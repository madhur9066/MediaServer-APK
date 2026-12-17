"""Shared application state + server access (the one object passed around everywhere)."""
import asyncio
import json
import os
import re
import ssl
import threading

import requests
import flet as ft

from .constants import CERT_DIR, DEFAULT_CERT_FILE, DEFAULT_HOST, DEFAULT_PORT, DEFAULT_SERVERS, PAGE, TIMEOUT
from . import listcache
from .constants import DANGER, EDGE, POOL, SURFACE, TEAL, TEXT
from .thumbs import ThumbMemCache
from .utils import is_admin, is_manager, run_ui, safe_update

class _Session(requests.Session):
    """requests lets the REQUESTS_CA_BUNDLE environment variable override session.verify;
    pin the uploaded certificate so it is always the one used."""
    ca = None

    def merge_environment_settings(self, url, proxies, stream, verify, cert):
        out = super().merge_environment_settings(url, proxies, stream, verify, cert)
        if self.ca and verify is None:
            out["verify"] = self.ca
        return out


def pem_from_file(path):
    """Read a certificate file (PEM or DER) and return it as PEM text."""
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    return text if "BEGIN CERTIFICATE" in text else ssl.DER_cert_to_PEM_cert(raw)


PREF_KEYS = ("host", "port", "sort", "shuffle", "repeat", "pagesize", "remember", "servers", "cert", "cert_name", "https", "favs", "dldir", "dlasked", "statsoff", "subs")


class Ctx:
    def __init__(self, page: ft.Page, prefs: ft.SharedPreferences):
        self.page = page
        self.prefs = prefs
        self.cfg = {}
        # "tabs": cached Home / Playlists views, so switching tabs re-uses them
        self.S = {"sess": _Session(), "trust": None, "dir": "", "playing": False, "thumbs": ThumbMemCache(),
                  "hidden": False, "deferred": set(),
                  "admin": False, "manage": False, "manage_top": False, "home": True, "tok": 0, "wid": 0, "sleep_end": None, "lazies": [],
                  "mount": {}, "mini": None, "watch": None, "pw": "", "refresh": None,
                  "tabs": {}, "tab_refresh": {}}
        # set = signed in (or no sign-in under way). Cleared while the saved login runs in the
        # background after Home was shown from the saved list.
        self.login_ready = threading.Event()
        self.login_ready.set()
        # upload queue state
        self.UQ = {"jobs": [], "running": False, "after": None, "tok": 0,
                   "rows": None, "open": False}
        # mini-player widgets (one per screen, all kept in sync)
        self.MINIS = []
        self.mini_guess = {"p": True}

    # ---------- preferences ----------
    async def load_prefs(self):
        """Load saved settings. Returns (saved_user, saved_password)."""
        cfg, prefs, page = self.cfg, self.prefs, self.page
        for k in PREF_KEYS:
            cfg[k] = await prefs.get(k) or ""
        cfg["user"] = ""  # name of the logged-in user, for "Logged in as"
        saved_user = saved_pw = ""
        if cfg["remember"] == "1":
            saved_user = await prefs.get("user") or ""
            saved_pw = await prefs.get("pass") or ""
        else:  # not saving logins: erase anything stored earlier
            for k in ("user", "pass"):
                await prefs.remove(k)
        cfg["host"] = cfg["host"] or DEFAULT_HOST
        cfg["port"] = cfg["port"] or DEFAULT_PORT
        self.S["trust"] = None
        self.S["sess"] = self.new_session()  # now that the saved certificate is known

        return saved_user, saved_pw

    def put(self, k, v):
        self.cfg[k] = v
        self.page.run_task(self.prefs.set, k, v)

    # ---------- Stats: folders left out of the numbers (stored on this device, by folder path) ----------
    def stats_off(self):
        try:
            data = json.loads(self.cfg.get("statsoff") or "[]")
        except Exception:
            data = []
        return [str(x) for x in data] if isinstance(data, list) else []

    # ---------- favourites (stored on this device, by video id) ----------
    def fav_ids(self):
        try:
            data = json.loads(self.cfg.get("favs") or "[]")
        except Exception:
            data = []
        return [str(x) for x in data] if isinstance(data, list) else []

    def is_fav(self, vid):
        return str(vid) in self.fav_ids()

    def toggle_fav(self, vid):
        """Add / remove a video from Favorites. Returns True when it is now a favourite."""
        vid, ids = str(vid), self.fav_ids()
        if vid in ids:
            ids.remove(vid)
            on = False
        else:
            ids.insert(0, vid)  # newest favourite first
            on = True
        self.put("favs", json.dumps(ids))
        return on

    def forget_login(self):
        for k in ("user", "pass"):
            self.page.run_task(self.prefs.remove, k)

    def save_login(self):
        """Store the current login only when "Save login" is switched on."""
        if self.cfg["remember"] != "1":
            self.forget_login()
        elif self.cfg["user"] and self.S["pw"]:
            self.put("user", self.cfg["user"])
            self.put("pass", self.S["pw"])

    # ---------- server list: starts with DEFAULT_SERVERS, fully editable afterwards ----------
    @staticmethod
    def _entry(x):
        return {"name": str(x.get("name") or "").strip(), "host": str(x.get("host") or "").strip(),
                "port": str(x.get("port") or "").strip()}

    def servers(self):
        """The list shown in Settings: the saved one, or DEFAULT_SERVERS until it is changed."""
        raw = self.cfg.get("servers") or ""
        try:
            data = json.loads(raw) if raw else None
        except Exception:
            data = None
        if isinstance(data, dict):
            lst = data.get("list") or []
        elif isinstance(data, list):  # older version stored only the extra servers
            lst = list(DEFAULT_SERVERS) + data
        else:
            lst = list(DEFAULT_SERVERS)
        out = []
        for x in lst:
            if isinstance(x, dict) and str(x.get("host") or "").strip():
                e = self._entry(x)
                if not any(o["host"] == e["host"] and o["port"] == e["port"] for o in out):
                    out.append(e)
        return out

    def _store_servers(self, lst):
        self.put("servers", json.dumps({"v": 2, "list": lst}))

    def find_server(self, host, port):
        host, port = (host or "").strip(), (port or "").strip()
        return next((i for i, e in enumerate(self.servers())
                     if e["host"] == host and e["port"] == port), None)

    def add_server(self, host, port, name=""):
        """Add a server unless that host + port is already in the list."""
        e = self._entry({"name": name, "host": host, "port": port})
        if e["host"] and self.find_server(e["host"], e["port"]) is None:
            self._store_servers(self.servers() + [e])

    def update_server(self, index, host, port, name=""):
        lst = self.servers()
        e = self._entry({"name": name, "host": host, "port": port})
        if e["host"] and 0 <= index < len(lst):
            lst[index] = e
            self._store_servers(lst)

    def remove_server(self, index):
        lst = self.servers()
        if 0 <= index < len(lst):
            del lst[index]
            self._store_servers(lst)

    def reset_servers(self):
        self.put("servers", "")

    # ---------- layout settings ----------
    def card_cols(self):
        # 1 card per row on phones, more on wider screens (tablets).
        return {"xs": 12, "sm": 6, "md": 4, "lg": 3}

    def psize(self):
        """Videos per page (saved setting, falls back to PAGE)."""
        try:
            n = int(self.cfg.get("pagesize") or PAGE)
        except ValueError:
            n = PAGE
        return min(max(n, 5), 200)

    # ---------- server ----------
    def use_https(self):
        return self.cfg.get("https") != "0"  # on unless switched off in Settings

    def base(self, host=None, port=None, https=None):
        """Server URL. HTTPS unless switched off in Settings (a typed-in http:// or https://
        prefix is ignored). host / port / https can be given to test values not saved yet."""
        h = (self.cfg["host"] if host is None else host).strip()
        h = re.sub(r"^https?://", "", h, flags=re.I).rstrip("/")
        p = str(self.cfg["port"] if port is None else port).strip()
        if ":" in h and not h.startswith("["):  # bare IPv6 address -> needs [brackets] in a URL
            h = f"[{h}]"
        scheme = "https" if (self.use_https() if https is None else https) else "http"
        return f"{scheme}://{h}:{p}" if p else f"{scheme}://{h}"

    def test_connection(self, host, port, https):
        """Try the server and explain what is wrong. Returns (ok, message). Runs on a thread."""
        url = self.base(host, port, https)

        def answers(u):
            try:  # any HTTP reply (even an error page) means a server is listening there
                self.S["sess"].get(u + "/api/me", timeout=5)
                return True
            except requests.RequestException:
                return False

        try:
            self.S["sess"].get(url + "/api/me", timeout=5)
            return True, f"Connected to {url}"
        except requests.exceptions.SSLError as ex:
            t = str(ex).upper()
            if any(k in t for k in ("WRONG_VERSION", "RECORD_LAYER", "UNKNOWN_PROTOCOL", "HTTP_REQUEST")):
                return False, (f"{url} answers, but not with HTTPS. Turn HTTPS on at the server, "
                               "or switch \"Use HTTPS\" off here.")
            return False, (f"{url} uses HTTPS but its certificate is not trusted. Upload the "
                           "server's certificate (it must be issued for this exact address).")
        except requests.RequestException:
            if https and answers(self.base(host, port, False)):
                return False, (f"{url} is not available, but the same address works over plain "
                               "HTTP. The server isn't serving HTTPS on this port yet.")
            return False, (f"Can't reach {url}. Check the IP and port, and that the server "
                           "is running and reachable from this device.")

    # ---------- SSL certificates: built-in (constants.py) + uploaded (Settings) ----------
    def _default_cert_file(self):
        """Full path of the built-in certificate file from constants.py, or "" if not found."""
        f = (DEFAULT_CERT_FILE or "").strip()
        if not f:
            return ""
        if os.path.isabs(f):
            return f if os.path.isfile(f) else ""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for base in (root, os.getcwd()):
            p = os.path.join(base, f)
            if os.path.isfile(p):
                return p
        return ""

    def has_default_cert(self):
        return bool(self._default_cert_file())

    def default_cert_missing(self):
        """A path is configured in constants.py but no file is there."""
        return bool((DEFAULT_CERT_FILE or "").strip()) and not self._default_cert_file()

    def uploaded_cert(self):
        """File name of the certificate uploaded in Settings, or ""."""
        p = self.cfg.get("cert") or ""
        return (self.cfg.get("cert_name") or "certificate") if p and os.path.isfile(p) else ""

    def _build_trust(self):
        """One CA file = normal public CAs + built-in cert + uploaded cert, so servers with
        any of them verify. Returns its path, or "" when there is no custom certificate."""
        pems = []
        files = [self._default_cert_file(), self.cfg.get("cert") if self.uploaded_cert() else ""]
        good = []
        for f in files:
            if not f:
                continue
            try:
                pem = pem_from_file(f)
                ssl.create_default_context().load_verify_locations(cadata=pem)
                good.append(pem)
            except Exception:
                pass  # an invalid certificate must never stop the app from starting
        if not good:
            return ""
        try:
            import certifi
            with open(certifi.where()) as fh:
                base = fh.read()
            os.makedirs(CERT_DIR, exist_ok=True)
            dst = os.path.join(CERT_DIR, "trust.pem")
            with open(dst, "w") as fh:
                fh.write(base + "\n" + "\n".join(good))
            return dst
        except Exception:
            return ""

    def cert_path(self):
        """CA file used for HTTPS (cached; rebuilt when the uploaded cert changes)."""
        if self.S.get("trust") is None:
            self.S["trust"] = self._build_trust()
        return self.S["trust"]

    def new_session(self):
        """A requests session that trusts the uploaded certificate (if there is one)."""
        s = _Session()
        p = self.cert_path()
        if p:
            s.verify = s.ca = p
        return s

    def _rebuild_session(self):
        old, new = self.S["sess"], self.new_session()
        new.cookies.update(old.cookies)  # stay logged in
        self.S["sess"] = new

    def set_cert(self, src):
        """Validate + store a certificate (PEM or DER) and trust it from now on.
        Raises an exception with a readable message when the file is not a certificate."""
        pem = pem_from_file(src)
        ssl.create_default_context().load_verify_locations(cadata=pem)  # checks it parses
        os.makedirs(CERT_DIR, exist_ok=True)
        dst = os.path.join(CERT_DIR, "server_ca.pem")
        with open(dst, "w") as fh:
            fh.write(pem)
        self.put("cert", dst)
        self.put("cert_name", os.path.basename(src))
        self.S["trust"] = None
        self._rebuild_session()

    def clear_cert(self):
        p = self.cfg.get("cert") or ""
        self.put("cert", "")
        self.put("cert_name", "")
        try:
            if p:
                os.remove(p)
        except OSError:
            pass
        self.S["trust"] = None
        self._rebuild_session()

    def mpv_tls(self):
        """libmpv options so the video stream trusts the same certificate."""
        p = self.cert_path()
        return {"tls-verify": "yes", "tls-ca-file": p} if p else {}

    def wait_login(self, timeout=20):
        """Block a worker thread until the background login has finished (never the UI loop)."""
        self.login_ready.wait(timeout)

    def set_hidden(self, hidden):
        """App moved to / returned from the background: pause / resume thumbnail fetching."""
        self.S["hidden"] = hidden
        if not hidden:
            pending, self.S["deferred"] = self.S["deferred"], set()
            for fn in pending:
                POOL.submit(fn)

    def api(self, method, path, **kw):
        if path not in ("/api/login", "/api/me"):
            self.wait_login()
        r = self.S["sess"].request(method, self.base() + path, timeout=TIMEOUT, **kw)
        r.raise_for_status()
        try:
            return r.json()
        except Exception:
            return None

    def do_login(self, user, pw):
        S = self.S
        S["sess"] = self.new_session()
        S["thumbs"].clear()
        S["admin"] = False
        S["manage"] = S["manage_top"] = False
        S["home"] = True
        self.api("POST", "/api/login", json={"username": user, "password": pw})
        try:
            me = self.api("GET", "/api/me")
            S["admin"] = is_admin(me)
            S["manage"] = is_manager(me)          # admin or operator: shows upload / move / delete
            S["manage_top"] = S["admin"] or bool(isinstance(me, dict) and me.get("can_manage_top"))
            S["home"] = not (isinstance(me, dict) and me.get("home_enabled") is False)
        except Exception:
            pass

    def cookie_header(self):
        return "; ".join(f"{c.name}={c.value}" for c in self.S["sess"].cookies)

    def end_session(self):
        """Log out on the server and forget everything about the user."""
        for j in self.UQ["jobs"]:
            j["cancel"] = True
        self.UQ["jobs"].clear()
        sess, self.S["sess"] = self.S["sess"], self.new_session()
        self.S["admin"] = False
        self.S["manage"] = self.S["manage_top"] = False
        self.S["thumbs"].clear()
        listcache.clear()  # logged out: don't keep the saved list
        self.cfg["user"] = ""
        self.S["pw"] = ""
        if sess.cookies:
            try:
                sess.post(self.base() + "/api/logout", timeout=3)
            except Exception:
                pass

    # ---------- feedback ----------
    def snack(self, msg, duration=None, kind=None):
        """Floating toast at the top centre (a dark rounded pill with a small icon). One toast
        control lives in page.overlay and is reused, so a new message replaces the old one.
        kind: "ok" (teal tick) or "error" (red alert); guessed from the wording when omitted."""
        low = str(msg).lower()
        if kind is None:
            bad = ("fail", "could not", "couldn't", "can't", "cannot", "error", "not valid",
                   "do not match", "enter ", "choose ", "must ")
            kind = "error" if any(w in low for w in bad) else "ok"
        ms = duration or 2500

        def go():
            page, S = self.page, self.S
            try:
                top = max(float(page.media.view_padding.top or 0), 0.0)
            except Exception:
                top = 0.0
            t = S.get("toast")
            if t is None:
                icon = ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=20, color=TEAL)
                text = ft.Text("", size=14, color=TEXT, max_lines=2,
                               overflow=ft.TextOverflow.ELLIPSIS)
                pill = ft.Container(
                    ft.Row([icon, text], tight=True, spacing=10,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    bgcolor=SURFACE, border_radius=12,
                    border=ft.Border.all(1, EDGE),
                    padding=ft.Padding(left=18, right=18, top=10, bottom=10),
                    shadow=ft.BoxShadow(blur_radius=14,
                                        color=ft.Colors.with_opacity(0.55, ft.Colors.BLACK)))
                holder = ft.Container(pill, left=24, right=24, top=top + 12,
                                      alignment=ft.Alignment(0, 0), visible=False)
                t = S["toast"] = {"holder": holder, "icon": icon, "text": text}
            h = t["holder"]
            if kind == "error":
                t["icon"].icon, t["icon"].color = ft.Icons.ERROR_OUTLINE, DANGER
            else:
                t["icon"].icon, t["icon"].color = ft.Icons.CHECK_CIRCLE_OUTLINE, TEAL
            t["text"].value = str(msg)
            h.top, h.visible = top + 12, True
            # keep the toast above everything else in the overlay (mini-player card etc.)
            if h in page.overlay:
                page.overlay.remove(h)
            page.overlay.append(h)
            tok = S["toast_tok"] = S.get("toast_tok", 0) + 1
            page.update()

            async def hide():
                await asyncio.sleep(ms / 1000)
                if S.get("toast_tok") == tok:
                    h.visible = False
                    safe_update(h)

            page.run_task(hide)
        run_ui(go)
