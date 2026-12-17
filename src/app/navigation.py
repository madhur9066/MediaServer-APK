"""View-stack navigation, tab switching, top bar and bottom bar.

Views are imported lazily inside functions to avoid circular imports
(views -> navigation -> views).
"""
import asyncio
import time

import flet as ft

from . import lucide
from .widgets import glow, logo_mark, with_wave

from . import constants as C
from .constants import ACCENT_INK, BG, LINE, MUTED, TABBAR_BG, TEAL2, TEXT, TRACK
from .mini_player import (close_mini, expand_mini, float_show, mini_set_icon, sync_mini_icon)
from .models import vid_name
from .utils import friendly, run_ui, safe_update


def push(ctx, view):
    page, S = ctx.page, ctx.S

    def go():
        page.views.append(view)
        page.update()
        fn = S["mount"].pop(id(view), None)
        if fn:
            fn()
    run_ui(go)


def open_settings(ctx, from_login=False):
    """Settings. From the login screen it opens on top (no nav bar). Otherwise it is a
    tab of the shared shell, so the bottom bar stays put."""
    from .views.settings import settings_view
    page, S = ctx.page, ctx.S
    if from_login:
        top = page.views[-1] if page.views else None
        if top is not None and getattr(top, "route", None) == "/settings":
            return
        push(ctx, settings_view(ctx, True))
        return
    if S.get("active") == "settings":
        return
    show_tab(ctx, "settings", lambda c: settings_view(c, False), rebuild=True)


def open_users(ctx):
    """Admin only: the Users screen (users, folder access, groups). Pushed on top of the shell."""
    from .views.users import users_view
    page, S = ctx.page, ctx.S
    if not S["admin"]:
        return
    top = page.views[-1] if page.views else None
    if top is not None and getattr(top, "route", None) == "/users":
        return  # already open
    push(ctx, users_view(ctx))


def _inset_bottom(ctx):
    """Height of the system navigation area (3-button / gesture bar) at the bottom, in dp."""
    try:
        return max(float(ctx.page.media.view_padding.bottom or 0), 0.0)
    except Exception:
        return 0.0


_LUCIDE = {"home": "home", "lists": "list", "downloads": "download", "stats": "chart"}


class _TabBar:
    """The bottom bar, built from plain controls (a stock NavigationBar clipped its highlight
    and added its own safe-area padding on top of ours). `.box` is the control to place in a
    layout; its bottom padding equals the system navigation area, so it sits above the
    gesture bar / 3 buttons and follows the device when that setting changes."""

    def __init__(self, ctx, spec, on_pick, selected=None):
        self.spec, self.cells = spec, []
        cells = []
        for key, label, icon, _sel in spec:
            ic = lucide.icon(_LUCIDE[key], 22, MUTED, fallback=icon)
            pill = ft.Container(ic, width=60, height=30, border_radius=10,
                                alignment=ft.Alignment(0, 0))
            txt = ft.Text(label, size=11, color=MUTED, max_lines=1)
            self.cells.append((pill, ic, txt))
            cells.append(ft.Container(
                ft.Column([pill, txt], spacing=2, tight=True,
                          horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True, ink=True, on_click=lambda _, k=key: on_pick(k),
                padding=ft.Padding(left=0, right=0, top=8, bottom=8)))
        self.row = ft.Row(cells, spacing=0)
        self.box = ft.Container(self.row, bgcolor=TABBAR_BG,
                                border=ft.Border(top=ft.BorderSide(1, LINE)),
                                padding=ft.Padding(left=0, right=0, top=0, bottom=_inset_bottom(ctx)))
        self.select(selected)
        self._track(ctx)

    def select(self, idx, update=True):
        """Highlight one destination (None = nothing highlighted). update=False when the
        caller sends its own page.update() right after (saves a second round trip)."""
        for i, ((pill, ic, txt), (_k, _l, icon, sel_icon)) in enumerate(zip(self.cells, self.spec)):
            on = i == idx
            pill.bgcolor = TRACK if on else ft.Colors.TRANSPARENT
            pill.shadow = None
            lucide.set_icon(ic, _LUCIDE[self.spec[i][0]], TEAL2 if on else MUTED)
            txt.color = TEXT if on else MUTED
            txt.weight = ft.FontWeight.W_600 if on else ft.FontWeight.W_400
        if update:
            safe_update(self.row)

    def _track(self, ctx):
        S = ctx.S
        boxes = S.setdefault("bar_boxes", [])
        boxes.append(self.box)
        del boxes[:-8]  # old player bars are discarded; keep the list short
        if S.get("insets_hooked"):
            return
        S["insets_hooked"] = True

        def changed(_=None):
            pad = _inset_bottom(ctx)
            for b in list(S.get("bar_boxes", [])):
                b.padding = ft.Padding(left=0, right=0, top=0, bottom=pad)
                safe_update(b)

        ctx.page.on_media_change = changed


def clear_tabs(ctx):
    ctx.S["tabs"].clear()
    ctx.S["tab_refresh"].clear()
    ctx.S["shell"] = None  # a new session gets a fresh shell (admin state may differ)
    ctx.S.pop("plain_appbar", None)
    ctx.S["active"] = None


def _shell(ctx):
    """The one persistent view that hosts every main tab. It owns the bottom nav bar, so the
    bar is created once and never re-rendered when you switch Home / Playlists / Settings."""
    S = ctx.S
    sh = S.get("shell")
    if sh is None:
        bar = _make_bar(ctx)
        body = ft.Stack(expand=True)  # every tab's content is layered in here; one is shown
        sh = ft.View(route="/", bgcolor=BG, padding=0, **glow(),
                     controls=[with_wave(ctx.page, ft.Column([body, bar.box], expand=True, spacing=0))])
        S["shell"], S["shell_body"], S["shell_bar"] = sh, body, bar
        S["shell_boxes"] = {}  # one container per tab, kept mounted and just shown / hidden
    return sh


def _activate(ctx, key, view):
    """Show a tab's content inside the shell (the nav bar itself is left untouched)."""
    S = ctx.S
    sh = _shell(ctx)
    sh.route = view.route
    # Playlists / Downloads / Stats have identical top bars, so they share ONE app bar object:
    # switching between them no longer throws the bar away and rebuilds it (logo, menu, chip).
    target = view.appbar
    if key in ("lists", "downloads", "stats"):
        target = S.setdefault("plain_appbar", view.appbar)
    if sh.appbar is not target:
        sh.appbar = target
    # Every tab keeps its own layer inside the shell and stays built. Switching only changes
    # which layer is opaque / touchable. (visible=False would make Flutter throw the tab's
    # widgets away and rebuild every card on return, and re-attaching the controls re-sends them.)
    boxes = S.setdefault("shell_boxes", {})
    box = boxes.get(key)
    if box is None:
        box = ft.Container(content=ft.Column(list(view.controls), expand=True, spacing=0),
                           left=0, top=0, right=0, bottom=0, opacity=0, ignore_interactions=True)
        box.data = view
        boxes[key] = box
        S["shell_body"].controls.append(box)
    elif box.data is not view:  # the tab was rebuilt: swap in its new content
        box.content = ft.Column(list(view.controls), expand=True, spacing=0)
        box.data = view
    for k, b in boxes.items():
        on = (k == key)
        b.opacity = 1 if on else 0
        b.ignore_interactions = not on
    S["active"] = key
    bar = S.get("shell_bar")
    keys = S.get("nav_keys") or []
    if key == "home" and "home" not in keys:
        key = "lists"  # Home is off: a playlist opened from Playlists keeps that tab lit
    if bar is not None:
        # no separate update: every caller sends page.update() right after this
        bar.select(keys.index(key) if key in keys else None, update=False)  # e.g. Settings: no tab lit
    return sh


def show_tab(ctx, key, factory, rebuild=False):
    """Switch to a main tab (Home / Playlists / Settings). Tab content is built once and
    re-used; only the shell's content changes, the bottom bar stays."""
    page, S = ctx.page, ctx.S

    def go():
        m = S["mini"]
        view = None if rebuild else S["tabs"].get(key)
        fresh = view is None
        if fresh:
            view = factory(ctx)
            S["tabs"][key] = view
        sh = _shell(ctx)
        top = page.views[-1] if page.views else None
        if top is sh and S.get("active") == key and not fresh:
            return
        if S.get("active") not in (None, "settings") and key == "settings":
            S["prev_tab"] = S["active"]
        S["playing"] = bool(m)
        _activate(ctx, key, view)
        for x in list(page.views):
            if x is not sh and not (m and x is m["view"]):
                page.views.remove(x)
        if sh not in page.views:
            page.views.append(sh)
        page.update()
        if fresh:
            fn = S["mount"].pop(id(view), None)
            if fn:
                fn()
        else:
            S["refresh"] = S["tab_refresh"].get(key)
    run_ui(go)


def minimize(ctx):
    """Back from the player: show the list, keep the video playing underneath."""
    from .views.browse import browse_view
    S = ctx.S
    w = S["watch"]
    S["mini"] = w
    back = S.get("back")  # where in the list the video was opened from
    S["dir"] = back["dir"] if back else w["dir"]
    ctx.mini_guess["p"] = True
    # Normal video: the picture floats over the list. Audio-only: the text bar is enough.
    use_float = bool(w.get("move")) and not w["audio"]["on"]
    S["float_on"] = use_float  # set first: the list screens built below hide their text bar
    mini_set_icon(ctx, ft.Icons.PAUSE)
    if S["home"] or S["dir"]:
        reset_to(ctx, browse_view(ctx, back), "home")  # new screen's mini_widget() reads S["mini"]
    else:
        view, key = _landing(ctx)
        reset_to(ctx, view, key)
    if use_float:
        run_ui(lambda: float_show(ctx, w))  # queued after reset_to, so the list is already up
    ctx.page.run_task(sync_mini_icon, ctx)


def _loading_view(ctx, title):
    """What the player screen shows while the real one is being built."""
    return ft.View(
        route="/watch", bgcolor=BG, padding=0,
        appbar=ft.AppBar(
            bgcolor=ft.Colors.TRANSPARENT, elevation=0,
            leading=ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back", on_click=lambda _: pop(ctx)),
            title=ft.Text(title, size=16, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)),
        controls=[ft.Container(
            aspect_ratio=16 / 9, margin=16, bgcolor="#000000", alignment=ft.Alignment(0, 0),
            content=ft.ProgressRing(width=36, height=36, color=TEAL2))])


def open_watch(ctx, playlist, idx, d):
    """Open the player. Ignores repeat taps: building the player takes a moment, and every
    extra tap used to push another player on the stack (each one playing in the background)."""
    from .views.watch import watch_view
    page, S = ctx.page, ctx.S
    top = page.views[-1] if page.views else None
    if top is not None and getattr(top, "route", None) == "/watch":
        return  # a player is already on screen
    now = time.monotonic()
    if now - S.get("opening", 0) < 1.0:
        return  # a player is already being opened
    S["opening"] = now
    close_mini(ctx)  # opening another video replaces the one in the mini player
    loading = _loading_view(ctx, vid_name(playlist[idx]))
    push(ctx, loading)  # go to the player screen at once, fill it in afterwards

    async def load():
        await asyncio.sleep(0.15)  # give the loading screen time to be drawn
        if not page.views or page.views[-1] is not loading:
            return  # the person already went back
        try:
            view = watch_view(ctx, playlist, idx, d)
        except Exception as ex:
            ctx.snack(friendly(ex))
            pop(ctx)
            return
        page.views[-1] = view
        page.update()
        S["opening"] = time.monotonic()

    page.run_task(load)


def pop(ctx, _=None):
    page, S = ctx.page, ctx.S

    def go():
        w = S.get("watch")
        top = page.views[-1] if page.views else None
        m = S["mini"]
        if top is S.get("shell") and S.get("active") == "settings":
            prev = S.get("prev_tab") or ("home" if S["home"] else ("stats" if S["admin"] else "lists"))
            pv = S["tabs"].get(prev)
            if pv is not None:
                _activate(ctx, prev, pv)
                S["refresh"] = S["tab_refresh"].get(prev)
                page.update()
                return
        if w and not m and top is not None and w["view"] is top:
            minimize(ctx)  # back on the player -> mini player over the list
            return
        if m and top is not m["view"] and len(page.views) >= 2 \
                and page.views[-2] is m["view"]:
            expand_mini(ctx)  # back on the list while minimised -> return to the player
            return
        if len(page.views) > 1:
            page.views.pop()
        nt = page.views[-1] if page.views else None
        # keep the progress-saver / sleep timer alive if the player is still on screen
        S["playing"] = bool(S["mini"]) or bool(w and nt is w["view"])
        page.update()
    run_ui(go)


def reset_to(ctx, view, key=None):
    """Replace the whole view stack (login, logout, returning from the player).
    key = register the view as a cached tab ("home" / "lists")."""
    page, S = ctx.page, ctx.S

    def go():
        m = S["mini"]
        S["playing"] = bool(m)
        S["tok"] += 1
        clear_tabs(ctx)  # old views are discarded, so their cache goes too
        target = view
        if key:
            S["tabs"][key] = view
            target = _activate(ctx, key, view)  # tabs live inside the shared shell
        keep = m["lazy"] if m else None
        for z in list(S["lazies"]):
            if z is not keep:
                z.alive = False
        S["lazies"][:] = [keep] if keep else []
        for x in list(page.views):
            if not (m and x is m["view"]):
                page.views.remove(x)
        page.views.append(target)
        page.update()
        fn = S["mount"].pop(id(view), None)
        if fn:
            fn()
    run_ui(go)


def _landing(ctx):
    """(view, tab key) shown when there is no homepage: Stats for the admin, else Playlists."""
    if ctx.S["admin"]:
        from .views.stats import stats_view
        return stats_view(ctx), "stats"
    from .views.playlists import playlists_view
    return playlists_view(ctx), "lists"


def reset_home(ctx):
    """The first screen after signing in: Home, or Stats / Playlists when the homepage is off."""
    from .views.browse import browse_view
    ctx.S["dir"] = ""
    if ctx.S["home"]:
        reset_to(ctx, browse_view(ctx), "home")
    else:
        view, key = _landing(ctx)
        reset_to(ctx, view, key)


def go_stats(ctx, _=None):
    from .views.stats import stats_view
    show_tab(ctx, "stats", stats_view)


def go_videos(ctx, _=None):
    from .views.browse import browse_view
    if not ctx.S["home"] and not ctx.S["dir"]:
        go_stats(ctx) if ctx.S["admin"] else go_playlists(ctx)  # no homepage for this user
        return
    if ctx.S["dir"]:
        # Home was left inside a playlist: Home means "all videos", so build it fresh
        ctx.S["dir"] = ""
        show_tab(ctx, "home", browse_view, rebuild=True)
    else:
        show_tab(ctx, "home", browse_view)


def go_playlists(ctx, _=None):
    from .views.playlists import playlists_view
    show_tab(ctx, "lists", playlists_view)


def go_downloads(ctx, _=None):
    from .views.downloads_view import downloads_view
    show_tab(ctx, "downloads", downloads_view)


def go_folder(ctx, p):
    from .views.browse import browse_view
    ctx.S["dir"] = p
    show_tab(ctx, "home", browse_view, rebuild=True)


def nav_bar(ctx, leading=None, extra_actions=None, active="home", theme_button=True):
    """Top bar: logo + app name (navigation between tabs is the bottom bar)."""
    def go_home(_):
        top = ctx.page.views[-1] if ctx.page.views else None
        if top is not None and getattr(top, "route", None) == "/watch":
            minimize(ctx)  # on the player: back to the list, video keeps playing in the mini player
        else:
            go_videos(ctx)

    logo = ft.Container(
        ft.Row(
            [logo_mark(28),
             ft.Row([ft.Text("My", size=18, weight=ft.FontWeight.W_600, color=TEXT, style=ft.TextStyle(letter_spacing=-0.4)),
                     ft.Text("Tube", size=18, weight=ft.FontWeight.W_600, color=TEAL2, style=ft.TextStyle(letter_spacing=-0.4))],
                    spacing=0, tight=True)],
            spacing=10, tight=True,
        ),
        on_click=go_home, ink=True, border_radius=8, tooltip="Home",
        padding=ft.Padding(left=4, right=8, top=4, bottom=4),
    )
    # The back/up arrow lives inside the title row instead of AppBar.leading: the leading slot
    # is a fixed 56px wide (even while the arrow is hidden), which left a big gap before the logo.
    if leading is not None:
        if hasattr(leading, "width"):
            leading.width = 40
        title = ft.Row([leading, logo], spacing=0, tight=True,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER)
    else:
        title = logo
    # automatically_imply_leading=False: while a video is minimised the player view stays
    # underneath the list, and the app bar would otherwise add its own back arrow on Home.
    # (The folder "up" arrow is passed in as `leading` and still shows when it is needed.)
    return ft.AppBar(bgcolor=ft.Colors.TRANSPARENT, elevation=0, automatically_imply_leading=False,
                     title_spacing=4, title=title,
                     actions=[*(extra_actions or []), *user_chip(ctx, theme_button)])


def theme_button_for(ctx, before=None):
    """Sun / moon in the top bar: one tap switches between light and dark.
    `before` runs first, for a screen that has something to keep."""
    from .theme import switch_theme  # imported here: theme imports this module
    light = C.IS_LIGHT

    def toggle(_):
        if before:
            before()
        switch_theme(ctx, "dark" if light else "light")

    return ft.IconButton(
        ft.Icons.DARK_MODE_OUTLINED if light else ft.Icons.LIGHT_MODE_OUTLINED,
        tooltip="Dark theme" if light else "Light theme",
        on_click=toggle)


def user_chip(ctx, theme_button=True):
    """Top-right badge with the logged-in username ([] when nobody is logged in).
    Tapping it opens a small menu with Settings and Log out."""
    user = (ctx.cfg.get("user") or "").strip()
    if not user:
        return []

    def logout():
        from .views.login import login_view  # imported here: login/settings import this module
        ctx.forget_login()  # an explicit log out always asks for login next time
        ctx.end_session()
        reset_to(ctx, login_view(ctx))

    chip = ft.Row([ft.Text(user, size=14, weight=ft.FontWeight.W_500, max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS),
                   ft.Container(
                       width=30, height=30, border_radius=8, alignment=ft.Alignment(0, 0),
                       gradient=ft.LinearGradient(begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
                                                  colors=["#5eead4", "#14b8a6"]),
                       content=ft.Text(user[:1].upper(), size=14, weight=ft.FontWeight.W_700, color=ACCENT_INK))],
                  spacing=8, tight=True)
    theme = [theme_button_for(ctx)] if theme_button else []
    return [*theme, ft.Container(
        ft.PopupMenuButton(
            content=chip, tooltip=f"Logged in as {user}",
            menu_position=ft.PopupMenuPosition.UNDER,
            items=[ft.PopupMenuItem(content=ft.Text("Settings"), icon=ft.Icons.SETTINGS,
                                    on_click=lambda _: open_settings(ctx)),
                   ft.PopupMenuItem(content=ft.Text("Log out"), icon=ft.Icons.LOGOUT,
                                    on_click=lambda _: logout())]),
        padding=ft.Padding(left=4, right=12, top=0, bottom=0))]


def bottom_nav(ctx, active=None):
    """Kept for compatibility: views no longer own a bar, the shell does (see _make_bar)."""
    return None


def _nav_spec(ctx):
    """The bottom-bar destinations: (key, label, icon, selected icon)."""
    spec = [("home", "Home", ft.Icons.HOME_OUTLINED, ft.Icons.HOME),
            ("lists", "Playlists", ft.Icons.VIDEO_LIBRARY_OUTLINED, ft.Icons.VIDEO_LIBRARY),
            ("downloads", "Downloads", ft.Icons.DOWNLOAD_OUTLINED, ft.Icons.DOWNLOAD)]
    if not ctx.S["home"]:
        spec = spec[1:]  # homepage turned off for this user (the default for admins)
        if ctx.S["admin"]:
            spec.insert(0, ("stats", "Stats", ft.Icons.BAR_CHART_OUTLINED, ft.Icons.BAR_CHART))
    # Settings is no longer a tab: it opens from the username menu in the top bar.
    return spec


def player_bar(ctx):
    """Bottom bar for the player screen. Same tabs as the main bar (none highlighted).
    Tapping one sends the video to the mini player, so it keeps playing, and opens that tab."""
    S, page = ctx.S, ctx.page
    spec = _nav_spec(ctx)

    def pick(k):
        minimize(ctx)
        if k == "stats":
            go_stats(ctx)
        elif k == "lists":
            go_playlists(ctx)
        elif k == "downloads":
            go_downloads(ctx)
        # "home": minimize() already shows the list the video was opened from

    return _TabBar(ctx, spec, pick, selected=None).box


def _make_bar(ctx):
    """YouTube-style bottom navigation, created once per session. Returns a _TabBar."""
    S, page = ctx.S, ctx.page
    spec = _nav_spec(ctx)
    S["nav_keys"] = [x[0] for x in spec]

    def pick(k):
        active = S.get("active") or ("home" if S["home"] else ("stats" if S["admin"] else "lists"))
        if k == "stats":
            if active != "stats":
                go_stats(ctx)
        elif k == "home":
            if active != "home" or S["dir"]:
                go_videos(ctx)
        elif k == "lists":
            if active != "lists":
                go_playlists(ctx)
        elif k == "downloads":
            if active != "downloads":
                go_downloads(ctx)

    return _TabBar(ctx, spec, pick, selected=0)
