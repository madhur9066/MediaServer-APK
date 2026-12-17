"""Downloads: queue, worker with live progress, cancel / retry / remove."""
import asyncio
import mimetypes
import os
import re
import time
from urllib.parse import unquote

import flet as ft

from .constants import DANGER, DL_DIR, MUTED, TIMEOUT
from .models import vid_id, vid_name
from .utils import friendly, run_ui

# Shared download state (one per app run).
DQ = {
    "jobs": [],        # newest last
    "running": False,  # worker loop is active
    "rebuild": None,   # Downloads screen: redraw the whole list (job added / removed)
    "next_id": 1,
}
ACTIVE = ("queued", "downloading")


class DownloadCancelled(Exception):
    pass


# ---------------------------------------------------------------- folder
def download_folder(ctx):
    """Folder chosen by the user, or the app's own downloads folder."""
    return ctx.cfg.get("dldir") or DL_DIR


async def pick_folder(ctx):
    """Let the user choose where downloads go. Returns the path, or '' if cancelled."""
    try:
        path = await ft.FilePicker().get_directory_path(dialog_title="Download folder")
    except Exception as ex:
        ctx.snack(f"Folder picker error: {ex}")
        return ""
    return path or ""


# ---------------------------------------------------------------- helpers
def fmt_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _safe(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return name[:150] or "video"


def _filename(r, v):
    cd = r.headers.get("content-disposition") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    name = unquote(m.group(1).strip().strip('"')) if m else ""
    if not name:
        name = str(v.get("filename") or "") or vid_name(v)
        name = os.path.basename(name.replace("\\", "/"))
    if not os.path.splitext(name)[1]:  # no extension: take it from the content type
        ext = mimetypes.guess_extension((r.headers.get("content-type") or "").split(";")[0].strip())
        name += ext if ext and ext != ".bin" else ".mp4"
    return _safe(name)


def _unique(folder, name):
    base, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{base} ({n}){ext}")
        n += 1
    return path


def find_job(vid, active_only=False):
    """Newest job for this video id (optionally only one that is still running/queued)."""
    for j in reversed(DQ["jobs"]):
        if j["vid"] == str(vid) and (not active_only or j["status"] in ACTIVE):
            return j
    return None


def active_count():
    return sum(1 for j in DQ["jobs"] if j["status"] in ACTIVE)


def job_text(job):
    st = job["status"]
    if st == "queued":
        return "Waiting..."
    if st == "downloading":
        done, total = job["done"], job["total"]
        speed = f" · {fmt_size(job['speed'])}/s" if job["speed"] else ""
        if total:
            return f"Downloading {int(job['frac'] * 100)}% · {fmt_size(done)} of {fmt_size(total)}{speed}"
        return f"Downloading {fmt_size(done)}{speed}"
    if st == "done":
        return f"Done · {fmt_size(job['total'] or job['done'])} · saved in {job['folder']}"
    if st == "cancelled":
        return "Cancelled"
    return f"Failed: {job.get('error', '')}"


def job_sync(job):
    """Push the job's state into its row (if shown) and the player chip."""
    def go():
        ui = job.get("ui")
        if ui:
            bar, label, cancel, retry, remove = ui
            bar.value = job["frac"] if (job["total"] or job["status"] != "downloading") else None
            bar.visible = job["status"] in ACTIVE
            label.value = job_text(job)
            label.color = DANGER if job["status"] == "failed" else MUTED
            cancel.visible = job["status"] in ACTIVE
            retry.visible = job["status"] in ("failed", "cancelled")
            remove.visible = job["status"] not in ACTIVE
            for c in ui:
                try:
                    c.update()
                except Exception:
                    pass

    run_ui(go)


def _rebuild():
    cb = DQ.get("rebuild")
    if cb:
        run_ui(cb)


# ---------------------------------------------------------------- the transfer
def _fetch(ctx, job, progress):
    v = job["v"]
    r = ctx.S["sess"].get(f"{ctx.base()}/api/videos/{job['vid']}/stream", stream=True,
                          timeout=(TIMEOUT, 60))
    try:
        r.raise_for_status()
        name = _filename(r, v)
        total = int(r.headers.get("content-length") or 0)
        job["name"], job["total"] = name, total
        folder, fell_back = download_folder(ctx), False
        try:
            os.makedirs(folder, exist_ok=True)
            path = _unique(folder, name)
            open(path + ".part", "wb").close()
        except OSError:  # chosen folder isn't writable (e.g. Android storage rules)
            folder, fell_back = DL_DIR, True
            os.makedirs(folder, exist_ok=True)
            path = _unique(folder, name)
        job["folder"] = folder + (" (app folder)" if fell_back else "")
        part, done = path + ".part", 0
        t0 = last_t = time.monotonic()
        last_b = 0
        try:
            with open(part, "wb") as fh:
                for chunk in r.iter_content(1 << 18):
                    if job["cancel"]:
                        raise DownloadCancelled()
                    if not chunk:
                        continue
                    fh.write(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if now - last_t >= 0.4:
                        job["speed"] = (done - last_b) / (now - last_t)
                        last_t, last_b = now, done
                        progress(done, total)
            os.replace(part, path)
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        job["path"], job["done"] = path, done
    finally:
        r.close()


async def download_worker(ctx):
    if DQ["running"]:
        return
    DQ["running"] = True
    ok = bad = 0
    try:
        while True:
            job = next((j for j in DQ["jobs"] if j["status"] == "queued"), None)
            if job is None:
                break
            job.update(status="downloading", frac=0.0, done=0, speed=0, error="")
            job_sync(job)

            def progress(done, total, job=job):
                job["done"] = done
                job["frac"] = min(1.0, done / total) if total else 0.0
                job_sync(job)

            try:
                await asyncio.to_thread(_fetch, ctx, job, progress)
                job.update(status="done", frac=1.0, speed=0)
                ok += 1
            except DownloadCancelled:
                job["status"] = "cancelled"
            except Exception as ex:
                if job["cancel"]:
                    job["status"] = "cancelled"
                else:
                    job.update(status="failed", error=friendly(ex))
                    bad += 1
            job_sync(job)
    finally:
        DQ["running"] = False
    if ok or bad:
        ctx.snack(f"Downloaded {ok}" + (f", {bad} failed" if bad else ""))


# ---------------------------------------------------------------- actions
async def download_video(ctx, v):
    """Add a video to the download queue (asks for a folder the first time)."""
    vid = vid_id(v)
    cur = find_job(vid)
    if cur and cur["status"] in ACTIVE:
        ctx.snack("Already downloading. See the Downloads tab")
        return
    if cur and cur["status"] == "done":
        ctx.snack("Already downloaded. See the Downloads tab")
        return
    if not ctx.cfg.get("dldir") and not ctx.cfg.get("dlasked"):
        ctx.put("dlasked", "1")
        path = await pick_folder(ctx)
        if path:
            ctx.put("dldir", path)
    job = {"id": DQ["next_id"], "vid": str(vid), "v": v, "name": vid_name(v),
           "status": "queued", "frac": 0.0, "done": 0, "total": 0, "speed": 0,
           "folder": "", "path": "", "error": "", "cancel": False}
    DQ["next_id"] += 1
    DQ["jobs"].append(job)
    _rebuild()
    job_sync(job)
    ctx.snack("Added to Downloads")
    ctx.page.run_task(download_worker, ctx)


def cancel_job(job):
    job["cancel"] = True
    if job["status"] == "queued":
        job["status"] = "cancelled"
    job_sync(job)


def retry_job(ctx, job):
    job.update(status="queued", frac=0.0, done=0, total=0, speed=0, error="", cancel=False)
    job_sync(job)
    ctx.page.run_task(download_worker, ctx)


def remove_job(job):
    if job["status"] in ACTIVE:
        return
    if job in DQ["jobs"]:
        DQ["jobs"].remove(job)
    _rebuild()


def cancel_all():
    for j in list(DQ["jobs"]):
        if j["status"] in ACTIVE:
            cancel_job(j)


def clear_finished():
    DQ["jobs"][:] = [j for j in DQ["jobs"] if j["status"] in ACTIVE]
    _rebuild()
