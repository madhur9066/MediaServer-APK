"""Saved copy of the Home listing, so Home can be shown instantly on launch."""
import hashlib
import json
import os

from .constants import LIST_DIR


def _path(ctx, user):
    key = hashlib.sha1(f"{ctx.base()}|{user}".encode()).hexdigest()
    return os.path.join(LIST_DIR, f"home_{key}.json")


def load(ctx, user):
    """{"videos": [...], "folders": [...], "admin": bool} or None."""
    try:
        with open(_path(ctx, user), encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("videos"), list):
            return d
    except (OSError, ValueError):
        pass
    return None


def save(ctx, user, videos, folders, admin):
    """Called from a worker thread. Failures are ignored: this is only a speed-up."""
    if not user:
        return
    try:
        os.makedirs(LIST_DIR, exist_ok=True)
        p = _path(ctx, user)
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"videos": videos, "folders": folders, "admin": bool(admin)}, fh)
        os.replace(p + ".tmp", p)
    except (OSError, TypeError, ValueError):
        pass


def clear():
    """Delete every saved listing (used when the login is not being remembered)."""
    try:
        for n in os.listdir(LIST_DIR):
            try:
                os.remove(os.path.join(LIST_DIR, n))
            except OSError:
                pass
    except OSError:
        pass
