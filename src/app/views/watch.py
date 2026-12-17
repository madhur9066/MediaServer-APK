"""Watch page: video player with custom controls, options row and "Up next" sidebar."""
import asyncio
import inspect
import random
import time
from types import SimpleNamespace

import flet as ft
import flet_video as fv

from .. import navigation as nav
from ..constants import BG, DANGER, MAX_QUEUE, MUTED, PLAYER_MPV, POOL, RATIO, ROUTE_POLL_SECS, TEAL
from ..dialogs import close_dialog, delete_video, show_once
from ..dialogs import move_video as move_video_dialog  # not move_video: the player has its own function of that name
from ..downloads import download_video
from ..audio_route import headphones_connected
from ..mini_player import mini_set_icon, mini_set_title, sync_mini_icon
from ..models import vid_dur, vid_id, vid_name, vid_prog
from ..thumbs import Lazy, thumb_box
from ..utils import fmt_time, image_size, run_ui, safe_update, to_ms


def watch_view(ctx, playlist, idx, folder_dir, orig=None):
    page, cfg, S = ctx.page, ctx.cfg, ctx.S
    put, snack = ctx.put, ctx.snack

    if orig is None:
        # freshly opened from a list: keep the player queue small
        if len(playlist) > MAX_QUEUE:
            lo = max(0, idx - 10)
            playlist = playlist[lo:lo + MAX_QUEUE]
            idx -= lo
        orig = playlist
        items = playlist
        if cfg.get("shuffle") == "1" and len(playlist) > 1:
            rest = [x for k, x in enumerate(playlist) if k != idx]
            random.shuffle(rest)
            items = [playlist[idx]] + rest
            idx = 0
    else:
        items = playlist  # rebuilt by the shuffle button: keep the order given
    # The player always opens at the first entry, and a jump sent while it is still loading
    # can be lost (wrong video plays). So start the queue at the chosen video instead.
    items = items[idx:] + items[:idx]
    idx = 0
    cur = {"i": idx, "started": False}
    S["playing"] = True
    S["wid"] += 1
    wid = S["wid"]
    hdrs = {"Cookie": ctx.cookie_header()}
    # Ask the server for this video's details (duration, saved position) right away, while the
    # player is still opening, so the resume seek doesn't wait for a round trip after play().
    info_fut = POOL.submit(ctx.api, "GET", f"/api/videos/{vid_id(items[idx])}")

    title = ft.Text(vid_name(items[idx]), size=16, weight=ft.FontWeight.W_600,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    meta = ft.Text("", size=11, color=MUTED)
    title_open = {"v": False}

    def toggle_title(_=None):
        """Tap the title: show the full name, tap again to cut it back to one line."""
        title_open["v"] = not title_open["v"]
        # explicit numbers: setting max_lines back to None is not reliably applied by Flet
        title.max_lines = 30 if title_open["v"] else 1
        title.overflow = ft.TextOverflow.VISIBLE if title_open["v"] else ft.TextOverflow.ELLIPSIS
        safe_update(title)

    status = ft.Text("", size=11, color=DANGER, selectable=True, visible=False)

    def meta_text(v, info=None):
        info = info or {}
        return fmt_time(info.get("duration") or info.get("length") or vid_dur(v))

    meta.value = meta_text(items[idx])

    # ---------- extra buttons that live INSIDE the player's control bar ----------
    speeds = [1.0, 1.25, 1.5, 2.0, 0.5, 0.75]
    spd = {"k": 0}
    speed_labels = []

    async def skip(delta_ms):
        try:
            pos = to_ms(await video.get_current_position())
            await video.seek(ft.Duration(milliseconds=max(0, pos + delta_ms)))
        except Exception:
            pass

    def cycle_speed(_):
        spd["k"] = (spd["k"] + 1) % len(speeds)
        r = speeds[spd["k"]]
        video.playback_rate = r
        video.update()
        for lb in speed_labels:
            lb.value = f"{r:g}x"
            safe_update(lb)
        refresh_menus()

    # repeat modes use the player's own playlist mode
    rep_modes = [
        ("none", "Repeat: off", ft.Icons.REPEAT, fv.PlaylistMode.NONE),
        ("loop", "Repeat: whole playlist", ft.Icons.REPEAT, fv.PlaylistMode.LOOP),
        ("single", "Repeat: this video", ft.Icons.REPEAT_ONE, fv.PlaylistMode.SINGLE),
    ]
    REP_SHORT = ["Repeat off", "Repeat all", "Repeat one"]

    def rep_index():
        return next((i for i, m in enumerate(rep_modes) if m[0] == cfg.get("repeat")), 0)

    # video fit modes: tap the button in the control bar to cycle through them
    fit_modes = [
        ("Fit", ft.BoxFit.CONTAIN, ft.Icons.FIT_SCREEN),
        ("Stretch (fill both ways)", ft.BoxFit.FILL, ft.Icons.OPEN_WITH),
        ("Zoom (crop to fill)", ft.BoxFit.COVER, ft.Icons.ZOOM_IN),
        ("Fit width (horizontal)", ft.BoxFit.FIT_WIDTH, ft.Icons.SWAP_HORIZ),
        ("Fit height (vertical)", ft.BoxFit.FIT_HEIGHT, ft.Icons.HEIGHT),
    ]
    fit_state = {"k": 0}
    fit_btns = []
    manual = {"mode": None}  # manual rotation: None = automatic, "land" / "port" = locked
    rot_btns = []
    ROT_ICON = {None: ft.Icons.SCREEN_ROTATION, "land": ft.Icons.SCREEN_LOCK_LANDSCAPE,
                "port": ft.Icons.SCREEN_LOCK_PORTRAIT}
    ROT_LABEL = {None: "Auto rotate", "land": "Landscape (locked)", "port": "Portrait (locked)"}

    def cycle_fit(_):
        fit_state["k"] = (fit_state["k"] + 1) % len(fit_modes)
        label, fmode, icon = fit_modes[fit_state["k"]]
        video.fit = fmode
        video.update()
        for b in fit_btns:
            b.icon = icon
            b.tooltip = f"Video fit: {label}"
            safe_update(b)
        refresh_menus()
        ctx.snack(f"Video: {label}", duration=1200)

    # subtitles: on by default, the choice is remembered between videos and app launches
    subs = {"on": cfg.get("subs") != "0"}
    sub_btns = []

    def sub_look(b):
        b.icon = ft.Icons.SUBTITLES if subs["on"] else ft.Icons.SUBTITLES_OFF
        b.tooltip = "Subtitles: on" if subs["on"] else "Subtitles: off"

    def sub_track():
        return fv.VideoSubtitleTrack.auto() if subs["on"] else fv.VideoSubtitleTrack.none()

    def toggle_subs(_):
        subs["on"] = not subs["on"]
        put("subs", "1" if subs["on"] else "0")
        video.subtitle_track = sub_track()
        safe_update(video)
        for b in sub_btns:
            sub_look(b)
            safe_update(b)
        refresh_menus()
        ctx.snack("Subtitles on" if subs["on"] else "Subtitles off", duration=1200)

    # ---------- "more" (3-dot) menu: speed, fit, rotation and subtitles live here on phones ----------
    more_btns = []

    def menu_items():
        def row(icon, text, fn):
            return ft.PopupMenuItem(
                content=ft.Row([ft.Icon(icon, size=20, color=ft.Colors.WHITE),
                                ft.Text(text, size=14, color=ft.Colors.WHITE)], spacing=12),
                on_click=lambda _: fn(None),
            )
        return [
            row(ft.Icons.SPEED, f"Playback speed: {speeds[spd['k']]:g}x", cycle_speed),
            row(fit_modes[fit_state["k"]][2], f"Video fit: {fit_modes[fit_state['k']][0]}", cycle_fit),
            row(ROT_ICON[manual["mode"]], f"Rotation: {ROT_LABEL[manual['mode']]}",
                lambda _: cycle_rotation()),
            row(ft.Icons.SUBTITLES if subs["on"] else ft.Icons.SUBTITLES_OFF,
                "Subtitles: on" if subs["on"] else "Subtitles: off", toggle_subs),
        ]

    def refresh_menus():
        for m in more_btns:
            m.items = menu_items()
            safe_update(m)

    def make_more():
        more = ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, icon_color=ft.Colors.WHITE,
                                  icon_size=22, tooltip="More", items=menu_items(),
                                  menu_position=ft.PopupMenuPosition.UNDER,
                                  padding=0, width=36, height=36)
        more_btns.append(more)
        return more

    def extras(compact=False):
        skip_btns = [
            ft.IconButton(ft.Icons.REPLAY_10, icon_color=ft.Colors.WHITE, icon_size=22,
                          width=36, height=36, padding=0,
                          tooltip="Back 10s", on_click=lambda _: page.run_task(skip, -10_000)),
            ft.IconButton(ft.Icons.FORWARD_10, icon_color=ft.Colors.WHITE, icon_size=22,
                          width=36, height=36, padding=0,
                          tooltip="Forward 10s", on_click=lambda _: page.run_task(skip, 10_000)),
        ]
        if compact:
            return skip_btns

        lb = ft.Text(f"{speeds[spd['k']]:g}x", size=14, weight=ft.FontWeight.W_600,
                     color=ft.Colors.WHITE)
        speed_labels.append(lb)
        fb = ft.IconButton(fit_modes[fit_state["k"]][2], icon_color=ft.Colors.WHITE,
                           icon_size=22, width=36, height=36, padding=0,
                           tooltip="Video fit", on_click=cycle_fit)
        fit_btns.append(fb)
        rb = ft.IconButton(ROT_ICON[manual["mode"]], icon_color=ft.Colors.WHITE,
                           icon_size=22, width=36, height=36, padding=0,
                           tooltip=ROT_LABEL[manual["mode"]],
                           on_click=lambda _: cycle_rotation())
        rot_btns.append(rb)
        sb = ft.IconButton(ft.Icons.SUBTITLES, icon_color=ft.Colors.WHITE, icon_size=22,
                           width=36, height=36, padding=0, on_click=toggle_subs)
        sub_look(sb)
        sub_btns.append(sb)
        return [
            *skip_btns,
            ft.TextButton(content=lb, tooltip="Playback speed", on_click=cycle_speed),
            fb,
            rb,
            sb,
        ]

    def center_bar():
        """Previous / play-pause / next in the middle of the video."""
        # spacer ratio 1 : 2 puts previous / next between the edge and the centre
        return [fv.VideoSpacer(flex=1), fv.VideoSkipPreviousButton(icon_size=36),
                fv.VideoSpacer(flex=2), fv.VideoPlayOrPauseButton(icon_size=56),
                fv.VideoSpacer(flex=2), fv.VideoSkipNextButton(icon_size=36),
                fv.VideoSpacer(flex=1)]

    def bottom_bar(mobile, more=True):
        volume = [] if mobile else [fv.VideoVolumeButton()]
        bar = [*volume, fv.VideoPositionIndicator(), fv.VideoSpacer(), *extras(compact=mobile),
               fv.VideoFullscreenButton()]
        if mobile and more:
            bar.append(make_more())  # right-most; fullscreen has the menu at the top instead
        return bar

    # ---------- top bar inside the player: back arrow + video name (fullscreen only) ----------
    top_titles = []
    top_items = []  # every control in the top bar, so we can show/hide them together
    fs = {"on": False}
    top_boxes = []
    TOP_RIGHT = 28  # right gap of the top bar: raise to move the 3-dot menu further from the edge

    def top_title_width():
        # page width - bar margins (8 + TOP_RIGHT) - back button (36) - menu button (36) - small slack
        return max(60, (page.width or 400) - 8 - TOP_RIGHT - 36 - 36 - 8)

    def fit_top_titles(_=None):
        for b in top_boxes:
            b.width = top_title_width()
            safe_update(b)

    def back_click(_):
        if fs["on"]:
            video.fullscreen = False
            safe_update(video)
        else:
            nav.pop(ctx)

    def top_bar(menu=False):
        t = ft.Text(vid_name(items[cur["i"]]), size=16, weight=ft.FontWeight.W_600,
                    color=ft.Colors.WHITE, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
        top_titles.append(t)
        back = ft.IconButton(ft.Icons.ARROW_BACK, icon_color=ft.Colors.WHITE, icon_size=22,
                             width=36, height=36, padding=0, tooltip="Back",
                             on_click=back_click)

        def toggle_top(_, t=t):
            """Tap the name in fullscreen: show all of it, tap again for one line."""
            more = t.max_lines == 1
            t.max_lines = 4 if more else 1
            t.overflow = ft.TextOverflow.VISIBLE if more else ft.TextOverflow.ELLIPSIS
            safe_update(t)

        # The player's top bar ignores `expand`, so the title box gets an explicit width that
        # fills the space between the back arrow and the menu (keeps the 3-dot menu at the right).
        title_box = ft.Container(t, width=top_title_width(), on_click=toggle_top)
        top_boxes.append(title_box)
        top_items.extend([back, title_box])
        if menu:
            mb = make_more()
            top_items.append(mb)
            return [back, title_box, mb]
        return [back, title_box]

    TOP_MARGIN = ft.Margin(left=8, right=TOP_RIGHT, top=8, bottom=0)

    def top_kwargs(menu=False):
        return dict(top_button_bar=top_bar(menu), top_button_bar_margin=TOP_MARGIN)

    try:  # make sure this flet-video version accepts a top bar before using it
        fv.MaterialVideoControls(**top_kwargs())
        fv.MaterialDesktopVideoControls(**top_kwargs())
        top_ok = True
    except Exception:
        top_ok = False

    def make_controls(with_top):
        """Player controls; the top bar (back arrow + name) is included only for fullscreen."""

        def tk(menu=False):
            return top_kwargs(menu) if (with_top and top_ok) else {}

        pc = fv.AdaptiveVideoControls(
            material=fv.MaterialVideoControls(
                display_seek_bar=True,
                seek_bar_color=ft.Colors.WHITE_30,
                seek_bar_position_color=TEAL,
                seek_bar_thumb_color=TEAL,
                seek_bar_buffer_color=ft.Colors.WHITE_54,
                seek_bar_height=4,
                seek_bar_container_height=32,
                seek_bar_thumb_size=14,
                # progress bar sits ABOVE the button row (row height 56 + 4 margin -> bar starts at 58)
                seek_bar_margin=ft.Margin(left=12, right=12, top=0, bottom=58),
                seek_on_double_tap=True,
                seek_on_double_tap_backward_duration=ft.Duration(seconds=10),
                seek_on_double_tap_forward_duration=ft.Duration(seconds=10),
                seek_gesture=True,
                volume_gesture=False,
                brightness_gesture=False,
                speed_up_on_long_press=True,
                speed_up_factor=2.0,
                primary_button_bar=center_bar(),
                bottom_button_bar=bottom_bar(mobile=True, more=not (with_top and top_ok)),
                bottom_button_bar_margin=ft.Margin(left=8, right=8, top=0, bottom=4),  # buttons now at the very bottom
                **tk(menu=True),
            ),
            material_desktop=fv.MaterialDesktopVideoControls(
                display_seek_bar=True,
                seek_bar_color=ft.Colors.WHITE_30,
                seek_bar_position_color=TEAL,
                seek_bar_margin=ft.Margin(left=16, right=16, top=0, bottom=16),
                toggle_fullscreen_on_double_press=True,
                play_and_pause_on_tap=True,
                modify_volume_on_scroll=True,
                primary_button_bar=center_bar(),
                bottom_button_bar=bottom_bar(mobile=False),
                bottom_button_bar_margin=ft.Margin(left=16, right=16, top=0, bottom=24),
                **tk(),
            ),
        )
        return pc

    if hasattr(fv, "VideoControlsMode"):
        player_controls = {
            fv.VideoControlsMode.NORMAL: make_controls(False),      # no top bar inline
            fv.VideoControlsMode.FULLSCREEN: make_controls(True),   # back arrow + name
        }
    else:
        player_controls = make_controls(False)

    # A re-created player always opens at playlist entry 0. So when the picture moves to the
    # mini player (or back) the playlist is rotated to start at the CURRENT video: no jump,
    # no flash of other videos. poff = how far the playlist is rotated against `items`.
    poff = {"v": 0}
    vol0 = 100.0  # volume to bring back after the muted re-open

    def to_real(local):
        return (local + poff["v"]) % len(items)

    def to_local(real):
        return (real - poff["v"]) % len(items)

    def media_list():
        o = poff["v"]
        return [fv.VideoMedia(f"{ctx.base()}/api/videos/{vid_id(v)}/stream", http_headers=hdrs)
                for v in items[o:] + items[:o]]

    mpv_props = dict(PLAYER_MPV)
    video = fv.Video(
        left=0, top=0, right=0, bottom=0,
        autoplay=(idx == 0),
        controls=player_controls,
        fit=ft.BoxFit.CONTAIN,
        wakelock=True,
        playlist_mode=rep_modes[rep_index()][3],
        pause_upon_entering_background_mode=False,  # keep playing when the app is minimised
        configuration=fv.VideoConfiguration(
            hardware_decoding_api="mediacodec-copy",  # tolerant of 4K / HEVC / 10-bit
            mpv_properties=mpv_props,
        ),
        playlist=media_list(),
        subtitle_track=sub_track(),
    )

    # ---------- audio-only cover (hides the picture, keeps the sound + simple controls) ----------
    audio = {"on": False}
    audio_title = ft.Text(vid_name(items[idx]), size=16, weight=ft.FontWeight.W_600,
                          text_align=ft.TextAlign.CENTER, max_lines=2,
                          overflow=ft.TextOverflow.ELLIPSIS)
    audio_overlay = ft.Container(
        visible=False, bgcolor="#000000", left=0, top=0, right=0, bottom=0,
        padding=12,
        content=ft.Column(
            [
                ft.Icon(ft.Icons.HEADPHONES, size=40, color=TEAL),
                audio_title,
                ft.Row(
                    [
                        ft.IconButton(ft.Icons.SKIP_PREVIOUS, icon_size=32,
                                      icon_color=ft.Colors.WHITE,
                                      on_click=lambda _: page.run_task(video.previous)),
                        ft.IconButton(ft.Icons.PLAY_CIRCLE, icon_size=48, icon_color=TEAL,
                                      tooltip="Play / pause",
                                      on_click=lambda _: page.run_task(video.play_or_pause)),
                        ft.IconButton(ft.Icons.SKIP_NEXT, icon_size=32,
                                      icon_color=ft.Colors.WHITE,
                                      on_click=lambda _: page.run_task(video.next)),
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4,
        ),
    )

    layers = ft.Stack([video, audio_overlay])
    video_box = ft.Container(layers, bgcolor=ft.Colors.BLACK, border_radius=0)

    # ---------- options row: shuffle / repeat / audio-only / sleep timer ----------
    def toggle_shuffle(_=None):
        on = cfg.get("shuffle") != "1"
        put("shuffle", "1" if on else "0")
        now = items[cur["i"]]
        if on:
            rest = [v for v in orig if vid_id(v) != vid_id(now)]
            random.shuffle(rest)
            new_items, new_idx = [now] + rest, 0
        else:
            new_items = orig
            new_idx = next((k for k, v in enumerate(orig) if vid_id(v) == vid_id(now)), 0)
        S["playing"] = False  # stop this view's loops; the rebuilt view restarts them
        new_view = watch_view(ctx, new_items, new_idx, folder_dir, orig=orig)

        def swap():
            page.views[-1] = new_view
            page.update()

        run_ui(swap)
        snack("Shuffle on" if on else "Shuffle off")

    def cycle_repeat(_=None):
        k = (rep_index() + 1) % len(rep_modes)
        key, label, icon, pmode = rep_modes[k]
        put("repeat", key)
        video.playlist_mode = pmode
        safe_update(video)
        sync_menu()
        snack(label)

    def toggle_audio(_=None):
        audio["on"] = not audio["on"]
        audio_overlay.visible = audio["on"]
        safe_update(audio_overlay)
        sync_menu()

    def sleep_text():
        end = S.get("sleep_end")
        if not end:
            return ""
        return f"Sleep in {max(1, int((end - time.monotonic()) // 60) + 1)}m"

    def sync_sleep_pill():
        sync_menu()

    def set_sleep(mins):
        S["sleep_end"] = (time.monotonic() + mins * 60) if mins else None
        sync_sleep_pill()
        snack(f"Sleep timer: {mins} min" if mins else "Sleep timer off")

    def sleep_dialog(_=None):
        box = {}

        def pick(m):
            close_dialog(ctx, box["dlg"])
            set_sleep(m)

        tiles = [ft.ListTile(title=ft.Text("Off" if m == 0 else f"{m} min"),
                             on_click=lambda _, m=m: pick(m))
                 for m in (0, 15, 30, 45, 60, 90)]
        def build():
            box["dlg"] = ft.AlertDialog(
                title=ft.Text("Sleep timer"),
                content=ft.Container(ft.Column(tiles, tight=True, scroll=ft.ScrollMode.AUTO),
                                     width=280),
                actions=[ft.TextButton("Close",
                                       on_click=lambda _: close_dialog(ctx, box["dlg"]))],
            )
            return box["dlg"]

        show_once(ctx, "dlg_sleep", build)

    async def sleeper():
        while S["playing"] and S["wid"] == wid:
            await asyncio.sleep(5)
            end = S.get("sleep_end")
            if end:
                if end - time.monotonic() <= 0:
                    S["sleep_end"] = None
                    try:
                        await video.pause()
                    except Exception:
                        pass
                sync_sleep_pill()

    async def route_watcher():
        """Pause when headphones / Bluetooth are disconnected, so the sound does not suddenly
        come out of the phone speaker. Needs pyjnius on Android; otherwise it does nothing."""
        prev = await asyncio.to_thread(headphones_connected)
        if prev is None:
            return
        fails = 0
        while S["playing"] and S["wid"] == wid:
            await asyncio.sleep(ROUTE_POLL_SECS)
            now = await asyncio.to_thread(headphones_connected)
            if now is None:  # a hiccup: retry a few times, then give up quietly
                fails += 1
                if fails >= 5:
                    return
                continue
            fails = 0
            if prev and not now:
                try:
                    await video.pause()
                except Exception:
                    pass
                mini_set_icon(ctx, ft.Icons.PLAY_ARROW)
            prev = now

    # ---------- all player options live in one 3-dot menu ----------
    def menu_entry(icon, label, handler):
        state = ft.Text("", size=11, color=MUTED)
        item = ft.PopupMenuItem(
            content=ft.Container(
                ft.Row([ft.Text(label, size=13), state],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                width=170),
            icon=icon, on_click=handler)
        return item, state

    shuf_item, shuf_st = menu_entry(ft.Icons.SHUFFLE, "Shuffle", toggle_shuffle)
    rep_item, rep_st = menu_entry(rep_modes[rep_index()][2], "Repeat", cycle_repeat)
    aud_item, aud_st = menu_entry(ft.Icons.HEADPHONES, "Audio only", toggle_audio)
    sleep_item, sleep_st = menu_entry(ft.Icons.BEDTIME, "Sleep timer", sleep_dialog)
    dl_item, _dl_st = menu_entry(
        ft.Icons.DOWNLOAD, "Download",
        lambda _: page.run_task(download_video, ctx, items[cur["i"]]))
    more_btn = ft.PopupMenuButton(
        icon=ft.Icons.MORE_VERT, tooltip="Options",
        menu_position=ft.PopupMenuPosition.UNDER,  # keep the button itself uncovered
        items=[shuf_item, rep_item, aud_item, sleep_item, dl_item])

    def sync_menu():
        """Show each option's current state (On / Off, repeat mode, minutes left)."""
        rep_item.icon = rep_modes[rep_index()][2]
        shuf_st.value = "On" if cfg.get("shuffle") == "1" else "Off"
        rep_st.value = ("Off", "All", "One")[rep_index()]
        aud_st.value = "On" if audio["on"] else "Off"
        sl = sleep_text()
        sleep_st.value = sl.replace("Sleep in ", "") if sl else "Off"
        for st in (shuf_st, rep_st, aud_st, sleep_st):
            st.color = MUTED if st.value == "Off" else TEAL
        safe_update(more_btn)

    sync_menu()

    # ---------- layout sizing ----------
    ITEM_H, GAP = 90, 12
    PITCH = ITEM_H + GAP
    side = ft.Column(spacing=GAP, scroll=ft.ScrollMode.AUTO, scroll_interval=150,
                     on_scroll=lambda e: side_scroll(e))

    def fit_player(_=None):
        w = page.width or 400
        h = page.height or 700
        wide = w >= 992
        main_w = (w - 48) * (0.75 if wide else 1) if wide else (w - 32)
        video_box.height = max(200, min(main_w / RATIO, h * 0.8))
        # sidebar is its own scroll area: as tall as the player on wide screens
        side.height = (video_box.height + 20) if wide else PITCH * 4
        safe_update(video_box)
        safe_update(side)
        fit_top_titles()

    fit_player()
    page.on_resize = fit_player

    # ---------- sidebar ("Up next") ----------
    refs = {}
    loaders = []

    async def scroll_side(k, animate=True):
        """Bring video k to the top of the sidebar (so it and the next ones are visible)."""
        try:
            kw = {"offset": max(0, k * PITCH)}
            if animate:
                kw["duration"] = 300
            r = side.scroll_to(**kw)
            if inspect.isawaitable(r):
                await r
        except Exception:
            pass
        lazy.show(k - 2, k + 8)

    async def initial_scroll():
        for _ in range(40):  # wait (max 4 s) until the video has started
            if cur["started"]:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.8)
        await scroll_side(idx, animate=False)

    def play_index(k):
        page.run_task(video.jump_to, to_local(k))

    # A row per queued video is a lot to build and send before the screen can appear (slow on
    # phones), so only the visible ones are made now and fill_side() adds the rest afterwards.
    FIRST_ROWS = 6

    def side_row(k):
        v = items[k]
        on = k == hl["k"]
        box, loader = thumb_box(ctx, v)
        loaders.append(loader)
        name = ft.Text(vid_name(v), size=14, weight=ft.FontWeight.W_600, max_lines=3,
                       overflow=ft.TextOverflow.ELLIPSIS,
                       color=TEAL if on else None)
        sub = ft.Text("Now playing" if on else fmt_time(vid_dur(v)),
                      size=12, color=MUTED)
        thumb = ft.Container(box, width=150, border_radius=12,
                             border=ft.Border.all(2, TEAL) if on else None)
        refs[k] = (thumb, name, sub, v)
        return ft.Container(
            ft.Row([thumb,
                    ft.Container(ft.Column([name, sub], spacing=2, tight=True),
                                 expand=True)],
                   vertical_alignment=ft.CrossAxisAlignment.START, spacing=12),
            ink=True, border_radius=12, height=ITEM_H,
            on_click=lambda _, k=k: play_index(k),
        )

    hl = {"k": idx}  # the row marked "Now playing"
    side.controls = [side_row(k) for k in range(min(FIRST_ROWS, len(items)))]
    lazy = Lazy(ctx, loaders)
    # Thumbnails are NOT fetched here: they would compete with the video stream for network and
    # CPU right while it opens. They start once playback has begun (see start_playback).

    async def fill_side():
        await asyncio.sleep(0.6)  # let the screen appear and the player start first
        for start in range(FIRST_ROWS, len(items), 12):
            if S["wid"] != wid:
                return  # another video was opened meanwhile
            side.controls.extend(side_row(k) for k in range(start, min(start + 12, len(items))))
            safe_update(side)
            await asyncio.sleep(0.1)
        if cur["started"]:  # rows that arrived after the thumbnails were first asked for
            lazy.show(cur["i"] - 2, cur["i"] + 8)

    def side_scroll(e):
        try:
            first = int((e.pixels or 0) // PITCH)
            lazy.show(first - 2, first + int((side.height or 400) // PITCH) + 5)
        except Exception:
            pass

    def highlight(i):
        old, hl["k"] = hl["k"], i
        if old == i:
            return

        def go():
            for k in (old, i):
                if k not in refs:
                    continue  # not built yet: side_row() marks it when it is
                thumb, name, sub, v = refs[k]
                thumb.border = ft.Border.all(2, TEAL) if k == i else None
                name.color = TEAL if k == i else None
                sub.value = "Now playing" if k == i else fmt_time(vid_dur(v))
                try:
                    thumb.update()
                    name.update()
                    sub.update()
                except Exception:
                    pass

        run_ui(go)

    # ---------- moving the picture to the floating mini player and back ----------
    # The player belongs to the Video widget, so moving the control to another place
    # re-creates it (it would restart at the first video). Before a move we note which video,
    # position and play state we are at, and put them back once the new player is up.
    pend = {"v": None}          # state waiting to be restored
    restoring = {"on": False}   # True from the move until the state is restored
    last_idx = {"v": None}      # last track index reported by the (new) player

    async def restore_state():
        st, pend["v"] = pend["v"], None
        if not st:
            return
        want = to_local(st["i"])  # 0 now that the playlist starts at the current video
        try:
            if want > 0:
                for _ in range(6):  # a jump sent while the new player is still opening can be lost
                    if last_idx["v"] == want:
                        break
                    try:
                        await video.jump_to(want)
                    except Exception:
                        pass
                    await asyncio.sleep(0.7)
            if st["playing"]:
                await video.play()  # already running (muted): no silent gap while we seek
            if st["pos"] > 1500:
                for _ in range(4):
                    try:
                        await video.seek(ft.Duration(milliseconds=int(st["pos"])))
                        await asyncio.sleep(0.15)
                        if to_ms(await video.get_current_position()) >= st["pos"] - 3000:
                            break
                    except Exception:
                        await asyncio.sleep(0.2)
            if not st["playing"]:
                await video.pause()
        except Exception:
            pass
        finally:
            video.volume = vol0  # sound back on
            safe_update(video)
        restoring["on"] = False
        on_track(SimpleNamespace(data=str(want)))  # bring titles / highlight back in sync
        page.run_task(sync_mini_icon, ctx)

    async def restore_fallback():
        await asyncio.sleep(4)  # in case the player's "load" event never arrives
        if pend["v"]:
            await restore_state()

    async def move_video(holder, to_float, after=None):
        """Move the Video between the player page (layers) and the floating card (holder).
        `after` (optional) runs in the same UI update and must call page.update() itself."""
        try:
            pos = to_ms(await video.get_current_position())
            playing = bool(await video.is_playing())
        except Exception:
            pos, playing = 0, True
        pend["v"] = {"i": cur["i"], "pos": pos, "playing": playing}
        restoring["on"] = True
        last_idx["v"] = None
        # the new player opens at the current video, muted and already playing (no pause while
        # it loads); restore_state then seeks to the saved position and turns the sound back on
        video.autoplay = bool(playing)
        video.volume = 0
        poff["v"] = cur["i"] % len(items)
        video.playlist = media_list()

        def go():
            src, dst = (layers, holder) if to_float else (holder, layers)
            if video in src.controls:
                src.controls.remove(video)
            # in the small card there is no room for the control bar
            video.controls = None if to_float else player_controls
            dst.controls.insert(0, video)
            if after:
                after()
            else:
                page.update()
        run_ui(go)
        page.run_task(restore_fallback)

    # ---------- player events ----------
    def on_track(e):
        try:
            li = int(float(e.data))
            last_idx["v"] = li
            if restoring["on"]:
                return  # the re-created player is still opening: ignore until restored
            i = to_real(li)
            cur["i"] = i
            name = vid_name(items[cur["i"]])
            title.value = name
            title_open["v"] = False
            title.max_lines = 1
            title.overflow = ft.TextOverflow.ELLIPSIS
            meta.value = meta_text(items[cur["i"]])
            safe_update(title)
            safe_update(meta)
            audio_title.value = name
            safe_update(audio_title)
            for t in top_titles:
                t.value = name
                t.max_lines = 1
                t.overflow = ft.TextOverflow.ELLIPSIS
                safe_update(t)
            m = S.get("mini")
            if m and m["wid"] == wid:
                mini_set_title(ctx, name)
            highlight(cur["i"])
            if not S.get("float_on"):  # the list is hidden under the mini player: skip the work
                page.run_task(scroll_side, cur["i"])
            if status.visible:
                status.visible = False  # a video is playing again: clear an old error message
                safe_update(status)
            reset_rotation()  # a manual lock applies to one video; the next one starts automatic
            if cur["i"] not in shapes:
                page.run_task(video_shape, cur["i"])  # measured ahead, so fullscreen turns only once
            if fs["on"]:  # next / previous video while fullscreen: rotate to fit it
                page.run_task(auto_rotate)
        except Exception:
            pass

    async def start_playback():
        """Jump to the tapped video, resume where we left off."""
        if cur["started"]:
            return
        cur["started"] = True
        try:
            if idx > 0:
                await video.jump_to(idx)
            await video.play()
        except Exception:
            pass
        lazy.show(idx - 2, idx + 8)  # now load the thumbnails around the playing video
        try:
            info = await asyncio.to_thread(info_fut.result) or {}
            meta.value = meta_text(items[idx], info)
            safe_update(meta)
            pos = vid_prog(info)
            if pos and float(pos) > 5:
                await video.seek(ft.Duration(milliseconds=int(float(pos) * 1000)))
        except Exception:
            pass

    async def on_load(_):
        if pend["v"]:  # the player was re-created after a move: put video / position back
            await asyncio.sleep(0.2)  # let it open its playlist first
            await restore_state()
            return
        await start_playback()

    async def fallback_start():
        await asyncio.sleep(3)
        await start_playback()

    sw = {"on": False, "tried": set()}  # software decoding in use / videos already retried

    async def retry_software():
        """The hardware decoder could not open this video. The decoder is only chosen when the
        player is created, so re-create the player (hide + show) with software decoding and
        put the same video back."""
        try:
            pos = to_ms(await video.get_current_position())
        except Exception:
            pos = 0
        pend["v"] = {"i": cur["i"], "pos": pos, "playing": True}
        restoring["on"] = True
        last_idx["v"] = None
        sw["on"] = True
        try:
            video.autoplay = True
            video.volume = 0
            poff["v"] = cur["i"] % len(items)
            video.playlist = media_list()
            video.configuration = fv.VideoConfiguration(
                hardware_decoding_api="no", mpv_properties=mpv_props)
            video.visible = False
            video.update()
            await asyncio.sleep(0.4)
            video.visible = True
            video.update()
        except Exception:
            restoring["on"] = False
            pend["v"] = None
            return
        page.run_task(restore_fallback)

    def on_error(e):
        msg = str(e.data or "")
        i = cur["i"]
        if "codec" in msg.lower() and not sw["on"] and i not in sw["tried"]:
            sw["tried"].add(i)
            status.value = "The hardware decoder can't play this video. Retrying with software decoding\u2026"
            status.visible = True
            safe_update(status)
            page.run_task(retry_software)
            return
        status.value = f"Player error: {msg}" + (
            " (software decoding was tried too, so this format isn't supported)" if sw["on"] else "")
        status.visible = True
        safe_update(status)

    DO = ft.DeviceOrientation
    shapes = {}  # video index -> "land" / "port" (measured once per video)

    applied = {"mode": "unset"}  # last orientation sent: an identical request is skipped
    rot = {"gen": 0}             # bumped on every rotate request, so an older one gives up

    async def set_orient(mode):
        """Lock the screen to landscape / portrait; "free" = follow the sensor, None = system."""
        if applied["mode"] == mode:
            return  # sending the same lock again can make the screen turn again
        applied["mode"] = mode
        try:
            if mode == "land":
                lst = [DO.LANDSCAPE_LEFT, DO.LANDSCAPE_RIGHT]
            elif mode == "port":
                lst = [DO.PORTRAIT_UP]
            elif mode == "free":
                lst = [DO.PORTRAIT_UP, DO.LANDSCAPE_LEFT, DO.LANDSCAPE_RIGHT]
            else:
                lst = []
            await page.set_allowed_device_orientations(lst)
        except Exception:
            pass  # desktop / web / unsupported: ignore

    async def video_shape(i):
        """Is the current video wider than tall? Measured from a frame (tries for ~4 s)."""
        if i in shapes:
            return shapes[i]
        for _ in range(8):
            try:
                b = await video.take_screenshot(format="image/jpeg")
                sz = image_size(b) if b else None
                if sz and sz[0] and sz[1]:
                    shapes[i] = "port" if sz[1] > sz[0] else "land"
                    return shapes[i]
            except Exception:
                pass
            await asyncio.sleep(0.5)
        return None

    async def auto_rotate():
        """In fullscreen: rotate the screen to match the video (landscape or portrait)."""
        rot["gen"] += 1
        g = rot["gen"]
        if manual["mode"]:  # the user picked a direction: use it, no measuring needed
            if fs["on"]:
                await set_orient(manual["mode"])
            return
        i = cur["i"]
        mode = shapes.get(i)
        if mode is None:
            # measure quietly. Unlocking to "follow the sensor" first made the screen turn once
            # before it turned again to the final direction.
            mode = await video_shape(i)
        if fs["on"] and cur["i"] == i and rot["gen"] == g:
            await set_orient(mode or "free")  # "free" only if the shape could not be measured

    def set_rot_icons():
        for b in rot_btns:
            b.icon = ROT_ICON[manual["mode"]]
            b.tooltip = ROT_LABEL[manual["mode"]]
            safe_update(b)
        refresh_menus()

    def cycle_rotation(_=None):
        """Rotate button: Auto -> turn to the other direction -> back to this video's own
        direction -> Auto. The first tap always visibly turns the screen."""
        shape = shapes.get(cur["i"]) or "land"
        other = "port" if shape == "land" else "land"
        m = manual["mode"]
        manual["mode"] = other if m is None else (shape if m == other else None)
        set_rot_icons()
        applied["mode"] = "unset"  # force the new lock to be sent
        ctx.snack(f"Rotation: {ROT_LABEL[manual['mode']]}", duration=1200)
        if fs["on"]:
            page.run_task(auto_rotate)
        elif manual["mode"]:
            video.fullscreen = True  # a screen lock only makes sense in fullscreen
            safe_update(video)       # entering fullscreen applies the lock (_enter_fs)

    def reset_rotation():
        if manual["mode"] is not None:
            manual["mode"] = None
            set_rot_icons()

    def _enter_fs(e):
        fs["on"] = True
        fit_top_titles()
        applied["mode"] = "unset"  # the player sets its own orientation on entering: always send ours
        page.run_task(auto_rotate)

    def _exit_fs(e):
        fs["on"] = False
        reset_rotation()
        rot["gen"] += 1  # drop a rotate request that is still measuring
        applied["mode"] = "unset"
        page.run_task(set_orient, None)

    video.on_enter_fullscreen = _enter_fs
    video.on_exit_fullscreen = _exit_fs
    video.on_track_change = on_track
    video.on_load = on_load
    video.on_error = on_error
    page.run_task(fallback_start)
    page.run_task(fill_side)
    page.run_task(initial_scroll)
    page.run_task(sleeper)
    page.run_task(route_watcher)

    async def saver():
        """Save watch progress to the server every 10 s while this player is alive."""
        while S["playing"] and S["wid"] == wid:
            await asyncio.sleep(10)
            if not S["playing"] or S["wid"] != wid:
                break
            try:
                ms = to_ms(await video.get_current_position())
                if ms:
                    await asyncio.to_thread(
                        ctx.api, "POST", f"/api/videos/{vid_id(items[cur['i']])}/progress",
                        json={"seconds": ms / 1000.0},
                    )
            except Exception:
                pass

    page.run_task(saver)

    # ---------- page layout ----------
    def continue_after_remove(removed):
        """The video was deleted (or moved to another folder): carry on with the next one in
        the queue (the previous one if it was the last). Back to the list only when nothing is left."""
        rid = vid_id(removed)
        pos = next((k for k, v in enumerate(items) if vid_id(v) == rid), cur["i"])
        now = items[cur["i"]]
        rest = [v for v in items if vid_id(v) != rid]
        if not rest:
            nav.go_folder(ctx, folder_dir)
            return
        if vid_id(now) != rid:  # the person had already moved on to another video
            ni = next((k for k, v in enumerate(rest) if vid_id(v) == vid_id(now)), 0)
        else:
            ni = pos if pos < len(rest) else len(rest) - 1
        new_orig = [v for v in orig if vid_id(v) != rid] or rest
        S["playing"] = False  # stop this view's loops; the rebuilt view restarts them
        new_view = watch_view(ctx, rest, ni, folder_dir, orig=new_orig)

        def swap():
            page.views[-1] = new_view
            page.update()

        run_ui(swap)

    admin_row = ft.Row(
        [ft.OutlinedButton(
            "Move video", icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
            on_click=lambda _: (lambda v: move_video_dialog(
                ctx, v, lambda: continue_after_remove(v)))(items[cur["i"]])),
         ft.OutlinedButton(
            "Delete video", icon=ft.Icons.DELETE_OUTLINE,
            style=ft.ButtonStyle(color=DANGER, side=ft.BorderSide(1, ft.Colors.with_opacity(0.4, DANGER)),
                                 shape=ft.RoundedRectangleBorder(radius=8)),
            on_click=lambda _: (lambda v: delete_video(
                ctx, v, lambda: continue_after_remove(v)))(items[cur["i"]]))],
        visible=S["manage"], wrap=True, spacing=8,
    )

    main_col = ft.Column(
        [video_box,
         ft.Row([ft.Container(ft.Column([title, meta], spacing=2), expand=True,
                              on_click=toggle_title,
                              padding=ft.Padding(left=0, right=0, top=8, bottom=0)),
                 more_btn],
                vertical_alignment=ft.CrossAxisAlignment.START, spacing=0),
         admin_row, status],
        spacing=8,
        col={"xs": 12, "lg": 9},
    )
    side_col = ft.Column(
        [ft.Text("Up next", size=16, weight=ft.FontWeight.W_600), side],
        spacing=12,
        col={"xs": 12, "lg": 3},
    )

    async def confirm_back(e):
        # Back (app-bar arrow / system back) must NOT pop this view: popping
        # destroys the player and stops the video. Cancel the pop and turn it into the mini player.
        try:
            await wv.confirm_pop(False)
        except Exception:
            pass
        nav.pop(ctx)

    wv = ft.View(
        route="/watch",
        bgcolor=BG,
        padding=0,
        can_pop=False,
        on_confirm_pop=confirm_back,
        appbar=nav.nav_bar(ctx, leading=ft.IconButton(
            ft.Icons.ARROW_BACK, tooltip="Back", on_click=lambda _: nav.pop(ctx)), theme_button=False),
        controls=[ft.Column([
            ft.SafeArea(
                expand=True, avoid_intrusions_bottom=False,  # the bar below handles the bottom inset
                content=ft.Column(
                    [ft.Container(ft.ResponsiveRow([main_col, side_col], spacing=24, run_spacing=24),
                                  padding=ft.Padding(left=16, right=16, top=16, bottom=32))],
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                ),
            ),
            nav.player_bar(ctx),
        ], expand=True, spacing=0)],
    )
    # remembered so "back" can turn this player into the mini player instead of closing it
    S["watch"] = {"view": wv, "video": video, "dir": folder_dir, "wid": wid,
                  "items": items, "cur": cur, "lazy": lazy,
                  "audio": audio, "move": move_video}
    return wv
