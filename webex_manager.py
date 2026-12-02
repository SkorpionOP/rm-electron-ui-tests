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
    user32.ShowWindow(hwnd, 9) # SW_RESTORE
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0040)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0040)

def find_webex_windows():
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
        
        if any(k in proc_name.lower() or k in cls_buff.value.lower() or k in buff.value.lower() for k in ['ciscocollabhost', 'webex', 'spark', 'wbx_']):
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

def find_win_by_title(title_substr, visible_only=True):
    for w in find_webex_windows():
        if visible_only and not w['visible']:
            continue
        if title_substr.lower() in w['title'].lower() and w['rect']['right'] > w['rect']['left']:
            return w
    return None

def find_main_webex():
    for w in find_webex_windows():
        if w['title'] == 'Webex' and 'QWindowIcon' in w['class'] and (w['rect']['right'] - w['rect']['left'] > 400 or w['rect']['left'] < -1000):
            return w
    return None

def find_webex_exe():
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Cisco Spark\Webex.exe"),
        r"C:\Program Files\Cisco Spark\Webex.exe",
        r"C:\Program Files (x86)\Cisco Spark\Webex.exe",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None

def install_webex():
    if find_webex_exe():
        return {'status': 'already_installed', 'path': find_webex_exe()}
    # 1. Try winget
    res = subprocess.run(
        ['winget', 'install', '--id', 'Cisco.Webex', '-e', '--silent',
         '--accept-package-agreements', '--accept-source-agreements'],
        capture_output=True, text=True
    )
    if find_webex_exe():
        return {'status': 'installed', 'method': 'winget', 'path': find_webex_exe()}
    # 2. Fallback: download official Webex.exe installer
    try:
        import urllib.request
        import tempfile
        installer = os.path.join(tempfile.gettempdir(), 'WebexInstaller.exe')
        urllib.request.urlretrieve('https://binaries.webex.com/WebexDesktop-Windows-Gold/Webex.exe', installer)
        subprocess.run([installer, '/silent'], check=False)
        for _ in range(30):
            time.sleep(2)
            if find_webex_exe():
                return {'status': 'installed', 'method': 'installer', 'path': find_webex_exe()}
    except Exception as e:
        return {'status': 'error', 'message': f'Webex install failed: {e} ({res.stderr or res.stdout})'}
    return {'status': 'error', 'message': f'Webex install failed: {res.stderr or res.stdout}'}

def auto_login_webex_if_needed(wnd):
    email = (os.environ.get('WEBEX_EMAIL') or '').strip()
    password = (os.environ.get('WEBEX_PASSWORD') or '').strip()
    if not (email and password):
        return
    # If Webex is showing its smaller Sign-in window (no Meetings tab), type email -> Enter -> password -> Enter
    r = wnd['rect']
    if (r['right'] - r['left']) < 900:
        bring_to_front(wnd['hwnd_int'])
        time.sleep(0.4)
        click_at((r['left'] + r['right']) // 2, r['top'] + int((r['bottom'] - r['top']) * 0.48))
        time.sleep(0.3)
        ps1 = f'Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait({json.dumps(email + "{ENTER}")})'
        subprocess.run(['powershell', '-NoProfile', '-Command', ps1], capture_output=True)
        time.sleep(3.0)
        ps2 = f'Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait({json.dumps(password + "{ENTER}")})'
        subprocess.run(['powershell', '-NoProfile', '-Command', ps2], capture_output=True)
        time.sleep(4.0)

def ensure_webex_open():
    main_wnd = find_main_webex()
    if not main_wnd:
        webex_exe = find_webex_exe()
        if not webex_exe:
            ires = install_webex()
            if ires.get('status') == 'error':
                return ires
            webex_exe = find_webex_exe()
        if webex_exe and os.path.exists(webex_exe):
            subprocess.Popen([webex_exe])
            for _ in range(25):
                time.sleep(1)
                main_wnd = find_main_webex()
                if main_wnd:
                    break
    if main_wnd:
        auto_login_webex_if_needed(main_wnd)
        bring_to_front(main_wnd['hwnd_int'])
        time.sleep(0.3)
        main_wnd = find_main_webex()
        return {'status': 'open', 'main_window': main_wnd}
    return {'status': 'error', 'message': 'Webex main window not found'}

def click_get_ready_start():
    for _ in range(4):
        preview = find_win_by_title('Get ready to join')
        if not preview:
            return True
        bring_to_front(preview['hwnd_int'])
        time.sleep(0.4)
        pr = preview['rect']
        pim = capture_pil()
        gpts = []
        for y in range(max(0, pr['bottom'] - 80), min(pim.height, pr['bottom'])):
            for x in range(max(0, pr['right'] - 160), min(pim.width, pr['right'])):
                rr, gg, bb = pim.getpixel((x, y))
                if gg > 110 and rr < 60 and bb < 110:
                    gpts.append((x, y))
        if gpts:
            click_at(sum(p[0] for p in gpts) // len(gpts), sum(p[1] for p in gpts) // len(gpts))
        else:
            click_at(pr['right'] - 75, pr['bottom'] - 35)
        time.sleep(1.2)
        if not find_win_by_title('Get ready to join'):
            return True
    return False

def start_new_meeting():
    existing = find_win_by_title("'s meeting")
    if existing:
        return {'status': 'already_in_meeting', 'window': existing}

    if find_win_by_title('Get ready to join'):
        click_get_ready_start()
    else:
        res = ensure_webex_open()
        if res['status'] != 'open':
            return res
        main_wnd = res['main_window']
        r = main_wnd['rect']

        # Find green "Start" button on Webex Meetings view (handles both centered-circle and top-right pill layouts)
        def find_start_green():
            im = capture_pil()
            pts = []
            for y in range(max(0, r['top'] + 60), min(im.height, r['top'] + 220)):
                for x in range(max(0, r['left'] + 200), min(im.width, r['right'] - 50)):
                    pr, pg, pb = im.getpixel((x, y))
                    if pg > 110 and pr < 70 and pb < 110:
                        pts.append((x, y))
            if not pts:
                return None
            # Group by X proximity to separate Start from Join; Start is the leftmost green button
            pts.sort()
            first_group = [pts[0]]
            for p in pts[1:]:
                if p[0] - first_group[-1][0] <= 20:
                    first_group.append(p)
                else:
                    break
            return (sum(p[0] for p in first_group) // len(first_group),
                    sum(p[1] for p in first_group) // len(first_group))

        pos = None
        for attempt in range(15):
            r = find_main_webex()['rect']
            pos = find_start_green()
            if pos:
                break
            if attempt in (3, 7):
                # Click Meetings tab on left sidebar
                click_at(r['left'] + 45, r['top'] + 140)
            time.sleep(1.0)

        if not pos:
            return {'status': 'error', 'message': 'Webex green Start button not found'}

        click_at(pos[0], pos[1])
        time.sleep(0.8)
        # If the top-right "Start v" pill opened a dropdown ("Start a Webex meeting"), click the first menu item
        if not find_win_by_title('Get ready to join') and not find_win_by_title("'s meeting"):
            click_at(pos[0] + 15, pos[1] + 38)

        for _ in range(25):
            time.sleep(0.4)
            if find_win_by_title('Get ready to join'):
                click_get_ready_start()
                break
            m = find_win_by_title("'s meeting")
            if m:
                return {'status': 'in_meeting', 'window': m}

    for _ in range(60):
        time.sleep(0.5)
        # Check for Webex error modal ("Unable to start an instant meeting")
        for w in find_webex_windows():
            if w['visible'] and w['title'] == 'Webex' and 200 < (w['rect']['right'] - w['rect']['left']) < 600:
                bring_to_front(w['hwnd_int'])
                click_at(w['rect']['right'] - 45, w['rect']['bottom'] - 30)
                return {'status': 'error', 'message': 'Webex service unreachable (Unable to start an instant meeting)'}
        m = find_win_by_title("'s meeting")
        if m:
            return {'status': 'in_meeting', 'window': m}

    return {'status': 'error', 'message': 'Timed out waiting for Webex meeting window'}

def send_ctrl_shift_s():
    attach_default_desktop()
    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_S = 0x53
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    user32.keybd_event(VK_S, 0, 0, 0)
    time.sleep(0.06)
    user32.keybd_event(VK_S, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

def find_share_dialog():
    for w in find_webex_windows():
        if w['visible'] and w['title'] == 'Webex' and 'QWindowIcon' in w['class']:
            width = w['rect']['right'] - w['rect']['left']
            if 900 < width < 1150:
                return w
    return None

def find_share_toolbar():
    for w in find_webex_windows():
        if w['visible'] and w['title'] == 'Webex' and 'QWindowIcon' in w['class']:
            r = w['rect']
            width = r['right'] - r['left']
            if r['top'] <= 5 and 300 < width < 700:
                return w
    # Also check for 2px sharing border windows
    for w in find_webex_windows():
        if w['visible'] and w['title'] == 'Webex' and 'ToolSaveBits' in w['class']:
            r = w['rect']
            if (r['right'] - r['left'] == 2 and r['bottom'] - r['top'] > 500) or (r['bottom'] - r['top'] == 2 and r['right'] - r['left'] > 500):
                return w
    return None

def start_screen_share(mode='window'):
    tb = find_share_toolbar()
    if tb:
        return {'status': 'already_sharing', 'mode': mode, 'toolbar': tb}

    m = find_win_by_title("'s meeting")
    if not m:
        mres = start_new_meeting()
        if mres.get('status') not in ('in_meeting', 'already_in_meeting'):
            return mres
        m = find_win_by_title("'s meeting")

    if m:
        bring_to_front(m['hwnd_int'])
        time.sleep(0.5)
        r = m['rect']
        # Click the "Share" pill button in the bottom meeting toolbar
        sx = r['left'] + int((r['right'] - r['left']) * 0.49)
        sy = r['bottom'] - 34
        click_at(sx, sy)

    picker = None
    for _ in range(15):
        time.sleep(0.3)
        picker = find_share_dialog()
        if picker:
            break

    if not picker:
        # Fallback: try Ctrl+Shift+S
        send_ctrl_shift_s()
        for _ in range(10):
            time.sleep(0.3)
            picker = find_share_dialog()
            if picker:
                break

    if not picker:
        return {'status': 'error', 'message': 'Webex Share Content dialog did not open'}

    bring_to_front(picker['hwnd_int'])
    time.sleep(0.3)
    pr = picker['rect']

    if mode == 'window':
        # Click the 2nd application window tile (e.g., Antigravity IDE)
        click_at(pr['left'] + 320, pr['top'] + 340)
        time.sleep(0.3)
    else:
        # Click Screen 1
        click_at(pr['left'] + 135, pr['top'] + 140)
        time.sleep(0.3)

    # Click Share button (white pill at bottom center of dialog)
    click_at((pr['left'] + pr['right']) // 2, pr['bottom'] - 36)

    for _ in range(15):
        time.sleep(0.4)
        tb = find_share_toolbar()
        if tb:
            return {'status': 'sharing', 'mode': mode, 'toolbar': tb}

    return {'status': 'error', 'message': 'Timed out waiting for Webex sharing toolbar'}

def get_share_panel():
    tb = None
    for w in find_webex_windows():
        if w['visible'] and w['title'] == 'Webex' and 'QWindowIcon' in w['class']:
            r = w['rect']
            if r['top'] <= 5 and 300 < (r['right'] - r['left']) < 700:
                tb = w
                break
    if tb:
        tr = tb['rect']
        user32.SetCursorPos((tr['left'] + tr['right']) // 2, max(2, tr['top'] + 10))
        time.sleep(0.4)
    return {'status': 'ok' if (tb or find_share_toolbar()) else 'not_found', 'toolbar': tb}

def find_red_button(rect):
    im = capture_pil()
    pts = []
    for y in range(max(0, rect['top']), min(im.height, rect['bottom'])):
        for x in range(max(0, rect['left']), min(im.width, rect['right'])):
            rr, gg, bb = im.getpixel((x, y))
            if rr > 180 and gg < 75 and bb < 75:
                pts.append((x, y))
    if not pts:
        return None
    return (sum(p[0] for p in pts) // len(pts), sum(p[1] for p in pts) // len(pts))

def stop_screen_share():
    tb = None
    for w in find_webex_windows():
        if w['visible'] and w['title'] == 'Webex' and 'QWindowIcon' in w['class']:
            r = w['rect']
            if r['top'] <= 5 and 300 < (r['right'] - r['left']) < 700:
                tb = w
                break
    if not tb:
        return False
    tr = tb['rect']
    # Hover top center to ensure Stop button is visible
    user32.SetCursorPos((tr['left'] + tr['right']) // 2, max(2, tr['top'] + 10))
    time.sleep(0.5)
    pt = find_red_button({'left': tr['left'], 'top': 0, 'right': tr['right'], 'bottom': 100})
    if pt:
        click_at(pt[0], pt[1])
        time.sleep(0.8)
        return True
    return False

def end_meeting():
    stop_screen_share()
    # Find main meeting window or mini floating meeting widget
    m = find_win_by_title("'s meeting")
    if not m:
        for w in find_webex_windows():
            if w['visible'] and w['title'] == 'Webex':
                r = w['rect']
                w_width = r['right'] - r['left']
                w_height = r['bottom'] - r['top']
                if 200 <= w_width <= 450 and 150 <= w_height <= 400:
                    m = w
                    break

    if m:
        bring_to_front(m['hwnd_int'])
        time.sleep(0.4)
        mr = m['rect']
        # Click the red X (Leave/End) button in the bottom bar of the meeting window
        pt = find_red_button({'left': mr['left'], 'top': max(0, mr['bottom'] - 80), 'right': mr['right'], 'bottom': mr['bottom']})
        if pt:
            click_at(pt[0], pt[1])
        else:
            # Fallback: Ctrl+L
            attach_default_desktop()
            user32.keybd_event(0x11, 0, 0, 0)
            user32.keybd_event(0x4C, 0, 0, 0)
            time.sleep(0.05)
            user32.keybd_event(0x4C, 0, 0x0002, 0)
            user32.keybd_event(0x11, 0, 0x0002, 0)

        time.sleep(0.8)
        # Look for confirmation popup ("End meeting" red button or "Leave meeting")
        for w in find_webex_windows():
            if w['visible'] and w['title'] in ('Webex', 'End or leave meeting', 'Leave meeting', 'End meeting'):
                r = w['rect']
                if 200 < (r['right'] - r['left']) < 600 and 100 < (r['bottom'] - r['top']) < 400:
                    bring_to_front(w['hwnd_int'])
                    time.sleep(0.2)
                    btn = find_red_button(r)
                    if btn:
                        click_at(btn[0], btn[1])
                        time.sleep(1.0)
                        return {'status': 'ended'}
        return {'status': 'ended'}

    p = find_win_by_title('Get ready to join')
    if p:
        user32.PostMessageW(p['hwnd_int'], 0x0010, 0, 0)
        return {'status': 'closed_preview'}
    return {'status': 'no_meeting'}

def close_webex():
    try:
        end_meeting()
    except Exception:
        pass
    exes = (
        'wmlhost.exe',
        'WebexHost.exe',
        'CiscoWebExStart.exe',
        'atmgr.exe',
        'CiscoCollabHost.exe',
        'Webex.exe',
    )
    for _ in range(2):
        for exe in exes:
            subprocess.run(['taskkill', '/F', '/T', '/IM', exe], capture_output=True, text=True)
        # Also kill any remaining process whose path is inside Cisco Spark or WebEx
        subprocess.run(
            ['powershell', '-NoProfile', '-Command',
             'Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -match "Cisco Spark|WebEx" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }'],
            capture_output=True, text=True
        )
        time.sleep(0.4)
    return {'status': 'closed'}

if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if action == 'status':
        wins = find_webex_windows()
        vis = [w for w in wins if w['visible']]
        print(json.dumps({'total': len(wins), 'visible': len(vis), 'windows': vis}))
    elif action == 'open':
        print(json.dumps(ensure_webex_open()))
    elif action == 'install':
        print(json.dumps(install_webex()))
    elif action == 'start_meeting':
        print(json.dumps(start_new_meeting()))
    elif action == 'start_share':
        mode = sys.argv[2] if len(sys.argv) > 2 else 'window'
        print(json.dumps(start_screen_share(mode)))
    elif action == 'share_panel':
        print(json.dumps(get_share_panel()))
    elif action == 'end_meeting':
        print(json.dumps(end_meeting()))
    elif action == 'close_app':
        print(json.dumps(close_webex()))
