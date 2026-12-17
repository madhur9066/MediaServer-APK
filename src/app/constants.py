"""Static settings, palette and shared thread pool."""
import os
import sys
import tempfile

from concurrent.futures import ThreadPoolExecutor

TIMEOUT = 10
# Servers listed in the app by default (Local = home network, Public = from anywhere).
# They are only the starting list: in Settings they can all be edited, removed or added to.
DEFAULT_SERVERS = [
    {"name": "Local", "host": "192.168.1.140", "port": "8443"},
    {"name": "Public", "host": "[2402:e280:21df:68:223:24ff:fee5:ace]", "port": "8443"},
]
# server selected the very first time the app opens
DEFAULT_HOST = DEFAULT_SERVERS[0]["host"]
DEFAULT_PORT = DEFAULT_SERVERS[0]["port"]
RATIO = 16 / 9
FAV_DIR = "__favorites__"  # virtual playlist: the videos you hearted (kept on this device)

SORTS = [
    ("default", "Default"),
    ("az", "Name A\u2013Z"),
    ("za", "Name Z\u2013A"),
    ("long", "Longest"),
    ("short", "Shortest"),
    ("big", "Largest"),
    ("small", "Smallest"),
    ("new", "Newest"),
    ("old", "Oldest"),
]

# ---- theme: "dark" (default) or "light", chosen in Settings > Appearance ----
_BASE = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".videos_client")
THEME_FILE = os.path.join(_BASE, "theme.txt")


def _saved_theme():
    try:
        with open(THEME_FILE, encoding="utf-8") as f:
            return "light" if f.read().strip() == "light" else "dark"
    except Exception:
        return "dark"


def save_theme(mode):
    os.makedirs(_BASE, exist_ok=True)
    with open(THEME_FILE, "w", encoding="utf-8") as f:
        f.write("light" if mode == "light" else "dark")


def _palette(mode):
    """Every theme-dependent value: the same tokens as the web app (neutral surfaces, one teal accent)."""
    light = mode == "light"
    if light:
        BG, SURFACE, CHIP = "#f6f7f9", "#ffffff", "#f4f5f7"
        LINE, EDGE, TRACK = "#e6e8ec", "#cfd2d9", "#eceef2"
        TEAL, TEAL2, ACCENT_INK = "#0f766e", "#0f766e", "#ffffff"
        MUTED, SUBTLE, TEXT = "#555964", "#636772", "#0e1014"
        PLACEHOLDER, AVATAR_BG = "#e3e5ea", "#e1efee"
        GLASS_LINE, DANGER, TABBAR_BG = "#dcdfe5", "#c62828", "#ffffff"
    else:
        BG, SURFACE, CHIP = "#08090b", "#111317", "#171a1f"
        LINE, EDGE, TRACK = "#1b1d20", "#2d2f33", "#1f2329"
        TEAL, TEAL2, ACCENT_INK = "#2dd4bf", "#5eead4", "#04201d"
        MUTED, SUBTLE, TEXT = "#a3a5ae", "#8b8d97", "#ededf0"
        PLACEHOLDER, AVATAR_BG = "#0e1013", "#142a2b"
        GLASS_LINE, DANGER, TABBAR_BG = "#25282d", "#f87171", "#0b0c0f"
    values = {k: v for k, v in locals().items() if k.isupper()}
    values.update(
        THEME="light" if light else "dark",
        IS_LIGHT=light,
        GLASS=SURFACE,             # card fill (name kept so existing views pick it up)
        GRAD_BTN=[TEAL, TEAL],     # filled buttons are flat
        # filter-chip look: state -> (background, text colour)
        PILL={"off": (CHIP, TEXT), "on": (AVATAR_BG, TEAL2), "sel": (TEAL, ACCENT_INK)})
    return values


def set_theme(mode):
    """Switch the palette while the app runs. Modules did `from .constants import BG, ...`,
    so their copies of these names are replaced too. Screens already built must be rebuilt."""
    values = _palette(mode)
    package = __name__.rpartition(".")[0]
    for name, module in list(sys.modules.items()):
        if module is not None and (name == package or name.startswith(package + ".")):
            for key, value in values.items():
                if key in module.__dict__:
                    setattr(module, key, value)
    globals().update(values)


globals().update(_palette(_saved_theme()))
BRAND = "#2dd4bf"          # constant brand teal, for fills drawn on top of thumbnails (web --brand)
VIOLET = "#8b7cff"       # kept for compatibility; no longer drawn
GRAD_TILE = ["#45e6d2", "#0ea5a0"]  # logo mark gradient (web --mark)

POOL = ThreadPoolExecutor(max_workers=6)  # thumbnails are fetched a few at a time
PAGE = 20        # default videos per page (changeable in the app)
MAX_QUEUE = 60   # most videos loaded into the player queue / sidebar
# Built-in SSL certificate: PATH to your server's certificate (.crt / .pem / .cer) or its CA.
# A relative path is looked up from the project folder (the one with main.py).
# Put the file there (e.g. assets/server.crt) so it is packaged with the app. "" = none.
DEFAULT_CERT_FILE = "assets/server.crt"

# where the uploaded SSL certificate is kept (app storage survives restarts; temp may not)
CERT_DIR = os.path.join(
    os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".videos_client"),
    "certs")
# Thumbnails live in app *data* storage (not temp): the OS may purge temp/cache folders at any
# time, which made every launch download all thumbnails again.
CACHE_DIR = os.path.join(
    os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".videos_client"),
    "thumb_cache")
# where downloaded videos go until another folder is chosen in Settings
DL_DIR = os.path.join(
    os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".videos_client"),
    "downloads")

# where the last Home listing is kept so Home can appear instantly on the next launch
LIST_DIR = os.path.join(
    os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".videos_client"),
    "list_cache")

# ---- performance limits ----
THUMB_MEM_MAX = 150                  # thumbnails kept in memory (most recently used)
THUMB_DISK_MAX = 200 * 1024 * 1024   # thumbnail files kept on disk (oldest deleted first)
ROUTE_POLL_SECS = 2.5                # how often the headphone-disconnect check runs

# Extra libmpv settings for the player. Tune these on your phone if seeking feels slow:
#   demuxer-max-bytes / demuxer-readahead-secs = how much is buffered ahead
#   demuxer-max-back-bytes = how much already-played video is kept, so seeking back is instant
#   cache-pause-wait = seconds of video to buffer again before resuming after a stall
PLAYER_MPV = {
    "cache": "yes",
    "demuxer-max-bytes": "200MiB",
    "demuxer-max-back-bytes": "64MiB",
    "demuxer-readahead-secs": 30,
    "cache-pause-wait": 3,
    "network-timeout": 60,
}
