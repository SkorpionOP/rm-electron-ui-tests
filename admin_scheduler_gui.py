import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

import rm_mailer
import rm_schedule
from rm_schedule import TASK_NAME


APP_TITLE = "RM Verification"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CATCHUP_GRACE_MIN = 15  # a scheduled start later than this counts as "missed" and asks first

# One entry per test suite. `script` is the npm script name in package.json,
# `prefix` is the report folder name prefix the suite writes under reports/.
SUITES = [
    {
        "key": "zoom", "cfg": "run_zoom", "default": True,
        "title": "Zoom",
        "desc": "RM overlay stays hidden while you share your screen in a Zoom meeting",
        "script": "test:zoom", "file": "zoom_screenshare_verification.cjs",
        "prefix": "zoom-screenshare-", "mode_key": "zoom_mode", "mode_env": "ZOOM_SHARE_MODE",
    },
    {
        "key": "webex", "cfg": "run_webex", "default": True,
        "title": "Webex",
        "desc": "RM overlay stays hidden while you share your screen in a Webex meeting",
        "script": "test:webex", "file": "webex_screenshare_verification.cjs",
        "prefix": "webex-screenshare-", "mode_key": "webex_mode", "mode_env": "WEBEX_SHARE_MODE",
    },
    {
        "key": "meet", "cfg": "run_meet", "default": True,
        "title": "Google Meet",
        "desc": "RM overlay stays hidden while you present in Google Meet",
        "script": "test:meet", "file": "meet_screenshare_verification.cjs",
        "prefix": "meet-screenshare-",
    },
    {
        "key": "teams", "cfg": "run_teams", "default": True,
        "title": "Microsoft Teams",
        "desc": "RM overlay stays hidden while you share in a Teams meeting",
        "script": "test:teams", "file": "teams_screenshare_verification.cjs",
        "prefix": "teams-screenshare-", "mode_key": "teams_mode", "mode_env": "TEAMS_SHARE_MODE",
    },
    {
        "key": "coding", "cfg": "run_coding", "default": True,
        "title": "Coding sites",
        "desc": "RM overlay stays hidden on HackerRank, LeetCode, CodeSignal and CoderPad",
        "script": "test:coding", "file": "coding_platforms_verification.cjs",
        "prefix": "coding-platforms-",
    },
    {
        "key": "core", "cfg": "run_core", "default": False,
        "title": "Core app checks",
        "desc": "RM app window, answer pipeline and response speed (no meeting needed)",
        "script": "test", "file": "run.cjs",
        "prefix": "core-",
    },
]

SHARE_MODES = {"Window": "window", "Entire screen": "screen"}
FREQUENCIES = {"Every day": "DAILY", "Weekdays only": "WEEKDAYS", "Just once": "ONCE"}

C = {
    "bg": "#0f172a", "card": "#1e293b", "field": "#0b1222", "line": "#334155",
    "text": "#e2e8f0", "white": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8",
    "green": "#16a34a", "blue": "#0284c7", "red": "#991b1b", "btn": "#334155",
}

BADGES = {
    "pass": ("#14532d", "#4ade80"),
    "fail": ("#7f1d1d", "#fca5a5"),
    "running": ("#075985", "#7dd3fc"),
    "queued": ("#334155", "#cbd5e1"),
    "warn": ("#78350f", "#fcd34d"),
    "none": ("#273449", "#94a3b8"),
}

BANNERS = {
    "pass": ("#14532d", "✔"),
    "fail": ("#7f1d1d", "✖"),
    "running": ("#075985", "⟳"),
    "none": ("#1e293b", "•"),
}


# ---------------------------------------------------------------- config --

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
    proj = detect_project_dir()
    sibling_app = os.path.join(os.path.dirname(proj), "Sutra-AI-APP")
    defaults = {
        "project_dir": proj,
        "rm_app_dir": sibling_app if os.path.isdir(sibling_app) else "",
        "zoom_mode": "screen",
        "webex_mode": "screen",
        "teams_mode": "screen",
        "schedule_time": "08:30",
        "schedule_freq": "DAILY",
        "backend_url": "https://round-mate-ai.onrender.com",
        "automation_key": "",
        "catchup_prompt": True,
        "email_enabled": False,
        "email_to": "",
        "email_when": "always",
        "email_attach_reports": True,
        "email_manual_runs": False,
        "smtp_preset": "Gmail",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_security": "STARTTLS",
        "smtp_user": "",
        "smtp_password": "",
        "email_from": "",
        "google_email": "",
        "google_password": "",
        "zoom_email": "",
        "zoom_password": "",
        "webex_email": "",
        "webex_password": "",
        "teams_email": "",
        "teams_password": "",
    }
    for s in SUITES:
        defaults[s["cfg"]] = s["default"]
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                defaults.update(json.load(f))
        except Exception:
            pass
    return defaults


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def reports_dir_for(proj):
    return os.path.join(proj, "reports")


def suite_env(cfg, suite):
    """Environment for one suite run. RM_REPORTS_DIR pins where reports land."""
    env = {"RM_REPORTS_DIR": reports_dir_for(cfg["project_dir"])}
    if cfg.get("rm_app_dir"):
        env["RM_APP_DIR"] = cfg["rm_app_dir"].strip()
    if cfg.get("backend_url"):
        env["PLATFORM_HEALTH_URL"] = cfg["backend_url"].strip()
    if cfg.get("automation_key"):
        env["PLATFORM_HEALTH_AUTOMATION_KEY"] = cfg["automation_key"].strip()
    for cfg_k, env_k in (
        ("google_email", "GOOGLE_EMAIL"),
        ("zoom_email", "ZOOM_EMAIL"),
        ("webex_email", "WEBEX_EMAIL"),
        ("teams_email", "TEAMS_EMAIL"),
    ):
        val = (cfg.get(cfg_k) or "").strip()
        if val:
            env[env_k] = val
    for cfg_k, env_k in (
        ("google_password", "GOOGLE_PASSWORD"),
        ("zoom_password", "ZOOM_PASSWORD"),
        ("webex_password", "WEBEX_PASSWORD"),
        ("teams_password", "TEAMS_PASSWORD"),
    ):
        val = rm_mailer.decrypt_secret(cfg.get(cfg_k, ""))
        if val:
            env[env_k] = val
    if suite.get("mode_env"):
        env[suite["mode_env"]] = cfg.get(suite["mode_key"], "screen")
    return env


def suite_command(suite):
    return "npm test" if suite["script"] == "test" else f"npm run {suite['script']}"


def preflight(proj, suite):
    """Return a human-readable problem if the suite can't run from `proj`, else None."""
    pkg_path = os.path.join(proj, "package.json")
    try:
        with open(pkg_path, "r", encoding="utf-8") as f:
            scripts = json.load(f).get("scripts", {})
    except Exception:
        return f"package.json not found in {proj}"
    if suite["script"] not in scripts:
        return (f"The harness folder is out of date ('{suite['script']}' is missing from package.json). "
                "Run the installer again to update it.")
    if not os.path.isfile(os.path.join(proj, suite["file"])):
        return f"{suite['file']} is missing from the harness folder. Run the installer again to update it."
    if not os.path.isdir(os.path.join(proj, "node_modules", "playwright-core")):
        return "Node dependencies are not installed. Run 'npm ci' in the harness folder or re-run the installer."
    return None


def summarize_report(folder):
    res_path = os.path.join(folder, "results.json")
    html = os.path.join(folder, "report.html")
    info = {
        "folder": folder,
        "report": html if os.path.isfile(html) else None,
        "time": os.path.getmtime(res_path if os.path.isfile(res_path) else folder),
        "passed": 0, "failed": 0, "total": 0, "state": "warn",
    }
    try:
        with open(res_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("results", []) if isinstance(data, dict) else data
        for item in items:
            status = str(item.get("status", "")).upper()
            info["total"] += 1
            if status == "PASS":
                info["passed"] += 1
            elif status == "FAIL":
                info["failed"] += 1
        if info["failed"]:
            info["state"] = "fail"
        elif info["passed"]:
            info["state"] = "pass"
    except Exception:
        pass
    return info


def latest_report(reports_dir, prefix, since=None):
    if not os.path.isdir(reports_dir):
        return None
    best = None
    for name in os.listdir(reports_dir):
        path = os.path.join(reports_dir, name)
        if not (name.startswith(prefix) and os.path.isdir(path)):
            continue
        mtime = os.path.getmtime(path)
        if since is not None and mtime < since - 2:
            continue
        if best is None or mtime > best[0]:
            best = (mtime, path)
    return summarize_report(best[1]) if best else None


def friendly_time(ts):
    d = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    if d.date() == today:
        day = "Today"
    elif d.date() == today - timedelta(days=1):
        day = "Yesterday"
    else:
        day = d.strftime("%d %b")
    return f"{day} {d:%H:%M}"


def friendly_next_run(raw):
    """schtasks prints the next run in the system locale; show 'Tomorrow 08:30' when we can parse it."""
    now = datetime.now()
    candidates = []
    for fmt in ("%d-%m-%Y %H:%M:%S", "%m-%d-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S",
                "%m/%d/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            d = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if d >= now - timedelta(minutes=1):
            candidates.append(d)
    if not candidates:
        return raw
    d = min(candidates)
    if d.date() == now.date():
        day = "Today"
    elif d.date() == now.date() + timedelta(days=1):
        day = "Tomorrow"
    else:
        day = d.strftime("%a %d %b")
    return f"{day} {d:%H:%M}"


def run_suite_process(cmd, cwd, extra_env=None, log_cb=None):
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    if extra_env:
        env.update(extra_env)

    if log_cb:
        log_cb(f"\n$ {cmd}\n")

    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, shell=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        creationflags=NO_WINDOW,
    )
    for line in proc.stdout:
        if log_cb:
            log_cb(line)
    proc.wait()
    return proc.returncode


# ------------------------------------------------- run state / catch-up --

STATE_PATH = os.path.join(get_exe_dir(), "run-state.json")


def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def update_state(**changes):
    state = load_state()
    state.update(changes)
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass


def mark_run_started():
    update_state(last_run_started=datetime.now().isoformat(timespec="seconds"))


def scheduled_time_today(cfg, now):
    freq = cfg.get("schedule_freq", "DAILY")
    if freq == "ONCE" or (freq == "WEEKDAYS" and now.weekday() >= 5):
        return None
    try:
        h, m = (int(x) for x in cfg.get("schedule_time", "08:30").split(":"))
    except ValueError:
        return None
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


def missed_run_today(cfg, now=None):
    """Today's scheduled datetime if it was missed and the user hasn't been asked yet, else None."""
    now = now or datetime.now()
    if not cfg.get("catchup_prompt", True):
        return None
    sched = scheduled_time_today(cfg, now)
    if not sched or now < sched + timedelta(minutes=CATCHUP_GRACE_MIN):
        return None
    state = load_state()
    if state.get("last_prompt_date") == now.date().isoformat():
        return None
    try:
        last = datetime.fromisoformat(state.get("last_run_started", ""))
        if last >= sched - timedelta(hours=1):
            return None  # it already ran (or someone ran it by hand) this morning
    except ValueError:
        pass
    if not rm_schedule.task_exists():
        return None
    return sched


_mutex = None


def acquire_single_instance(name):
    """Startup check and a late scheduled start can fire together; only one may prompt."""
    global _mutex
    import ctypes
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, name)
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def self_command(*args):
    """(command, arguments) that re-launches this app with `args`."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable), " ".join(args)
    return sys.executable, " ".join([f'"{os.path.abspath(__file__)}"', *args])


def apply_schedule(cfg):
    """Register the morning task and the sign-in missed-run check. Returns (ok, message)."""
    command, arguments = self_command("--run-scheduled")
    ok, msg = rm_schedule.register_task(command, arguments, cfg["schedule_time"], cfg["schedule_freq"])
    target, args = self_command("--check-missed")
    rm_schedule.set_startup_check(ok and cfg.get("catchup_prompt", True), target, get_exe_dir(), args)
    return ok, msg


def show_catchup_prompt(cfg, sched):
    """Ask whether to run the missed morning check now. Opens the dashboard and runs on 'Run now'."""
    update_state(last_prompt_date=datetime.now().date().isoformat())
    root = tk.Tk()
    root.title("RM Verification — missed run")
    root.configure(bg=C["bg"])
    root.resizable(False, False)
    root.attributes("-topmost", True)

    box = tk.Frame(root, bg=C["bg"], padx=24, pady=20)
    box.pack(fill="both", expand=True)
    tk.Label(box, text="The morning verification didn't run", bg=C["bg"], fg=C["white"],
             font=("Segoe UI", 14, "bold")).pack(anchor="w")
    names = ", ".join(s["title"] for s in SUITES if cfg.get(s["cfg"]))
    tk.Label(
        box, justify="left", wraplength=440, bg=C["bg"], fg="#cbd5e1", font=("Segoe UI", 10),
        text=(f"It was scheduled for {sched:%H:%M} today, but the computer was off, asleep or signed out.\n\n"
              f"Run it now? Tests: {names}.\nIt takes a few minutes and opens the meeting apps — "
              "please don't use the mouse or keyboard while it runs."),
    ).pack(anchor="w", pady=(8, 16))

    btns = tk.Frame(box, bg=C["bg"])
    btns.pack(fill="x")

    def run_now():
        for w in root.winfo_children():
            w.destroy()
        root.attributes("-topmost", False)
        root.resizable(True, True)
        root.title(APP_TITLE)
        AdminSchedulerApp(root, autorun="Missed morning run (started after sign-in)")

    def remind():
        root.withdraw()
        root.after(30 * 60 * 1000, lambda: (root.deiconify(), root.lift()))

    for text, cmd, bg in (("Run now", run_now, C["green"]), ("Remind me in 30 min", remind, C["btn"]),
                          ("Skip today", root.destroy, C["btn"])):
        tk.Button(btns, text=text, command=cmd, bg=bg, fg="#ffffff", activebackground=bg, activeforeground="#ffffff",
                  relief="flat", bd=0, padx=14, pady=7, cursor="hand2",
                  font=("Segoe UI", 10, "bold" if bg == C["green"] else "normal")).pack(side="left", padx=(0, 8))

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.lift()
    root.focus_force()
    root.mainloop()


def check_missed_and_prompt():
    cfg = load_config()
    sched = missed_run_today(cfg)
    if sched and acquire_single_instance("Local\\RM-Verification-Catchup"):
        show_catchup_prompt(cfg, sched)


# -------------------------------------------------------- scheduled mode --

def run_scheduled_headless():
    cfg = load_config()
    now = datetime.now()
    sched = scheduled_time_today(cfg, now)
    if sched and now > sched + timedelta(minutes=CATCHUP_GRACE_MIN):
        # Windows started us late (PC was off/asleep at the scheduled time): ask, don't run silently.
        check_missed_and_prompt()
        return

    cfg["project_dir"] = cfg.get("project_dir") or detect_project_dir()
    proj = cfg["project_dir"]
    rdir = reports_dir_for(proj)
    os.makedirs(rdir, exist_ok=True)
    log_file = os.path.join(rdir, "admin-schedule-last-run.log")
    mark_run_started()

    overall_rc = 0
    outcomes = []
    # Write as we go so a crash mid-run still leaves a useful log behind.
    with open(log_file, "w", encoding="utf-8") as fh:
        def log(msg):
            fh.write(msg)
            fh.flush()

        log(f"[{datetime.now().isoformat()}] Starting scheduled RM verification in {proj}\n")
        for suite in SUITES:
            if not cfg.get(suite["cfg"]):
                continue
            problem = preflight(proj, suite)
            if problem:
                log(f"\n[SKIPPED] {suite['title']}: {problem}\n")
                outcomes.append({"title": suite["title"], "rep": None, "note": "SETUP NEEDED"})
                overall_rc = overall_rc or 1
                continue
            started = time.time()
            rc = run_suite_process(suite_command(suite), proj, suite_env(cfg, suite), log)
            for proc_name in ("Zoom.exe", "Webex.exe", "ms-teams.exe"):
                subprocess.run(["taskkill", "/F", "/T", "/IM", proc_name],
                               capture_output=True, creationflags=NO_WINDOW)
            time.sleep(1.5)
            if rc != 0:
                overall_rc = rc
            rep = latest_report(rdir, suite["prefix"], since=started)
            outcomes.append({"title": suite["title"], "rep": rep, "note": None if rep else "NO REPORT"})
            if not rep:
                log(f"[WARN] {suite['title']} finished (exit {rc}) but wrote no report to {rdir}\n")
        log(f"\n[{datetime.now().isoformat()}] Finished with exit code {overall_rc}\n")
        if outcomes:
            rm_mailer.email_results(cfg, outcomes, "Scheduled morning run", log)
    sys.exit(overall_rc)


# -------------------------------------------------------------------- UI --

class AdminSchedulerApp:
    def __init__(self, root, autorun=None):
        self.root = root
        root.title(APP_TITLE)
        root.geometry("920x860")
        root.minsize(820, 760)
        root.configure(bg=C["bg"])
        self.cfg = load_config()
        self.running = False
        self.rows = {}

        self._build_styles()
        self._build_ui()
        self.refresh_results()
        self.refresh_schedule_status()
        if autorun:
            root.after(800, lambda: self.run_now(reason=autorun))

    # ---- widget helpers
    def _build_styles(self):
        st = ttk.Style()
        st.theme_use("clam")
        flat = {"bordercolor": C["bg"], "lightcolor": C["bg"], "darkcolor": C["bg"]}
        st.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(0, 0, 0, 0), **flat)
        st.configure("TNotebook.Tab", background=C["bg"], foreground=C["muted"],
                     padding=(20, 8), font=("Segoe UI", 10), borderwidth=0, focuscolor=C["bg"], **flat)
        st.map("TNotebook.Tab", background=[("selected", C["card"])],
               foreground=[("selected", C["white"])], expand=[("selected", (0, 0, 0, 0))],
               lightcolor=[("selected", C["accent"])])
        st.map("TCombobox",
               fieldbackground=[("readonly", C["field"])], foreground=[("readonly", C["text"])],
               selectbackground=[("readonly", C["field"])], selectforeground=[("readonly", C["text"])],
               background=[("readonly", C["line"])], arrowcolor=[("readonly", C["text"])])
        st.configure("TCombobox", bordercolor=C["line"], lightcolor=C["field"], darkcolor=C["field"])
        st.configure("Horizontal.TProgressbar", troughcolor=C["field"], background=C["accent"],
                     bordercolor=C["bg"], lightcolor=C["accent"], darkcolor=C["accent"], thickness=6)
        self.root.option_add("*TCombobox*Listbox.background", C["field"])
        self.root.option_add("*TCombobox*Listbox.foreground", C["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", C["blue"])

    def _label(self, parent, text="", size=10, color=None, bold=False, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=color or C["text"],
                        font=("Segoe UI", size, "bold" if bold else "normal"), **kw)

    def _button(self, parent, text, cmd, kind="secondary"):
        bg, fg = {
            "primary": (C["green"], "#ffffff"), "blue": (C["blue"], "#ffffff"),
            "danger": (C["red"], "#ffffff"), "secondary": (C["btn"], C["text"]),
        }[kind]
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=bg,
                         activeforeground=fg, relief="flat", bd=0, padx=14, pady=7, cursor="hand2",
                         font=("Segoe UI", 11 if kind == "primary" else 9,
                               "bold" if kind in ("primary", "blue") else "normal"))

    def _entry(self, parent, var, show="", width=None, mono=True):
        e = tk.Entry(parent, textvariable=var, show=show, bg=C["field"], fg=C["white"],
                     insertbackground=C["white"], relief="flat", highlightthickness=1,
                     highlightbackground=C["line"], highlightcolor=C["accent"],
                     font=("Consolas" if mono else "Segoe UI", 10))
        if width:
            e.config(width=width)
        return e

    def _card(self, parent, **pack):
        card = tk.Frame(parent, bg=C["card"], padx=16, pady=10)
        card.pack(fill="x", **({"pady": (0, 8)} | pack))
        return card

    def _section(self, parent, title, help_text):
        card = self._card(parent)
        self._label(card, title, 11, C["white"], bold=True).pack(anchor="w")
        if help_text:
            self._label(card, help_text, 9, C["muted"], wraplength=820, justify="left").pack(anchor="w", pady=(2, 6))
        return card

    # ---- layout
    def _build_ui(self):
        outer = tk.Frame(self.root, bg=C["bg"], padx=20, pady=16)
        outer.pack(fill="both", expand=True)

        self._label(outer, "RM Verification", 18, C["white"], bold=True).pack(anchor="w")
        self._label(
            outer,
            "Checks that the RM overlay stays invisible to anyone watching your screen share.",
            10, C["muted"],
        ).pack(anchor="w", pady=(2, 12))

        # Summary banner: the one-glance answer to "is everything OK?"
        self.banner = tk.Frame(outer, bg=C["card"], padx=16, pady=12)
        self.banner.pack(fill="x", pady=(0, 12))
        self.banner_icon = self._label(self.banner, "•", 22, C["white"], bold=True, width=2)
        self.banner_icon.pack(side="left")
        txt = tk.Frame(self.banner, bg=C["card"])
        txt.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.banner_title = self._label(txt, "", 13, C["white"], bold=True, anchor="w")
        self.banner_title.pack(anchor="w", fill="x")
        self.banner_sub = self._label(txt, "", 9, "#cbd5e1", anchor="w")
        self.banner_sub.pack(anchor="w", fill="x")
        right = tk.Frame(self.banner, bg=C["card"])
        right.pack(side="right")
        self._label(right, "NEXT AUTOMATIC RUN", 8, "#cbd5e1", bold=True).pack(anchor="e")
        self.banner_next = self._label(right, "Off", 11, C["white"], bold=True)
        self.banner_next.pack(anchor="e")

        self.nb = ttk.Notebook(outer)
        self.nb.pack(fill="both", expand=True)
        self._build_tests_tab()
        self._build_schedule_tab()
        self._build_email_tab()
        self._build_settings_tab()
        self._build_log_tab()

    def _tab(self, title):
        tab = tk.Frame(self.nb, bg=C["bg"], pady=12)
        self.nb.add(tab, text=title)
        return tab

    def _build_tests_tab(self):
        tab = self._tab("Tests")

        head = tk.Frame(tab, bg=C["bg"])
        head.pack(fill="x", pady=(0, 8))
        self._label(head, "Tick the tests you want to run", 11, C["white"], bold=True).pack(side="left")
        self._button(head, "Open reports folder", self.open_reports_folder).pack(side="right")

        for s in SUITES:
            row = tk.Frame(tab, bg=C["card"], padx=14, pady=10)
            row.pack(fill="x", pady=(0, 8))
            row.grid_columnconfigure(1, weight=1)

            var = tk.BooleanVar(value=self.cfg.get(s["cfg"], s["default"]))
            tk.Checkbutton(row, variable=var, bg=C["card"], activebackground=C["card"],
                           selectcolor=C["field"], fg=C["white"], bd=0, highlightthickness=0,
                           cursor="hand2").grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 8))
            self._label(row, s["title"], 11, C["white"], bold=True).grid(row=0, column=1, sticky="w")
            self._label(row, s["desc"], 9, C["muted"]).grid(row=1, column=1, sticky="w")

            mode_var = None
            if s.get("mode_key"):
                mode_box = tk.Frame(row, bg=C["card"])
                mode_box.grid(row=0, column=2, rowspan=2, padx=(12, 12))
                self._label(mode_box, "Share", 8, C["muted"]).pack(anchor="w")
                current = self.cfg.get(s["mode_key"], "screen")
                label = next((k for k, v in SHARE_MODES.items() if v == current), "Entire screen")
                mode_var = tk.StringVar(value=label)
                ttk.Combobox(mode_box, textvariable=mode_var, values=list(SHARE_MODES),
                             width=12, state="readonly").pack()

            badge = tk.Label(row, text="NOT RUN YET", font=("Segoe UI", 8, "bold"), padx=8, pady=3)
            badge.grid(row=0, column=3, sticky="e")
            when = self._label(row, "", 8, C["muted"])
            when.grid(row=1, column=3, sticky="e")
            link = self._label(row, "", 9, C["accent"], cursor="hand2")
            link.grid(row=0, column=4, rowspan=2, padx=(14, 0))
            link.bind("<Button-1>", lambda _e, k=s["key"]: self.open_report(k))

            self.rows[s["key"]] = {"suite": s, "var": var, "mode": mode_var, "badge": badge,
                                   "when": when, "link": link, "report": None}
            self._set_badge(s["key"], "none", "NOT RUN YET")

        bar = tk.Frame(tab, bg=C["bg"])
        bar.pack(fill="x", pady=(6, 0))
        self.btn_run = self._button(bar, "▶  Run selected tests", self.run_now, "primary")
        self.btn_run.pack(side="left")
        status = tk.Frame(bar, bg=C["bg"])
        status.pack(side="left", fill="x", expand=True, padx=(16, 0))
        self.lbl_run_status = self._label(status, "Ready. Each test takes a few minutes and will open the meeting apps.",
                                          9, C["muted"], anchor="w")
        self.lbl_run_status.pack(fill="x")
        self.progress = ttk.Progressbar(status, mode="determinate")
        self.progress.pack(fill="x", pady=(5, 0))

    def _build_schedule_tab(self):
        tab = self._tab("Schedule")
        card = self._section(
            tab, "Run the tests automatically",
            "Windows runs the tests ticked on the Tests tab at this time. You must be signed in to Windows "
            "for the tests to drive the meeting apps.",
        )
        row = tk.Frame(card, bg=C["card"])
        row.pack(fill="x", pady=(4, 10))
        self._label(row, "Time").pack(side="left")
        self.var_time = tk.StringVar(value=self.cfg["schedule_time"])
        self._entry(row, self.var_time, width=7).pack(side="left", padx=(8, 4), ipady=4)
        self._label(row, "24-hour, e.g. 08:30", 8, C["muted"]).pack(side="left", padx=(0, 24))
        self._label(row, "Repeat").pack(side="left")
        freq_label = next((k for k, v in FREQUENCIES.items() if v == self.cfg["schedule_freq"]), "Every day")
        self.var_freq = tk.StringVar(value=freq_label)
        ttk.Combobox(row, textvariable=self.var_freq, values=list(FREQUENCIES), width=14,
                     state="readonly").pack(side="left", padx=(8, 0))

        self.var_catchup = tk.BooleanVar(value=self.cfg.get("catchup_prompt", True))
        self._check(card, "If the computer was off or asleep at that time, ask me to run the tests "
                          "as soon as I'm back (after startup, sign-in or wake)", self.var_catchup)

        self.lbl_sched_status = self._label(card, "Checking…", 10, C["muted"], bold=True)
        self.lbl_sched_status.pack(anchor="w", pady=(8, 10))

        btns = tk.Frame(card, bg=C["card"])
        btns.pack(fill="x")
        self._button(btns, "Turn on / Save", self.enable_schedule, "blue").pack(side="left", padx=(0, 8))
        self._button(btns, "Turn off", self.disable_schedule, "danger").pack(side="left", padx=(0, 8))
        self._button(btns, "Refresh", self.refresh_schedule_status).pack(side="left")

        info = self._section(tab, "Where to find results",
                             "Every run saves an HTML report in the reports folder, plus a log of the last "
                             "automatic run (admin-schedule-last-run.log). Results also go to the backend if "
                             "an automation key is set in Settings.")
        self._button(info, "Open reports folder", self.open_reports_folder).pack(anchor="w")

    def _check(self, parent, text, var):
        cb = tk.Checkbutton(parent, text=text, variable=var, bg=parent["bg"], fg=C["text"],
                            activebackground=parent["bg"], activeforeground=C["white"], selectcolor=C["field"],
                            bd=0, highlightthickness=0, cursor="hand2", font=("Segoe UI", 10),
                            anchor="w", justify="left", wraplength=800)
        cb.pack(anchor="w", pady=2)
        return cb

    def _build_email_tab(self):
        tab = self._tab("Email")
        card = self._section(tab, "Email the results",
                             "After each automatic run, send a summary (pass/fail per test, what failed) "
                             "with the full reports attached as a zip.")
        self.var_email_on = tk.BooleanVar(value=self.cfg.get("email_enabled", False))
        self._check(card, "Send results by email", self.var_email_on)

        grid = tk.Frame(card, bg=C["card"])
        grid.pack(fill="x", pady=(6, 4))
        grid.grid_columnconfigure(1, weight=1)
        self._label(grid, "Send to").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=3)
        self.var_email_to = tk.StringVar(value=self.cfg.get("email_to", ""))
        self._entry(grid, self.var_email_to).grid(row=0, column=1, sticky="ew", ipady=4, pady=3)
        self._label(grid, "Separate addresses with commas", 8, C["muted"]).grid(row=1, column=1, sticky="w")
        self._label(grid, "When").grid(row=2, column=0, sticky="w", padx=(0, 12), pady=(8, 3))
        self.var_email_when = tk.StringVar(
            value="Only when something fails" if self.cfg.get("email_when") == "failures" else "After every run")
        ttk.Combobox(grid, textvariable=self.var_email_when, state="readonly", width=26,
                     values=["After every run", "Only when something fails"]).grid(row=2, column=1, sticky="w", pady=(8, 3))

        self.var_email_attach = tk.BooleanVar(value=self.cfg.get("email_attach_reports", True))
        self._check(card, "Attach the full reports with screenshots (zip, usually a few MB)", self.var_email_attach)
        self.var_email_manual = tk.BooleanVar(value=self.cfg.get("email_manual_runs", False))
        self._check(card, "Also email after runs started with the “Run selected tests” button", self.var_email_manual)

        card = self._section(tab, "Mail server (SMTP)",
                             "Gmail needs an App Password (Google Account → Security → 2-Step Verification → "
                             "App passwords). Office 365 needs SMTP AUTH enabled for the mailbox by your admin.")
        grid = tk.Frame(card, bg=C["card"])
        grid.pack(fill="x")
        grid.grid_columnconfigure(1, weight=1)

        self.var_smtp_preset = tk.StringVar(value=self.cfg.get("smtp_preset", "Gmail"))
        self.var_smtp_host = tk.StringVar(value=self.cfg.get("smtp_host", ""))
        self.var_smtp_port = tk.StringVar(value=str(self.cfg.get("smtp_port", 587)))
        self.var_smtp_sec = tk.StringVar(value=self.cfg.get("smtp_security", "STARTTLS"))
        self.var_smtp_user = tk.StringVar(value=self.cfg.get("smtp_user", ""))
        self.var_smtp_pass = tk.StringVar(value=rm_mailer.decrypt_secret(self.cfg.get("smtp_password", "")))
        self.var_email_from = tk.StringVar(value=self.cfg.get("email_from", ""))

        self._label(grid, "Provider").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=3)
        preset = ttk.Combobox(grid, textvariable=self.var_smtp_preset, state="readonly", width=24,
                              values=list(rm_mailer.SMTP_PRESETS))
        preset.grid(row=0, column=1, sticky="w", pady=3)
        preset.bind("<<ComboboxSelected>>", lambda _e: self._apply_smtp_preset())

        self._label(grid, "Server").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=3)
        srv = tk.Frame(grid, bg=C["card"])
        srv.grid(row=1, column=1, sticky="ew", pady=3)
        self._entry(srv, self.var_smtp_host).pack(side="left", fill="x", expand=True, ipady=4)
        self._label(srv, "Port").pack(side="left", padx=(12, 6))
        self._entry(srv, self.var_smtp_port, width=6).pack(side="left", ipady=4)
        ttk.Combobox(srv, textvariable=self.var_smtp_sec, state="readonly", width=10,
                     values=["STARTTLS", "SSL", "None"]).pack(side="left", padx=(8, 0))

        self._label(grid, "Username").grid(row=2, column=0, sticky="w", padx=(0, 12), pady=3)
        self._entry(grid, self.var_smtp_user).grid(row=2, column=1, sticky="ew", ipady=4, pady=3)
        self._label(grid, "Password").grid(row=3, column=0, sticky="w", padx=(0, 12), pady=3)
        self._entry(grid, self.var_smtp_pass, show="•").grid(row=3, column=1, sticky="ew", ipady=4, pady=3)
        self._label(grid, "From (optional)").grid(row=4, column=0, sticky="w", padx=(0, 12), pady=3)
        self._entry(grid, self.var_email_from).grid(row=4, column=1, sticky="ew", ipady=4, pady=3)
        self._label(grid, "The password is encrypted for your Windows account before it's saved.",
                    8, C["muted"]).grid(row=5, column=1, sticky="w")

        row = tk.Frame(tab, bg=C["bg"])
        row.pack(fill="x")
        self.btn_test_email = self._button(row, "Send test email", self.send_test_email)
        self.btn_test_email.pack(side="left")
        self.lbl_email = self._label(row, "", 9, C["muted"])
        self.lbl_email.pack(side="left", padx=(12, 0))
        self._button(row, "Save", self._save_settings, "blue").pack(side="right")

    def _apply_smtp_preset(self):
        preset = rm_mailer.SMTP_PRESETS.get(self.var_smtp_preset.get())
        if preset:
            host, port, sec = preset
            self.var_smtp_host.set(host)
            self.var_smtp_port.set(str(port))
            self.var_smtp_sec.set(sec)

    def send_test_email(self):
        cfg = self._current_cfg()
        if not rm_mailer.recipients(cfg):
            messagebox.showwarning("No recipients", "Enter at least one address in “Send to”.")
            return
        self.btn_test_email.config(state="disabled")
        self.lbl_email.config(text="Sending…", fg=C["accent"])
        rdir = reports_dir_for(cfg["project_dir"])
        outcomes = [{"title": s["title"], "rep": latest_report(rdir, s["prefix"]), "note": "NOT RUN YET"}
                    for s in SUITES if cfg.get(s["cfg"])]

        def worker():
            try:
                subject, text, body, _ok = rm_mailer.build_summary(outcomes, "Test email (latest results)")
                rm_mailer.send_email(cfg, "[Test] " + subject, text, body)
                result = ("Sent — check your inbox.", "#4ade80")
            except Exception as e:
                result = (f"Failed: {str(e)[:90]}", "#f87171")
                self.append_log(f"[EMAIL ERROR] {e}\n")
            self.root.after(0, lambda: (self.lbl_email.config(text=result[0], fg=result[1]),
                                        self.btn_test_email.config(state="normal")))

        threading.Thread(target=worker, daemon=True).start()

    def _build_settings_tab(self):
        tab = self._tab("Settings")

        card = self._section(tab, "Test harness folder",
                             "Where the test scripts are installed. Reports are saved in its 'reports' subfolder.")
        row = tk.Frame(card, bg=C["card"])
        row.pack(fill="x")
        self.var_proj = tk.StringVar(value=self.cfg["project_dir"])
        self._entry(row, self.var_proj).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self._button(row, "Browse…", lambda: self._browse(self.var_proj)).pack(side="right")
        self.lbl_reports_path = self._label(card, "", 8, C["muted"])
        self.lbl_reports_path.pack(anchor="w", pady=(6, 0))
        self.var_proj.trace_add("write", lambda *_: self._update_reports_label())
        self._update_reports_label()

        card = self._section(tab, "RM app folder", "Source folder of the RM Electron app (Sutra-AI-APP).")
        row = tk.Frame(card, bg=C["card"])
        row.pack(fill="x")
        self.var_rm_dir = tk.StringVar(value=self.cfg.get("rm_app_dir", ""))
        self._entry(row, self.var_rm_dir).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self._button(row, "Browse…", lambda: self._browse(self.var_rm_dir)).pack(side="right")

        card = self._section(tab, "Backend reporting",
                             "Optional. Sends each platform's result to the backend health dashboard.")
        grid = tk.Frame(card, bg=C["card"])
        grid.pack(fill="x")
        grid.grid_columnconfigure(1, weight=1)
        self._label(grid, "Backend URL").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=3)
        self.var_backend_url = tk.StringVar(value=self.cfg.get("backend_url", ""))
        self._entry(grid, self.var_backend_url).grid(row=0, column=1, columnspan=2, sticky="ew", ipady=4, pady=3)
        self._label(grid, "Automation key").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=3)
        self.var_api_key = tk.StringVar(value=self.cfg.get("automation_key", ""))
        self.key_entry = self._entry(grid, self.var_api_key, show="•")
        self.key_entry.grid(row=1, column=1, sticky="ew", ipady=4, pady=3)
        self.btn_show_key = self._button(grid, "Show", self._toggle_key)
        self.btn_show_key.grid(row=1, column=2, padx=(8, 0))

        card = self._section(tab, "Required apps & auto-login",
                             "Checks Zoom, Webex, Teams & RM, or saves credentials for auto-login if logged out.")
        row = tk.Frame(card, bg=C["card"])
        row.pack(fill="x")
        self.btn_install = self._button(row, "Check / install apps", self.install_missing_apps)
        self.btn_install.pack(side="left", padx=(0, 8))
        self._button(row, "Auto-login credentials", self.edit_credentials, "blue").pack(side="left")
        self.lbl_apps = self._label(row, "", 9, C["muted"])
        self.lbl_apps.pack(side="left", padx=(12, 0))

        self._button(tab, "Save settings", self._save_settings, "blue").pack(anchor="e")

    def _build_log_tab(self):
        tab = self._tab("Log")
        head = tk.Frame(tab, bg=C["bg"])
        head.pack(fill="x", pady=(0, 8))
        self._label(head, "Technical output from the last run — useful when a test fails.", 9, C["muted"]).pack(side="left")
        self._button(head, "Clear", lambda: self.log_box.delete("1.0", "end")).pack(side="right")
        self.log_box = scrolledtext.ScrolledText(tab, bg="#020617", fg="#cbd5e1", insertbackground="#cbd5e1",
                                                 font=("Consolas", 9), relief="flat", bd=0)
        self.log_box.pack(fill="both", expand=True)

    # ---- small UI helpers
    def _browse(self, var):
        chosen = filedialog.askdirectory(initialdir=var.get() or None)
        if chosen:
            var.set(os.path.normpath(chosen))

    def _toggle_key(self):
        hidden = self.key_entry.cget("show") != ""
        self.key_entry.config(show="" if hidden else "•")
        self.btn_show_key.config(text="Hide" if hidden else "Show")

    def _update_reports_label(self):
        self.lbl_reports_path.config(text=f"Reports folder: {reports_dir_for(self.var_proj.get().strip())}")

    def _save_settings(self):
        self._current_cfg()
        self.refresh_results()
        messagebox.showinfo("Saved", "Settings saved.")

    def edit_credentials(self):
        win = tk.Toplevel(self.root)
        win.title("Auto-Login Credentials (Encrypted Locally)")
        win.geometry("500x400")
        win.configure(bg=C["bg"])
        win.transient(self.root)
        win.grab_set()

        frame = tk.Frame(win, bg=C["bg"], padx=18, pady=16)
        frame.pack(fill="both", expand=True)
        self._label(frame, "Used automatically only if an account is logged out. Passwords are encrypted for your Windows account.", 9, C["muted"]).pack(anchor="w", pady=(0, 12))

        fields = [
            ("Google / Chrome Email", "google_email", False),
            ("Google / Chrome Password", "google_password", True),
            ("Zoom Email", "zoom_email", False),
            ("Zoom Password", "zoom_password", True),
            ("Webex Email", "webex_email", False),
            ("Webex Password", "webex_password", True),
            ("Microsoft Teams Email", "teams_email", False),
            ("Microsoft Teams Password", "teams_password", True),
        ]
        vars_map = {}
        for label, key, is_pw in fields:
            r = tk.Frame(frame, bg=C["bg"])
            r.pack(fill="x", pady=3)
            self._label(r, label, 9).configure(width=24, anchor="w")
            lbl = tk.Label(r, text=label, bg=C["bg"], fg=C["text"], font=("Segoe UI", 9), width=24, anchor="w")
            lbl.pack(side="left")
            raw = self.cfg.get(key, "")
            val = rm_mailer.decrypt_secret(raw) if is_pw else raw
            v = tk.StringVar(value=val)
            vars_map[key] = (v, is_pw)
            self._entry(r, v, show="•" if is_pw else "").pack(side="left", fill="x", expand=True, ipady=3)

        def save_creds():
            for k, (v, is_pw) in vars_map.items():
                txt = v.get().strip()
                self.cfg[k] = rm_mailer.encrypt_secret(txt) if (is_pw and txt) else txt
            save_config(self.cfg)
            self.append_log("[CREDENTIALS] Saved encrypted auto-login credentials.\n")
            win.destroy()

        self._button(frame, "Save credentials", save_creds, "green").pack(anchor="e", pady=(14, 0))

    def _set_badge(self, key, state, text):
        bg, fg = BADGES[state]
        self.rows[key]["badge"].config(text=text, bg=bg, fg=fg)

    def _paint(self, widget, bg):
        widget.config(bg=bg)
        for child in widget.winfo_children():
            self._paint(child, bg)

    def _set_banner(self, state, title, sub):
        bg, icon = BANNERS[state]
        self._paint(self.banner, bg)
        self.banner_icon.config(text=icon)
        self.banner_title.config(text=title)
        self.banner_sub.config(text=sub)

    def _show_row_result(self, key, rep):
        row = self.rows[key]
        row["report"] = rep["report"] if rep else None
        if not rep:
            self._set_badge(key, "none", "NOT RUN YET")
            row["when"].config(text="")
            row["link"].config(text="")
            return
        if rep["state"] == "pass":
            self._set_badge(key, "pass", f"PASSED  {rep['passed']}/{rep['total']}")
        elif rep["state"] == "fail":
            self._set_badge(key, "fail", f"FAILED  {rep['failed']} of {rep['total']}")
        else:
            self._set_badge(key, "warn", "DIDN'T FINISH")
        row["when"].config(text=friendly_time(rep["time"]))
        row["link"].config(text="View report ›" if rep["report"] else "")

    def append_log(self, text):
        self.root.after(0, lambda: (self.log_box.insert("end", text), self.log_box.see("end")))

    def _current_cfg(self):
        cfg = dict(self.cfg)
        cfg.update({
            "project_dir": self.var_proj.get().strip(),
            "rm_app_dir": self.var_rm_dir.get().strip(),
            "schedule_time": self.var_time.get().strip(),
            "schedule_freq": FREQUENCIES.get(self.var_freq.get(), "DAILY"),
            "backend_url": self.var_backend_url.get().strip(),
            "automation_key": self.var_api_key.get().strip(),
            "catchup_prompt": self.var_catchup.get(),
            "email_enabled": self.var_email_on.get(),
            "email_to": self.var_email_to.get().strip(),
            "email_when": "failures" if self.var_email_when.get().startswith("Only") else "always",
            "email_attach_reports": self.var_email_attach.get(),
            "email_manual_runs": self.var_email_manual.get(),
            "smtp_preset": self.var_smtp_preset.get(),
            "smtp_host": self.var_smtp_host.get().strip(),
            "smtp_port": int(port) if (port := self.var_smtp_port.get().strip()).isdigit() else 587,
            "smtp_security": self.var_smtp_sec.get(),
            "smtp_user": self.var_smtp_user.get().strip(),
            "smtp_password": rm_mailer.encrypt_secret(self.var_smtp_pass.get()),
            "email_from": self.var_email_from.get().strip(),
        })
        for row in self.rows.values():
            s = row["suite"]
            cfg[s["cfg"]] = row["var"].get()
            if row["mode"] is not None:
                cfg[s["mode_key"]] = SHARE_MODES.get(row["mode"].get(), "screen")
        self.cfg = cfg
        save_config(cfg)
        return cfg

    # ---- results
    def refresh_results(self):
        rdir = reports_dir_for(self.var_proj.get().strip())
        latest = {}
        for key, row in self.rows.items():
            rep = latest_report(rdir, row["suite"]["prefix"])
            latest[key] = rep
            self._show_row_result(key, rep)

            if not rep:
                problem = preflight(self.var_proj.get().strip(), row["suite"])
                if problem:
                    self._set_badge(key, "warn", "SETUP NEEDED")
                    row["when"].config(text="re-run the installer")

        ticked = [k for k, r in self.rows.items() if r["var"].get()]
        ran = [k for k in ticked if latest[k]]
        never = [self.rows[k]["suite"]["title"] for k in ticked if not latest[k]]
        never_txt = f" Not run yet: {', '.join(never)}." if never else ""
        if not ran:
            self._set_banner("none", "No results yet",
                             "Tick the tests you want and press “Run selected tests”, or turn on the schedule.")
            return
        failed = [self.rows[k]["suite"]["title"] for k in ran if latest[k]["state"] != "pass"]
        last = friendly_time(max(latest[k]["time"] for k in ran))
        if failed:
            self._set_banner("fail", f"{len(failed)} of {len(ran)} tests need attention: {', '.join(failed)}",
                             f"Last run {last}. Click “View report” next to a failed test to see why.{never_txt}")
        elif never:
            self._set_banner("pass", f"{len(ran)} of {len(ticked)} tests passed — the overlay is hidden",
                             f"Last run {last}.{never_txt}")
        else:
            self._set_banner("pass", f"All {len(ran)} tests passed — the overlay is hidden",
                             f"Last run {last}.")

    def open_report(self, key):
        rep = self.rows[key]["report"]
        if rep and os.path.isfile(rep):
            webbrowser.open(Path(rep).as_uri())

    def open_reports_folder(self):
        rdir = reports_dir_for(self.var_proj.get().strip())
        os.makedirs(rdir, exist_ok=True)
        os.startfile(rdir)

    # ---- schedule
    def enable_schedule(self):
        cfg = self._current_cfg()
        t_str = cfg["schedule_time"]
        try:
            datetime.strptime(t_str, "%H:%M")
        except ValueError:
            messagebox.showerror("Invalid time", "Enter the time in 24-hour HH:MM format, e.g. 08:30.")
            return

        ok, msg = apply_schedule(cfg)
        if ok:
            self.append_log(f"[SCHEDULE] Enabled '{TASK_NAME}' at {t_str} ({cfg['schedule_freq']}), "
                            f"missed-run prompt {'on' if cfg['catchup_prompt'] else 'off'}\n")
            self.refresh_schedule_status()
            extra = ("\n\nIf the computer is off or asleep then, you'll be asked to run them when you're back."
                     if cfg["catchup_prompt"] else "")
            messagebox.showinfo("Schedule on",
                                f"Tests will run automatically at {t_str} ({self.var_freq.get().lower()}).{extra}")
        else:
            self.append_log(f"[SCHEDULE ERROR] {msg}\n")
            messagebox.showerror("Couldn't turn on schedule", msg)

    def disable_schedule(self):
        ok, msg = rm_schedule.delete_task()
        target, args = self_command("--check-missed")
        rm_schedule.set_startup_check(False, target, get_exe_dir(), args)
        self.append_log(f"[SCHEDULE] {'Removed ' + TASK_NAME if ok else msg}\n")
        self.refresh_schedule_status()

    def refresh_schedule_status(self):
        res = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"],
                             capture_output=True, text=True, creationflags=NO_WINDOW)
        if res.returncode != 0:
            self.lbl_sched_status.config(text="● Automatic runs are OFF", fg=C["muted"])
            self.banner_next.config(text="Off")
            return
        next_run, last_result = "Unknown", None
        for line in res.stdout.splitlines():
            if line.startswith("Next Run Time:"):
                next_run = friendly_next_run(line.split(":", 1)[1].strip())
            elif line.startswith("Last Result:"):
                last_result = line.split(":", 1)[1].strip()
        text = f"● Automatic runs are ON — next run {next_run}"
        if last_result not in (None, "0", "267011"):  # 267011 = task has not run yet
            text += f"  (last automatic run exited with code {last_result})"
        self.lbl_sched_status.config(text=text, fg="#4ade80")
        self.banner_next.config(text=next_run)

    # ---- running tests
    def _set_busy(self, busy):
        self.running = busy
        state = "disabled" if busy else "normal"
        self.btn_run.config(state=state, text="Running…" if busy else "▶  Run selected tests")
        self.btn_install.config(state=state)

    def run_now(self, reason=None):
        """reason=None for a manual click; otherwise a label like 'Missed morning run' (always emailed)."""
        if self.running:
            return
        cfg = self._current_cfg()
        proj = cfg["project_dir"]
        if not os.path.isfile(os.path.join(proj, "package.json")):
            messagebox.showerror("Harness folder not found",
                                 f"No test harness found in:\n{proj}\n\nFix it on the Settings tab.")
            return

        queue = [r["suite"] for r in self.rows.values() if r["var"].get()]
        if not queue:
            messagebox.showwarning("Nothing selected", "Tick at least one test first.")
            return

        rdir = reports_dir_for(proj)
        os.makedirs(rdir, exist_ok=True)
        mark_run_started()
        outcomes = []
        self._set_busy(True)
        self.log_box.delete("1.0", "end")
        self.progress.config(maximum=len(queue), value=0)
        for s in queue:
            self._set_badge(s["key"], "queued", "WAITING")
        self._set_banner("running", f"Running {len(queue)} test(s)…",
                         "Don't use the mouse or keyboard until the run finishes — the tests drive the meeting apps.")

        def ui(fn):
            self.root.after(0, fn)

        def worker():
            for i, s in enumerate(queue, 1):
                key = s["key"]
                ui(lambda s=s, i=i: (
                    self.lbl_run_status.config(text=f"Running {i} of {len(queue)}: {s['title']}…", fg=C["accent"]),
                    self._set_badge(s["key"], "running", "RUNNING…"),
                ))
                self.append_log(f"\n=== {s['title']} ===\n")
                problem = preflight(proj, s)
                if problem:
                    self.append_log(f"[SKIPPED] {problem}\n")
                    outcomes.append({"title": s["title"], "rep": None, "note": "SETUP NEEDED"})
                    ui(lambda k=key: (self._set_badge(k, "warn", "SETUP NEEDED"),
                                      self.rows[k]["when"].config(text="see Log tab")))
                else:
                    started = time.time()
                    rc = run_suite_process(suite_command(s), proj, suite_env(cfg, s), self.append_log)
                    for proc_name in ("Zoom.exe", "Webex.exe", "ms-teams.exe"):
                        subprocess.run(["taskkill", "/F", "/T", "/IM", proc_name],
                                       capture_output=True, creationflags=NO_WINDOW)
                    time.sleep(1.5)
                    rep = latest_report(rdir, s["prefix"], since=started)
                    outcomes.append({"title": s["title"], "rep": rep, "note": None if rep else "NO REPORT"})
                    if rep:
                        ui(lambda k=key, r=rep: self._show_row_result(k, r))
                    else:
                        self.append_log(f"[WARN] {s['title']} exited with code {rc} but wrote no report to {rdir}\n")
                        ui(lambda k=key: (self._set_badge(k, "warn", "NO REPORT"),
                                          self.rows[k]["when"].config(text="see Log tab")))
                ui(lambda i=i: self.progress.config(value=i))

            def finish():
                self._set_busy(False)
                self.refresh_results()
                badges = [self.rows[s["key"]]["badge"].cget("text") for s in queue]
                ok = sum(b.startswith("PASSED") for b in badges)
                if ok == len(queue):
                    self.lbl_run_status.config(text=f"Done — all {ok} passed.", fg="#4ade80")
                else:
                    self.lbl_run_status.config(text=f"Done — {ok} of {len(queue)} passed. Check the highlighted tests.",
                                               fg="#f87171")

            if cfg.get("email_enabled") and (reason or cfg.get("email_manual_runs")):
                rm_mailer.email_results(cfg, outcomes, reason or "Manual run", self.append_log)
            ui(finish)

        threading.Thread(target=worker, daemon=True).start()

    def install_missing_apps(self):
        if self.running:
            return
        cfg = self._current_cfg()
        proj = cfg["project_dir"]
        app_dir = cfg.get("rm_app_dir") or os.path.join(os.path.dirname(proj), "Sutra-AI-APP")
        self._set_busy(True)
        self.lbl_apps.config(text="Checking Zoom, Webex, Teams & RM…", fg=C["accent"])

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
                setup_exe = None
                for search_dir in (os.path.dirname(proj), os.path.join(app_dir, "release")):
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

            electron_exe = os.path.join(app_dir, "node_modules", "electron", "dist", "electron.exe")
            if os.path.isfile(electron_exe):
                self.append_log(f'{{"app": "RM-Electron", "status": "already_installed", "path": "{electron_exe}"}}\n')
            elif os.path.isfile(os.path.join(app_dir, "package.json")):
                self.append_log(f"\n[RM-Electron] Installing dependencies in {app_dir}...\n")
                run_suite_process("npm install", app_dir, None, self.append_log)

        def worker():
            run_suite_process("python zoom_manager.py install", proj, None, self.append_log)
            run_suite_process("python webex_manager.py install", proj, None, self.append_log)
            run_suite_process("python teams_manager.py install", proj, None, self.append_log)
            check_or_install_rm()
            self.root.after(0, lambda: (
                self._set_busy(False),
                self.lbl_apps.config(text="Done — see the Log tab for details.", fg="#4ade80"),
            ))

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    if "--run-scheduled" in sys.argv:
        run_scheduled_headless()
    elif "--check-missed" in sys.argv:
        check_missed_and_prompt()
    else:
        root = tk.Tk()
        AdminSchedulerApp(root)
        root.mainloop()
