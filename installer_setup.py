import json
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


TASK_NAME = "RM-Admin-Daily-Verification"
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
    "run.cjs",
]


def resource_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def create_shortcut(lnk_path, target_exe, work_dir):
    ps = (
        f'$s=(New-Object -ComObject WScript.Shell).CreateShortcut("{lnk_path}");'
        f'$s.TargetPath="{target_exe}";'
        f'$s.WorkingDirectory="{work_dir}";'
        f'$s.Save()'
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)


def perform_install(install_dir, rm_app_dir, sched_time, backend_url, api_key, log_cb=None):
    def log(msg):
        if log_cb:
            log_cb(msg + "\n")

    os.makedirs(install_dir, exist_ok=True)
    src_root = resource_dir()

    log(f"Installing RM Admin Scheduler to: {install_dir}")
    exe_src = os.path.join(src_root, "RM-Admin-Scheduler.exe")
    if not os.path.isfile(exe_src):
        exe_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "RM-Admin-Scheduler.exe")
    exe_dst = os.path.join(install_dir, "RM-Admin-Scheduler.exe")
    shutil.copy2(exe_src, exe_dst)
    log("Copied RM-Admin-Scheduler.exe")

    for name in HARNESS_FILES:
        src = os.path.join(src_root, name)
        if not os.path.isfile(src):
            src = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(install_dir, name))
            log(f"Copied {name}")

    if not os.path.isdir(os.path.join(install_dir, "node_modules")):
        log("Installing Node.js dependencies (npm ci)...")
        subprocess.run("npm ci --omit=dev", cwd=install_dir, shell=True, capture_output=True)

    cfg = {
        "project_dir": install_dir,
        "rm_app_dir": rm_app_dir,
        "run_zoom": True,
        "zoom_mode": "window",
        "run_webex": True,
        "webex_mode": "window",
        "run_meet": True,
        "run_core": False,
        "schedule_time": sched_time,
        "schedule_freq": "DAILY",
        "backend_url": backend_url,
        "automation_key": api_key,
    }
    with open(os.path.join(install_dir, "admin-schedule.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    log("Saved admin-schedule.json")

    # Register Windows Task Scheduler daily morning job
    target_cmd = f'"{exe_dst}" --run-scheduled'
    res = subprocess.run(
        ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", target_cmd, "/SC", "DAILY", "/ST", sched_time, "/F"],
        capture_output=True, text=True,
    )
    if res.returncode == 0:
        log(f"Scheduled daily morning task '{TASK_NAME}' at {sched_time}")
    else:
        log(f"Warning: Could not register task ({res.stderr or res.stdout})")

    # Desktop & Start Menu shortcuts
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    start_menu = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
    if os.path.isdir(desktop):
        create_shortcut(os.path.join(desktop, "RM Admin Scheduler.lnk"), exe_dst, install_dir)
    if os.path.isdir(start_menu):
        create_shortcut(os.path.join(start_menu, "RM Admin Scheduler.lnk"), exe_dst, install_dir)
    log("Created Desktop & Start Menu shortcuts")
    log("Installation complete!")


class SetupWizard:
    def __init__(self, root):
        self.root = root
        self.root.title("RM Admin Scheduler — Installer")
        self.root.geometry("620x460")
        self.root.configure(bg="#0f172a")

        outer = ttk.Frame(root, padding=20)
        outer.pack(fill="both", expand=True)

        tk.Label(outer, text="Install RM Admin Verification Scheduler", fg="#f8fafc", bg="#0f172a", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(outer, text="Installs the verification suite, creates shortcuts, and schedules daily morning runs.", fg="#94a3b8", bg="#0f172a", font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 14))

        self.var_dir = tk.StringVar(value=os.path.expandvars(r"%LOCALAPPDATA%\RM-Admin-Scheduler"))
        self.var_rm_dir = tk.StringVar(value=r"C:\Users\user\Documents\SUTRA-AI\Sutra-AI-APP")
        self.var_time = tk.StringVar(value="08:30")
        self.var_url = tk.StringVar(value="https://round-mate-ai.onrender.com")
        self.var_key = tk.StringVar(value="")

        for label, var, show in [
            ("Install Folder:", self.var_dir, ""),
            ("Morning Time (HH:MM):", self.var_time, ""),
            ("Backend URL:", self.var_url, ""),
            ("Automation Key (X-Automation-Key):", self.var_key, "*"),
        ]:
            row = tk.Frame(outer, bg="#0f172a")
            row.pack(fill="x", pady=4)
            tk.Label(row, text=label, fg="#cbd5e1", bg="#0f172a", width=28, anchor="w", font=("Segoe UI", 9)).pack(side="left")
            tk.Entry(row, textvariable=var, show=show, bg="#1e293b", fg="#f8fafc", insertbackground="#f8fafc", relief="flat", font=("Consolas", 9)).pack(side="left", fill="x", expand=True, ipady=4)

        self.log = tk.Text(outer, bg="#020617", fg="#94a3b8", height=9, relief="flat", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, pady=(12, 10))

        self.btn = tk.Button(outer, text="Install & Enable Daily Morning Schedule", command=self.start_install, bg="#16a34a", fg="#ffffff", relief="flat", padx=16, pady=8, font=("Segoe UI", 10, "bold"), cursor="hand2")
        self.btn.pack(anchor="e")

    def start_install(self):
        self.btn.config(state="disabled", text="Installing...")

        def worker():
            perform_install(
                self.var_dir.get().strip(),
                self.var_rm_dir.get().strip(),
                self.var_time.get().strip(),
                self.var_url.get().strip(),
                self.var_key.get().strip(),
                lambda m: self.root.after(0, lambda: (self.log.insert("end", m), self.log.see("end"))),
            )
            self.root.after(0, lambda: (
                self.btn.config(state="normal", text="Done"),
                messagebox.showinfo("Installed", "RM Admin Scheduler installed and scheduled successfully!"),
            ))

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    if "/S" in sys.argv or "--silent" in sys.argv:
        perform_install(
            os.path.expandvars(r"%LOCALAPPDATA%\RM-Admin-Scheduler"),
            r"C:\Users\user\Documents\SUTRA-AI\Sutra-AI-APP",
            "08:30",
            os.environ.get("PLATFORM_HEALTH_URL", "https://round-mate-ai.onrender.com"),
            os.environ.get("PLATFORM_HEALTH_AUTOMATION_KEY", ""),
        )
    else:
        root = tk.Tk()
        SetupWizard(root)
        root.mainloop()
