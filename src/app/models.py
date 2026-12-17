"""Helpers for reading the server's video / folder dictionaries."""
from .utils import fmt_time  # noqa: F401  (re-exported for convenience)


def vid_id(v):
    return str(v.get("id") or v.get("vid") or v.get("path") or "")


def vid_name(v):
    return str(v.get("title") or v.get("name") or v.get("filename") or vid_id(v))


def vid_dur(v):
    return v.get("duration") or v.get("length") or 0


def vid_size(v):
    """File size in bytes, whichever key the server uses (0 when it sends none)."""
    for k in ("size", "filesize", "file_size", "bytes", "size_bytes"):
        try:
            n = float(v.get(k))
            if n > 0:
                return n
        except Exception:
            pass
    return 0


def vid_folder(v):
    """Folder the video lives in ("" for the top level), e.g. "Movies/Telugu"."""
    return str(v.get("folder") or "").strip("/")


def vid_prog(v):
    return v.get("progress") or v.get("position") or v.get("seconds") or 0


def vid_fraction(v):
    try:
        dur, prog = float(vid_dur(v)), float(vid_prog(v))
        return min(1.0, prog / dur) if dur > 0 and prog > 0 else 0
    except Exception:
        return 0


def date_of(v):
    for k in ("created", "created_at", "added", "added_at", "mtime", "modified",
              "uploaded_at", "date"):
        if v.get(k) not in (None, ""):
            return v.get(k)
    return None


def sort_videos(videos, mode):
    mode = mode or "default"
    vs = list(videos)

    def num(x):
        try:
            return float(x)
        except Exception:
            return 0.0

    if mode in ("az", "za"):
        vs.sort(key=lambda v: vid_name(v).lower(), reverse=(mode == "za"))
    elif mode in ("long", "short"):
        vs.sort(key=lambda v: num(vid_dur(v)), reverse=(mode == "long"))
    elif mode in ("big", "small"):
        vs.sort(key=vid_size, reverse=(mode == "big"))
    elif mode in ("new", "old"):
        if any(date_of(v) is not None for v in vs):
            def dk(v):
                d = date_of(v)
                try:
                    return (0, float(d))
                except Exception:
                    return (1, str(d))
            vs.sort(key=dk, reverse=(mode == "new"))
        elif mode == "new":
            vs.reverse()  # no date field from the server: assume it lists oldest first
    return vs


def folder_path(f):
    if isinstance(f, str):
        return f
    return str(f.get("path") or f.get("dir") or f.get("name") or "")


def folder_name(f):
    p = folder_path(f).rstrip("/")
    return p.split("/")[-1] or p


def folders_of(data):
    """Subfolder list from a /api/folders reply (server uses a few different keys)."""
    data = data or {}
    return data.get("folders") or data.get("subfolders") or data.get("dirs") or []


def avatar_letter(v):
    """First letter of the video's folder (or of its title) for the round avatar."""
    src = v.get("folder") or v.get("dir") or v.get("playlist") or ""
    s = folder_name(str(src)) if src else vid_name(v)
    return (s[:1] or "?").upper()
