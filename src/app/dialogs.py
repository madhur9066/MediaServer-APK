"""Admin dialogs: delete confirmation, new folder, folder chooser, move video / folder."""
import flet as ft

from .constants import MUTED, TEAL
from .models import folder_name, folder_path, folders_of, vid_id, vid_name
from .utils import friendly, run_ui, safe_update


def close_dialog(ctx, dlg):
    """Close THIS dialog. page.pop_dialog() closes whatever is on top, and snackbars are
    dialogs too, so it could close a snackbar and leave the real dialog stuck open."""
    try:
        dlg.open = False
        dlg.update()
    except Exception:
        pass


def show_once(ctx, key, build):
    """Open a dialog unless one with the same key is already open (rapid taps used to
    stack several copies, so Cancel seemed to do nothing). Returns the dialog or None."""
    cur = ctx.S.get(key)
    if cur is not None and getattr(cur, "open", False):
        return None
    dlg = build()
    ctx.S[key] = dlg
    ctx.page.show_dialog(dlg)
    return dlg


def confirm_delete(ctx, text, on_yes):
    done = {"v": False}

    def build():
        def cancel(_):
            close_dialog(ctx, dlg)

        def yes(_):
            if done["v"]:  # double-tap on Delete must not delete twice
                return
            done["v"] = True
            close_dialog(ctx, dlg)
            on_yes()

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Delete?"),
            content=ft.Text(text),
            actions=[
                ft.TextButton("Cancel", on_click=cancel),
                ft.TextButton("Delete", on_click=yes,
                              style=ft.ButtonStyle(color=ft.Colors.RED_300)),
            ],
        )
        return dlg

    show_once(ctx, "dlg_confirm", build)


def run_delete(ctx, path, params, after, ok_msg):
    def work():
        try:
            ctx.api("DELETE", path, params=params)
        except Exception as ex:
            ctx.snack(f"Delete failed. {friendly(ex)}")
            return
        ctx.snack(ok_msg)
        after()

    ctx.page.run_thread(work)


def delete_video(ctx, v, after):
    confirm_delete(
        ctx,
        f"Delete \"{vid_name(v)}\" from the server? This cannot be undone.",
        lambda: run_delete(ctx, f"/api/videos/{vid_id(v)}", None, after, "Video deleted"),
    )


def delete_folder(ctx, path, after):
    confirm_delete(
        ctx,
        f"Delete folder \"{folder_name(path)}\" and everything inside it? This cannot be undone.",
        lambda: run_delete(ctx, "/api/folders", {"dir": path}, after, "Folder deleted"),
    )


def new_folder(ctx, parent, after):
    page = ctx.page
    name = ft.TextField(label="Folder name", autofocus=True)
    box = {}

    def create(_):
        n = (name.value or "").strip()
        if not n:
            return
        close_dialog(ctx, box["dlg"])

        def work():
            try:
                ctx.api("POST", "/api/folders", json={"dir": parent, "name": n})
            except Exception as ex:
                ctx.snack(f"Could not create folder. {friendly(ex)}")
                return
            ctx.snack("Folder created")
            after()

        page.run_thread(work)

    name.on_submit = create

    def build():
        box["dlg"] = ft.AlertDialog(
            modal=True,
            title=ft.Text("New folder"),
            content=name,
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: close_dialog(ctx, box["dlg"])),
                ft.TextButton("Create", on_click=create),
            ],
        )
        return box["dlg"]

    show_once(ctx, "dlg_newfolder", build)


def choose_folder(ctx, start, on_pick, title="Upload to which folder?", confirm="Upload here",
                  exclude=None):
    """Dialog to browse the server's folders and pick a target (upload, move).
    `exclude`: a folder that is hidden from the list together with everything inside it."""
    page = ctx.page
    st = {"dir": start}
    path_txt = ft.Text("", weight=ft.FontWeight.W_600)
    lst = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, height=260)

    def load(d):
        st["dir"] = d
        path_txt.value = "/" + d.strip("/") if d else "/ (top level)"
        safe_update(path_txt)

        def work():
            try:
                subs = folders_of(ctx.api("GET", "/api/folders", params={"dir": d}))
            except Exception as ex:
                msg = friendly(ex)

                def show_err():
                    lst.controls = [ft.Text(msg, color=ft.Colors.RED_300)]
                    lst.update()

                run_ui(show_err)
                return

            def apply():
                tiles = []
                if d:
                    up = "/".join(d.rstrip("/").split("/")[:-1])
                    tiles.append(ft.ListTile(leading=ft.Icon(ft.Icons.ARROW_UPWARD),
                                             title=ft.Text(".."),
                                             on_click=lambda _, up=up: load(up)))
                for f in subs:
                    fp = folder_path(f)
                    if exclude and (fp == exclude or fp.startswith(exclude + "/")):
                        continue
                    tiles.append(ft.ListTile(leading=ft.Icon(ft.Icons.FOLDER, color=TEAL),
                                             title=ft.Text(folder_name(f)),
                                             on_click=lambda _, fp=fp: load(fp)))
                if not subs:
                    tiles.append(ft.Text("No subfolders here", color=MUTED, italic=True))
                lst.controls = tiles
                lst.update()

            run_ui(apply)

        page.run_thread(work)

    box = {}

    def pick(_):
        close_dialog(ctx, box["dlg"])
        on_pick(st["dir"])

    def build():
        box["dlg"] = ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Container(ft.Column([path_txt, ft.Divider(), lst], tight=True), width=320),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: close_dialog(ctx, box["dlg"])),
                ft.TextButton("New folder",
                              on_click=lambda _: new_folder(ctx, st["dir"], lambda: load(st["dir"]))),
                ft.FilledButton(confirm, on_click=pick),
            ],
        )
        return box["dlg"]

    if show_once(ctx, "dlg_choose", build) is not None:
        load(start)


def _parent(path):
    return "/".join(path.rstrip("/").split("/")[:-1])


def move_video(ctx, v, after):
    """Pick a folder and move one video into it. A video's id comes from its path, so it
    changes; `after()` should reload the list."""
    here = v.get("folder") or ""

    def picked(dest):
        if dest == here:
            ctx.snack("The video is already in that folder")
            return

        def work():
            try:
                ctx.api("POST", f"/api/videos/{vid_id(v)}/move", json={"dest": dest})
            except Exception as ex:
                ctx.snack(f"Could not move the video. {friendly(ex)}")
                return
            ctx.snack("Video moved")
            after()

        ctx.page.run_thread(work)

    choose_folder(ctx, here, picked, title="Move to which folder?", confirm="Move here")


def move_videos(ctx, ids, start, after):
    """Move several selected videos into one folder."""
    def picked(dest):
        def work():
            ok, bad = 0, []
            for vid in ids:
                try:
                    ctx.api("POST", f"/api/videos/{vid}/move", json={"dest": dest})
                    ok += 1
                except Exception as ex:
                    bad.append(friendly(ex))
            ctx.snack(f"Moved {ok} video(s)" + (f", {len(bad)} failed: {bad[0]}" if bad else ""))
            after()

        ctx.page.run_thread(work)

    choose_folder(ctx, start, picked, title="Move to which folder?", confirm="Move here")


def move_folder(ctx, path, after):
    """Pick a folder and move `path`, with everything inside it, into it.
    `after(new_path)` is called when done."""
    here = _parent(path)

    def picked(dest):
        if dest == here:
            ctx.snack("The folder is already there")
            return

        def work():
            try:
                res = ctx.api("POST", "/api/folders/move", json={"dir": path, "dest": dest})
            except Exception as ex:
                ctx.snack(f"Could not move the folder. {friendly(ex)}")
                return
            ctx.snack("Folder moved")
            after((res or {}).get("path") or (f"{dest}/{folder_name(path)}" if dest else folder_name(path)))

        ctx.page.run_thread(work)

    choose_folder(ctx, here, picked, title="Move folder to...", confirm="Move here", exclude=path)
