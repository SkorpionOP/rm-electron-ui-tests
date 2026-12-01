"""Email the verification results over SMTP.

The SMTP password is encrypted with Windows DPAPI (bound to the current Windows user)
before it is written to admin-schedule.json.
"""
import base64
import ctypes
import html
import json
import os
import smtplib
import ssl
import tempfile
import zipfile
from ctypes import wintypes
from datetime import datetime
from email.message import EmailMessage

SMTP_PRESETS = {
    "Gmail": ("smtp.gmail.com", 587, "STARTTLS"),
    "Office 365 / Outlook": ("smtp.office365.com", 587, "STARTTLS"),
    "Custom": None,
}
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024


# ------------------------------------------------------------------ DPAPI --

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def encrypt_secret(plain):
    if not plain:
        return ""
    return "dpapi:" + base64.b64encode(_dpapi(plain.encode("utf-8"), True)).decode("ascii")


def decrypt_secret(stored):
    if not stored:
        return ""
    if not stored.startswith("dpapi:"):
        return stored
    try:
        return _dpapi(base64.b64decode(stored[6:]), False).decode("utf-8")
    except Exception:
        return ""


# ---------------------------------------------------------------- content --

def _failed_checks(folder, limit=5):
    try:
        with open(os.path.join(folder, "results.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    items = data.get("results", []) if isinstance(data, dict) else data
    out = []
    for item in items:
        if str(item.get("status", "")).upper() == "FAIL":
            out.append((item.get("name", ""), str(item.get("expected", ""))[:80], str(item.get("actual", ""))[:120]))
    return out[:limit]


def build_summary(outcomes, kind):
    """outcomes: [{"title", "rep" (summarize_report dict or None), "note"}]. Returns (subject, text, html, ok)."""
    total = len(outcomes)
    passed = [o for o in outcomes if o["rep"] and o["rep"]["state"] == "pass"]
    bad = [o for o in outcomes if o not in passed]
    ok = not bad
    stamp = datetime.now().strftime("%d %b %Y %H:%M")
    if ok:
        subject = f"[RM Verification] ✔ All {total} tests passed — {stamp}"
        headline = f"All {total} tests passed — the RM overlay stayed hidden."
    else:
        subject = f"[RM Verification] ✖ {len(bad)} of {total} need attention ({', '.join(o['title'] for o in bad)}) — {stamp}"
        headline = f"{len(bad)} of {total} tests need attention."

    colors = {"pass": "#15803d", "fail": "#b91c1c", "warn": "#b45309"}
    rows_html, lines = [], [headline, f"Run type: {kind}", ""]
    for o in outcomes:
        rep = o["rep"]
        if rep and rep["state"] == "pass":
            state, status = "pass", f"PASSED {rep['passed']}/{rep['total']}"
        elif rep and rep["state"] == "fail":
            state, status = "fail", f"FAILED {rep['failed']} of {rep['total']}"
        else:
            state, status = "warn", o.get("note") or "DIDN'T FINISH"
        detail = ""
        if rep and rep["state"] == "fail":
            fails = _failed_checks(rep["folder"])
            detail = "".join(
                f"<div style='color:#475569;font-size:12px;margin-top:4px'>• {html.escape(n)}"
                f"<br>&nbsp;&nbsp;expected <b>{html.escape(e)}</b>, got <b>{html.escape(a)}</b></div>"
                for n, e, a in fails)
            lines += [f"{o['title']}: {status}"] + [f"   - {n}: expected {e}, got {a}" for n, e, a in fails]
        else:
            lines.append(f"{o['title']}: {status}")
        where = html.escape(rep["folder"]) if rep else ""
        rows_html.append(
            f"<tr><td style='padding:10px;border-bottom:1px solid #e2e8f0;vertical-align:top'><b>{html.escape(o['title'])}</b>{detail}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #e2e8f0;vertical-align:top;white-space:nowrap'>"
            f"<span style='background:{colors[state]};color:#fff;border-radius:4px;padding:3px 8px;font-size:12px;font-weight:bold'>{html.escape(status)}</span></td>"
            f"<td style='padding:10px;border-bottom:1px solid #e2e8f0;vertical-align:top;color:#64748b;font-size:11px'>{where}</td></tr>"
        )

    banner = "#15803d" if ok else "#b91c1c"
    body = f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:760px">
<div style="background:{banner};color:#fff;padding:16px 20px;border-radius:8px 8px 0 0">
<div style="font-size:18px;font-weight:bold">{html.escape(headline)}</div>
<div style="font-size:12px;opacity:.9;margin-top:4px">{html.escape(kind)} · {stamp}</div></div>
<table style="border-collapse:collapse;width:100%;border:1px solid #e2e8f0;border-top:0">
<tr style="background:#f8fafc;text-align:left;font-size:12px;color:#475569">
<th style="padding:8px 10px">Test</th><th style="padding:8px 10px">Result</th><th style="padding:8px 10px">Report folder</th></tr>
{''.join(rows_html)}</table>
<p style="font-size:12px;color:#64748b">Full HTML reports with screenshots are attached as a zip when available
(unzip and open each <i>report.html</i>).</p></div>"""
    return subject, "\n".join(lines), body, ok


def zip_reports(folders):
    folders = [f for f in folders if f and os.path.isdir(f)]
    if not folders:
        return None
    path = os.path.join(tempfile.gettempdir(), f"rm-verification-{datetime.now():%Y%m%d-%H%M%S}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in folders:
            base = os.path.dirname(folder)
            for root, _dirs, files in os.walk(folder):
                for name in files:
                    full = os.path.join(root, name)
                    z.write(full, os.path.relpath(full, base))
    return path


# ------------------------------------------------------------------- send --

def recipients(cfg):
    raw = cfg.get("email_to", "").replace(";", ",")
    return [r.strip() for r in raw.split(",") if r.strip()]


def send_email(cfg, subject, text, html_body, attachments=()):
    to = recipients(cfg)
    if not to:
        raise ValueError("No recipients set")
    host = cfg.get("smtp_host", "").strip()
    if not host:
        raise ValueError("No SMTP server set")
    port = int(cfg.get("smtp_port") or 587)
    security = cfg.get("smtp_security", "STARTTLS")
    user = cfg.get("smtp_user", "").strip()
    password = decrypt_secret(cfg.get("smtp_password", ""))

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("email_from", "").strip() or user
    msg["To"] = ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    for path in attachments:
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="zip", filename=os.path.basename(path))

    ctx = ssl.create_default_context()
    if security == "SSL":
        server = smtplib.SMTP_SSL(host, port, context=ctx, timeout=30)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
    with server:
        if security == "STARTTLS":
            server.starttls(context=ctx)
        if user:
            server.login(user, password)
        server.send_message(msg)


def email_results(cfg, outcomes, kind, log=print):
    """Build and send the results email according to cfg. Never raises; logs instead."""
    if not cfg.get("email_enabled"):
        return False
    try:
        subject, text, body, ok = build_summary(outcomes, kind)
        if ok and cfg.get("email_when") == "failures":
            log("[EMAIL] All passed — not sending (set to failures only)\n")
            return False
        attachments, zip_path = [], None
        if cfg.get("email_attach_reports", True):
            zip_path = zip_reports([o["rep"]["folder"] for o in outcomes if o["rep"]])
            if zip_path and os.path.getsize(zip_path) <= MAX_ATTACHMENT_BYTES:
                attachments.append(zip_path)
            elif zip_path:
                log("[EMAIL] Reports zip is over 15 MB — sending without attachment\n")
        try:
            send_email(cfg, subject, text, body, attachments)
        finally:
            if zip_path and os.path.isfile(zip_path):
                os.remove(zip_path)
        log(f"[EMAIL] Sent results to {', '.join(recipients(cfg))}\n")
        return True
    except Exception as e:
        log(f"[EMAIL ERROR] {e}\n")
        return False
