"""Home tab: YouTube-style feed with search, sort, paging, folders and multi-select."""
import asyncio
import inspect
import threading

import flet as ft
import requests

from .. import navigation as nav
from .. import listcache
from ..constants import AVATAR_BG, BG, EDGE, FAV_DIR, MUTED, PAGE, SORTS, SURFACE, TEAL
from ..dialogs import (choose_folder, confirm_delete, delete_folder, delete_video,
                       move_folder, move_video, move_videos, new_folder)
from ..mini_player import mini_widget
from ..models import (avatar_letter, folder_name, folder_path, folders_of, sort_videos,
                      vid_dur, vid_folder, vid_fraction, vid_id, vid_name, vid_size)
from ..thumbs import Lazy, thumb_box
from ..uploads import pick_and_queue, show_queue
from ..utils import fmt_size, fmt_time, friendly, run_ui, safe_update
from ..widgets import field_border, glow, pill, pull_to_refresh
from .login import login_view


def browse_view(ctx, restore=None):
    page, cfg, S = ctx.page, ctx.cfg, ctx.S
    api, snack, put = ctx.api, ctx.snack, ctx.put
    UQ = ctx.UQ

    # popup buttons default to a 48 px touch target, which leaves a wide gap between the icons
    COMPACT = ft.BoxConstraints(min_width=36, min_height=36)

    title = ft.Text("All videos", size=20, weight=ft.FontWeight.W_600, style=ft.TextStyle(letter_spacing=-0.4))
    # search starts collapsed: only the search icon is shown; the field appears on tap
    search = ft.TextField(hint_text="Search", prefix_icon=ft.Icons.SEARCH, dense=True,
                          border=field_border(8, EDGE), expand=True,
                          cursor_color=TEAL,
                          visible=False)
    search_btn = ft.IconButton(ft.Icons.SEARCH, tooltip="Search")
    search_close = ft.IconButton(ft.Icons.CLOSE, tooltip="Close search", visible=False)
    search_spacer = ft.Container(expand=True)  # pushes the icons right while collapsed
    # clear (X) button next to the field, outside it: only shown while there is text
    search_clear = ft.IconButton(ft.Icons.CLOSE, tooltip="Clear search", icon_size=20,
                                 width=28, height=28, padding=0, visible=False)
    folders_row = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=8, visible=False)
    grid = ft.ResponsiveRow(spacing=16, run_spacing=20)
    empty = ft.Text("", italic=True, color=MUTED)
    up_btn = ft.IconButton(ft.Icons.ARROW_BACK, visible=False)
    lock = threading.Lock()
    lz = {"cur": None}
    listed = {"videos": []}
    cards = {}
    hearts = {}  # video id -> its heart button
    paging = {"videos": [], "page": 0, "key": None}  # page = index of the page being shown (0-based)
    scroll = {"y": 0, "to": 0}  # current position / position still to be restored
    if restore:  # coming back from the player: same search, page and scroll position
        search.value = restore["q"]
        paging.update(page=restore.get("page", 0), key=(restore["dir"], restore["q"].strip()))
        scroll["to"] = restore["y"]

    def set_search_open(on):
        search.visible = on
        search_close.visible = on
        search_btn.visible = not on
        search_spacer.visible = not on
        search_clear.visible = on and bool((search.value or "").strip())

    async def focus_search():
        try:
            r = search.focus()
            if inspect.isawaitable(r):
                await r
        except Exception:
            pass

    def open_search(_=None):
        set_search_open(True)
        page.update()
        page.run_task(focus_search)

    def close_search(_=None):
        had = bool((search.value or "").strip())
        search.value = ""
        set_search_open(False)
        page.update()
        if had:
            refresh()  # clear the old search results

    def clear_search(_=None):
        had = bool((search.value or "").strip())
        search.value = ""
        search_clear.visible = False
        page.update()
        if had:
            refresh()  # back to the full list
        page.run_task(focus_search)  # keep the keyboard ready for a new search

    search_clear.on_click = clear_search
    search_btn.on_click = open_search
    search_close.on_click = close_search
    set_search_open(True)  # the search field is expanded by default (X collapses it)

    sel = set()
    mode = {"on": False}
    deb = {"n": 0}
    gen = {"want": 0}
    tok0 = {"v": S["tok"]}

    # ---- sorting ----
    def sort_items():
        current = cfg.get("sort") or "default"
        return [
            ft.PopupMenuItem(
                content=ft.Text(("\u2713  " if key == current else "      ") + label),
                on_click=lambda _, key=key: set_sort(key),
            )
            for key, label in SORTS
        ]

    sort_btn = ft.PopupMenuButton(icon=ft.Icons.SWAP_VERT, tooltip="Sort", items=sort_items(),
                                  padding=0, width=28, height=28, size_constraints=COMPACT,
                                  menu_position=ft.PopupMenuPosition.UNDER)  # open below, not over the row

    def set_sort(key):
        put("sort", key)
        sort_btn.items = sort_items()
        safe_update(sort_btn)
        refresh()

    # ---- multi-select ----
    sel_count = ft.Text("0 selected", expand=True, weight=ft.FontWeight.W_600)
    sel_bar = ft.Container(
        visible=False, bgcolor=SURFACE, border_radius=12,
        padding=ft.Padding(left=12, right=4, top=2, bottom=2),
        margin=ft.Margin(left=16, right=16, top=4, bottom=0),
        content=ft.Row(
            [
                sel_count,
                ft.TextButton("All", on_click=lambda _: select_all()),
                ft.IconButton(ft.Icons.DRIVE_FILE_MOVE_OUTLINE, tooltip="Move selected",
                              on_click=lambda _: move_selected()),
                ft.IconButton(ft.Icons.DELETE_FOREVER, icon_color=ft.Colors.RED_300,
                              tooltip="Delete selected", on_click=lambda _: delete_selected()),
                ft.IconButton(ft.Icons.CLOSE, tooltip="Cancel selection",
                              on_click=lambda _: exit_select()),
            ],
            spacing=0,
        ),
    )

    def style_card(vid):
        def go():
            c = cards.get(vid)
            if c is None:
                return
            on = vid in sel
            c.border = ft.Border.all(2, TEAL) if on else None
            c.bgcolor = SURFACE if on else None
            try:
                c.update()
            except Exception:
                pass

        run_ui(go)

    def update_bar():
        def go():
            sel_bar.visible = mode["on"]
            sel_count.value = f"{len(sel)} selected"
            try:
                sel_bar.update()
            except Exception:
                pass

        run_ui(go)

    def toggle(vid):
        if vid in sel:
            sel.discard(vid)
        else:
            sel.add(vid)
        style_card(vid)
        update_bar()

    def enter_select():
        mode["on"] = True
        update_bar()

    def exit_select():
        mode["on"] = False
        ids = list(sel)
        sel.clear()
        for vid in ids:
            style_card(vid)
        update_bar()

    def select_all():
        for v in list(listed["videos"]):
            sel.add(vid_id(v))
            style_card(vid_id(v))
        update_bar()

    def run_multi_delete(ids):
        ok, bad = 0, []
        for i, vid in enumerate(ids, 1):
            def show(i=i):
                sel_count.value = f"Deleting {i}/{len(ids)}..."
                try:
                    sel_count.update()
                except Exception:
                    pass

            run_ui(show)
            try:
                api("DELETE", f"/api/videos/{vid}")
                ok += 1
            except Exception as ex:
                bad.append(friendly(ex))
        exit_select()
        snack(f"Deleted {ok} video(s)" + (f", {len(bad)} failed: {bad[0]}" if bad else ""))
        refresh()

    def delete_selected():
        ids = list(sel)
        if not ids:
            return
        confirm_delete(
            ctx,
            f"Delete {len(ids)} video(s) from the server? This cannot be undone.",
            lambda: page.run_thread(lambda: run_multi_delete(ids)),
        )

    def move_selected():
        ids = list(sel)
        if not ids:
            return

        def done():
            exit_select()
            refresh()

        move_videos(ctx, ids, S["dir"], done)

    # ---- admin menu (upload, queue, new folder, select, move / delete folder) ----
    queue_item = ft.PopupMenuItem(content=ft.Text("Upload queue"), icon=ft.Icons.UPLOAD,
                                  visible=bool(UQ["jobs"]), on_click=lambda _: show_queue(ctx))
    move_folder_item = ft.PopupMenuItem(content=ft.Text("Move this folder"),
                                        icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE, visible=False)
    del_folder_item = ft.PopupMenuItem(content=ft.Text("Delete this folder"),
                                       icon=ft.Icons.DELETE_FOREVER, visible=False)
    new_folder_item = ft.PopupMenuItem(content=ft.Text("New folder"), icon=ft.Icons.CREATE_NEW_FOLDER,
                                       on_click=lambda _: new_folder(ctx, S["dir"], refresh))
    admin_btns = []
    if S["manage"]:        # admins and operators; the server limits operators to their own folders
        admin_btns = [
            ft.PopupMenuButton(
                icon=ft.Icons.MORE_VERT,
                tooltip="Manage",
                padding=0, width=28, height=28, size_constraints=COMPACT,
                menu_position=ft.PopupMenuPosition.UNDER,  # open below, not over the row
                items=[
                    ft.PopupMenuItem(
                        content=ft.Text("Upload videos"), icon=ft.Icons.UPLOAD_FILE,
                        on_click=lambda _: choose_folder(
                            ctx, S["dir"],
                            lambda t: page.run_task(pick_and_queue, ctx, t, refresh))),
                    queue_item,
                    new_folder_item,
                    ft.PopupMenuItem(content=ft.Text("Select videos"), icon=ft.Icons.CHECKLIST,
                                     on_click=lambda _: enter_select()),
                    move_folder_item,
                    del_folder_item,
                ],
            )
        ]

    # ---- cards ----
    def on_tap(vid, playlist, idx):
        if mode["on"]:
            toggle(vid)
        elif not ctx.login_ready.is_set():
            snack("Signing in, one moment...")
        else:
            S["back"] = {"dir": S["dir"], "q": search.value or "",
                         "page": paging["page"], "y": scroll["y"]}
            nav.open_watch(ctx, playlist, idx, S["dir"])

    def long_press(vid):
        if not S["manage"]:
            return
        if not mode["on"]:
            enter_select()
        toggle(vid)

    def on_heart(vid):
        ctx.toggle_fav(vid)
        if S["dir"] == FAV_DIR:
            refresh()  # removed from Favorites: drop it from this list
            return
        ctl = hearts.get(vid)
        if ctl is not None:  # re-render just this card's heart
            on = ctx.is_fav(vid)
            ctl.icon = ft.Icons.FAVORITE if on else ft.Icons.FAVORITE_BORDER
            ctl.icon_color = TEAL if on else MUTED
            safe_update(ctl)

    def card(v, playlist, idx):
        """YouTube-style card: big thumbnail, round avatar, title and a small meta line."""
        box, loader = thumb_box(ctx, v)
        vid = vid_id(v)
        frac = vid_fraction(v)
        meta_bits = [fmt_time(vid_dur(v)), fmt_size(vid_size(v))]
        if frac:
            meta_bits.append(f"{int(frac * 100)}% watched")
        meta = " \u00b7 ".join(b for b in meta_bits if b)
        folder = vid_folder(v)

        avatar = ft.Container(
            ft.Text(avatar_letter(v), weight=ft.FontWeight.W_600, color=TEAL),
            width=36, height=36, border_radius=18, bgcolor=AVATAR_BG,
            alignment=ft.Alignment(0, 0),
        )
        def act(icon, tip, color, fn):
            # compact, still finger-sized (36px) buttons
            return ft.IconButton(icon, icon_size=19, icon_color=color, tooltip=tip, width=36, height=36,
                                 style=ft.ButtonStyle(padding=0), on_click=fn)

        heart = act(ft.Icons.FAVORITE if ctx.is_fav(vid) else ft.Icons.FAVORITE_BORDER, "Favorite",
                    TEAL if ctx.is_fav(vid) else MUTED, lambda _, vid=vid: on_heart(vid))
        hearts[vid] = heart
        actions = [heart]
        if S["manage"]:
            # Move / Delete live in a 3-dot menu so the card stays uncluttered
            actions.append(ft.PopupMenuButton(
                icon=ft.Icons.MORE_VERT, icon_size=19, icon_color=MUTED, tooltip="More",
                menu_position=ft.PopupMenuPosition.UNDER, width=36, height=36,
                style=ft.ButtonStyle(padding=0),
                items=[
                    ft.PopupMenuItem(content=ft.Text("Move video"), icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE,
                                     on_click=lambda _: move_video(ctx, v, refresh)),
                    ft.PopupMenuItem(content=ft.Text("Delete video", color=ft.Colors.RED_300),
                                     icon=ft.Icons.DELETE_OUTLINE,
                                     on_click=lambda _: delete_video(ctx, v, refresh))]))
        # the title spans the full width beside the avatar; the buttons share the line below it
        # with the size / folder text instead of eating into the title's width
        details = ft.Column(
            [ft.Text(meta, size=12, color=MUTED),
             # where it lives; left out when you are already looking inside that folder
             *([ft.Text(folder, size=12, color=MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=folder)] if folder and folder != S["dir"] else [])],
            spacing=2, tight=True, expand=True)
        info = ft.Column(
            [ft.Text(vid_name(v), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                     weight=ft.FontWeight.W_600, size=15),
             ft.Row([details, *actions], spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER)],
            spacing=2, tight=True, expand=True)
        col = ft.Column(
            [box,
             ft.Container(
                 ft.Row([avatar, info], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START),
                 padding=ft.Padding(left=4, right=0, top=0, bottom=8))],
            spacing=8,
            tight=True,
        )
        on = vid in sel
        c = ft.Container(col, ink=True, border_radius=12,
                         border=ft.Border.all(2, TEAL) if on else None,
                         bgcolor=SURFACE if on else None,
                         col=ctx.card_cols(),
                         on_click=lambda _, vid=vid: on_tap(vid, playlist, idx),
                         on_long_press=lambda _, vid=vid: long_press(vid))
        cards[vid] = c
        return c, loader

    # ---- paging: ctx.psize() videos per page, with Previous / Next below the list ----
    page_text = ft.Text("", size=13)

    def pager_btn(icon, tip, step):
        return ft.IconButton(
            icon, icon_size=20, tooltip=tip, width=40, height=36,
            style=ft.ButtonStyle(bgcolor=SURFACE, padding=0, shape=ft.RoundedRectangleBorder(radius=8)),
            on_click=lambda _: go_page(paging["page"] + step))

    prev_btn = pager_btn(ft.Icons.SKIP_PREVIOUS, "Previous page", -1)
    next_btn = pager_btn(ft.Icons.SKIP_NEXT, "Next page", 1)
    # The page-size menu must open ABOVE its icon: a popup opened at the bottom of the screen
    # covers the Previous / Next buttons beside it. Flutter places an "over" menu with its top
    # at the top of the button, so the button box is made tall (the icon sits at its bottom
    # and the box reaches up by the menu's height); the menu then fills the space above the icon.
    ITEM_H, ICON_H = 44, 36
    sizes = sorted({10, 20, 30, 50, 100, ctx.psize()})
    size_items = [ft.PopupMenuItem(content=f"{n} per page", checked=n == ctx.psize(), data=n,
                                   height=ITEM_H, on_click=lambda _, n=n: set_page_size(str(n)))
                  for n in sizes]
    menu_h = ITEM_H * len(sizes) + 16 + 8   # items + menu padding + small gap above the icon
    tall = menu_h + ICON_H
    size_btn = ft.Stack(
        [ft.PopupMenuButton(
            content=ft.Container(
                ft.Container(ft.Icon(ft.Icons.TUNE, size=20), width=40, height=ICON_H,
                             alignment=ft.Alignment.CENTER,
                             border=ft.Border.all(1, MUTED), border_radius=8),
                width=40, height=tall, alignment=ft.Alignment.BOTTOM_CENTER),
            menu_position=ft.PopupMenuPosition.OVER, tooltip="Videos per page", items=size_items,
            left=0, top=ICON_H - tall, width=40, height=tall)],
        width=40, height=ICON_H, clip_behavior=ft.ClipBehavior.NONE)
    pager = ft.Row([prev_btn, page_text, next_btn, size_btn], alignment=ft.MainAxisAlignment.END,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER, visible=False)

    def page_len():
        """Videos per page. Up to PAGE (20) videos everything is shown on one page: paging
        (and the pager) only starts once the list has more than 20."""
        n = len(paging["videos"])
        return ctx.psize() if n > PAGE else max(n, 1)

    def total_pages():
        return max(1, -(-len(paging["videos"]) // page_len()))

    def update_pager():
        n = total_pages()
        page_text.value = f"{paging['page'] + 1} / {n}"
        prev_btn.disabled = paging["page"] <= 0
        next_btn.disabled = paging["page"] >= n - 1
        for item in size_items:
            item.checked = item.data == ctx.psize()
        # stays visible on a single page of a long list, so the size can be changed back
        pager.visible = len(paging["videos"]) > PAGE

    def render_cards():
        """Build the cards of the current page only."""
        cards.clear()
        hearts.clear()
        if lz["cur"] is not None:
            lz["cur"].kill()
        z = Lazy(ctx, [])
        lz["cur"] = z
        grid.controls = []
        vs, n = paging["videos"], page_len()
        paging["page"] = min(max(paging["page"], 0), total_pages() - 1)
        start = paging["page"] * n
        for i in range(start, min(start + n, len(vs))):
            c, loader = card(vs[i], vs, i)  # i is the index in the whole list (the player queue)
            grid.controls.append(c)
            z.loaders.append(loader)
        update_pager()
        return z

    async def to_top():
        try:
            r = body.scroll_to(offset=0)
            if inspect.isawaitable(r):
                await r
        except Exception:
            pass

    def on_scroll(e):
        scroll["y"] = e.pixels or 0

    def go_page(n):
        if n < 0 or n >= total_pages() or n == paging["page"]:
            return
        show_page(n)

    def set_page_size(value):
        if not value or value == str(ctx.psize()):
            return
        first = paging["page"] * page_len()  # keep the first video on screen in view
        ctx.put("pagesize", value)
        show_page(first // page_len())

    def show_page(n):
        paging["page"] = n
        z = render_cards()
        scroll["y"] = 0
        page.update()
        z.show(0, len(z.loaders))  # thumbnails: disk cache first, server only for new ones
        page.run_task(to_top)

    async def restore_scroll(y):
        await asyncio.sleep(0.3)  # let the cards lay out first
        try:
            r = body.scroll_to(offset=y, duration=0)
            if inspect.isawaitable(r):
                await r
        except Exception:
            pass

    # ---- loading: threads fetch, the UI loop applies (never edit controls from a thread) ----
    def apply_listing(mine, cur_dir, q, new_title, videos, folders, cached=False):
        """Show a listing. Must run on the UI loop."""
        if mine != gen["want"] or S["tok"] != tok0["v"]:
            return  # stale result / view is gone
        if cached and paging["videos"]:
            return  # the real list got here first
        title.value = new_title
        cards.clear()
        hearts.clear()
        up_btn.visible = bool(cur_dir) or bool(q)
        # move / delete this folder, and add things to it: only where the server says this user may
        # (an operator can't move or delete the folder they were given, nor add to a folder they only pass through)
        del_folder_item.visible = bool(cur_dir) and cur_dir != FAV_DIR and not q and S.get("can_modify", True)
        move_folder_item.visible = del_folder_item.visible
        new_folder_item.visible = (S["manage_top"] if not cur_dir
                                   else S.get("can_add", True) if cur_dir != FAV_DIR else True)
        queue_item.visible = bool(UQ["jobs"])
        sort_btn.visible = (not cur_dir) or bool(q)  # folders keep natural playlist order

        chips = []
        if not q:
            if cur_dir:
                chips.append(pill("All", "off", lambda _: open_dir("")))
                chips.append(pill("Favorites" if cur_dir == FAV_DIR else folder_name(cur_dir), "sel"))
            else:
                chips.append(pill("All", "sel"))
            for f in folders:
                p = folder_path(f)
                chips.append(pill(folder_name(f), "off",
                                  lambda _, p=p: open_dir(p), ft.Icons.FOLDER_OUTLINED))
        folders_row.controls = chips
        folders_row.visible = bool(chips)

        listed["videos"] = videos
        sel.intersection_update({vid_id(v) for v in videos})
        key = (cur_dir, q)
        if paging["key"] != key:
            paging["page"] = 0  # new folder / search: start from the first page
            if paging["key"] is not None:
                scroll["y"] = 0
                page.run_task(to_top)
        paging["key"] = key
        paging["videos"] = videos
        z = render_cards()  # only the current page
        if videos or folders:
            empty.value = ""
        elif cur_dir == FAV_DIR and not q:
            empty.value = "No favorites yet. Tap the heart on a video to add it."
        else:
            empty.value = ("No videos match your search." if q else "No videos here yet. Ask the admin to add some.")
        sel_bar.visible = mode["on"]
        sel_count.value = f"{len(sel)} selected"
        page.update()
        z.show(0, len(z.loaders))
        if scroll["to"]:
            y, scroll["to"] = scroll["to"], 0
            scroll["y"] = y
            page.run_task(restore_scroll, y)

    def _refresh(mine):
        with lock:
            if mine != gen["want"]:
                return  # superseded by a newer refresh before we even started
            q = (search.value or "").strip()
            cur_dir = S["dir"]
            try:
                if cur_dir == FAV_DIR and not q:
                    # virtual playlist: hearted videos, newest favourite first
                    data = api("GET", "/api/videos", params={"q": ""})
                    allv = data if isinstance(data, list) else (data or {}).get("videos", [])
                    by_id = {vid_id(v): v for v in allv}
                    videos = [by_id[i] for i in ctx.fav_ids() if i in by_id]
                    folders = []
                    new_title = "Favorites"
                elif q or not cur_dir:
                    # home page / search: every video on the server
                    data = api("GET", "/api/videos", params={"q": q})
                    videos = data if isinstance(data, list) else (data or {}).get("videos", [])
                    raw_videos = videos
                    videos = sort_videos(videos, cfg.get("sort"))
                    folders, folders_ok = [], False
                    if not q:  # playlists as filter chips under the search bar
                        try:
                            folders = folders_of(api("GET", "/api/folders", params={"dir": ""}))
                            folders_ok = True
                        except Exception:
                            folders = []
                    new_title = f"Search: {q}" if q else "All videos"
                    if not q and folders_ok:  # keep a copy so the next launch can show Home at once
                        listcache.save(ctx, cfg.get("user"), raw_videos, folders, S["manage"])
                else:
                    # inside a playlist/folder: that folder's videos (+ any subfolders)
                    data = api("GET", "/api/folders", params={"dir": cur_dir}) or {}
                    S["can_modify"] = data.get("can_modify", True)   # older servers don't send these: assume yes
                    S["can_add"] = data.get("can_add", True)
                    videos = data.get("videos", [])
                    folders = folders_of(data)
                    new_title = folder_name(cur_dir)
            except requests.HTTPError as ex:
                if ex.response is not None and ex.response.status_code in (401, 403):
                    if S["tok"] == tok0["v"]:
                        nav.reset_to(ctx, login_view(ctx, "Session expired, please log in."))
                    return
                snack(friendly(ex))
                return
            except Exception as ex:
                snack(friendly(ex))
                return

        run_ui(lambda: apply_listing(mine, cur_dir, q, new_title, videos, folders))

    def refresh(_=None):
        gen["want"] += 1
        mine = gen["want"]
        page.run_thread(lambda: _refresh(mine))

    # ---- live search (debounced) ----
    async def debounced():
        deb["n"] += 1
        mine = deb["n"]
        await asyncio.sleep(0.4)
        if mine != deb["n"]:
            return
        refresh()

    def open_dir(p):
        S["dir"] = p
        search.value = ""
        set_search_open(True)
        refresh()

    def go_up(_):
        if (search.value or "").strip():
            search.value = ""
            set_search_open(True)
        else:
            S["dir"] = "/".join(S["dir"].rstrip("/").split("/")[:-1])
            if not S["home"] and not S["dir"]:
                (nav.go_stats if S["admin"] else nav.go_playlists)(ctx)
                return
        refresh()

    def after_folder_delete():
        S["dir"] = "/".join(S["dir"].rstrip("/").split("/")[:-1])
        if not S["home"] and not S["dir"]:
            (nav.go_stats if S["admin"] else nav.go_playlists)(ctx)
            return
        refresh()

    up_btn.on_click = go_up
    del_folder_item.on_click = lambda _: delete_folder(ctx, S["dir"], after_folder_delete)

    def after_folder_move(new_path):
        S["dir"] = new_path  # stay inside the folder, at its new address
        refresh()

    move_folder_item.on_click = lambda _: move_folder(ctx, S["dir"], after_folder_move)
    search.on_submit = refresh
    def on_search_change(_):
        has = bool((search.value or "").strip())
        if search_clear.visible != has:
            search_clear.visible = has
            safe_update(search_clear)
        page.run_task(debounced)

    search.on_change = on_search_change

    body = ft.Column(
        [
            ft.Container(
                ft.Row([search, search_clear, sort_btn, *admin_btns], spacing=0),
                padding=ft.Padding(left=16, right=16, top=8, bottom=0)),
            ft.Container(folders_row, padding=ft.Padding(left=16, right=16, top=4, bottom=0)),
            sel_bar,
            ft.Container(title, padding=ft.Padding(left=16, right=16, top=4, bottom=0)),
            ft.Container(grid, padding=ft.Padding(left=16, right=16, top=4, bottom=0)),
            ft.Container(pager, padding=ft.Padding(left=16, right=16, top=0, bottom=0)),
            ft.Container(height=8),
            empty,
        ],
        scroll=ft.ScrollMode.AUTO,
        on_scroll=on_scroll,
        scroll_interval=100,
        expand=True,
        spacing=8,
    )

    view = ft.View(
        **glow(),
        route="/",
        bgcolor=BG,
        padding=0,
        appbar=nav.nav_bar(ctx, leading=up_btn, active="home"),
        navigation_bar=nav.bottom_nav(ctx, "home"),
        controls=[ft.Column(
            [ft.SafeArea(content=pull_to_refresh(body, lambda: refresh()), expand=True, avoid_intrusions_top=False,
                         avoid_intrusions_bottom=False),
             mini_widget(ctx)],
            expand=True, spacing=0)],
    )

    def mount():
        tok0["v"] = S["tok"]  # start counting once the view is actually on screen
        S["refresh"] = refresh
        S["tab_refresh"]["home"] = refresh
        if not restore and not S["dir"] and not (search.value or "").strip():
            c = listcache.load(ctx, cfg.get("user"))  # last Home listing: show it while the server answers
            if c:
                apply_listing(gen["want"], "", "", "All videos",
                              sort_videos(c["videos"], cfg.get("sort")),
                              c.get("folders") or [], cached=True)
        refresh()

    S["mount"][id(view)] = mount  # reset_to/push/show_tab call this after the view is shown
    return view
