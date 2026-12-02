import ctypes
from ctypes import wintypes
import subprocess
import time
import json
import sys
import os
from PIL import Image

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32


def attach_default_desktop():
    h_desk = user32.OpenDesktopW('Default', 0, False, 0x01FF)
    if h_desk:
        user32.SetThreadDesktop(h_desk)
    return h_desk


def capture_pil():
    attach_default_desktop()
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    hdcScreen = user32.GetDC(0)
    hdcMem = gdi32.CreateCompatibleDC(hdcScreen)
    hbm = gdi32.CreateCompatibleBitmap(hdcScreen, w, h)
    gdi32.SelectObject(hdcMem, hbm)
    gdi32.BitBlt(hdcMem, 0, 0, w, h, hdcScreen, 0, 0, 0x00CC0020)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ('biSize', ctypes.c_uint32), ('biWidth', ctypes.c_int32), ('biHeight', ctypes.c_int32),
            ('biPlanes', ctypes.c_uint16), ('biBitCount', ctypes.c_uint16), ('biCompression', ctypes.c_uint32),
            ('biSizeImage', ctypes.c_uint32), ('biXPelsPerMeter', ctypes.c_int32), ('biYPelsPerMeter', ctypes.c_int32),
            ('biClrUsed', ctypes.c_uint32), ('biClrImportant', ctypes.c_uint32)
        ]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = bytearray(w * h * 4)
    gdi32.GetDIBits(hdcMem, hbm, 0, h, (ctypes.c_char * len(buf)).from_buffer(buf), ctypes.byref(bi), 0)
    im = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
    user32.ReleaseDC(0, hdcScreen)
    gdi32.DeleteDC(hdcMem)
    gdi32.DeleteObject(hbm)
    return im


def click_at(x, y):
    attach_default_desktop()
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


def bring_to_front(hwnd):
    attach_default_desktop()
    user32.ShowWindow(hwnd, 9)
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0040)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0040)


def type_text(text):
    if not text:
        return
    ps = f'Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait({json.dumps(text)})'
    subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True)


def send_combo(vk1, vk2, vk3=None):
    attach_default_desktop()
    user32.keybd_event(vk1, 0, 0, 0)
    user32.keybd_event(vk2, 0, 0, 0)
    if vk3:
        user32.keybd_event(vk3, 0, 0, 0)
    time.sleep(0.06)
    if vk3:
        user32.keybd_event(vk3, 0, 0x0002, 0)
    user32.keybd_event(vk2, 0, 0x0002, 0)
    user32.keybd_event(vk1, 0, 0x0002, 0)


def find_teams_windows():
    attach_default_desktop()
    windows = []

    def enum_cb(hwnd, lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        buff = ctypes.create_unicode_buffer(length + 1)
        if length > 0:
            user32.GetWindowTextW(hwnd, buff, length + 1)
        cls_buff = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buff, 256)
        vis = bool(user32.IsWindowVisible(hwnd))

        hProc = kernel32.OpenProcess(0x1000, False, pid.value)
        proc_name = ""
        if hProc:
            name_buff = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(hProc, 0, name_buff, ctypes.byref(size)):
                proc_name = name_buff.value
            kernel32.CloseHandle(hProc)

        if 'ms-teams' in proc_name.lower() or 'teamswebview' in cls_buff.value.lower() or 'microsoft teams' in buff.value.lower():
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            windows.append({
                'hwnd': hex(hwnd),
                'hwnd_int': hwnd,
                'pid': pid.value,
                'visible': vis,
                'class': cls_buff.value,
                'title': buff.value,
                'rect': {'left': rect.left, 'top': rect.top, 'right': rect.right, 'bottom': rect.bottom}
            })
        return True

    h_desk = user32.OpenDesktopW('Default', 0, False, 0x01FF)
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumDesktopWindows(h_desk, WNDENUMPROC(enum_cb), 0)
    return windows


def is_teams_installed():
    res = subprocess.run(
        ['powershell', '-NoProfile', '-Command', '(Get-AppxPackage *MSTeams* -ErrorAction SilentlyContinue).PackageFamilyName'],
        capture_output=True, text=True
    )
    return bool(res.stdout.strip())


def install_teams():
    if is_teams_installed():
        return {'status': 'already_installed'}
    res = subprocess.run(
        ['winget', 'install', '--id', 'Microsoft.Teams', '-e', '--silent',
         '--accept-package-agreements', '--accept-source-agreements'],
        capture_output=True, text=True
    )
    if is_teams_installed():
        return {'status': 'installed', 'method': 'winget'}
    return {'status': 'error', 'message': f'Teams install failed: {res.stderr or res.stdout}'}


def find_main_teams():
    for w in find_teams_windows():
        if w['visible'] and 'TeamsWebView' in w['class'] and (w['rect']['right'] - w['rect']['left']) > 500:
            return w
    return None


def auto_login_if_needed(wnd):
    email = (os.environ.get('TEAMS_EMAIL') or '').strip()
    password = (os.environ.get('TEAMS_PASSWORD') or '').strip()
    title = (wnd.get('title') or '').lower()
    if ('sign in' in title or title == 'microsoft teams') and email and password:
        bring_to_front(wnd['hwnd_int'])
        r = wnd['rect']
        # Click "Use another account" / email field area and enter credentials
        click_at((r['left'] + r['right']) // 2, r['top'] + int((r['bottom'] - r['top']) * 0.45))
        time.sleep(0.4)
        type_text(email + "{ENTER}")
        time.sleep(2.5)
        type_text(password + "{ENTER}")
        time.sleep(4.0)


def ensure_teams_open():
    if not is_teams_installed():
        ires = install_teams()
        if ires.get('status') == 'error':
            return ires

    main_wnd = find_main_teams()
    if not main_wnd:
        subprocess.Popen(['explorer.exe', r'shell:AppsFolder\MSTeams_8wekyb3d8bbwe!MSTeams'])
        for _ in range(20):
            time.sleep(1)
            main_wnd = find_main_teams()
            if main_wnd:
                break
    if main_wnd:
        auto_login_if_needed(main_wnd)
        bring_to_front(main_wnd['hwnd_int'])
        return {'status': 'open', 'main_window': main_wnd}
    return {'status': 'error', 'message': 'Microsoft Teams main window not found'}


def find_purple_button(rect, bottom_most=False):
    im = capture_pil()
    pts = []
    for y in range(max(0, rect['top']), min(im.height, rect['bottom'])):
        row_pts = []
        for x in range(max(0, rect['left']), min(im.width, rect['right'])):
            rr, gg, bb = im.getpixel((x, y))
            if bb > 170 and 70 < rr < 130 and 70 < gg < 130:
                row_pts.append((x, y))
        if row_pts:
            pts.extend(row_pts)
    if not pts:
        return None
    if bottom_most:
        max_y = max(p[1] for p in pts)
        band = [p for p in pts if p[1] >= max_y - 36]
        return (sum(p[0] for p in band) // len(band), sum(p[1] for p in band) // len(band))
    return (sum(p[0] for p in pts) // len(pts), sum(p[1] for p in pts) // len(pts))


def find_meeting_window():
    for w in find_teams_windows():
        if w['visible'] and 'TeamsWebView' in w['class']:
            t = w['title'].lower()
            if ('meeting' in t or 'call' in t) and 'chat |' not in t:
                return w
    return None


def start_new_meeting():
    m = find_meeting_window()
    if m:
        return {'status': 'already_in_meeting', 'window': m}

    res = ensure_teams_open()
    if res['status'] != 'open':
        return res
    main_wnd = res['main_window']
    bring_to_front(main_wnd['hwnd_int'])
    time.sleep(0.4)

    # Ensure we are on the Meet tab (video camera icon on left rail) if not already there
    if 'meet |' not in (main_wnd.get('title') or '').lower():
        r = main_wnd['rect']
        click_at(r['left'] + 28, r['top'] + 168)
        time.sleep(1.5)
        main_wnd = find_main_teams() or main_wnd

    r = main_wnd['rect']
    w = r['right'] - r['left']
    h = r['bottom'] - r['top']

    # Click "Join" on an existing meeting card (right card first, then left card)
    for fx, fy in ((0.70, 0.285), (0.48, 0.285)):
        click_at(r['left'] + int(w * fx), r['top'] + int(h * fy))
        for _ in range(8):
            time.sleep(0.5)
            if find_meeting_window():
                break
        if find_meeting_window():
            break

    # Pre-join screen: click bottom-most purple "Join now" button
    for _ in range(12):
        m = find_meeting_window()
        if m:
            mr = m['rect']
            jbtn = find_purple_button(
                {'left': (mr['left'] + mr['right']) // 2, 'top': mr['top'] + 300, 'right': mr['right'], 'bottom': mr['bottom'] - 100},
                bottom_most=True
            )
            if jbtn:
                click_at(jbtn[0], jbtn[1])
            else:
                mw = mr['right'] - mr['left']
                mh = mr['bottom'] - mr['top']
                click_at(mr['left'] + int(mw * 0.738), mr['top'] + int(mh * 0.736))
            for _ in range(16):
                time.sleep(0.5)
                cur = find_meeting_window()
                if cur and 'meeting join' not in cur['title'].lower():
                    return {'status': 'in_meeting', 'window': cur}
            return {'status': 'in_meeting', 'window': find_meeting_window() or m}
        time.sleep(0.5)

    return {'status': 'error', 'message': 'Could not start or join a Teams meeting'}


def start_screen_share(mode='window'):
    m = find_meeting_window() or find_main_teams()
    if not m:
        return {'status': 'error', 'message': 'No active Teams meeting window'}

    bring_to_front(m['hwnd_int'])
    time.sleep(0.4)
    # New Teams shortcut for Share tray: Ctrl+Shift+E
    send_combo(0x11, 0x10, 0x45)
    time.sleep(1.5)
    r = m['rect']
    cx = (r['left'] + r['right']) // 2
    if mode == 'window':
        # Click "Window" option in Teams share tray, then first window item
        click_at(cx + 125, r['top'] + 335)
        time.sleep(1.2)
        click_at(cx + 60, r['top'] + 220)
    else:
        # Click "Screen" option in Teams share tray
        click_at(cx - 32, r['top'] + 335)
        time.sleep(1.0)
    time.sleep(1.5)
    return {'status': 'sharing', 'mode': mode}


def close_teams():
    m = find_meeting_window()
    if m:
        bring_to_front(m['hwnd_int'])
        time.sleep(0.2)
        # Leave Teams call: Ctrl+Shift+H
        send_combo(0x11, 0x10, 0x48)
        time.sleep(0.8)
    subprocess.run(['taskkill', '/F', '/T', '/IM', 'ms-teams.exe'], capture_output=True, text=True)
    return {'status': 'closed'}


if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if action == 'status':
        wins = find_teams_windows()
        vis = [w for w in wins if w['visible']]
        print(json.dumps({'total': len(wins), 'visible': len(vis), 'windows': vis}))
    elif action == 'install':
        print(json.dumps(install_teams()))
    elif action == 'open':
        print(json.dumps(ensure_teams_open()))
    elif action == 'start_meeting':
        print(json.dumps(start_new_meeting()))
    elif action == 'start_share':
        mode = sys.argv[2] if len(sys.argv) > 2 else 'window'
        print(json.dumps(start_screen_share(mode)))
    elif action == 'close_app':
        print(json.dumps(close_teams()))
