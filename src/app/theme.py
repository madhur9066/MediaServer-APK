"""Page theme, and switching between dark and light while the app is running."""
import flet as ft

from . import constants as C
from . import navigation as nav
from .mini_player import close_mini, float_recolor
from .utils import run_ui


def style_page(page):
    """Apply the current palette to the page-wide Material theme."""
    page.theme_mode = ft.ThemeMode.LIGHT if C.IS_LIGHT else ft.ThemeMode.DARK
    page.bgcolor = C.BG

    # AMOLED theme: accent colour for buttons / switches / progress
    try:
        scheme = ft.ColorScheme(primary=C.TEAL, on_primary=C.ACCENT_INK, secondary=C.TEAL2,
                                surface=C.BG, on_surface=C.TEXT, outline=C.EDGE)
        page.theme = ft.Theme(
            color_scheme=scheme,
            dialog_theme=ft.DialogTheme(bgcolor=C.SURFACE),
            popup_menu_theme=ft.PopupMenuTheme(color=C.SURFACE),
            bottom_sheet_theme=ft.BottomSheetTheme(bgcolor=C.SURFACE),
            progress_indicator_theme=ft.ProgressIndicatorTheme(color=C.TEAL, linear_track_color=C.TRACK),
            switch_theme=ft.SwitchTheme(thumb_color=C.TEAL, track_color=C.AVATAR_BG),
            checkbox_theme=ft.CheckboxTheme(fill_color=C.TEAL, check_color=C.ACCENT_INK),
            slider_theme=ft.SliderTheme(active_track_color=C.TEAL, thumb_color=C.TEAL),
            divider_theme=ft.DividerTheme(color=C.LINE),
            focus_color=ft.Colors.with_opacity(0.35, C.TEAL),
            # slimmer bottom bar: 64 high instead of 80, small labels
            navigation_bar_theme=ft.NavigationBarTheme(
                height=64, label_text_style=ft.TextStyle(size=10),
                label_padding=ft.Padding(left=0, right=0, top=0, bottom=0)))
        page.dark_theme = page.theme
    except Exception:
        pass


def switch_theme(ctx, mode):
    """Save the choice, recolour, rebuild the screens and stay where the person was."""
    def go():
        page, S = ctx.page, ctx.S
        tab, folder = S.get("active"), S["dir"]
        on_login = bool(page.views) and page.views[-1].route == "/login"
        C.save_theme(mode)
        mini = S["mini"]  # a minimised video keeps playing through the switch
        if not mini:
            close_mini(ctx)
            S["watch"] = None
        # these overlay controls are created once and reused: drop them so they are rebuilt
        # (the floating mini-player card holds the playing Video, so it stays and is repainted)
        for name, key in (("toast", "holder"), ("float", "card")):
            if name == "float" and mini:
                continue
            old = S.pop(name, None)
            if old and old[key] in page.overlay:
                page.overlay.remove(old[key])
        C.set_theme(mode)
        style_page(page)
        if mini:
            float_recolor(ctx)
        if on_login:
            from .views.login import login_view  # imported here: login imports navigation
            nav.reset_to(ctx, login_view(ctx))
            return
        nav.reset_home(ctx)
        if tab == "home" and folder:
            nav.go_folder(ctx, folder)
        else:
            reopen = {"settings": nav.open_settings, "lists": nav.go_playlists,
                      "downloads": nav.go_downloads, "stats": nav.go_stats}.get(tab)
            if reopen:
                reopen(ctx)
    run_ui(go)
