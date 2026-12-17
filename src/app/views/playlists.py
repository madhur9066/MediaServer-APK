"""Playlists tab (= top-level server folders)."""
import threading

import flet as ft

from ..widgets import glow, pull_to_refresh

from .. import navigation as nav
from ..constants import BG, EDGE, FAV_DIR, GLASS, GLASS_LINE, MUTED, PLACEHOLDER, POOL, TRACK
from ..dialogs import delete_folder, move_folder, new_folder
from ..mini_player import mini_widget
from ..models import folder_name, folder_path, folders_of, vid_id
from ..thumbs import thumb_box
from ..utils import friendly, run_ui


def playlists_view(ctx):
    page, S = ctx.page, ctx.S
    grid = ft.ResponsiveRow(spacing=12, run_spacing=12)
    msg = ft.Text("", color=MUTED)
    tok0 = {"v": S["tok"]}
    gen = {"want": 0}
    lock = threading.Lock()

    def _videos_in(f):
        """Videos directly inside a playlist (for its count and cover image)."""
        try:
            d = ctx.api("GET", "/api/folders", params={"dir": folder_path(f)}) or {}
            return d.get("videos") or []
        except Exception:
            return []

    def _card(f, vids, cols, fav=False):
        """YouTube-style playlist card: stacked cover, video-count badge, title."""
        p = FAV_DIR if fav else folder_path(f)
        n = len(vids)
        layers = [
            ft.Container(bgcolor=TRACK, border_radius=12, height=60,
                         left=26, right=26, top=0),
            ft.Container(bgcolor=EDGE, border_radius=13, height=60,
                         left=13, right=13, top=7),
        ]
        if vids:
            cover, loader = thumb_box(ctx, vids[0], radius=14, with_bar=False)
        else:
            cover, loader = ft.Container(
                bgcolor=PLACEHOLDER, border_radius=12, aspect_ratio=16 / 9,
                alignment=ft.Alignment(0, 0),
                content=ft.Icon(ft.Icons.VIDEO_LIBRARY, size=40, color=MUTED)), None
        cover.margin = ft.Margin(left=0, top=0, right=0, bottom=0)
        badge = ft.Container(
            ft.Row([ft.Icon(ft.Icons.PLAYLIST_PLAY, size=16, color=ft.Colors.WHITE),
                    ft.Text(f"{n} video{'s' if n != 1 else ''}", size=12,
                            weight=ft.FontWeight.W_600, color=ft.Colors.WHITE)],
                   spacing=4, tight=True),
            bgcolor=ft.Colors.with_opacity(0.78, ft.Colors.BLACK), border_radius=6,
            padding=ft.Padding(left=8, right=8, top=3, bottom=3), right=8, bottom=8)
        title = [ft.Column([
            ft.Text("Favorites" if fav else folder_name(f), size=16, weight=ft.FontWeight.W_600,
                    max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text("View full playlist", size=12, color=MUTED)],
            spacing=2, expand=True)]
        if S["manage"] and not fav and (not isinstance(f, dict) or f.get("can_manage", True)):
            title.append(ft.IconButton(
                ft.Icons.DRIVE_FILE_MOVE_OUTLINE, icon_size=20, icon_color=MUTED,
                tooltip="Move folder",
                on_click=lambda _, p=p: move_folder(ctx, p, lambda _new: load())))
            title.append(ft.IconButton(
                ft.Icons.DELETE_OUTLINE, icon_size=20, icon_color=ft.Colors.RED_300,
                tooltip="Delete folder",
                on_click=lambda _, p=p: delete_folder(ctx, p, load)))
        card = ft.Container(
            ft.Column([ft.Stack([cover, badge]),
                       ft.Container(ft.Row(title, vertical_alignment=ft.CrossAxisAlignment.START),
                                    padding=ft.Padding(left=4, right=0, top=0, bottom=0))],
                      spacing=10),
            border_radius=12, ink=True, padding=8, col=cols, bgcolor=GLASS, border=ft.Border.all(1, GLASS_LINE),
            on_click=lambda _, p=p: nav.go_folder(ctx, p))
        return card, loader

    def _load(mine):
        with lock:
            if mine != gen["want"]:
                return  # a newer refresh is already queued
            try:
                folders = folders_of(ctx.api("GET", "/api/folders", params={"dir": ""}))
                infos = list(POOL.map(_videos_in, folders))
                fav_vids = []
                fav_ids = ctx.fav_ids()
                if fav_ids:  # only download the whole library when there are favourites to look up
                    try:  # Favorites: hearted videos that still exist on the server
                        allv = ctx.api("GET", "/api/videos", params={"q": ""})
                        allv = allv if isinstance(allv, list) else (allv or {}).get("videos", [])
                        by_id = {vid_id(v): v for v in allv}
                        fav_vids = [by_id[i] for i in fav_ids if i in by_id]
                    except Exception:
                        fav_vids = []
                err = None
            except Exception as ex:
                folders, infos, fav_vids, err = [], [], [], f"Could not load playlists. {friendly(ex)}"

        def apply():
            if mine != gen["want"] or S["tok"] != tok0["v"]:
                return
            if err:
                msg.value = err
                page.update()
                return
            msg.value = ""
            rows, loaders = [], []
            cols = ctx.card_cols()
            card, loader = _card("Favorites", fav_vids, cols, fav=True)
            rows.append(card)
            if loader:
                loaders.append(loader)
            for f, vids in zip(folders, infos):
                card, loader = _card(f, vids, cols)
                rows.append(card)
                if loader:
                    loaders.append(loader)
            grid.controls = rows  # swap the whole list in one go
            page.update()
            for ld in loaders:  # fetch covers a few at a time
                POOL.submit(ld)

        run_ui(apply)

    def load(_=None):
        gen["want"] += 1
        mine = gen["want"]
        page.run_thread(lambda: _load(mine))

    content = ft.Column(
        [ft.Container(ft.Column([
            ft.Row([ft.Text("Playlists", size=22, weight=ft.FontWeight.W_600, expand=True,
                            style=ft.TextStyle(letter_spacing=-0.4)),
                    ft.IconButton(ft.Icons.REFRESH, tooltip="Refresh", on_click=load),
                    *([ft.IconButton(ft.Icons.CREATE_NEW_FOLDER, tooltip="New folder",
                                     on_click=lambda _: new_folder(ctx, "", load))]
                      if S["manage_top"] else [])]),
            grid, msg, ft.Container(height=8)], spacing=12), padding=16)],
        scroll=ft.ScrollMode.AUTO, expand=True,
    )
    v = ft.View(route="/playlists", bgcolor=BG, padding=0, **glow(),
                appbar=nav.nav_bar(ctx, active="lists"),
                navigation_bar=nav.bottom_nav(ctx, "lists"),
                controls=[ft.Column(
                    [ft.SafeArea(content=pull_to_refresh(content, lambda: load()), expand=True, avoid_intrusions_top=False,
                                 avoid_intrusions_bottom=False),
                     mini_widget(ctx)],
                    expand=True, spacing=0)])

    def mount():
        tok0["v"] = S["tok"]  # start counting once the view is actually on screen
        S["refresh"] = load
        S["tab_refresh"]["lists"] = load
        load()

    S["mount"][id(v)] = mount
    return v
