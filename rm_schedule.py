"""Windows scheduling helpers shared by the Admin Scheduler and its installer.

The morning task is registered from XML (not plain `schtasks /SC`) so it can set
StartWhenAvailable: if the PC was off or asleep at the scheduled time, Windows starts
the task as soon as it can, and the app then asks the user before running late.
A Startup-folder shortcut (`--check-missed`) covers sign-in after a shutdown.
"""
import getpass
import os
import subprocess
import tempfile
from datetime import datetime, timedelta
from xml.sax.saxutils import escape

TASK_NAME = "RM-Admin-Daily-Verification"
STARTUP_LNK = "RM Verification - missed run check.lnk"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def _trigger_xml(sched_time, freq):
    h, m = (int(x) for x in sched_time.split(":"))
    now = datetime.now()
    start = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if freq == "ONCE":
        if start <= now:
            start += timedelta(days=1)
        return f"<TimeTrigger><StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary><Enabled>true</Enabled></TimeTrigger>"
    if freq == "WEEKDAYS":
        days = "".join(f"<{d} />" for d in WEEKDAYS)
        sched = f"<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek>{days}</DaysOfWeek></ScheduleByWeek>"
    else:
        sched = "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
    return (f"<CalendarTrigger><StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary>"
            f"<Enabled>true</Enabled>{sched}</CalendarTrigger>")


def register_task(command, arguments, sched_time, freq):
    """Create/replace the morning task. Returns (ok, message)."""
    user = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}".lstrip("\\")
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>RM screen-share concealment verification</Description></RegistrationInfo>
  <Triggers>{_trigger_xml(sched_time, freq)}</Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT4H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{escape(command)}</Command><Arguments>{escape(arguments)}</Arguments></Exec>
  </Actions>
</Task>
"""
    fd, path = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-16") as f:
            f.write(xml)
        res = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", path, "/F"],
                             capture_output=True, text=True, creationflags=NO_WINDOW)
    finally:
        os.remove(path)
    return res.returncode == 0, (res.stderr or res.stdout).strip()


def delete_task():
    res = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    return res.returncode == 0, (res.stderr or res.stdout).strip()


def task_exists():
    res = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    return res.returncode == 0


def create_shortcut(lnk_path, target, work_dir, arguments=""):
    def q(s):
        return s.replace("'", "''")
    ps = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(lnk_path)}');"
        f"$s.TargetPath='{q(target)}';"
        f"$s.Arguments='{q(arguments)}';"
        f"$s.WorkingDirectory='{q(work_dir)}';"
        f"$s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, creationflags=NO_WINDOW)


def startup_shortcut_path():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu",
                        "Programs", "Startup", STARTUP_LNK)


def set_startup_check(enabled, target, work_dir, arguments):
    lnk = startup_shortcut_path()
    if enabled:
        os.makedirs(os.path.dirname(lnk), exist_ok=True)
        create_shortcut(lnk, target, work_dir, arguments)
    elif os.path.isfile(lnk):
        os.remove(lnk)
