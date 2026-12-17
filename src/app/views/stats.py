"""Stats tab (admin): library size, users and the biggest playlists. Admin start screen when the homepage is off."""
import flet as ft

from ..constants import GLASS, GLASS_LINE
from ..widgets import glow, pull_to_refresh

from .. import navigation as nav
from ..constants import BG, MUTED, POOL, TEAL, TRACK
from ..mini_player import mini_widget
from ..utils import friendly, run_ui


def _size(b):
    b = float(b or 0)
    for unit, div in (("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2)):
        if b >= div:
            return f"{b / div:.1f} {unit}" if unit != "MB" else f"{b / div:.0f} MB"
    return f"{b / 1024:.0f} KB"


def _hours(s):
    s = float(s or 0)
    return f"{s / 3600:.1f} h" if s >= 3600 else f"{s / 60:.0f} min"


def stats_view(ctx):
    page, S = ctx.page, ctx.S
    tok0 = {"v": S["tok"]}
    cards = ft.Column(spacing=12)
    msg = ft.Text("", color=MUTED)

    def card(icon, label, value, sub):
        return ft.Container(
            ft.Column([ft.Row([ft.Icon(icon, size=16, color=TEAL), ft.Text(label, size=12, color=MUTED)], spacing=6),
                       ft.Text(value, size=26, weight=ft.FontWeight.W_700),
                       ft.Text(sub, size=12, color=MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)],
                      spacing=2, tight=True),
            bgcolor=GLASS, border_radius=12, padding=14, col={"xs": 6},
            border=ft.Border.all(1, GLASS_LINE))

    def folder_row(f, top):
        frac = (f["videos"] / top) if top else 0
        return ft.Column([
            ft.Row([ft.Text(f["name"], size=13, weight=ft.FontWeight.W_600, expand=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(f"{f['videos']} video{'s' if f['videos'] != 1 else ''}", size=12, color=MUTED)]),
            ft.ProgressBar(value=frac, color=TEAL, bgcolor=TRACK, bar_height=6, border_radius=3)], spacing=6)

    def show(d):
        if S["tok"] != tok0["v"]:
            return  # this screen is gone
        top = max([f["videos"] for f in d.get("folders", [])] or [0])
        grid = ft.ResponsiveRow([
            card(ft.Icons.VIDEO_LIBRARY_OUTLINED, "Videos", f"{d['videos']:,}",
                 f"in {d['folder_count']} playlist{'s' if d['folder_count'] != 1 else ''}"),
            card(ft.Icons.STORAGE_OUTLINED, "Library size", _size(d["size"]), "on the server"),
            card(ft.Icons.SCHEDULE, "Total length", _hours(d["duration"]), "all videos"),
            card(ft.Icons.VISIBILITY_OUTLINED, "Watched", _hours(d["watched"]), "all users, so far"),
            card(ft.Icons.PEOPLE_OUTLINE, "Users", str(d["users"]),
                 f"{d['groups']} group{'s' if d['groups'] != 1 else ''}"),
        ], spacing=10, run_spacing=10)
        biggest = ft.Container(
            ft.Column([ft.Text("Biggest playlists", size=14, weight=ft.FontWeight.W_600)]
                      + [folder_row(f, top) for f in d.get("folders", [])]
                      + ([] if d.get("folders") else [ft.Text("No videos yet.", color=MUTED)]), spacing=12),
            bgcolor=GLASS, border_radius=12, padding=14,
            border=ft.Border.all(1, GLASS_LINE))
        n = d.get("excluded", 0)
        #note = ft.Text(f"{n} folder{'s' if n != 1 else ''} left out of these numbers", size=12, color=MUTED,
        #               visible=n > 0)
        cards.controls = [grid, biggest]#, note]
        msg.value = ""
        try:
            page.update()
        except Exception:
            pass

    def fail(ex):
        if S["tok"] == tok0["v"]:
            msg.value = friendly(ex)
            try:
                page.update()
            except Exception:
                pass

    def refresh(*_):
        def work():
            try:
                off = ctx.stats_off()
                d = ctx.api("GET", "/api/stats", params={"exclude": off} if off else None) or {}
                run_ui(lambda d=d: show(d))
            except Exception as ex:
                run_ui(lambda ex=ex: fail(ex))  # bind now: `ex` is deleted when this block ends
        POOL.submit(work)

    content = ft.Column(
        [ft.Container(ft.Column([
            ft.Row([ft.Text("Stats", size=22, weight=ft.FontWeight.W_600, expand=True,
                            style=ft.TextStyle(letter_spacing=-0.4)),
                    ft.IconButton(ft.Icons.REFRESH, tooltip="Refresh", icon_color=MUTED, on_click=refresh)]),
            cards, msg, ft.Container(height=8)], spacing=12), padding=16)],
        scroll=ft.ScrollMode.AUTO, expand=True)

    v = ft.View(route="/stats", bgcolor=BG, padding=0, **glow(),
                appbar=nav.nav_bar(ctx, active="stats"),
                navigation_bar=nav.bottom_nav(ctx, "stats"),
                controls=[ft.Column(
                    [ft.SafeArea(content=pull_to_refresh(content, lambda: refresh()), expand=True, avoid_intrusions_top=False,
                                 avoid_intrusions_bottom=False),
                     mini_widget(ctx)],
                    expand=True, spacing=0)])

    def mount():
        tok0["v"] = S["tok"]  # start counting once the view is actually on screen
        S["refresh"] = refresh
        S["tab_refresh"]["stats"] = refresh
        refresh()

    S["mount"][id(v)] = mount
    return v
