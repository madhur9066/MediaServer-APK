"""App bootstrap: theme, preferences, lifecycle hooks and the first screen."""
import asyncio

import flet as ft

from . import listcache
from . import navigation as nav
from .constants import POOL
from .context import Ctx
from .theme import style_page
from .thumbs import trim_disk_cache
from .utils import friendly, set_loop
from .views.browse import browse_view
from .views.login import login_view


async def main(page: ft.Page):
    set_loop(asyncio.get_running_loop())

    page.title = "MyTube"
    page.padding = 0
    style_page(page)

    ctx = Ctx(page, ft.SharedPreferences())
    saved_user, saved_pw = await ctx.load_prefs()

    page.on_view_pop = lambda e: nav.pop(ctx)

    # ---------- logout on close (skipped when "Save login" is on) ----------
    def close_session():
        if ctx.cfg["remember"] != "1":
            ctx.end_session()

    def on_lifecycle(e):
        # Thumbnail fetching pauses while the app is hidden and resumes when it is shown again.
        # (Playback, the sleep timer and progress saving keep running: they are what make
        # background play work.) INACTIVE is ignored: it also happens for the notification shade.
        st = e.state
        if st in (ft.AppLifecycleState.HIDE, ft.AppLifecycleState.PAUSE):
            ctx.set_hidden(True)
        elif st in (ft.AppLifecycleState.RESUME, ft.AppLifecycleState.SHOW):
            ctx.set_hidden(False)
        # DETACH = app is closing. Minimising is ignored, so background play still works.
        if e.state == ft.AppLifecycleState.DETACH and ctx.cfg["remember"] != "1":
            ctx.end_session()
            nav.reset_to(ctx, login_view(ctx))

    page.on_app_lifecycle_state_change = on_lifecycle

    if page.web:
        page.on_disconnect = lambda _: close_session()  # tab closed or refreshed
    elif page.platform.is_desktop():
        async def on_window(e):
            if e.type == ft.WindowEventType.CLOSE:
                close_session()
                await page.window.destroy()

        page.window.prevent_close = True
        page.window.on_event = on_window

    POOL.submit(trim_disk_cache)  # keep the thumbnail files on disk under their size limit

    # ---------- startup: saved login if there is one, else the login screen ----------
    cached = listcache.load(ctx, saved_user) if saved_user and saved_pw else None
    if cached and not cached.get("admin"):  # admins skip this: their homepage may be off
        # Show Home from the saved list right away and sign in behind it.
        ctx.cfg["user"], ctx.S["pw"] = saved_user, saved_pw
        ctx.S["admin"] = bool(cached.get("admin"))
        ctx.login_ready.clear()
        nav.reset_to(ctx, browse_view(ctx), "home")

        async def background_login():
            was_admin = ctx.S["admin"]
            try:
                await asyncio.to_thread(ctx.do_login, saved_user, saved_pw)
            except Exception as ex:
                ctx.login_ready.set()
                nav.reset_to(ctx, login_view(ctx, friendly(ex, login=True)))
                return
            ctx.cfg["user"], ctx.S["pw"] = saved_user, saved_pw
            ctx.login_ready.set()
            if ctx.S["admin"] != was_admin or not ctx.S["home"]:  # rebuild: admin buttons / no homepage
                nav.reset_home(ctx)

        page.run_task(background_login)
    elif saved_user and saved_pw:
        try:
            await asyncio.to_thread(ctx.do_login, saved_user, saved_pw)
            ctx.cfg["user"], ctx.S["pw"] = saved_user, saved_pw
            nav.reset_home(ctx)
        except Exception as ex:
            nav.reset_to(ctx, login_view(ctx, friendly(ex, login=True)))
    else:
        nav.reset_to(ctx, login_view(ctx))
