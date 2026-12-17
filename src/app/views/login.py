"""Login screen (same look as the web sign-in page)."""
import inspect

import flet as ft

from .. import navigation as nav
from ..constants import ACCENT_INK, BG, CHIP, DANGER, EDGE, MUTED, SUBTLE, SURFACE, TEAL, TEAL2, TEXT
from ..mini_player import close_mini
from ..utils import friendly
from .. import lucide
from ..widgets import field_border, login_glow, logo_mark


_SEEN = {"w": 0.0, "h": 0.0}  # window width + tallest height seen at that width (keyboard closed)


def _metrics(page):
    """Work out device class / orientation / keyboard state from the current window size."""
    try:
        w, h = float(page.width), float(page.height)
    except Exception:
        w, h = 400.0, 800.0
    if abs(_SEEN["w"] - w) > 1:       # first call, or the device was rotated / window resized
        _SEEN["w"], _SEEN["h"] = w, h
    else:
        _SEEN["h"] = max(_SEEN["h"], h)
    full_h = _SEEN["h"]
    tablet = min(w, full_h) >= 600     # shortest side >= 600dp -> tablet / iPad
    kb = h < full_h * 0.85 or (not tablet and h > w and h / w < 1.7)
    landscape = w > full_h * 1.05
    return dict(w=w, h=h, full_h=full_h, tablet=tablet, landscape=landscape, kb=kb)


def _brand_tile(size):
    """Logo mark shown beside the wordmark (same as the web logo)."""
    return logo_mark(size)


def _feature(icon, label, s=1.0):
    name = {"layers": ft.Icons.VIDEO_LIBRARY_OUTLINED, "shield": ft.Icons.LOCK_OUTLINE, "cast": ft.Icons.DEVICES}[icon]
    return ft.Column([lucide.icon(icon, 18 * s, TEAL, fallback=name), ft.Text(label, size=11 * s, color=MUTED)],
                     spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER)


def _brand(s, align):
    return ft.Column(
        [ft.Row([_brand_tile(38 * s),
                 ft.Row([ft.Text("My", size=30 * s, weight=ft.FontWeight.W_600, color=TEXT,
                                 style=ft.TextStyle(letter_spacing=-0.5)),
                         ft.Text("Tube", size=30 * s, weight=ft.FontWeight.W_600, color=TEAL2,
                                 style=ft.TextStyle(letter_spacing=-0.5))], spacing=0, tight=True)],
                spacing=10, tight=True, alignment=align),
         ft.Text("Your Private Video Library", size=13 * s, color=MUTED)],
        horizontal_alignment=(ft.CrossAxisAlignment.START if align == ft.MainAxisAlignment.START
                              else ft.CrossAxisAlignment.CENTER), spacing=6, tight=True)


def login_view(ctx, error=""):
    page, cfg, S = ctx.page, ctx.cfg, ctx.S
    close_mini(ctx)  # logging out / session expired: stop the mini player too
    # rounded glass fields with a teal focus ring
    look = dict(border=field_border(10, EDGE), filled=True, bgcolor=CHIP, cursor_color=TEAL,
                content_padding=ft.Padding(left=14, right=14, top=14, bottom=14), hint_style=ft.TextStyle(color=MUTED))
    user = ft.TextField(hint_text="Username", prefix_icon=ft.Icons.PERSON_OUTLINE, autofocus=True,
                        autocorrect=False, enable_suggestions=False, **look)
    pw = ft.TextField(hint_text="Password", prefix_icon=ft.Icons.LOCK_OUTLINE, password=True,
                      can_reveal_password=True, **look)
    # Newer Flet only: make the keyboard's action key "Next" / "Done".
    tia = getattr(ft, "TextInputAction", None)
    if tia is not None:
        try:
            user.text_input_action = tia.NEXT
            pw.text_input_action = tia.DONE
        except Exception:
            pass
    err = ft.Text(error, color=DANGER, text_align=ft.TextAlign.CENTER, visible=bool(error))
    busy = ft.ProgressRing(visible=False, width=20, height=20, stroke_width=2.5, color=ACCENT_INK)

    def submit(_):
        if busy.visible:
            return
        err.value = ""
        err.visible = False
        if not (user.value or "").strip() or not pw.value:
            err.value = "Please enter both username and password."
            err.visible = True
            page.update()
            return
        busy.visible = True
        page.update()
        try:
            ctx.do_login(user.value.strip(), pw.value)
            cfg["user"] = user.value.strip()
            S["pw"] = pw.value
            ctx.save_login()
            nav.reset_home(ctx)
        except Exception as ex:
            busy.visible = False
            err.value = friendly(ex, login=True)
            err.visible = True
            page.update()

    async def to_password(_):
        # Enter / the keyboard's Next key on the username field moves to the password field.
        r = pw.focus()  # sync in older Flet, a coroutine in newer Flet
        if inspect.isawaitable(r):
            await r

    # switching theme rebuilds this screen: keep what was typed and any error message
    draft = S.pop("login_draft", None)
    if draft:
        user.value, pw.value, err.value = draft
        err.visible = bool(err.value)

    def keep_draft():
        S["login_draft"] = (user.value, pw.value, err.value)

    user.on_submit = to_password
    pw.on_submit = submit

    # flat accent button, same corner radius as the fields
    btn_label = ft.Text("Sign in", size=15, weight=ft.FontWeight.W_600, color=ACCENT_INK)
    login_btn = ft.Container(
        height=46, border_radius=10, ink=True, on_click=submit, alignment=ft.Alignment(0, 0), bgcolor=TEAL,
        content=ft.Row([busy, btn_label], alignment=ft.MainAxisAlignment.CENTER, spacing=10, tight=True))

    # fields, error and button share one column so they are exactly the same width
    form = ft.Column([user, pw, err, login_btn], width=320, spacing=10,
                     horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    title_t = ft.Text("Welcome back", size=20, weight=ft.FontWeight.W_600, text_align=ft.TextAlign.CENTER)
    sub_t = ft.Text("Sign in to access your video library", size=13, color=MUTED, text_align=ft.TextAlign.CENTER)
    secure_icon = ft.Icon(ft.Icons.VERIFIED_USER_OUTLINED, size=14, color=SUBTLE)
    secure_t = ft.Text("Secured private access", size=12, color=SUBTLE)
    card = ft.Container(
        width=352, padding=ft.Padding(left=16, right=16, top=20, bottom=16), border_radius=20,
        bgcolor=SURFACE, border=ft.Border.all(1, EDGE),
        content=ft.Column(
            [title_t, sub_t, ft.Container(height=2), form,
             ft.Row([secure_icon, secure_t], alignment=ft.MainAxisAlignment.CENTER, spacing=6)],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6))

    # Full-screen stage with the login content. Everything below is
    # re-laid-out by layout() whenever the window changes (rotation, keyboard, split screen),
    # so it adapts to phone / tablet / iPad and portrait / landscape automatically.
    content_col = ft.Column(horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=0, tight=True)
    content_box = ft.Container(left=0, right=0, top=0, bottom=0, content=content_col)
    stage = ft.Stack(expand=True, controls=[content_box])

    def layout(update=True):
        m = _metrics(page)
        tablet, land, kb, w = m["tablet"], m["landscape"], m["kb"], m["w"]
        s = 1.25 if tablet else 1.0                       # overall scale factor
        # short phone landscape (about 360dp tall): shrink spacing so the card fits on screen
        compact = land and not tablet and m["full_h"] < 480

        # --- form / card width
        if land:
            form_w = 380 if tablet else max(260, min(340, w * 0.38))
        else:
            form_w = 420 if tablet else max(240, min(340, w - 72))
        form_w = int(min(form_w, max(240, w - 72)))
        form.width = form_w
        card.width = form_w + 32
        card.padding = (ft.Padding(left=16, right=16, top=12, bottom=8) if compact
                        else ft.Padding(left=16 * s, right=16 * s, top=20 * s, bottom=16 * s))
        card.content.spacing = 3 if compact else 6
        form.spacing = 8 if compact else 10
        sub_t.visible = not compact

        # --- sizes that scale with the device
        title_t.size, sub_t.size = (18 if compact else 20 * s), 13 * s
        secure_t.size, secure_icon.size = 12 * s, 14 * s
        btn_label.size, login_btn.height = (15 if compact else 16 * s), (42 if compact else 50 * s)
        for f in (user, pw):
            f.text_size = 14 * s if tablet else None
            vpad = 9 if compact else 14 * s
            f.content_padding = ft.Padding(left=14, right=14, top=vpad, bottom=vpad)

        features = ft.Row([_feature("layers", "Organize", s),
                           _feature("shield", "Private", s),
                           _feature("cast", "Anywhere", s)],
                          alignment=ft.MainAxisAlignment.CENTER, spacing=28 * s, tight=True)

        if land:
            # two columns: brand + features on the left, the card on the right
            if kb:
                content_col.controls = [card]             # keyboard in landscape: just the form
            else:
                left = ft.Column([_brand(s, ft.MainAxisAlignment.START), ft.Container(height=24 * s), features],
                                 horizontal_alignment=ft.CrossAxisAlignment.START, spacing=0, tight=True)
                content_col.controls = [ft.Row([left, ft.Container(width=(56 if tablet else 36)), card],
                                               alignment=ft.MainAxisAlignment.CENTER,
                                               vertical_alignment=ft.CrossAxisAlignment.CENTER, tight=True)]
            content_box.alignment = ft.Alignment(0, 0)
        else:
            gap = 18 * s
            content_col.controls = ([_brand(s, ft.MainAxisAlignment.CENTER), ft.Container(height=gap), card]
                                    + ([] if kb else [ft.Container(height=gap), features]))
            content_box.alignment = ft.Alignment(0, 0 if kb else (-0.1 if tablet else -0.2))

        content_box.padding = (ft.Padding(left=20, right=20, top=0, bottom=4) if compact
                               else ft.Padding(left=20, right=20, top=8, bottom=12))
        # scroll only when the keyboard has squeezed the screen (scrollbar hidden)
        content_col.scroll = ft.ScrollMode.HIDDEN if kb else None
        if update:
            try:
                page.update()
            except Exception:
                pass

    page.on_resize = lambda _: layout()
    layout(update=False)

    return ft.View(
        **login_glow(),
        route="/login",
        bgcolor=BG,
        appbar=ft.AppBar(
            bgcolor=ft.Colors.TRANSPARENT,  # let the corner wash show behind the settings gear
            actions=[nav.theme_button_for(ctx, keep_draft),
                     ft.IconButton(ft.Icons.SETTINGS,
                                   on_click=lambda _: nav.open_settings(ctx, True))],
        ),
        controls=[stage],
    )
