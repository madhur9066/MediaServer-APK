"""Detect headphones / Bluetooth / USB audio being plugged or unplugged (Android only).

Flet has no event for this, so the player polls Android's AudioManager through pyjnius.
Everywhere else (desktop, web, or when pyjnius is not bundled) it quietly reports "unknown"
and the player simply does not auto-pause.
"""
# AudioDeviceInfo.TYPE_* values that count as "private" output (not the phone speaker)
_PRIVATE = {
    3,   # wired headset
    4,   # wired headphones
    7,   # bluetooth SCO (calls)
    8,   # bluetooth A2DP (music)
    11,  # USB device (DAC / adapter)
    22,  # USB headset
    23,  # hearing aid
    26,  # BLE headset
    27,  # BLE speaker
    30,  # BLE broadcast
}

_jni = {}
_last = {"error": "", "types": []}  # what the last check saw, for the Settings screen


def _context():
    """The Android application context (works without any Activity helper class)."""
    from jnius import autoclass
    try:
        return autoclass("android.app.ActivityThread").currentApplication()
    except Exception:
        return autoclass("org.kivy.android.PythonActivity").mActivity


def headphones_connected():
    """True / False = a headset-type output is / is not connected. None = cannot tell.
    Blocking (JNI), so call it from a worker thread."""
    try:
        from jnius import autoclass, cast
        if "am_cls" not in _jni:
            _jni["ctx_cls"] = autoclass("android.content.Context")
            _jni["am_cls"] = autoclass("android.media.AudioManager")
        ctx = _context()
        am = cast("android.media.AudioManager",
                  ctx.getSystemService(_jni["ctx_cls"].AUDIO_SERVICE))
        devices = am.getDevices(_jni["am_cls"].GET_DEVICES_OUTPUTS)
        types = sorted(int(d.getType()) for d in devices)
        _last.update(error="", types=types)
        return any(t in _PRIVATE for t in types)
    except Exception as ex:
        _last["error"] = f"{type(ex).__name__}: {ex}"
        return None


def describe():
    """One readable line for the Settings screen. Blocking: run it on a worker thread."""
    now = headphones_connected()
    if now is None:
        err = _last["error"] or "unknown error"
        hint = (" Add pyjnius to the Android build and rebuild the app."
                if "jnius" in err.lower() else "")
        return f"Not available on this device ({err}).{hint}"
    state = "connected" if now else "not connected"
    return (f"Working. Headphones / Bluetooth: {state}. "
            f"Audio output types seen: {_last['types']} "
            "(2 = phone speaker, 3/4 = wired, 8 = Bluetooth).")
