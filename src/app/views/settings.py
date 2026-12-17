"""Settings screen."""
import json

import flet as ft

from .. import lucide
from ..widgets import card as make_card, glow, with_wave

from .. import navigation as nav
from ..constants import (ACCENT_INK, BG, CHIP, DEFAULT_CERT_FILE, DEFAULT_HOST, DEFAULT_PORT, EDGE,
                         MUTED, TEAL, TEXT)
from ..audio_route import describe
from ..constants import POOL
from ..dialogs import close_dialog, show_once
from ..downloads import DL_DIR, download_folder, pick_folder
from ..utils import friendly, run_ui, safe_update
from .browse import browse_view
from .login import login_view
from .users import change_password_dialog


def settings_view(ctx, from_login=False):
    page, cfg, S = ctx.page, ctx.cfg, ctx.S
    pill_style = ft.ButtonStyle(
        shape=ft.StadiumBorder(), side=ft.BorderSide(1, EDGE), color=TEXT,
        padding=ft.Padding(left=14, right=14, top=6, bottom=6),
        text_style=ft.TextStyle(size=12))
    link_style = ft.ButtonStyle(
        color=MUTED, padding=ft.Padding(left=0, right=0, top=0, bottom=0),
        text_style=ft.TextStyle(size=11), icon_size=14)

    def pill_btn(label, icon, on_click):
        """Small rounded outlined button (Test connection, Upload certificate, ...)."""
        return ft.OutlinedButton(label, icon=icon, on_click=on_click, style=pill_style)

    def link_btn(label, icon, on_click):
        """Small muted text action under the server dropdown."""
        return ft.TextButton(label, icon=icon, on_click=on_click, style=link_style)

    def switch_row(label, sw):
        """Label on the left, switch on the right."""
        return ft.Row([ft.Text(label, size=13, expand=True), sw],
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

    host = ft.TextField(label="Server IP / host", value=cfg["host"], hint_text=DEFAULT_HOST)
    port = ft.TextField(label="Port", value=cfg["port"], hint_text=DEFAULT_PORT,
                        keyboard_type=ft.KeyboardType.NUMBER)

    _i = ctx.find_server(cfg["host"], cfg["port"])
    name = ft.TextField(label="Name (optional, e.g. Local / Public)",
                        value=ctx.servers()[_i]["name"] if _i is not None else "")

    def label(e):
        addr = f"{e['host']}:{e['port']}" if e["port"] else e["host"]
        return f"{e['name']} - {addr}" if e["name"] else addr

    def cur_key():
        i = ctx.find_server(cfg["host"], cfg["port"])
        return None if i is None else str(i)

    def sel_index():
        k = picker.value
        lst = ctx.servers()
        return int(k) if k is not None and k.isdigit() and int(k) < len(lst) else None

    def fill_options(select=None):
        picker.options = [ft.DropdownOption(key=str(i), text=label(e))
                          for i, e in enumerate(ctx.servers())]
        picker.value = select
        safe_update(picker)

    def fill_fields(e):
        name.value, host.value, port.value = e["name"], e["host"], e["port"]
        for c in (name, host, port):
            safe_update(c)

    def choose(_):
        i = sel_index()
        if i is not None:
            fill_fields(ctx.servers()[i])

    def typed():
        return host.value.strip(), port.value.strip(), name.value.strip()

    # The Name / IP / Port form stays hidden until "Add as new" or "Update selected" is tapped.
    form_mode = {"m": None}  # "add" or "edit"
    form_title = ft.Text("", weight=ft.FontWeight.W_600)
    form = ft.Container(
        visible=False, padding=12, border_radius=12, bgcolor=CHIP,
        content=ft.Column(
            [form_title, name, host, port,
             ft.Row([ft.FilledButton("Save server", on_click=lambda _: save_server()),
                     ft.TextButton("Cancel", on_click=lambda _: hide_form(True))], spacing=8)],
            spacing=12, tight=True))

    def show_form(mode):
        form_mode["m"] = mode
        form_title.value = "Add a server" if mode == "add" else "Edit server"
        form.visible = True
        safe_update(form_title)
        safe_update(form)

    def hide_form(reset):
        form.visible = False
        safe_update(form)
        if reset:  # drop what was typed: fields go back to the selected server
            i = sel_index()
            fill_fields(ctx.servers()[i] if i is not None else
                        {"name": "", "host": cfg["host"], "port": cfg["port"]})

    def add_new(_):
        fill_fields({"name": "", "host": "", "port": ""})
        show_form("add")

    def update_sel(_):
        i = sel_index()
        if i is None:
            ctx.snack("Choose a server in the list first")
            return
        fill_fields(ctx.servers()[i])
        show_form("edit")

    def save_server():
        h, p, n = typed()
        if not h:
            ctx.snack("Enter an IP / host")
            return
        if form_mode["m"] == "edit" and sel_index() is not None:
            idx = sel_index()
            ctx.update_server(idx, h, p, n)
            msg = "Server updated"
        else:
            existed = ctx.find_server(h, p) is not None
            ctx.add_server(h, p, n)
            idx = ctx.find_server(h, p)
            msg = "Already in the list" if existed else "Server added"
        fill_options(None if idx is None else str(idx))
        hide_form(False)
        ctx.snack(msg)

    def forget(_):
        i = sel_index()
        if i is None:
            ctx.snack("Choose a server in the list first")
            return
        ctx.remove_server(i)
        fill_options(None)
        hide_form(True)
        ctx.snack("Server removed")

    def restore(_):
        ctx.reset_servers()
        fill_options(cur_key())
        hide_form(True)
        ctx.snack("Default servers restored")

    # CHOOSE a server from the list (Local / Public / yours); the form opens only to add or edit.
    # The list starts with the defaults from constants.py and every entry is editable.
    picker = ft.Dropdown(label="Choose a server", expand=True, value=cur_key())
    fill_options(cur_key())
    picker.on_select = choose
    list_btns = ft.Row(
        [link_btn("Update", ft.Icons.EDIT, update_sel),
         link_btn("Add as new", ft.Icons.ADD, add_new),
         link_btn("Remove", ft.Icons.DELETE_OUTLINE, forget),
         link_btn("Restore defaults", ft.Icons.RESTORE, restore)],
        wrap=True, spacing=12, run_spacing=6)

    # ---- SSL certificate: upload the server's (or its CA's) .crt / .pem / .cer ----
    cert_txt = ft.Text("", size=11, color=MUTED)

    def sync_cert():
        up = ctx.uploaded_cert()
        bits = (["built-in"] if ctx.has_default_cert() else []) + ([f"uploaded: {up}"] if up else [])
        if ctx.default_cert_missing():
            bits.append(f"built-in file not found ({DEFAULT_CERT_FILE})")
        cert_txt.value = "Certificates: " + (", ".join(bits) if bits else "none (system trust store)")
        cert_remove.visible = bool(up)
        safe_update(cert_txt)
        safe_update(cert_remove)

    async def upload_cert(_):
        try:
            picked = await ft.FilePicker().pick_files(
                allow_multiple=False, file_type=ft.FilePickerFileType.ANY)
        except Exception as ex:
            ctx.snack(f"File picker error: {ex}")
            return
        if not picked:
            return
        f = picked[0]
        if not f.path:
            ctx.snack("Can't read that file here (no local path). Use the Android or desktop app.")
            return
        try:
            ctx.set_cert(f.path)
        except Exception:
            ctx.snack("That file is not a valid certificate (.crt / .pem / .cer).")
            return
        sync_cert()
        ctx.snack("Certificate installed")

    def remove_cert(_):
        ctx.clear_cert()
        sync_cert()
        ctx.snack("Certificate removed")

    cert_remove = ft.IconButton(ft.Icons.DELETE_OUTLINE, tooltip="Remove certificate",
                                on_click=remove_cert)
    cert_row = ft.Row([pill_btn("Upload SSL certificate", ft.Icons.LOCK, upload_cert),
                       cert_remove], spacing=8)
    sync_cert()
    # ---- download folder ----
    dl_txt = ft.Text("", size=11, color=MUTED, selectable=True)

    def sync_dl():
        dl_txt.value = "Downloads go to: " + download_folder(ctx)
        safe_update(dl_txt)

    async def choose_dl(_):
        path = await pick_folder(ctx)
        if path:
            ctx.put("dldir", path)
            ctx.put("dlasked", "1")
            sync_dl()

    def reset_dl(_):
        ctx.put("dldir", "")
        ctx.put("dlasked", "1")
        sync_dl()
        ctx.snack("Downloads will go to the app's own folder")

    dl_row = ft.Row([pill_btn("Download folder", ft.Icons.FOLDER_OPEN, choose_dl),
                     ft.IconButton(ft.Icons.RESTART_ALT, tooltip="Use the app's own folder",
                                   on_click=reset_dl)], spacing=8)
    sync_dl()
    # ---- headphone detection (pauses the video when headphones / Bluetooth disconnect) ----
    route_txt = ft.Text("Play a video, then disconnect your headphones: it should pause.",
                        size=11, color=MUTED, selectable=True)

    def check_route(_):
        route_txt.value = "Checking..."
        safe_update(route_txt)

        def work():
            txt = describe()

            def show():
                route_txt.value = txt
                safe_update(route_txt)

            run_ui(show)

        page.run_thread(work)

    route_row = pill_btn("Check headphone detection", ft.Icons.HEADPHONES, check_route)
    https_sw = ft.Switch(value=ctx.use_https())
    https_row = switch_row("Use HTTPS (secure)", https_sw)
    test_txt = ft.Text("", size=11, selectable=True)

    def test(_):
        test_txt.value, test_txt.color = "Testing...", None
        safe_update(test_txt)
        h, p, sec = host.value or "", port.value or "", bool(https_sw.value)

        def work():
            ok, msg = ctx.test_connection(h, p, sec)

            def show():
                test_txt.value = ("OK: " if ok else "Failed: ") + msg
                test_txt.color = ft.Colors.GREEN_300 if ok else ft.Colors.RED_300
                safe_update(test_txt)

            run_ui(show)

        page.run_thread(work)

    test_btn = pill_btn("Test connection", ft.Icons.WIFI_FIND, test)
    remember = ft.Switch(value=cfg.get("remember") == "1")
    remember_row = switch_row("Save login", remember)

    def save(_):
        if not host.value.strip():
            ctx.snack("Choose or add a server first")
            return
        changed = (host.value.strip() != cfg["host"]
                   or port.value.strip() != cfg["port"]
                   or bool(https_sw.value) != ctx.use_https())
        ctx.put("https", "1" if https_sw.value else "0")
        ctx.put("host", host.value.strip())
        ctx.put("port", port.value.strip())
        ctx.add_server(host.value, port.value, name.value)  # new servers join the list
        ctx.put("remember", "1" if remember.value else "0")
        ctx.save_login()
        nav.pop(ctx)
        if S["watch"] is None and not page.views:
            return
        ctx.snack("Saved")
        # only rebuild the screens when something that affects them actually changed
        if changed and not from_login and len(page.views) <= 2 and not S["mini"]:
            nav.reset_home(ctx)

    def logout(_):
        ctx.forget_login()  # an explicit log out always asks for login next time
        ctx.end_session()
        nav.reset_to(ctx, login_view(ctx))

    def section(icon, title, items, expanded=False):
        """A titled card that groups related settings. Tap the header to expand / collapse."""
        state = {"open": expanded}
        chevron = ft.Icon(ft.Icons.KEYBOARD_ARROW_UP if expanded else ft.Icons.KEYBOARD_ARROW_DOWN,
                          size=22, color=MUTED)
        body = ft.Container(ft.Column(items, spacing=12, tight=True),
                            padding=ft.Padding(left=0, right=0, top=12, bottom=0),
                            visible=expanded)
        card = make_card()

        def toggle(_):
            state["open"] = not state["open"]
            body.visible = state["open"]
            chevron.icon = (ft.Icons.KEYBOARD_ARROW_UP if state["open"]
                            else ft.Icons.KEYBOARD_ARROW_DOWN)
            safe_update(card)

        header = ft.Container(
            ft.Row([(lucide.icon(lucide.FROM_MATERIAL[icon], 20, TEAL, fallback=icon) if icon in lucide.FROM_MATERIAL
                    else ft.Icon(icon, size=20, color=TEAL)),
                    ft.Text(title, size=15, weight=ft.FontWeight.W_500, expand=True),
                    chevron], spacing=8),
            on_click=toggle, ink=True, border_radius=8)
        card.content = ft.Column([header, body], spacing=0, tight=True)
        return card

    def choose_stats_folders(_=None):
        """Admin: tick the folders that count towards the Stats (a folder covers everything inside it)."""
        def work():
            try:
                tree = ctx.api("GET", "/api/folder-tree") or []
            except Exception as ex:
                ctx.snack(friendly(ex))
                return
            run_ui(lambda tree=tree: open_stats_dialog(tree))
        POOL.submit(work)

    def open_stats_dialog(tree):
        off = ctx.stats_off()
        boxes = {}  # folder path -> checkbox

        def inside(path, parent):
            return path.startswith(parent + "/")

        def toggled(path):
            def go(e):
                for q, b in boxes.items():  # a folder switches everything inside it too
                    if inside(q, path):
                        b.value = e.control.value
                        safe_update(b)
            return go

        for path in tree:
            boxes[path] = ft.Checkbox(
                label=path.rsplit("/", 1)[-1], value=not any(path == o or inside(path, o) for o in off),
                active_color=TEAL, check_color=ACCENT_INK, on_change=toggled(path))
        rows = [ft.Container(b, padding=ft.Padding(left=16 * p.count("/"), right=0, top=0, bottom=0))
                for p, b in boxes.items()]

        def build():
            def save_stats(_):
                left_out = sorted(p for p, b in boxes.items() if not b.value)
                ctx.put("statsoff", json.dumps(left_out))
                close_dialog(ctx, dlg)
                fn = S["tab_refresh"].get("stats")  # Stats re-counts with the new selection
                if fn:
                    fn()
                ctx.snack("Stats folders saved")

            dlg = ft.AlertDialog(
                modal=True, title=ft.Text("Folders in Stats"),
                content=ft.Container(ft.Column(
                    [ft.Text("Untick a folder to leave it, and everything inside it, out of the Stats numbers. "
                             "Saved on this device.", size=12, color=MUTED)]
                    + (rows or [ft.Text("No folders yet.", color=MUTED)]),
                    scroll=ft.ScrollMode.AUTO, spacing=0, tight=True), width=320),
                actions=[ft.TextButton("Cancel", on_click=lambda _: close_dialog(ctx, dlg)),
                         ft.TextButton("Save", on_click=save_stats)])
            return dlg

        show_once(ctx, "dlg_stats", build)

    # Server (incl. HTTPS and certificate) is always shown; Downloads and Account only once logged in
    controls = [
        section(ft.Icons.DNS, "Server", [picker, list_btns, form, https_row, cert_row, cert_txt,
                                         test_btn, test_txt], expanded=from_login),
    ]
    if not from_login:
        controls += [
            section(ft.Icons.DOWNLOAD, "Downloads", [dl_row, dl_txt]),
            #section(ft.Icons.HEADPHONES, "Playback", [
            #    ft.Text("Pause automatically when headphones or Bluetooth disconnect.",
            #            size=12, color=MUTED),
            #    route_row, route_txt]),
            section(ft.Icons.ACCOUNT_CIRCLE, "Account", [
                #ft.Text(f"Logged in as {cfg['user'] or '?'}", size=12, color=MUTED),
                remember_row,
                ft.Row([pill_btn("Change password", ft.Icons.PASSWORD,
                                 lambda _: change_password_dialog(ctx)),
                        #pill_btn("Log out", ft.Icons.LOGOUT, logout)
                        ],
                       wrap=True, spacing=8, run_spacing=8)]),
        ]
        if S["admin"]:
            controls.append(section(ft.Icons.MANAGE_ACCOUNTS, "Administration", [
                ft.Text("Add or remove viewers, choose which folders they can open, "
                        "and manage groups.", size=12, color=MUTED),
                pill_btn("Manage users", ft.Icons.GROUP, lambda _: nav.open_users(ctx)),
                ft.Text("Choose which folders count towards the Stats numbers.", size=12, color=MUTED),
                pill_btn("Stats folders", ft.Icons.FOLDER_OPEN, choose_stats_folders)]))
    controls.append(ft.Row([ft.FilledButton(
        "Save", on_click=save, expand=True,
        style=ft.ButtonStyle(bgcolor=TEAL, color=ACCENT_INK, shape=ft.StadiumBorder(),
                             padding=ft.Padding(left=0, right=0, top=10, bottom=10)))]))
    return ft.View(
        **glow(),
        route="/settings",
        bgcolor=BG,
        # logged in: shown as a tab of the shared shell (fixed bottom bar)
        appbar=ft.AppBar(
            bgcolor=ft.Colors.TRANSPARENT, elevation=0, title=ft.Text("Settings", size=18, weight=ft.FontWeight.W_500),
            actions=[] if from_login else nav.user_chip(ctx),
            leading=ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back",
                                  on_click=lambda _: nav.pop(ctx))),
        # expand=True: a scrolling Column needs a bounded height, otherwise the
        # whole form collapses to nothing and the screen looks empty.
        controls=[with_wave(page, ft.Container(
            padding=ft.Padding(left=14, right=14, top=6, bottom=14), expand=True,
            content=ft.Column(controls, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)))],
    )
