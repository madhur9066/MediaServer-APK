"""Thumbnail fetching (memory + disk cache), thumbnail widget and lazy loader."""
import base64
import hashlib
import os
import threading
import time
from collections import OrderedDict

import flet as ft
import requests

from .constants import (BRAND, CACHE_DIR, LINE, PLACEHOLDER, POOL, RATIO, THUMB_DISK_MAX,
                        THUMB_MEM_MAX, TIMEOUT)
from .models import vid_dur, vid_fraction, vid_id
from .utils import fmt_time, run_ui


class ThumbMemCache:
    """Small thread-safe LRU: keeps only the most recently used thumbnails in memory."""

    def __init__(self, limit=THUMB_MEM_MAX):
        self.limit, self._d, self._lock = limit, OrderedDict(), threading.Lock()

    def __contains__(self, k):
        with self._lock:
            return k in self._d

    def __getitem__(self, k):
        with self._lock:
            self._d.move_to_end(k)
            return self._d[k]

    def __setitem__(self, k, v):
        with self._lock:
            self._d[k] = v
            self._d.move_to_end(k)
            while len(self._d) > self.limit:
                self._d.popitem(last=False)

    def clear(self):
        with self._lock:
            self._d.clear()


_trim_lock = threading.Lock()
_writes = {"n": 0}


def trim_disk_cache(max_bytes=THUMB_DISK_MAX):
    """Delete the least recently used thumbnail files until the folder fits max_bytes."""
    if not _trim_lock.acquire(blocking=False):
        return
    try:
        files, total, now = [], 0, time.time()
        for n in os.listdir(CACHE_DIR):
            fp = os.path.join(CACHE_DIR, n)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            if n.endswith(".tmp"):
                if now - st.st_mtime > 600:  # leftover of an interrupted write
                    try:
                        os.remove(fp)
                    except OSError:
                        pass
                continue
            files.append((st.st_mtime, st.st_size, fp))
            total += st.st_size
        if total <= max_bytes:
            return
        files.sort()  # oldest first (reading a thumbnail refreshes its time)
        for _, size, fp in files:
            if total <= max_bytes * 0.9:  # leave some room so we don't trim on every write
                break
            try:
                os.remove(fp)
                total -= size
            except OSError:
                pass
    except OSError:
        pass
    finally:
        _trim_lock.release()


def cache_path(ctx, vid):
    # Keyed by video id only (not host/port): Local and Public are the same server, so
    # switching between them must not throw the cached thumbnails away.
    key = hashlib.sha1(f"thumb|{vid}".encode()).hexdigest()
    return os.path.join(CACHE_DIR, key + ".img")


def fetch_thumb(ctx, vid):
    """Thumbnail as a base64 string: memory cache, then disk cache, then the server.
    The first try reuses a pooled connection; retries use a fresh one ("Connection: close"),
    because the server sometimes drops keep-alive sockets."""
    S = ctx.S
    if vid in S["thumbs"]:
        return S["thumbs"][vid]
    cp = cache_path(ctx, vid)
    try:
        if os.path.getsize(cp) > 0:
            with open(cp, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            try:
                os.utime(cp)  # mark as recently used for the disk trim
            except OSError:
                pass
            S["thumbs"][vid] = b64
            return b64
    except OSError:
        pass

    ctx.wait_login()  # the background login at launch may still be running
    content, last = None, None
    for attempt in range(4):
        try:
            # attempt 0 reuses a pooled connection; after a failure use a fresh one
            r = S["sess"].get(f"{ctx.base()}/api/videos/{vid}/thumb", timeout=TIMEOUT,
                              headers={"Connection": "close"} if attempt else None)
            r.raise_for_status()
            ctype = (r.headers.get("content-type") or "").lower()
            if not ctype.startswith("image/") or not r.content:
                raise ValueError(f"not an image ({ctype or 'no content-type'}, {len(r.content)} B)")
            content = r.content
            break
        except requests.HTTPError as ex:
            if ex.response is not None and ex.response.status_code in (401, 403, 404):
                raise  # retrying won't help
            last = ex
        except (requests.ConnectionError, requests.Timeout, ValueError) as ex:
            last = ex
        time.sleep(0.4 * (attempt + 1))
    if content is None:
        raise last

    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cp + ".tmp", "wb") as fh:
            fh.write(content)
        os.replace(cp + ".tmp", cp)
    except OSError:
        pass
    _writes["n"] += 1
    if _writes["n"] % 25 == 0:
        POOL.submit(trim_disk_cache)
    b64 = base64.b64encode(content).decode()
    S["thumbs"][vid] = b64
    return b64


def thumb_box(ctx, v, radius=12, with_bar=True):
    """16:9 thumbnail with duration badge + watch-progress bar. Returns (container, loader).
    The loader is called from a worker thread: it only fetches; the UI change runs on the loop."""
    fill = dict(left=0, top=0, right=0, bottom=0)
    ph_text = ft.Text("", size=10, color=ft.Colors.GREY_500, text_align=ft.TextAlign.CENTER)
    placeholder = ft.Container(
        alignment=ft.Alignment(0, 0),
        bgcolor=PLACEHOLDER,
        content=ft.Column(
            [ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, size=36, color=ft.Colors.GREY_500), ph_text],
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4,
        ),
        **fill,
    )
    layers = [placeholder]
    dur = fmt_time(vid_dur(v))
    if dur:
        layers.append(
            ft.Container(
                ft.Text(dur, size=11, weight=ft.FontWeight.W_600, color=ft.Colors.WHITE),
                bgcolor=ft.Colors.with_opacity(0.72, "#08090b"), border_radius=5, right=8, bottom=9,
                padding=ft.Padding(left=6, right=6, top=2, bottom=2),
            )
        )
    frac = vid_fraction(v) if with_bar else 0
    if frac:
        layers.append(
            ft.ProgressBar(value=frac, color=BRAND, bgcolor=ft.Colors.with_opacity(0.25, "#ffffff"),
                           left=0, right=0, bottom=0, height=3)
        )
    stack = ft.Stack(layers)
    box = ft.Container(content=stack, aspect_ratio=RATIO, border_radius=radius, border=ft.Border.all(1, LINE),
                       clip_behavior=ft.ClipBehavior.ANTI_ALIAS)
    vid = vid_id(v)

    def run():
        if ctx.S.get("hidden"):  # app in the background: wait until it is shown again
            ctx.S["deferred"].add(run)
            return
        try:
            b64 = fetch_thumb(ctx, vid)  # network / disk: fine on a worker thread
        except Exception:
            def show_msg():
                try:
                    ph_text.value = "thumb failed, tap to retry"

                    def retry(_):
                        ph_text.value = "loading..."
                        try:
                            ph_text.update()
                        except Exception:
                            pass
                        POOL.submit(run)

                    placeholder.on_click = retry
                    placeholder.update()
                    ph_text.update()
                except Exception:
                    pass

            run_ui(show_msg)
            return

        def apply():
            try:
                # replace the placeholder (layer 0), keep badge/progress layers on top
                stack.controls[0] = ft.Image(
                    src=b64, fit=ft.BoxFit.COVER,
                    error_content=ft.Container(
                        alignment=ft.Alignment(0, 0), bgcolor=PLACEHOLDER,
                        content=ft.Icon(ft.Icons.BROKEN_IMAGE, color=ft.Colors.RED_300)),
                    **fill,
                )
                stack.update()
            except Exception as ex:
                try:
                    ph_text.value = f"image: {str(ex)[:60]}"
                    ph_text.update()
                except Exception:
                    pass

        run_ui(apply)

    return box, run


class Lazy:
    """Loads thumbnails only for items near the visible window, a few at a time."""

    def __init__(self, ctx, loaders):
        self.ctx = ctx
        self.loaders, self.sub, self.alive = loaders, set(), True
        ctx.S["lazies"].append(self)

    def kill(self):
        self.alive = False
        try:
            self.ctx.S["lazies"].remove(self)
        except ValueError:
            pass

    def show(self, lo, hi):
        for i in range(max(0, int(lo)), min(len(self.loaders), int(hi))):
            if i not in self.sub:
                self.sub.add(i)
                POOL.submit(self._run, i)

    def _run(self, i):
        if self.alive:
            try:
                self.loaders[i]()
            except Exception:
                pass
