"""Pure helpers: UI-loop scheduling, formatting, error messages."""
import asyncio
import traceback

import requests

# The asyncio loop Flet runs on. ALL control changes + page.update() must happen on it,
# otherwise Flet's diff can run while a thread is editing a list -> "list index out of range".
_LOOP = None


def set_loop(loop):
    global _LOOP
    _LOOP = loop


def run_ui(fn):
    """Run fn on the UI loop (immediately if we're already on it, else scheduled thread-safely)."""
    if _LOOP is None:
        fn()
        return
    try:
        cur = asyncio.get_running_loop()
    except RuntimeError:
        cur = None
    if cur is _LOOP:
        fn()
        return

    def guarded():
        try:
            fn()
        except Exception:
            traceback.print_exc()

    _LOOP.call_soon_threadsafe(guarded)


def safe_update(c):
    def go():
        try:
            c.update()
        except Exception:
            pass

    run_ui(go)


class UploadCancelled(Exception):
    pass


def to_ms(d):
    """flet Duration (or number) -> milliseconds."""
    if d is None:
        return 0
    if isinstance(d, (int, float)):
        return int(d)
    try:
        return int(
            d.days * 86_400_000 + d.hours * 3_600_000 + d.minutes * 60_000
            + d.seconds * 1000 + d.milliseconds + d.microseconds / 1000
        )
    except Exception:
        return 0


def fmt_time(sec):
    try:
        sec = int(float(sec))
    except Exception:
        return ""
    if sec <= 0:
        return ""
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_size(b):
    try:
        b = float(b)
    except Exception:
        return ""
    if b <= 0:
        return ""
    if b >= 1024 ** 3:
        return f"{b / 1024 ** 3:.1f} GB"
    return f"{b / 1024 ** 2:.0f} MB"


def is_admin(me):
    """Best-effort admin detection from the /api/me reply."""
    if not isinstance(me, dict):
        return False
    for src in (me, me.get("user") if isinstance(me.get("user"), dict) else {}):
        for k in ("is_admin", "admin", "isAdmin"):
            if src.get(k):
                return True
        if str(src.get("role") or src.get("type") or "").lower() == "admin":
            return True
    return False


def is_manager(me):
    """Admin or operator: may upload, create folders, move and delete (the server limits operators to their folders)."""
    if is_admin(me):
        return True
    if not isinstance(me, dict):
        return False
    src = me.get("user") if isinstance(me.get("user"), dict) else me
    return str(src.get("role") or "").lower() == "operator" or bool(me.get("can_manage"))


def friendly(ex, login=False):
    """Turn a requests/network exception into a message a person can act on."""
    if isinstance(ex, requests.HTTPError) and ex.response is not None:
        code = ex.response.status_code
        detail = ""
        try:
            d = ex.response.json().get("detail")
            detail = d if isinstance(d, str) else ""
        except Exception:
            pass
        if login:
            if code in (400, 401, 403, 422):
                return detail or "Wrong username or password. Please try again."
            if code == 429:
                return "Too many login attempts. Please wait a moment and try again."
            if code == 404:
                return ("Login not found on this server. Check that the IP and port in "
                        "Settings point to the right server.")
        if code in (401, 403):
            return detail or "Not allowed. Please log in again."
        if code == 404:
            return "Not found on the server."
        if code >= 500:
            return f"The server had an internal error ({code}). Please try again later."
        return f"The server returned an error ({code})."
    if isinstance(ex, (requests.Timeout, requests.ConnectionError)):
        return "Failed to connect to server"
    if isinstance(ex, (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema)):
        return "The server address in Settings looks invalid."
    return f"Something went wrong: {ex}"


def image_size(b):
    """(width, height) of a PNG / JPEG given as bytes, or None."""
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        if b[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF:
                    i += 1
                    continue
                m = b[i + 1]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                n = int.from_bytes(b[i + 2:i + 4], "big")
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    return (int.from_bytes(b[i + 7:i + 9], "big"),
                            int.from_bytes(b[i + 5:i + 7], "big"))
                i += 2 + n
    except Exception:
        pass
    return None
