"""Admin: manage users, folder access and groups. Also: change my own password."""
import flet as ft

from ..constants import GLASS, GLASS_LINE
from .. import lucide
from ..widgets import glow, with_wave

from .. import navigation as nav
from ..constants import ACCENT_INK, AVATAR_BG, BG, CHIP, MUTED, TEAL
from ..dialogs import close_dialog, confirm_delete, show_once
from ..utils import friendly, is_admin, run_ui, safe_update


# ---------------------------------------------------------------- reply parsing
# The server's list replies are not documented, so every reader is forgiving.
def _items(data, *keys):
    if isinstance(data, list):
        return [x for x in data if x is not None]
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    return []


def _id(d):
    return d.get("id", d.get("uid", d.get("gid"))) if isinstance(d, dict) else None


def _name(d):
    return str(d.get("username") or d.get("name") or "?") if isinstance(d, dict) else str(d)


def _paths(data):
    out = []
    for x in _items(data, "folders", "tree", "items"):
        p = x if isinstance(x, str) else (x.get("path") or x.get("dir") or x.get("name") or "") if isinstance(x, dict) else ""
        if p:
            out.append(str(p))
    return out


def _group_ids(u, groups):
    by_name = {_name(g): _id(g) for g in groups}
    out = set()
    for g in u.get("groups") or []:
        if isinstance(g, dict):
            out.add(_id(g))
        elif isinstance(g, int):
            out.add(g)
        elif isinstance(g, str) and g in by_name:
            out.add(by_name[g])
    return out


def _access_text(u):
    if is_admin(u):
        return "Admin · full access"
    role = "Operator" if str(u.get("role") or "").lower() == "operator" else "Viewer"
    if u.get("all_folders", True):
        return f"{role} · all folders"
    nf, ng = len(u.get("folders") or []), len(u.get("groups") or [])
    return f"{role} · {nf} folder{'s' if nf != 1 else ''}" + (f" · {ng} group{'s' if ng != 1 else ''}" if ng else "")


# ---------------------------------------------------------------- dialog helper
def _dialog(ctx, key, title, content, ok_label, on_ok, width=300):
    """AlertDialog with Cancel + one action. on_ok() returns False to keep the dialog open."""
    box = {}

    def ok(_):
        if on_ok() is not False:
            close_dialog(ctx, box["dlg"])

    def build():
        box["dlg"] = ft.AlertDialog(
            modal=True, scrollable=True, title=ft.Text(title),
            content=ft.Container(content, width=width),
            actions=[ft.TextButton("Cancel", on_click=lambda _: close_dialog(ctx, box["dlg"])),
                     ft.TextButton(ok_label, on_click=ok)])
        return box["dlg"]

    show_once(ctx, key, build)


MIN_PASSWORD = 8  # the server enforces the same minimum


def _pw_field(label, rule=False):
    """Password box. rule=True adds the length hint (used where a NEW password is chosen)."""
    return ft.TextField(label=label, password=True, can_reveal_password=True,
                        helper=f"At least {MIN_PASSWORD} characters" if rule else None)


def _pw_short(ctx, value):
    """True (and tells the person) when a new password is too short; the server checks the rest."""
    if len(value) < MIN_PASSWORD:
        ctx.snack(f"Password must be at least {MIN_PASSWORD} characters")
        return True
    return False


def _call(ctx, method, path, ok_msg, after=None, **kw):
    """Run one API call off the UI thread, report the result, then refresh."""
    def work():
        try:
            ctx.api(method, path, **kw)
        except Exception as ex:
            ctx.snack(friendly(ex))
            return
        ctx.snack(ok_msg)
        if after:
            after()

    ctx.page.run_thread(work)


# ---------------------------------------------------------------- shared pieces
def _folder_checks(tree, chosen, height=170):
    checks = [ft.Checkbox(label=p, value=p in chosen) for p in tree]
    if not checks:
        return ft.Text("No folders on the server yet.", size=12, color=MUTED), []
    return ft.Container(ft.Column(checks, scroll=ft.ScrollMode.AUTO, spacing=0, height=height)), checks


def _access_editor(tree, groups, all_folders, folders, group_ids):
    """Who can see what: all folders, or picked folders + groups."""
    box, checks = _folder_checks(tree, set(folders or []))
    box.visible = not all_folders
    all_sw = ft.Switch(label="Access to all folders", value=bool(all_folders))

    def toggled(_):
        box.visible = not all_sw.value
        safe_update(box)

    all_sw.on_change = toggled
    gchecks = [(_id(g), ft.Checkbox(label=_name(g), value=_id(g) in group_ids)) for g in groups]
    parts = [all_sw, box]
    if gchecks:
        parts += [ft.Text("Groups", size=12, color=MUTED), *[c for _, c in gchecks]]

    def values():
        return {"all_folders": bool(all_sw.value),
                "folders": [c.label for c in checks if c.value],
                "groups": [gid for gid, c in gchecks if c.value]}

    return ft.Column(parts, tight=True, spacing=6), values


# ---------------------------------------------------------------- my own password
def change_password_dialog(ctx):
    cur, new, new2 = _pw_field("Current password"), _pw_field("New password", True), _pw_field("Repeat new password")

    def ok():
        if not cur.value or not new.value:
            ctx.snack("Enter your current and new password")
            return False
        if _pw_short(ctx, new.value):
            return False
        if new.value != new2.value:
            ctx.snack("The new passwords do not match")
            return False
        new_pw = new.value

        def synced():
            ctx.S["pw"] = new_pw  # keep auto-login / "Save login" working with the new password
            run_ui(ctx.save_login)

        _call(ctx, "POST", "/api/me/password", "Password changed", synced,
              json={"current": cur.value, "new": new_pw})

    _dialog(ctx, "dlg_mypw", "Change password",
            ft.Column([cur, new, new2], tight=True, spacing=8), "Change", ok)


# ---------------------------------------------------------------- the Users screen
def users_view(ctx):
    page, S = ctx.page, ctx.S
    users_col = ft.Column(spacing=8)
    groups_col = ft.Column(spacing=8)
    msg = ft.Text("", color=MUTED)
    data = {"users": [], "groups": [], "tree": []}

    # ---- loading ----
    def load(_=None):
        def work():
            try:
                users = _items(ctx.api("GET", "/api/users"), "users")
                groups = _items(ctx.api("GET", "/api/groups"), "groups")
            except Exception as ex:
                err = friendly(ex)
                run_ui(lambda: _show_error(err))
                return
            try:
                tree = _paths(ctx.api("GET", "/api/folder-tree"))
            except Exception:
                tree = data["tree"]
            data.update(users=users, groups=groups, tree=tree)
            run_ui(render)

        page.run_thread(work)

    def _show_error(err):
        msg.value = f"Could not load users. {err}"
        safe_update(msg)

    # ---- add / edit user ----
    def add_user(_=None):
        name, pw = ft.TextField(label="Username"), _pw_field("Password", True)
        editor, values = _access_editor(data["tree"], data["groups"], True, [], set())
        op_sw = ft.Switch(label="Operator", value=False,
                          tooltip="Can also upload, create folders, move and delete inside the folders below")
        op_hint = ft.Text("Operators can upload, create folders, move and delete, but only inside the folders below.",
                          size=11, color=MUTED)

        def ok():
            if not (name.value or "").strip() or not pw.value:
                ctx.snack("Enter a username and a password")
                return False
            if _pw_short(ctx, pw.value):
                return False
            body = {"username": name.value.strip(), "password": pw.value,
                    "role": "operator" if op_sw.value else "viewer", **values()}
            _call(ctx, "POST", "/api/users", "User added", load, json=body)

        _dialog(ctx, "dlg_user_add", "Add user",
                ft.Column([name, pw, op_sw, op_hint, ft.Divider(height=8), editor], tight=True, spacing=8), "Add", ok)

    def edit_access(u):
        editor, values = _access_editor(
            data["tree"], data["groups"], u.get("all_folders", True),
            u.get("folders") or [], _group_ids(u, data["groups"]))

        def ok():
            _call(ctx, "PUT", f"/api/users/{_id(u)}/access", "Access updated", load, json=values())

        _dialog(ctx, "dlg_user_access", f"Access: {_name(u)}", editor, "Save", ok)

    def switch_role(u):
        op = str(u.get("role") or "").lower() == "operator"
        _call(ctx, "PUT", f"/api/users/{_id(u)}/role", f"{_name(u)} is now a {'viewer' if op else 'operator'}",
              load, json={"role": "viewer" if op else "operator"})

    def reset_password(u):
        pw = _pw_field("New password", True)

        def ok():
            if not pw.value:
                ctx.snack("Enter a new password")
                return False
            if _pw_short(ctx, pw.value):
                return False
            _call(ctx, "PATCH", f"/api/users/{_id(u)}/password", "Password reset", json={"password": pw.value})

        _dialog(ctx, "dlg_user_pw", f"Reset password: {_name(u)}", pw, "Reset", ok)

    def delete_user(u):
        confirm_delete(ctx, f"Delete user {_name(u)}?",
                       lambda: _call(ctx, "DELETE", f"/api/users/{_id(u)}", "User deleted", load))

    # ---- groups ----
    def group_dialog(g=None):
        name = ft.TextField(label="Group name", value=_name(g) if g else "")
        box, checks = _folder_checks(data["tree"], set((g or {}).get("folders") or []))

        def ok():
            if not (name.value or "").strip():
                ctx.snack("Enter a group name")
                return False
            body = {"name": name.value.strip(), "folders": [c.label for c in checks if c.value]}
            if g:
                _call(ctx, "PUT", f"/api/groups/{_id(g)}", "Group saved", load, json=body)
            else:
                _call(ctx, "POST", "/api/groups", "Group created", load, json=body)

        _dialog(ctx, "dlg_group", "Edit group" if g else "New group",
                ft.Column([name, ft.Text("Folders in this group", size=12, color=MUTED), box],
                          tight=True, spacing=8), "Save", ok)

    def delete_group(g):
        confirm_delete(ctx, f"Delete group {_name(g)}?",
                       lambda: _call(ctx, "DELETE", f"/api/groups/{_id(g)}", "Group deleted", load))

    # ---- drawing ----
    def tile(icon, title, admin):
        """Square avatar like the web app: teal gradient with the initial for people, a quiet tile for groups."""
        if icon == ft.Icons.GROUP:
            return ft.Container(lucide.icon("users", 18, TEAL, fallback=icon), width=36, height=36, border_radius=8,
                                bgcolor=CHIP, alignment=ft.Alignment(0, 0), border=ft.Border.all(1, GLASS_LINE))
        return ft.Container(
            ft.Text((title or "?")[:1].upper(), size=15, weight=ft.FontWeight.W_700, color=ACCENT_INK),
            width=36, height=36, border_radius=8, alignment=ft.Alignment(0, 0),
            gradient=ft.LinearGradient(begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
                                       colors=["#5eead4", "#14b8a6"]))

    def badge(text):
        return ft.Container(ft.Text(text, size=11, weight=ft.FontWeight.W_600, color=TEAL), border_radius=999,
                            bgcolor=AVATAR_BG, border=ft.Border.all(1, TEAL),
                            padding=ft.Padding(left=8, right=8, top=1, bottom=1))

    def card(icon, title, sub, menu_items, admin=False, tag=None):
        return ft.Container(
            ft.Row([tile(icon, title, admin),
                    ft.Column([ft.Row([ft.Text(title, size=14, weight=ft.FontWeight.W_500, max_lines=1,
                                               overflow=ft.TextOverflow.ELLIPSIS),
                                       *([badge(tag or "Admin")] if (admin or tag) else [])], spacing=8, tight=True),
                               ft.Text(sub, size=11, color=MUTED)], spacing=1, expand=True, tight=True),
                    ft.PopupMenuButton(items=menu_items)], spacing=12),
            padding=ft.Padding(left=14, right=4, top=6, bottom=6), border_radius=12, bgcolor=GLASS, border=ft.Border.all(1, GLASS_LINE))

    def item(label, icon, fn):
        return ft.PopupMenuItem(content=ft.Text(label), icon=icon, on_click=lambda _: fn())

    def render():
        rows = []
        for u in data["users"]:
            if not isinstance(u, dict):
                continue
            if is_admin(u):
                menu = [item("Reset password", ft.Icons.PASSWORD, lambda u=u: reset_password(u))]
            else:
                is_op = str(u.get("role") or "").lower() == "operator"
                menu = [item("Edit access", ft.Icons.FOLDER_SHARED, lambda u=u: edit_access(u)),
                        item("Make viewer" if is_op else "Make operator", ft.Icons.SWAP_HORIZ, lambda u=u: switch_role(u)),
                        item("Reset password", ft.Icons.PASSWORD, lambda u=u: reset_password(u)),
                        item("Delete", ft.Icons.DELETE_OUTLINE, lambda u=u: delete_user(u))]
            rows.append(card(ft.Icons.ADMIN_PANEL_SETTINGS if is_admin(u) else ft.Icons.PERSON,
                             _name(u), _access_text(u), menu, admin=is_admin(u),
                             tag="Operator" if str(u.get("role") or "").lower() == "operator" else None))
        users_col.controls = rows
        grows = []
        for g in data["groups"]:
            if not isinstance(g, dict):
                continue
            n = len(g.get("folders") or [])
            grows.append(card(ft.Icons.GROUP, _name(g), f"{n} folder{'s' if n != 1 else ''}",
                              [item("Edit", ft.Icons.EDIT, lambda g=g: group_dialog(g)),
                               item("Delete", ft.Icons.DELETE_OUTLINE, lambda g=g: delete_group(g))]))
        groups_col.controls = grows
        msg.value = "" if rows else "No users yet."
        try:
            page.update()
        except Exception:
            pass

    def head(text, action_label, action):
        return ft.Row([ft.Text(text, size=16, weight=ft.FontWeight.W_600, expand=True),
                       ft.TextButton(action_label, icon=ft.Icons.ADD, on_click=lambda _: action())])

    content = ft.Column(
        [ft.Container(ft.Column([
            head("Users", "Add user", add_user), users_col, msg,
            ft.Container(height=8),
            head("Groups", "New group", group_dialog), groups_col,
            ft.Container(height=16)], spacing=10), padding=16)],
        scroll=ft.ScrollMode.AUTO, expand=True)

    v = ft.View(
        **glow(),
        route="/users", bgcolor=BG, padding=0,
        appbar=ft.AppBar(bgcolor=ft.Colors.TRANSPARENT, elevation=0, title=ft.Text("Users", size=18, weight=ft.FontWeight.W_500),
                         leading=ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back",
                                               on_click=lambda _: nav.pop(ctx)),
                         actions=[ft.IconButton(ft.Icons.REFRESH, tooltip="Refresh", on_click=load)]),
        controls=[with_wave(page, ft.SafeArea(content=content, expand=True))])
    S["mount"][id(v)] = load
    return v
