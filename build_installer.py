"""Build dist/RM-Admin-Scheduler.exe and dist/RM-Admin-Scheduler-Setup.exe.

The setup exe bundles every file in installer_setup.HARNESS_FILES, so the
installed harness always matches this checkout. Run:  python build_installer.py
"""
import os
import subprocess
import sys

from installer_setup import HARNESS_FILES

HERE = os.path.dirname(os.path.abspath(__file__))


def pyinstaller(*args):
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed", *args]
    print("$", " ".join(cmd))
    subprocess.run(cmd, cwd=HERE, check=True)


def main():
    missing = [f for f in HARNESS_FILES if not os.path.isfile(os.path.join(HERE, f))]
    if missing:
        sys.exit(f"Missing harness files: {', '.join(missing)}")

    pyinstaller("--name", "RM-Admin-Scheduler", "admin_scheduler_gui.py")

    data = [f"dist{os.sep}RM-Admin-Scheduler.exe;."] + [f"{f};." for f in HARNESS_FILES]
    add_data = [arg for d in data for arg in ("--add-data", d)]
    pyinstaller("--name", "RM-Admin-Scheduler-Setup", *add_data, "installer_setup.py")
    print("\nBuilt:", os.path.join(HERE, "dist", "RM-Admin-Scheduler-Setup.exe"))


if __name__ == "__main__":
    main()
