import json
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import rm_schedule


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_RM_APP_DIR = r"C:\Users\user\Documents\SUTRA-AI\Sutra-AI-APP"

# Everything the scheduler needs at runtime. build_installer.py bundles exactly this list,
# so adding a new suite only needs a new entry here (plus its npm script in package.json).
HARNESS_FILES = [
    "package.json",
    "package-lock.json",
    "pipeline.config.json",
    "mock-backend.cjs",
    "platform_health_reporter.cjs",
    "capture_screen.py",
    "zoom_manager.py",
    "zoom_screenshare_verification.cjs",
    "webex_manager.py",
    "webex_screenshare_verification.cjs",
    "meet_screenshare_verification.cjs",
    "teams_manager.py",
    "teams_screenshare_verification.cjs",
    "coding_platforms_verification.cjs",
    "run.cjs",
]


def resource_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


create_shortcut = rm_schedule.create_shortcut


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def verify_test_scripts(install_dir):
    """Every `npm run test*` script must point at a file that was actually installed."""
    try:
        with open(os.path.join(install_dir, "package.json"), "r", encoding="utf-8") as f:
            scripts = json.load(f).get("scripts", {})
    except Exception as e:
        return [f"package.json unreadable: {e}"]
    problems = []
    for name, cmd in scripts.items():
        parts = cmd.split()
        if name.startswith("test") and len(parts) >= 2 and parts[0] == "node":
            if not os.path.isfile(os.path.join(install_dir, parts[1])):
                problems.append(f"'{name}' needs {parts[1]}, which is not installed")
    return problems


def perform_install(install_dir, rm_app_dir, sched_time, backend_url, api_key, log_cb=None):
    """Install or update the harness. Returns a list of warnings (empty = clean install)."""
    warnings = []

    def log(msg):
        if log_cb:
            log_cb(msg + "\n")
        else:
            print(msg)

    def warn(msg):
        warnings.append(msg)
        log("WARNING: " + msg)

    os.makedirs(install_dir, exist_ok=True)
    os.makedirs(os.path.join(install_dir, "reports"), exist_ok=True)
    src_root = resource_dir()
    here = os.path.dirname(os.path.abspath(__file__))

    log(f"Installing RM Admin Scheduler to: {install_dir}")
    exe_src = os.path.join(src_root, "RM-Admin-Scheduler.exe")
    if not os.path.isfile(exe_src):
        exe_src = os.path.join(here, "dist", "RM-Admin-Scheduler.exe")
    exe_dst = os.path.join(install_dir, "RM-Admin-Scheduler.exe")
    try:
        shutil.copy2(exe_src, exe_dst)
        log("Copied RM-Admin-Scheduler.exe")
    except PermissionError:
        warn("RM-Admin-Scheduler.exe is in use. Close the scheduler window and run the installer again.")
    except OSError as e:
        warn(f"Could not copy RM-Admin-Scheduler.exe ({e})")

    old_lock = _read(os.path.join(install_dir, "package-lock.json"))
    for name in HARNESS_FILES:
        src = os.path.join(src_root, name)
        if not os.path.isfile(src):
            src = os.path.join(here, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(install_dir, name))
            log(f"Copied {name}")
        else:
            warn(f"{name} is missing from this installer build")

    for problem in verify_test_scripts(install_dir):
        warn(problem)

    deps_missing = not os.path.isdir(os.path.join(install_dir, "node_modules", "playwright-core"))
    if deps_missing or old_lock != _read(os.path.join(install_dir, "package-lock.json")):
        log("Installing Node.js dependencies (npm ci)...")
        res = subprocess.run("npm ci --omit=dev", cwd=install_dir, shell=True, capture_output=True,
                             text=True, creationflags=NO_WINDOW)
        if res.returncode != 0:
            warn("npm ci failed: " + (res.stderr or res.stdout).strip()[-400:])
        else:
            log("Node.js dependencies installed")

    # Keep the admin's existing choices (suites, schedule, key) when updating an install.
    cfg_path = os.path.join(install_dir, "admin-schedule.json")
    cfg = {
        "run_zoom": True, "zoom_mode": "screen",
        "run_webex": True, "webex_mode": "screen",
        "run_teams": True, "teams_mode": "screen",
        "run_meet": True, "run_coding": True, "run_core": False,
        "schedule_freq": "DAILY",
        "catchup_prompt": True,
        "email_enabled": False,
    }
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
            log("Kept existing settings from admin-schedule.json")
        except Exception:
            pass
    cfg["project_dir"] = install_dir
    cfg["rm_app_dir"] = rm_app_dir or cfg.get("rm_app_dir", "")
    cfg["schedule_time"] = sched_time or cfg.get("schedule_time", "08:30")
    cfg["backend_url"] = backend_url or cfg.get("backend_url", "https://round-mate-ai.onrender.com")
    if api_key:
        cfg["automation_key"] = api_key
    cfg.setdefault("automation_key", "")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    log("Saved admin-schedule.json")

    freq = cfg.get("schedule_freq", "DAILY")
    ok, msg = rm_schedule.register_task(exe_dst, "--run-scheduled", cfg["schedule_time"], freq)
    if ok:
        log(f"Scheduled '{rm_schedule.TASK_NAME}' at {cfg['schedule_time']} ({freq}), catches up if the PC was off/asleep")
    else:
        warn(f"Could not register scheduled task ({msg})")
    rm_schedule.set_startup_check(ok and cfg.get("catchup_prompt", True), exe_dst, install_dir, "--check-missed")
    if ok and cfg.get("catchup_prompt", True):
        log("Added sign-in check that offers to run a missed morning verification")

    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    start_menu = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
    if os.path.isdir(desktop):
        create_shortcut(os.path.join(desktop, "RM Admin Scheduler.lnk"), exe_dst, install_dir)
    if os.path.isdir(start_menu):
        create_shortcut(os.path.join(start_menu, "RM Admin Scheduler.lnk"), exe_dst, install_dir)
    log("Created Desktop & Start Menu shortcuts")
    log(f"Reports will be saved to: {os.path.join(install_dir, 'reports')}")
    log("Installation finished with warnings." if warnings else "Installation complete!")
    return warnings


class SetupWizard:
    def __init__(self, root):
        self.root = root
        self.root.title("RM Admin Scheduler — Installer")
        self.root.geometry("640x500")
        self.root.configure(bg="#0f172a")

        outer = ttk.Frame(root, padding=20)
        outer.pack(fill="both", expand=True)
        ttk.Style().configure("TFrame", background="#0f172a")

        tk.Label(outer, text="Install RM Admin Verification Scheduler", fg="#f8fafc", bg="#0f172a", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(outer, text="Installs or updates the verification suite, creates shortcuts, and schedules daily morning runs.\nRe-running it on an existing install keeps your settings.", fg="#94a3b8", bg="#0f172a", font=("Segoe UI", 9), justify="left").pack(anchor="w", pady=(2, 14))

        self.var_dir = tk.StringVar(value=os.path.expandvars(r"%LOCALAPPDATA%\RM-Admin-Scheduler"))
        self.var_rm_dir = tk.StringVar(value=DEFAULT_RM_APP_DIR)
        self.var_time = tk.StringVar(value="08:30")
        self.var_url = tk.StringVar(value="https://round-mate-ai.onrender.com")
        self.var_key = tk.StringVar(value="")

        for label, var, show in [
            ("Install Folder:", self.var_dir, ""),
            ("RM App Folder (Sutra-AI-APP):", self.var_rm_dir, ""),
            ("Morning Time (HH:MM):", self.var_time, ""),
            ("Backend URL:", self.var_url, ""),
            ("Automation Key (blank = keep):", self.var_key, "*"),
        ]:
            row = tk.Frame(outer, bg="#0f172a")
            row.pack(fill="x", pady=4)
            tk.Label(row, text=label, fg="#cbd5e1", bg="#0f172a", width=28, anchor="w", font=("Segoe UI", 9)).pack(side="left")
            tk.Entry(row, textvariable=var, show=show, bg="#1e293b", fg="#f8fafc", insertbackground="#f8fafc", relief="flat", font=("Consolas", 9)).pack(side="left", fill="x", expand=True, ipady=4)

        self.log = tk.Text(outer, bg="#020617", fg="#94a3b8", height=9, relief="flat", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, pady=(12, 10))

        self.btn = tk.Button(outer, text="Install & Enable Daily Morning Schedule", command=self.start_install, bg="#16a34a", fg="#ffffff", relief="flat", padx=16, pady=8, font=("Segoe UI", 10, "bold"), cursor="hand2")
        self.btn.pack(anchor="e")

    def launch_and_close(self):
        exe_path = os.path.join(self.var_dir.get().strip(), "RM-Admin-Scheduler.exe")
        if os.path.isfile(exe_path):
            subprocess.Popen([exe_path], cwd=os.path.dirname(exe_path), creationflags=NO_WINDOW)
        self.root.destroy()

    def start_install(self):
        self.btn.config(state="disabled", text="Installing...")

        def worker():
            warnings = perform_install(
                self.var_dir.get().strip(),
                self.var_rm_dir.get().strip(),
                self.var_time.get().strip(),
                self.var_url.get().strip(),
                self.var_key.get().strip(),
                lambda m: self.root.after(0, lambda: (self.log.insert("end", m), self.log.see("end"))),
            )

            def done():
                self.btn.config(state="normal", text="Open RM Admin Scheduler", command=self.launch_and_close)
                if warnings:
                    messagebox.showwarning("Installed with warnings", "\n\n".join(warnings))
                else:
                    messagebox.showinfo("Installed", "RM Admin Scheduler installed and scheduled successfully!")

            self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    if "/S" in sys.argv or "--silent" in sys.argv:
        # Silent mode keeps an existing install's schedule time and backend settings.
        problems = perform_install(
            os.path.expandvars(r"%LOCALAPPDATA%\RM-Admin-Scheduler"),
            DEFAULT_RM_APP_DIR,
            "",
            os.environ.get("PLATFORM_HEALTH_URL", ""),
            os.environ.get("PLATFORM_HEALTH_AUTOMATION_KEY", ""),
        )
        sys.exit(1 if problems else 0)
    else:
        root = tk.Tk()
        SetupWizard(root)
        root.mainloop()
