"""Mini player: keeps the video playing while you browse the list.

When you press back on the player, the player view is NOT destroyed: it stays in the
view stack underneath the list, still playing.

* Normal videos: the picture floats in a small card over the list (bottom-right, above the
  nav bar). The Video control is moved into that card (page.overlay); moving it re-creates
  the player, so the watch page saves video / position / play state and restores them.
* Audio-only mode: no picture is needed, so the old text bar (mini_widget, the last item of
  every list screen) is used and the Video stays inside the hidden player page.
"""
import asyncio

import flet as ft

from .constants import LINE, SURFACE, TEAL
from .models import vid_name
from .utils import run_ui


def mini_each(ctx, fn):
    for m in list(ctx.MINIS):
        try:
            fn(m)
        except Exception:
            pass


def mini_show(ctx, on):
    def f(m):
        m["card"].visible = on
        m["card"].update()
    run_ui(lambda: mini_each(ctx, f))


def mini_set_title(ctx, text):
    def f(m):
        m["title"].value = text
        m["title"].update()
    run_ui(lambda: mini_each(ctx, f))


def mini_set_icon(ctx, icon):
    def f(m):
        m["play"].icon = icon
        m["play"].update()

    def go():
        mini_each(ctx, f)
        fl = ctx.S.get("float")
        if fl and ctx.S.get("float_on"):
            try:
                fl["play"].icon = icon
                fl["play"].update()
            except Exception:
                pass
    run_ui(go)


async def sync_mini_icon(ctx):
    m = ctx.S["mini"]
    if not m:
        return
    await asyncio.sleep(0.25)
    try:
        playing = bool(await m["video"].is_playing())
    except Exception:
        playing = ctx.mini_guess["p"]
    mini_set_icon(ctx, ft.Icons.PAUSE if playing else ft.Icons.PLAY_ARROW)


async def mini_toggle(ctx):
    m = ctx.S["mini"]
    if not m:
        return
    ctx.mini_guess["p"] = not ctx.mini_guess["p"]
    try:
        await m["video"].play_or_pause()
    except Exception:
        pass
    await sync_mini_icon(ctx)


async def mini_next(ctx):
    m = ctx.S["mini"]
    if not m:
        return
    try:
        await m["video"].next()
    except Exception:
        pass


def mini_widget(ctx):
    """A mini-player bar to place at the bottom of a screen, right above the nav bar."""
    m = ctx.S["mini"]

    async def toggle(_):
        await mini_toggle(ctx)

    async def nxt(_):
        await mini_next(ctx)

    t = ft.Text(vid_name(m["items"][m["cur"]["i"]]) if m else "", size=14,
                weight=ft.FontWeight.W_600, max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS, expand=True)
    p = ft.IconButton(ft.Icons.PAUSE if ctx.mini_guess["p"] else ft.Icons.PLAY_ARROW,
                      icon_color=TEAL, tooltip="Play / pause", on_click=toggle)
    card = ft.Container(
        visible=bool(m) and not ctx.S.get("float_on"),  # the floating picture replaces the bar
        margin=ft.Margin(left=8, right=8, top=0, bottom=4),
        bgcolor=SURFACE, border_radius=12, ink=True, on_click=lambda _: expand_mini(ctx),
        padding=ft.Padding(left=14, right=4, top=2, bottom=2),
        content=ft.Row(
            [
                ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, color=TEAL, size=22),
                t,
                p,
                ft.IconButton(ft.Icons.SKIP_NEXT, tooltip="Next", on_click=nxt),
                ft.IconButton(ft.Icons.CLOSE, tooltip="Close player",
                              on_click=lambda _: close_mini(ctx)),
            ],
            spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )
    ctx.MINIS.append({"card": card, "title": t, "play": p})
    del ctx.MINIS[:-8]  # forget widgets of screens that were thrown away long ago
    return card


def _inset_bottom(ctx):
    try:
        return max(float(ctx.page.media.view_padding.bottom or 0), 0.0)
    except Exception:
        return 0.0


def _float(ctx):
    """The floating mini-player card (created once, lives in page.overlay)."""
    S = ctx.S
    fl = S.get("float")
    if fl:
        return fl

    async def toggle(_):
        await mini_toggle(ctx)

    async def nxt(_):
        await mini_next(ctx)

    # transparent layer above the picture: a tap opens the full player
    tap = ft.Container(left=0, top=0, right=0, bottom=0, tooltip="Open player",
                       bgcolor=ft.Colors.with_opacity(0.01, ft.Colors.BLACK),
                       on_click=lambda _: expand_mini(ctx))
    holder = ft.Stack([tap])  # the Video control is inserted here (below `tap`)
    area = ft.Container(holder, bgcolor="#000000")
    play = ft.IconButton(ft.Icons.PAUSE, icon_color=TEAL, icon_size=22, width=44, height=36,
                         padding=0, tooltip="Play / pause", on_click=toggle)
    row = ft.Row(
        [play,
         ft.IconButton(ft.Icons.SKIP_NEXT, icon_size=22, width=44, height=36, padding=0,
                       tooltip="Next", on_click=nxt),
         ft.IconButton(ft.Icons.CLOSE, icon_size=20, width=44, height=36, padding=0,
                       tooltip="Close player", on_click=lambda _: close_mini(ctx))],
        alignment=ft.MainAxisAlignment.SPACE_AROUND, spacing=0)
    card = ft.Container(
        ft.Column([area, row], spacing=0, tight=True),
        bgcolor=SURFACE, border_radius=12, border=ft.Border.all(1, LINE), clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        shadow=ft.BoxShadow(blur_radius=14, color=ft.Colors.with_opacity(0.55, ft.Colors.BLACK)),
        right=8, visible=False)
    ctx.page.overlay.append(card)
    fl = S["float"] = {"card": card, "holder": holder, "area": area, "tap": tap, "play": play,
                       "busy": False}
    return fl


def float_show(ctx, w):
    """Move the picture of player `w` into the floating card over the list."""
    page, S = ctx.page, ctx.S
    fl = _float(ctx)
    pw = page.width or 400
    cw = 200 if pw < 600 else 280
    ch = round(cw * 9 / 16)
    fl["holder"].width = fl["holder"].height = None
    fl["area"].width, fl["area"].height = cw, ch
    fl["card"].width = cw
    # sits just above the bottom nav bar (about 62 dp + the system navigation area)
    fl["card"].bottom = 62 + _inset_bottom(ctx) + 8
    fl["holder"].controls = [fl["tap"]]
    fl["play"].icon = ft.Icons.PAUSE
    fl["busy"] = False
    fl["card"].visible = True
    S["float_on"] = True
    page.update()
    page.run_task(w["move"], fl["holder"], True)


def float_recolor(ctx):
    """Theme switch while the picture floats: repaint the card in place. The Video control
    inside it must not be removed, or the video would stop."""
    fl = ctx.S.get("float")
    if not fl:
        return
    try:
        fl["card"].bgcolor = SURFACE
        fl["card"].border = ft.Border.all(1, LINE)
        fl["play"].icon_color = TEAL
        fl["card"].update()
    except Exception:
        pass


def float_hide(ctx):
    """Remove the floating card. Dropping the Video control from it stops the player."""
    S = ctx.S
    S["float_on"] = False
    fl = S.get("float")
    if fl:
        fl["holder"].controls = [fl["tap"]]
        fl["card"].visible = False
        fl["busy"] = False


def close_mini(ctx):
    """Stop and remove the mini player (e.g. when another video is opened)."""
    page, S = ctx.page, ctx.S

    def go():
        m = S["mini"]
        if not m:
            return
        S["mini"] = None
        S["playing"] = False
        float_hide(ctx)
        mini_show(ctx, False)
        if m["view"] in page.views:
            page.views.remove(m["view"])
        page.update()
    run_ui(go)


def _expand_now(ctx, m):
    """Show the full player again (drop the list views above it)."""
    page, S = ctx.page, ctx.S
    S["mini"] = None
    S["playing"] = True
    S["float_on"] = False
    fl = S.get("float")
    if fl:
        fl["card"].visible = False
        fl["holder"].controls = [fl["tap"]]
        fl["busy"] = False
    mini_show(ctx, False)
    if m["view"] in page.views:
        while page.views and page.views[-1] is not m["view"]:
            page.views.pop()
    S["tok"] += 1
    S["tabs"].clear()  # the list views were dropped: forget the cached ones
    S["tab_refresh"].clear()
    page.update()


def expand_mini(ctx):
    """Bring the player back to full screen (drop the list views above it)."""
    page, S = ctx.page, ctx.S

    def go():
        m = S["mini"]
        if not m:
            return
        fl = S.get("float")
        if S.get("float_on") and fl and m.get("move"):
            if fl["busy"]:
                return  # already on its way back
            fl["busy"] = True
            # the picture goes back into the player page first, then the views are switched
            page.run_task(m["move"], fl["holder"], False, lambda: _expand_now(ctx, m))
            return
        _expand_now(ctx, m)
    run_ui(go)
