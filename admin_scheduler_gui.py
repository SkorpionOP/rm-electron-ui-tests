import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk


APP_TITLE = "RM Admin Verification & Morning Scheduler"
TASK_NAME = "RM-Admin-Daily-Verification"


def get_exe_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def detect_project_dir():
    base = get_exe_dir()
    for candidate in (base, os.path.dirname(base), os.getcwd()):
        if os.path.isfile(os.path.join(candidate, "package.json")):
            return candidate
    return base


CONFIG_PATH = os.path.join(get_exe_dir(), "admin-schedule.json")


def load_config():
    defaults = {
        "project_dir": detect_project_dir(),
        "run_zoom": True,
        "zoom_mode": "window",
        "run_webex": True,
        "webex_mode": "window",
        "run_meet": True,
        "run_core": False,
        "schedule_time": "08:30",
        "schedule_freq": "DAILY",
        "backend_url": "https://round-mate-ai.onrender.com",
        "automation_key": "",
    }
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            defaults.update(data)
        except Exception:
            pass
    return defaults


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def run_suite_process(cmd, cwd, extra_env=None, log_cb=None):
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    if extra_env:
        env.update(extra_env)

    if log_cb:
        log_cb(f"\n$ {cmd}\n")

    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    for line in proc.stdout:
        if log_cb:
            log_cb(line)
    proc.wait()
    return proc.returncode


def run_scheduled_headless():
    cfg = load_config()
    proj = cfg.get("project_dir") or detect_project_dir()
    reports_dir = os.path.join(proj, "reports")
    os.makedirs(reports_dir, exist_ok=True)
    log_file = os.path.join(reports_dir, "admin-schedule-last-run.log")

    lines = [f"[{datetime.now().isoformat()}] Starting scheduled RM Admin verification\n"]

    def log(msg):
        lines.append(msg)

    common_env = {}
    if cfg.get("rm_app_dir"):
        common_env["RM_APP_DIR"] = cfg["rm_app_dir"].strip()
    if cfg.get("backend_url"):
        common_env["PLATFORM_HEALTH_URL"] = cfg["backend_url"].strip()
    if cfg.get("automation_key"):
        common_env["PLATFORM_HEALTH_AUTOMATION_KEY"] = cfg["automation_key"].strip()

    overall_rc = 0
    if cfg.get("run_zoom"):
        rc = run_suite_process(
            "npm run test:zoom",
            proj,
            {**common_env, "ZOOM_SHARE_MODE": cfg.get("zoom_mode", "window")},
            log,
        )
        if rc != 0:
            overall_rc = rc

    if cfg.get("run_webex"):
        rc = run_suite_process(
            "npm run test:webex",
            proj,
            {**common_env, "WEBEX_SHARE_MODE": cfg.get("webex_mode", "window")},
            log,
        )
        if rc != 0:
            overall_rc = rc

    if cfg.get("run_meet"):
        rc = run_suite_process("npm run test:meet", proj, common_env or None, log)
        if rc != 0:
            overall_rc = rc

    if cfg.get("run_core"):
        rc = run_suite_process("npm test", proj, common_env or None, log)
        if rc != 0:
            overall_rc = rc

    lines.append(f"\n[{datetime.now().isoformat()}] Finished with exit code {overall_rc}\n")
    with open(log_file, "w", encoding="utf-8") as f:
        f.writelines(lines)
    sys.exit(overall_rc)


class AdminSchedulerApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("880x820")
        self.root.configure(bg="#0f172a")
        self.cfg = load_config()
        self.running = False

        self._build_styles()
        self._build_ui()
        self.refresh_schedule_status()

    def _build_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#0f172a")
        style.configure("Card.TFrame", background="#1e293b", relief="flat")
        style.configure("TLabel", background="#0f172a", foreground="#e2e8f0", font=("Segoe UI", 10))
        style.configure("Card.TLabel", background="#1e293b", foreground="#e2e8f0", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#0f172a", foreground="#f8fafc", font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", background="#0f172a", foreground="#94a3b8", font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background="#1e293b", foreground="#38bdf8", font=("Segoe UI", 11, "bold"))
        style.configure("TCheckbutton", background="#1e293b", foreground="#e2e8f0", font=("Segoe UI", 10))
        style.map("TCheckbutton", background=[("active", "#1e293b")])

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="RM Admin Verification & Morning Scheduler", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="Run Zoom / Webex screenshare concealment checks manually or schedule automatic morning runs.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 12))

        # Project Directory Card
        dir_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        dir_card.pack(fill="x", pady=(0, 10))
        ttk.Label(dir_card, text="Test Harness Folder", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))
        dir_row = ttk.Frame(dir_card, style="Card.TFrame")
        dir_row.pack(fill="x")
        self.var_proj = tk.StringVar(value=self.cfg["project_dir"])
        tk.Entry(
            dir_row, textvariable=self.var_proj, bg="#0f172a", fg="#f8fafc", insertbackground="#f8fafc",
            relief="flat", font=("Consolas", 10)
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        tk.Button(
            dir_row, text="Browse...", command=self._browse_dir, bg="#334155", fg="#f8fafc",
            relief="flat", padx=12, pady=4, cursor="hand2"
        ).pack(side="right")

        # Suites Card
        suites_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        suites_card.pack(fill="x", pady=(0, 10))
        ttk.Label(suites_card, text="Verification Suites", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

        self.var_zoom = tk.BooleanVar(value=self.cfg["run_zoom"])
        self.var_zoom_mode = tk.StringVar(value=self.cfg["zoom_mode"])
        z_row = ttk.Frame(suites_card, style="Card.TFrame")
        z_row.pack(fill="x", pady=2)
        ttk.Checkbutton(z_row, text="Zoom Screen Share Concealment (npm run test:zoom)", variable=self.var_zoom).pack(side="left")
        ttk.Combobox(z_row, textvariable=self.var_zoom_mode, values=["window", "screen"], width=10, state="readonly").pack(side="right")
        ttk.Label(z_row, text="Share Mode:", style="Card.TLabel").pack(side="right", padx=(0, 6))

        self.var_webex = tk.BooleanVar(value=self.cfg["run_webex"])
        self.var_webex_mode = tk.StringVar(value=self.cfg["webex_mode"])
        w_row = ttk.Frame(suites_card, style="Card.TFrame")
        w_row.pack(fill="x", pady=2)
        ttk.Checkbutton(w_row, text="Webex Screen Share Concealment (npm run test:webex)", variable=self.var_webex).pack(side="left")
        ttk.Combobox(w_row, textvariable=self.var_webex_mode, values=["window", "screen"], width=10, state="readonly").pack(side="right")
        ttk.Label(w_row, text="Share Mode:", style="Card.TLabel").pack(side="right", padx=(0, 6))

        self.var_meet = tk.BooleanVar(value=self.cfg["run_meet"])
        ttk.Checkbutton(suites_card, text="Google Meet Screen Share Concealment (npm run test:meet)", variable=self.var_meet).pack(anchor="w", pady=2)

        self.var_core = tk.BooleanVar(value=self.cfg["run_core"])
        ttk.Checkbutton(suites_card, text="Core RM Electron UI + Pipeline + Latency (npm test)", variable=self.var_core).pack(anchor="w", pady=2)

        # Backend Reporting Card (X-Automation-Key)
        api_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        api_card.pack(fill="x", pady=(0, 10))
        ttk.Label(api_card, text="Backend Platform Health Reporting (X-Automation-Key)", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

        api_row1 = ttk.Frame(api_card, style="Card.TFrame")
        api_row1.pack(fill="x", pady=(0, 4))
        ttk.Label(api_row1, text="Backend URL:", style="Card.TLabel", width=16).pack(side="left")
        self.var_backend_url = tk.StringVar(value=self.cfg.get("backend_url", "https://round-mate-ai.onrender.com"))
        tk.Entry(
            api_row1, textvariable=self.var_backend_url, bg="#0f172a", fg="#f8fafc",
            insertbackground="#f8fafc", relief="flat", font=("Consolas", 9)
        ).pack(side="left", fill="x", expand=True, ipady=3)

        api_row2 = ttk.Frame(api_card, style="Card.TFrame")
        api_row2.pack(fill="x")
        ttk.Label(api_row2, text="Automation Key:", style="Card.TLabel", width=16).pack(side="left")
        self.var_api_key = tk.StringVar(value=self.cfg.get("automation_key", ""))
        tk.Entry(
            api_row2, textvariable=self.var_api_key, show="*", bg="#0f172a", fg="#f8fafc",
            insertbackground="#f8fafc", relief="flat", font=("Consolas", 9)
        ).pack(side="left", fill="x", expand=True, ipady=3)

        # Morning Schedule Card
        sched_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        sched_card.pack(fill="x", pady=(0, 10))
        ttk.Label(sched_card, text="Automatic Morning Schedule (Windows Task Scheduler)", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

        s_row = ttk.Frame(sched_card, style="Card.TFrame")
        s_row.pack(fill="x", pady=(0, 8))
        ttk.Label(s_row, text="Run Time (24h HH:MM):", style="Card.TLabel").pack(side="left")
        self.var_time = tk.StringVar(value=self.cfg["schedule_time"])
        tk.Entry(
            s_row, textvariable=self.var_time, width=8, bg="#0f172a", fg="#f8fafc",
            insertbackground="#f8fafc", relief="flat", font=("Consolas", 11), justify="center"
        ).pack(side="left", padx=(8, 16), ipady=3)

        ttk.Label(s_row, text="Frequency:", style="Card.TLabel").pack(side="left")
        self.var_freq = tk.StringVar(value=self.cfg["schedule_freq"])
        ttk.Combobox(s_row, textvariable=self.var_freq, values=["DAILY", "WEEKDAYS", "ONCE"], width=12, state="readonly").pack(side="left", padx=(8, 0))

        self.lbl_sched_status = ttk.Label(sched_card, text="Schedule Status: Checking...", style="Card.TLabel")
        self.lbl_sched_status.pack(anchor="w", pady=(0, 8))

        s_btns = ttk.Frame(sched_card, style="Card.TFrame")
        s_btns.pack(fill="x")
        tk.Button(
            s_btns, text="Save & Enable Morning Schedule", command=self.enable_schedule,
            bg="#0284c7", fg="#ffffff", relief="flat", padx=12, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2"
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            s_btns, text="Refresh Status", command=self.refresh_schedule_status,
            bg="#334155", fg="#f8fafc", relief="flat", padx=10, pady=6, cursor="hand2"
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            s_btns, text="Disable Schedule", command=self.disable_schedule,
            bg="#991b1b", fg="#ffffff", relief="flat", padx=10, pady=6, cursor="hand2"
        ).pack(side="left")

        # Action Bar
        act_row = ttk.Frame(outer)
        act_row.pack(fill="x", pady=(0, 8))
        self.btn_run = tk.Button(
            act_row, text="▶ Run Selected Tests Now", command=self.run_now,
            bg="#16a34a", fg="#ffffff", relief="flat", padx=16, pady=8, font=("Segoe UI", 10, "bold"), cursor="hand2"
        )
        self.btn_run.pack(side="left", padx=(0, 10))
        tk.Button(
            act_row, text="Open Latest Report", command=self.open_latest_report,
            bg="#334155", fg="#f8fafc", relief="flat", padx=12, pady=8, cursor="hand2"
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            act_row, text="Open Reports Folder", command=self.open_reports_folder,
            bg="#334155", fg="#f8fafc", relief="flat", padx=12, pady=8, cursor="hand2"
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            act_row, text="Install Missing Apps", command=self.install_missing_apps,
            bg="#0f766e", fg="#ffffff", relief="flat", padx=12, pady=8, cursor="hand2"
        ).pack(side="left")

        self.lbl_run_status = ttk.Label(act_row, text="Idle", style="Sub.TLabel")
        self.lbl_run_status.pack(side="right")

        # Live Log Output
        self.log_box = scrolledtext.ScrolledText(
            outer, bg="#020617", fg="#cbd5e1", insertbackground="#cbd5e1",
            font=("Consolas", 9), relief="flat", height=14
        )
        self.log_box.pack(fill="both", expand=True)

    def _browse_dir(self):
        chosen = filedialog.askdirectory(initialdir=self.var_proj.get())
        if chosen:
            self.var_proj.set(os.path.normpath(chosen))

    def _current_cfg(self):
        cfg = {
            "project_dir": self.var_proj.get().strip(),
            "rm_app_dir": self.cfg.get("rm_app_dir", r"C:\Users\user\Documents\SUTRA-AI\Sutra-AI-APP"),
            "run_zoom": self.var_zoom.get(),
            "zoom_mode": self.var_zoom_mode.get(),
            "run_webex": self.var_webex.get(),
            "webex_mode": self.var_webex_mode.get(),
            "run_meet": self.var_meet.get(),
            "run_core": self.var_core.get(),
            "schedule_time": self.var_time.get().strip(),
            "schedule_freq": self.var_freq.get(),
            "backend_url": self.var_backend_url.get().strip(),
            "automation_key": self.var_api_key.get().strip(),
        }
        save_config(cfg)
        return cfg

    def append_log(self, text):
        self.root.after(0, lambda: (self.log_box.insert("end", text), self.log_box.see("end")))

    def enable_schedule(self):
        cfg = self._current_cfg()
        t_str = cfg["schedule_time"]
        try:
            datetime.strptime(t_str, "%H:%M")
        except ValueError:
            messagebox.showerror("Invalid Time", "Please enter time in 24-hour HH:MM format (e.g. 08:30).")
            return

        if getattr(sys, "frozen", False):
            target = f'"{os.path.abspath(sys.executable)}" --run-scheduled'
        else:
            target = f'"{sys.executable}" "{os.path.abspath(__file__)}" --run-scheduled'

        freq = cfg["schedule_freq"]
        if freq == "WEEKDAYS":
            sc_args = ["/SC", "WEEKLY", "/D", "MON,TUE,WED,THU,FRI"]
        else:
            sc_args = ["/SC", freq]

        cmd = ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", target, *sc_args, "/ST", t_str, "/F"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            self.append_log(f"[SCHEDULE] Enabled '{TASK_NAME}' at {t_str} ({freq})\n")
            self.refresh_schedule_status()
            messagebox.showinfo("Schedule Saved", f"Morning verification scheduled at {t_str} ({freq}).")
        else:
            self.append_log(f"[SCHEDULE ERROR] {res.stderr or res.stdout}\n")
            messagebox.showerror("Schedule Failed", res.stderr or res.stdout)

    def disable_schedule(self):
        res = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
        if res.returncode == 0:
            self.append_log(f"[SCHEDULE] Removed '{TASK_NAME}'\n")
        else:
            self.append_log(f"[SCHEDULE] {res.stderr or res.stdout}\n")
        self.refresh_schedule_status()

    def refresh_schedule_status(self):
        res = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"], capture_output=True, text=True)
        if res.returncode != 0:
            self.lbl_sched_status.config(text="Schedule Status: Not scheduled", foreground="#94a3b8")
            return
        next_run = "Unknown"
        status = "Ready"
        for line in res.stdout.splitlines():
            if line.startswith("Next Run Time:"):
                next_run = line.split(":", 1)[1].strip()
            elif line.startswith("Status:"):
                status = line.split(":", 1)[1].strip()
        self.lbl_sched_status.config(
            text=f"Schedule Status: Active ({status}) · Next Run: {next_run}",
            foreground="#4ade80",
        )

    def run_now(self):
        if self.running:
            return
        cfg = self._current_cfg()
        proj = cfg["project_dir"]
        if not os.path.isfile(os.path.join(proj, "package.json")):
            messagebox.showerror("Invalid Folder", f"package.json not found in:\n{proj}")
            return

        common_env = {}
        if cfg.get("rm_app_dir"):
            common_env["RM_APP_DIR"] = cfg["rm_app_dir"]
        if cfg.get("backend_url"):
            common_env["PLATFORM_HEALTH_URL"] = cfg["backend_url"]
        if cfg.get("automation_key"):
            common_env["PLATFORM_HEALTH_AUTOMATION_KEY"] = cfg["automation_key"]

        suites = []
        if cfg["run_zoom"]:
            suites.append(("Zoom Screen Share", "npm run test:zoom", {**common_env, "ZOOM_SHARE_MODE": cfg["zoom_mode"]}))
        if cfg["run_webex"]:
            suites.append(("Webex Screen Share", "npm run test:webex", {**common_env, "WEBEX_SHARE_MODE": cfg["webex_mode"]}))
        if cfg["run_meet"]:
            suites.append(("Google Meet Screen Share", "npm run test:meet", common_env or None))
        if cfg["run_core"]:
            suites.append(("Core UI & Pipeline", "npm test", common_env or None))

        if not suites:
            messagebox.showwarning("No Suite Selected", "Please select at least one verification suite.")
            return

        self.running = True
        self.btn_run.config(state="disabled", text="Running...")
        self.lbl_run_status.config(text="Running...", foreground="#38bdf8")
        self.log_box.delete("1.0", "end")

        def worker():
            failed = []
            for label, cmd, env_vars in suites:
                self.append_log(f"\n=== Starting: {label} ===\n")
                rc = run_suite_process(cmd, proj, env_vars, self.append_log)
                if rc != 0:
                    failed.append(f"{label} (exit {rc})")

            def finish():
                self.running = False
                self.btn_run.config(state="normal", text="▶ Run Selected Tests Now")
                if failed:
                    self.lbl_run_status.config(text=f"FAILED: {', '.join(failed)}", foreground="#f87171")
                else:
                    self.lbl_run_status.config(text="All selected suites PASSED!", foreground="#4ade80")

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def open_latest_report(self):
        proj = self.var_proj.get().strip()
        reports_dir = os.path.join(proj, "reports")
        if not os.path.isdir(reports_dir):
            messagebox.showinfo("No Reports", "No reports folder found yet.")
            return
        candidates = []
        for name in os.listdir(reports_dir):
            rep = os.path.join(reports_dir, name, "report.html")
            if os.path.isfile(rep):
                candidates.append((os.path.getmtime(rep), rep))
        if not candidates:
            messagebox.showinfo("No Reports", "No HTML reports found yet.")
            return
        candidates.sort(reverse=True)
        webbrowser.open(f"file:///{candidates[0][1].replace(os.sep, '/')}")

    def open_reports_folder(self):
        proj = self.var_proj.get().strip()
        reports_dir = os.path.join(proj, "reports")
        os.makedirs(reports_dir, exist_ok=True)
        os.startfile(reports_dir)

    def install_missing_apps(self):
        if self.running:
            return
        proj = self.var_proj.get().strip()
        self.running = True
        self.btn_run.config(state="disabled")
        self.lbl_run_status.config(text="Checking / Installing Zoom & Webex...", foreground="#38bdf8")
        self.lbl_run_status.config(text="Checking / Installing Zoom, Webex & RM...", foreground="#38bdf8")

        def check_or_install_rm():
            rm_paths = [
                r"C:\Program Files\RM\RM.exe",
                r"C:\Program Files (x86)\RM\RM.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\RM\RM.exe"),
            ]
            rm_exe = next((p for p in rm_paths if os.path.isfile(p)), None)
            if rm_exe:
                self.append_log(f'\n{{"app": "RM", "status": "already_installed", "path": "{rm_exe}"}}\n')
            else:
                # Look for RM Setup *.exe in parent directory or Sutra-AI-APP/release
                parent = os.path.dirname(proj)
                setup_exe = None
                for search_dir in (parent, os.path.join(parent, "Sutra-AI-APP", "release")):
                    if os.path.isdir(search_dir):
                        for name in sorted(os.listdir(search_dir), reverse=True):
                            if name.lower().startswith("rm setup") and name.lower().endswith(".exe"):
                                setup_exe = os.path.join(search_dir, name)
                                break
                    if setup_exe:
                        break
                if setup_exe:
                    self.append_log(f"\n[RM] Installing from {setup_exe}...\n")
                    subprocess.run([setup_exe, "/S"], check=False)
                    rm_exe = next((p for p in rm_paths if os.path.isfile(p)), None)
                    status = "installed" if rm_exe else "installer_finished"
                    self.append_log(f'{{"app": "RM", "status": "{status}", "path": "{rm_exe or setup_exe}"}}\n')
                else:
                    self.append_log('\n{"app": "RM", "status": "not_found", "message": "RM.exe and RM Setup installer not found"}\n')

            # Also ensure Sutra-AI-APP Electron dependencies are present for Playwright harness
            app_dir = os.path.join(os.path.dirname(proj), "Sutra-AI-APP")
            electron_exe = os.path.join(app_dir, "node_modules", "electron", "dist", "electron.exe")
            if os.path.isfile(electron_exe):
                self.append_log(f'{{"app": "RM-Electron", "status": "already_installed", "path": "{electron_exe}"}}\n')
            elif os.path.isfile(os.path.join(app_dir, "package.json")):
                self.append_log(f"\n[RM-Electron] Installing dependencies in {app_dir}...\n")
                run_suite_process("npm install", app_dir, None, self.append_log)

        def worker():
            run_suite_process("python zoom_manager.py install", proj, None, self.append_log)
            run_suite_process("python webex_manager.py install", proj, None, self.append_log)
            check_or_install_rm()
            self.root.after(0, lambda: (
                setattr(self, "running", False),
                self.btn_run.config(state="normal"),
                self.lbl_run_status.config(text="Zoom & Webex ready", foreground="#4ade80"),
                self.lbl_run_status.config(text="Zoom, Webex & RM ready", foreground="#4ade80"),
            ))

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    if "--run-scheduled" in sys.argv:
        run_scheduled_headless()
    else:
        root = tk.Tk()
        AdminSchedulerApp(root)
        root.mainloop()
