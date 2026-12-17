"""Small reusable widgets."""
import flet as ft

from .constants import ACCENT_INK, EDGE, GLASS_LINE, GRAD_TILE, PILL, SUBTLE, SURFACE, TEAL


def pill_set(c, label, state="off", icon=None):
    """(Re)build the content of a YouTube-style filter chip."""
    bg, fg = PILL[state]
    kids = []
    if icon:
        kids.append(ft.Icon(icon, size=16, color=fg))
    kids.append(ft.Text(label, size=13, color=fg, weight=ft.FontWeight.W_500))
    c.content = ft.Row(kids, spacing=6, tight=True)
    c.bgcolor = bg


def pill(label, state="off", on_click=None, icon=None):
    """Rounded filter chip. """
    c = ft.Container(
        border_radius=999, ink=True, on_click=on_click,
        padding=ft.Padding(left=12, right=12, top=7, bottom=7),
    )
    pill_set(c, label, state, icon)
    return c


def _radial(center, color, opacity, radius):
    return ft.BoxDecoration(gradient=ft.RadialGradient(
        center=center, radius=radius,
        colors=[ft.Colors.with_opacity(opacity, color), ft.Colors.with_opacity(0.0, color)]))


def bg_glow():
    """Kept for compatibility. The web app's screens are flat, so there is no glow any more."""
    return ft.BoxDecoration()


def glow():
    """View keyword arguments for the screen background. Flat now (same as the web app), so
    every `ft.View(..., **glow())` simply gets the plain BG colour."""
    return {}


def login_glow():
    """The sign-in screen keeps the web page's two faint corner washes (teal top-left,
    teal bottom-right), at the same low strength."""
    return dict(decoration=_radial(ft.Alignment(-0.9, -1.0), TEAL, 0.13, 1.1),
                foreground_decoration=_radial(ft.Alignment(1.0, 1.0), TEAL, 0.07, 1.0))


def logo_mark(size):
    """The web logo: rounded square, teal gradient, hairline rim, dark play arrow."""
    return ft.Container(
        width=size, height=size, border_radius=size * 0.25, alignment=ft.Alignment(0, 0),
        gradient=ft.LinearGradient(begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1), colors=GRAD_TILE),
        border=ft.Border.all(1, ft.Colors.with_opacity(0.28, "#ffffff")),
        content=ft.Icon(ft.Icons.PLAY_ARROW_ROUNDED, size=size * 0.62, color=ACCENT_INK))


def with_wave(page, content, strength=0.55):
    """Kept for compatibility: the wave is gone, so this just returns the content."""
    return content


def pull_to_refresh(content, refresh):
    """Wrap a scrolling control so pulling it down from the top runs `refresh()`.
    (Touch only: on desktop / web the Refresh buttons are still there.)"""
    if not hasattr(ft, "RefreshIndicator"):  # added in Flet 1.1.0
        content.expand = True
        return content

    async def on_refresh(_):
        import asyncio
        try:
            r = refresh()
            if asyncio.iscoroutine(r):
                await r
        except Exception:
            pass
        await asyncio.sleep(0.8)  # the reload runs in the background; keep the spinner up briefly

    return ft.RefreshIndicator(content=content, on_refresh=on_refresh, color=TEAL,
                               bgcolor=SURFACE, expand=True)


def field_border(radius=10, color=None, focus=None):
    """Outline for text fields (replaces the deprecated border_radius / border_color / focused_border_color)."""
    color, focus = color or EDGE, focus or TEAL
    return {
        ft.ControlState.DEFAULT: ft.OutlineInputBorder(border_radius=radius, side=ft.BorderSide(1, color)),
        ft.ControlState.FOCUSED: ft.OutlineInputBorder(border_radius=radius, side=ft.BorderSide(1, focus)),
    }


def card(content=None, padding=14, **kw):
    """The standard surface card: solid fill, hairline border, 12 corners."""
    return ft.Container(content=content, padding=padding, border_radius=12, bgcolor=SURFACE,
                        border=ft.Border.all(1, GLASS_LINE), **kw)


def section_label(text):
    """Small uppercase label above a group, like the web app's section headings."""
    return ft.Text(text.upper(), size=11, weight=ft.FontWeight.W_600, color=SUBTLE,
                   style=ft.TextStyle(letter_spacing=0.8))
