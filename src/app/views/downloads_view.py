"""Downloads tab: every download with live progress, plus options."""
import flet as ft

from ..widgets import card, glow, pull_to_refresh

from .. import navigation as nav
from ..constants import BG, DANGER, MUTED, TEAL, TRACK
from ..downloads import DQ, ACTIVE, cancel_all, cancel_job, clear_finished, download_folder, job_text, pick_folder, remove_job, retry_job
from ..mini_player import mini_widget


def downloads_view(ctx):
    page, S = ctx.page, ctx.S
    rows = ft.Column(spacing=10)
    empty = ft.Text("No downloads yet.\nOpen a video and tap Download.", color=MUTED)
    folder_txt = ft.Text("", size=12, color=MUTED, selectable=True)

    def job_row(job):
        bar = ft.ProgressBar(value=job["frac"] if job["total"] else None, color=TEAL,
                             bgcolor=TRACK, visible=job["status"] in ACTIVE)
        label = ft.Text(job_text(job), size=12, color=MUTED)
        cancel = ft.IconButton(ft.Icons.CLOSE, icon_size=18, tooltip="Cancel",
                               visible=job["status"] in ACTIVE,
                               on_click=lambda _: cancel_job(job))
        retry = ft.IconButton(ft.Icons.REFRESH, icon_size=18, tooltip="Retry",
                              visible=job["status"] in ("failed", "cancelled"),
                              on_click=lambda _: retry_job(ctx, job))
        remove = ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_size=18, tooltip="Remove from list",
                               visible=job["status"] not in ACTIVE,
                               on_click=lambda _: remove_job(job))
        job["ui"] = (bar, label, cancel, retry, remove)
        label.color = DANGER if job["status"] == "failed" else MUTED
        return card(
            ft.Column(
                [ft.Row([ft.Text(job["name"], size=14, weight=ft.FontWeight.W_500, expand=True,
                                 max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                         cancel, retry, remove], spacing=0,
                        vertical_alignment=ft.CrossAxisAlignment.START),
                 bar, label],
                spacing=4, tight=True),
            padding=ft.Padding(left=14, right=6, top=10, bottom=10))

    def rebuild():
        rows.controls = [job_row(j) for j in reversed(DQ["jobs"])]
        empty.visible = not DQ["jobs"]
        folder_txt.value = "Saving to: " + download_folder(ctx)
        try:
            page.update()
        except Exception:
            pass

    async def choose_folder(_):
        path = await pick_folder(ctx)
        if path:
            ctx.put("dldir", path)
            ctx.put("dlasked", "1")
            rebuild()

    def use_app_folder(_):
        ctx.put("dldir", "")
        ctx.put("dlasked", "1")
        rebuild()
        ctx.snack("Downloads will go to the app's own folder")

    menu = ft.PopupMenuButton(items=[
        ft.PopupMenuItem(content=ft.Text("Choose download folder"), icon=ft.Icons.FOLDER_OPEN,
                         on_click=choose_folder),
        ft.PopupMenuItem(content=ft.Text("Use the app's own folder"), icon=ft.Icons.RESTART_ALT,
                         on_click=use_app_folder),
        ft.PopupMenuItem(content=ft.Text("Cancel all"), icon=ft.Icons.CANCEL,
                         on_click=lambda _: cancel_all()),
        ft.PopupMenuItem(content=ft.Text("Clear finished"), icon=ft.Icons.CLEAR_ALL,
                         on_click=lambda _: clear_finished()),
    ])

    content = ft.Column(
        [ft.Container(ft.Column([
            ft.Row([ft.Text("Downloads", size=22, weight=ft.FontWeight.W_600, expand=True,
                            style=ft.TextStyle(letter_spacing=-0.4)), menu]),
            folder_txt, rows, empty, ft.Container(height=8)], spacing=12), padding=16)],
        scroll=ft.ScrollMode.AUTO, expand=True)

    v = ft.View(route="/downloads", bgcolor=BG, padding=0, **glow(),
                appbar=nav.nav_bar(ctx, active="downloads"),
                navigation_bar=nav.bottom_nav(ctx, "downloads"),
                controls=[ft.Column(
                    [ft.SafeArea(content=pull_to_refresh(content, lambda: rebuild()), expand=True, avoid_intrusions_top=False,
                                 avoid_intrusions_bottom=False),
                     mini_widget(ctx)],
                    expand=True, spacing=0)])

    def mount():
        DQ["rebuild"] = rebuild
        S["refresh"] = rebuild
        S["tab_refresh"]["downloads"] = rebuild
        rebuild()

    S["mount"][id(v)] = mount
    return v
