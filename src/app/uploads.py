"""Upload queue: streaming file body, worker, queue dialog."""
import asyncio
import os
import time

import flet as ft

from .constants import MUTED, TEAL, TIMEOUT
from .dialogs import close_dialog
from .utils import UploadCancelled, friendly, run_ui, safe_update

# keep in sync with EXTENSIONS in the server's app/config.py
VIDEO_EXTENSIONS = ["mp4", "m4v", "webm", "mov", "mkv", "avi", "mpg"]


class ProgressBody:
    """File-like request body that reports upload progress (streams, never loads the file in RAM)."""

    def __init__(self, fh, size, cb, cancelled=None):
        self.fh, self.size, self.cb, self.sent = fh, size, cb, 0
        self.cancelled = cancelled

    def __len__(self):
        return self.size

    def read(self, n=-1):
        if self.cancelled and self.cancelled():
            raise UploadCancelled()
        data = self.fh.read(n if n and n > 0 else 1024 * 1024)
        self.sent += len(data)
        if self.size:
            self.cb(min(1.0, self.sent / self.size))
        return data

    def __iter__(self):
        while True:
            chunk = self.read(64 * 1024)
            if not chunk:
                break
            yield chunk


def send_file(ctx, path, name, target, progress, cancelled):
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        r = ctx.S["sess"].put(
            ctx.base() + "/api/upload",
            params={"name": name, "dir": target},
            data=ProgressBody(fh, size, progress, cancelled),
            headers={"Content-Type": "application/octet-stream"},
            timeout=(TIMEOUT, 3600),
        )
        r.raise_for_status()


def job_text(job):
    st = job["status"]
    if st == "queued":
        return "Waiting..."
    if st == "uploading":
        return f"Uploading {int(job['frac'] * 100)}%"
    if st == "done":
        return "Done"
    if st == "cancelled":
        return "Cancelled"
    return f"Failed: {job.get('error', '')}"


def job_sync(job):
    def go():
        ui = job.get("ui")
        if not ui:
            return
        bar, label, btn = ui
        bar.value = job["frac"]
        label.value = job_text(job)
        btn.visible = job["status"] in ("queued", "uploading")
        for c in (bar, label, btn):
            try:
                c.update()
            except Exception:
                pass

    run_ui(go)


def cancel_job(job):
    job["cancel"] = True
    if job["status"] == "queued":
        job["status"] = "cancelled"
    job_sync(job)


def job_row(job):
    bar = ft.ProgressBar(value=job["frac"], color=TEAL)
    label = ft.Text(job_text(job), size=12, color=MUTED)
    btn = ft.IconButton(ft.Icons.CLOSE, icon_size=18, tooltip="Cancel this upload",
                        visible=job["status"] in ("queued", "uploading"),
                        on_click=lambda _: cancel_job(job))
    job["ui"] = (bar, label, btn)
    return ft.Container(
        ft.Column(
            [ft.Row([ft.Text(job["name"], size=13, expand=True, max_lines=1,
                             overflow=ft.TextOverflow.ELLIPSIS), btn], spacing=0),
             bar, label],
            spacing=2, tight=True),
        padding=ft.Padding(left=0, right=0, top=6, bottom=6),
    )


def show_queue(ctx):
    page, UQ = ctx.page, ctx.UQ
    if UQ["open"] and UQ["rows"] is not None:
        UQ["rows"].controls = [job_row(j) for j in UQ["jobs"]]
        safe_update(UQ["rows"])
        return
    rows = ft.Column([job_row(j) for j in UQ["jobs"]], scroll=ft.ScrollMode.AUTO,
                     spacing=2, height=300)
    UQ["rows"], UQ["open"] = rows, True

    box = {}

    def close(_=None):
        UQ["open"] = False
        close_dialog(ctx, box["dlg"])

    def cancel_all(_):
        for j in UQ["jobs"]:
            if j["status"] in ("queued", "uploading"):
                cancel_job(j)

    def clear_done(_):
        UQ["jobs"][:] = [j for j in UQ["jobs"] if j["status"] in ("queued", "uploading")]
        rows.controls = [job_row(j) for j in UQ["jobs"]]
        safe_update(rows)

    box["dlg"] = dlg = (
        ft.AlertDialog(
            modal=False,
            title=ft.Text("Uploads"),
            content=ft.Container(rows, width=320),
            actions=[
                ft.TextButton("Cancel all", on_click=cancel_all),
                ft.TextButton("Clear done", on_click=clear_done),
                ft.TextButton("Close", on_click=close),
            ],
            on_dismiss=lambda _: UQ.update(open=False),
        )
    )
    page.show_dialog(dlg)


async def upload_worker(ctx):
    UQ, S = ctx.UQ, ctx.S
    if UQ["running"]:
        return
    UQ["running"] = True
    ok = bad = 0
    try:
        while True:
            job = next((j for j in UQ["jobs"] if j["status"] == "queued"), None)
            if job is None:
                break
            job["status"], job["frac"] = "uploading", 0.0
            job_sync(job)
            last = {"t": 0.0}

            def progress(frac, job=job, last=last):
                now = time.monotonic()
                if frac < 1 and now - last["t"] < 0.3:
                    return
                last["t"] = now
                job["frac"] = frac
                job_sync(job)

            try:
                await asyncio.to_thread(send_file, ctx, job["path"], job["name"], job["target"],
                                        progress, lambda job=job: job["cancel"])
                job["status"], job["frac"] = "done", 1.0
                ok += 1
            except Exception as ex:
                if job["cancel"]:
                    job["status"] = "cancelled"
                else:
                    job["status"], job["error"] = "failed", friendly(ex)
                    bad += 1
            job_sync(job)
    finally:
        UQ["running"] = False
    if ok:
        try:
            await asyncio.to_thread(ctx.api, "POST", "/api/scan")
        except Exception:
            pass
    if ok or bad:
        ctx.snack(f"Uploaded {ok}" + (f", {bad} failed" if bad else ""))
    after = UQ["after"]
    if ok and after and UQ["tok"] == S["tok"]:
        await asyncio.to_thread(after)


async def pick_and_queue(ctx, target, after):
    UQ, S = ctx.UQ, ctx.S
    try:
        # CUSTOM + extensions opens the normal document picker, which returns the real file name.
        # FilePickerFileType.VIDEO opens the Android media picker, which often returns numeric IDs.
        picked = await ft.FilePicker().pick_files(
            allow_multiple=True,
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=VIDEO_EXTENSIONS)
    except Exception as ex:
        ctx.snack(f"File picker error: {ex}")
        return
    if not picked:
        return
    for f in picked:
        job = {"name": f.name, "path": f.path, "target": target, "status": "queued",
               "frac": 0.0, "cancel": False}
        if not f.path:
            job["status"], job["error"] = "failed", "no local file path"
        UQ["jobs"].append(job)
    UQ["after"], UQ["tok"] = after, S["tok"]
    show_queue(ctx)
    ctx.page.run_task(upload_worker, ctx)
