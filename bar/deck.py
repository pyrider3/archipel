"""The middle of the bar as a stack of glass (bar.middle = "deck", with bar.face = "fused").

Each workspace is a sheet of glass; the one you are in lies in front and says what you are looking at. Below the pointer the
sheets part and come down one after the other, each with the windows of its workspace, as they look just now. A click goes
there, a window can be carried to another sheet.

Deck knows where everything is and draws it: on the bar while the stack is closed, in a window of its own (Sheets) while it is
open. Both draw the same, so that nobody sees when one takes over from the other. It counts from the middle of the stack, in the
units of the bar (a strip 44 high).
"""
import ctypes as c
import math
import mmap
import os
import subprocess
import time

import gi
from gi.repository import Gdk, GLib, Gsk, Gtk

import fused as F
import pane as P
import stickers as K
from draw import point, rect, rgba, rounded
from settings import HERE
from stickers import Sp, clamp

gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

TOP, HIGH = 5.0, 34.0                         # the front sheet while it is closed
DOWN, NARROW = (0.0, 4.2, 7.8), 15.0                       # how far those behind it look out below, and how much narrower they are
THUMB, GAP, PAD, APART = 106.0, 8.0, 12.0, 9.0             # of the windows, in pixels
DWELL, LINGER = 110, 230                                   # ms until it opens below the pointer, and until it closes without it
LIVE = HERE.parent / 'notifd/livewin/livewin'
SHARE = '/dev/shm/archipel-deck-%d' % os.getuid()
SLOT, SHRINK = 4 << 20, 8


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def mix(a, b, k):
    return a + (b - a) * k


def put(snap, picture, x, y, scale, size=1.0):
    """A picture with its middle at (x, y)."""
    _edge, shape, w, h = picture.at(round(scale * size, 3))
    w, h = w / scale, h / scale
    snap.append_texture(shape, rect(round((x - w / 2) * scale) / scale, round((y - h / 2) * scale) / scale, w, h))


# ------------------------------------------------------------------ what the windows look like
class Pictures:
    """The windows, small and alive, from livewin. What was seen last is kept, so that it is there at once the next time."""

    def __init__(self, shrink=SHRINK):
        self.shrink = shrink
        self.seen, self.ids, self.proc, self.mem, self.path, self.marks, self.n = {}, [], None, None, None, {}, 0
        self._stop_id, self._last_look = 0, 0.0

    def _cancel_stop(self):
        if self._stop_id:
            GLib.source_remove(self._stop_id)
            self._stop_id = 0

    def want(self, ids, fps=10):
        self._cancel_stop()
        ids = sorted(ids)[:24]
        if ids == self.ids and (self.proc is None or self.proc.poll() is None):
            return
        self.stop()
        self.ids = ids
        if not ids or not LIVE.exists():
            return
        os.makedirs(SHARE, mode=0o700, exist_ok=True)
        self.n += 1
        self.path = '%s/%d-%d' % (SHARE, os.getpid(), self.n)
        try:
            env = dict(os.environ, LIVEWIN_CARD='1')
            ns = os.environ.get('NIRI_SOCKET') or ''
            if os.environ.get('HYPRLAND_INSTANCE_SIGNATURE') and (not ns or 'archipel/niri-' in ns):
                env['LIVEWIN_HEX'] = '1'
            self.proc = subprocess.Popen([str(LIVE), self.path, str(self.shrink), str(fps), *map(str, ids)], stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        except OSError:
            self.proc = None

    def look(self, budget=4, min_gap=.07):
        """Take up to `budget` newly captured frames, throttled so uploads never stall 165Hz springs."""
        if self.proc is None:
            return False
        now = time.monotonic()
        if now - self._last_look < min_gap:
            return False
        self._last_look = now
        if self.mem is None:
            try:
                if os.path.getsize(self.path) != SLOT * len(self.ids):
                    return False
                with open(self.path, 'rb') as f:
                    self.mem = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ)
            except OSError:
                return False
        new = 0
        for i, window in enumerate(self.ids):
            at = i * SLOT
            head = memoryview(self.mem)[at:at + 16].cast('I')
            seq, w, h = head[0], head[1], head[2]
            if not seq or seq & 1 or self.marks.get(window) == seq or not 0 < w * h * 3 <= SLOT - 16:
                continue
            data = self.mem[at + 16:at + 16 + w * h * 3]
            if head[0] == seq:
                self.marks[window] = seq
                self.seen[window] = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8, GLib.Bytes.new(data), w * 3)
                new += 1
                if new >= budget:
                    break
        return new > 0

    def forget(self, there):
        for window in [v for v in self.seen if v not in there]:
            del self.seen[window]

    def stop_later(self, delay_ms=8000):
        """Keep livewin warm briefly after close so immediate re-hovers skip EGL cold-boot, then exit cleanly."""
        self._cancel_stop()
        if self.proc is not None:
            self._stop_id = GLib.timeout_add(delay_ms, self._stop_cb)

    def _stop_cb(self):
        self._stop_id = 0
        self.stop()
        return False

    def stop(self):
        self._cancel_stop()
        proc, self.proc, self.mem, self.ids, self.marks = self.proc, None, None, [], {}
        if proc is not None:
            proc.stdin.close()                             # then it leaves, and takes its file along
            GLib.timeout_add(1500, lambda: (proc.kill() if proc.poll() is None else None, proc.wait()) and False)


# ------------------------------------------------------------------ what lies in the stack
class Words:
    """What a sheet says: a program and the title of its window. A new one pushes the old one out sideways."""

    def __init__(self, deck):
        self.deck, self.now, self.old, self.at, self.way = deck, ('', ''), None, 9.0, 1

    def set(self, app, text, way=0):
        """way: from which side it comes; 0: it is only written anew."""
        if (app, text) != self.now:
            if way:
                self.old, self.at, self.way = self.now, 0.0, way
            self.now = (app, text)

    def wide(self, what=None):
        app, text = what or self.now
        return F.advance(text, 15, 900) + (27 if app else 0)

    def step(self, dt):
        if self.at < .3:
            self.at += dt
            return True
        self.old = None
        return False

    def draw(self, snap, y, scale):
        k = ease(self.at / .26)
        for what, off, seen in ((self.old, -self.way * 26 * k, 1 - 1.6 * k), (self.now, self.way * 26 * (1 - k), k)):
            if what is None or seen <= .01:
                continue
            app, text = what
            x = -self.wide(what) / 2 + off
            if seen < .995:
                snap.push_opacity(clamp(seen))
            if app:
                put(snap, self.deck.icon(app), x + 10, y, scale, .74)
                x += 27
            if text:
                put(snap, F.text(text, 15, 900, self.deck.ink), x + F.advance(text, 15, 900) / 2, y, scale)
            if seen < .995:
                snap.pop()


class Sheet:
    def __init__(self, deck, space, depth, shown):
        self.id, self.words = space, Words(deck)
        self.d, self.y, self.a = Sp(depth, 150, 20), Sp(0, 170, 22), Sp(1.0 if shown else 0.0, 200, 26)
        self.fly, self.up = None, 0.0                      # the one in front leaves over the edge of the screen
        self.rows, self.w, self.box = [], 0.0, None        # its windows: [(window, x, y, w, h)] from its own upper left corner
        self.aim = Sp(0, 260, 26)                          # a window is held above it


class Tile:
    """A window on its sheet."""

    def __init__(self):
        self.on, self.over = Sp(0, 260, 28), Sp(0, 300, 30)
        self.x, self.y, self.lift = Sp(0, 260, 27), Sp(0, 260, 27), Sp(0, 300, 24)
        self.place = None                                  # where it was drawn last
        self.wait = 0.0                                    # let go of above another sheet: it stays there until niri has moved it
        self.free = False                                  # let go of: until it has arrived it is drawn above everything


class Deck:
    def __init__(self, bar):
        self.bar, self.sheets, self.order, self.tiles, self.windows = bar, {}, [], {}, {}
        self.open, self.w = Sp(0, 175, 22), Sp(120, 210, 25)
        self.current, self.said, self.thumb, self.point = None, '', THUMB, None
        self.out, self.window, self.flip, self.fresh = False, None, False, True       # out: its own window shows it
        self.layout = None
        self._mkey, self._mtops = None, None
        self._anchor_mid, self._anchor_room = None, None
        self.pictures, self.held, self.timer, self.shut_off, self.total = Pictures(), None, 0, False, 0.0

    # --- colours
    @property
    def light(self):
        return self.bar.settings.glass in ('light', 'white') or (self.bar.settings.glass == 'material' and not self.bar.settings.bar_dark)

    @property
    def ink(self):
        return self.bar.settings.colors['text']

    @property
    def long(self):
        """How much room the name of a window has."""
        try:
            return max(60.0, min(420.0, float(self.bar.settings.options('ruler').get('length', 240))))
        except (TypeError, ValueError):
            return 240.0

    @property
    def news(self):
        return self.bar.host.news()

    def icon(self, app):
        return F.on_glass(self.news.icon(app), app, self.ink)

    # --- what niri says
    def title(self, v):
        app = v.get('app_id') or ''
        name, text = self.news.title(app or 'window'), ' '.join((v.get('title') or '').split())
        for tail in (' - Google Chrome', ' - Chromium', ' — Mozilla Firefox', ' - Visual Studio Code', ' - ' + name, ' — ' + name):
            if text.endswith(tail) and len(text) > len(tail):
                text = text[:-len(tail)]
        return app or 'window', F.shorten(text or name, 15, 900, self.long)

    def read(self):
        """The workspaces of this monitor. True if there is something new to be seen."""
        news = self.news
        spaces = sorted((w for w in news.spaces.values() if w.get('output') == self.bar.output), key=lambda w: w.get('idx', 0))
        if not spaces:
            return False
        here = next((w for w in spaces if w.get('is_active')), spaces[0])
        ids, n = [w['id'] for w in spaces], len(spaces)
        at = ids.index(here['id'])
        inside = {i: [] for i in ids}
        for v in news.windows.values():
            if v.get('workspace_id') in inside and not v.get('is_minimized'):
                inside[v['workspace_id']].append(v)
        self.windows = {v['id']: v for rows in inside.values() for v in rows}
        was, order = (self.current, self.order), [(w['id'], w.get('active_window_id')) for w in spaces]
        layout = tuple((v['id'], v.get('workspace_id'), str(v.get('layout', {}).get('pos_in_scrolling_layout')), *(v.get('layout', {}).get('tile_size') or ())) for v in self.windows.values())
        moved = layout != getattr(self, 'layout', None)
        self.layout = layout
        if moved:
            self.flip = True
        for i in [i for i in self.sheets if i not in inside]:
            del self.sheets[i]
        old = was[0]
        for k, w in enumerate(spaces):
            depth, s = (k - at) % n, self.sheets.get(w['id'])
            if s is None:
                s = self.sheets[w['id']] = Sheet(self, w['id'], depth, self.fresh)
            s.columns = self.columns(inside[w['id']])
            v = self.windows.get(w.get('active_window_id'))
            s.active = v['id'] if v and v.get('workspace_id') == w['id'] else None
            if s.active is None and inside[w['id']]:
                s.active = inside[w['id']][0]['id']
            if s.d.t != depth:
                if self.open.x < .3 and not self.fresh and old in ids and old != here['id']:
                    down = at > ids.index(old)
                    if down and w['id'] == old:
                        s.fly = 0.0                        # it goes up and away, and comes back as the last one
                    elif not down and depth == 0:
                        s.d.snap(0)                        # it comes down from where it went
                        s.y.x, s.y.v = s.up if s.fly is not None else -48.0, 0.0     # it may still be on its way up: then from there
                        s.fly, s.up = None, 0.0
                        s.a.snap(1)
                s.d.t = float(depth)
        self.current, self.order = here['id'], order
        for i in [i for i in self.tiles if i not in self.windows]:
            del self.tiles[i]
        for i in self.windows:
            self.tiles.setdefault(i, Tile())
        if moved:
            for t in self.tiles.values():
                t.wait = 0.0
        self.write()
        for i, t in self.tiles.items():
            t.on.t = float(i == self.sheets[self.current].active)
            if self.fresh:
                t.on.snap(t.on.t)
        self.pictures.forget(self.windows)
        if self.fresh:
            self.w.snap(self.w.t)
            self.fresh = False
        return True

    def columns(self, rows):
        """The windows of a workspace as niri lays them out: [[window, ...] from top to bottom] from left to right; what floats comes last."""
        cols, floats = {}, []
        for v in rows:
            at = (v.get('layout') or {}).get('pos_in_scrolling_layout')
            if at and not v.get('is_floating'):
                cols.setdefault(at[0], []).append((at[1], v['id']))
            else:
                floats.append([v['id']])
        return [[i for _n, i in sorted(col)] for _c, col in sorted(cols.items())] + sorted(floats)

    def write(self):
        """What the sheets say."""
        for s in self.sheets.values():
            front = s.id == self.current
            shown = self.point if front and self.point in self.windows else s.active
            v = self.windows.get(shown)
            app, text = self.title(v) if v else ('', '桌面')
            if front and self.said:
                app, text = '', F.shorten(self.said, 15, 900, max(self.long, 260))
            before, way = getattr(s, 'shown', shown), 0
            if (shown != before or (front and self.said) != getattr(s, 'said', '')) and not self.fresh:
                flat = [i for q in self.order for col in self.sheets[q[0]].columns for i in col]
                way = -1 if before in flat and shown in flat and flat.index(shown) < flat.index(before) else 1
            s.shown = shown
            if front:
                s.said = self.said
            s.words.set(app, text, way)
        # Keep the closed pill width frozen while expanded so hovering different windows never shakes the open stack.
        if not self.open.t and not self.out:
            self.w.t = max(74.0, self.sheets[self.current].words.wide() + 34)

    # --- motion
    def step(self, dt):
        busy = False
        for s in self.sheets.values():
            if s.fly is not None:
                s.fly += dt
                s.up, busy = -52 * ease(s.fly / .23), True
                if s.fly >= .23:
                    s.fly, s.up = None, 0.0
                    s.d.x, s.d.v = s.d.t + .9, 0.0
                    s.a.x = 0.0
            else:
                busy = s.d.step(dt, .003) or busy
            s.a.t = 1.0
            for p in (s.y, s.a, s.aim):
                busy = p.step(dt, .004) or busy
            busy = s.words.step(dt) or busy
        for i, t in self.tiles.items():
            t.over.t = float(self.point == i and self.held is None)
            t.lift.t = float(self.held is not None and self.held[0] == i)
            t.wait = max(0.0, t.wait - dt)
            busy = busy or t.wait > 0
            for p in (t.on, t.over, t.lift) if t.wait else (t.on, t.over, t.x, t.y, t.lift):
                busy = p.step(dt, .004) or busy
        busy = self.w.step(dt) or busy
        return self.open.step(dt, .002) or busy

    def visible_ids(self):
        """Only capture non-minimized windows so livewin never wastes capture sessions."""
        return [i for i, v in self.windows.items() if not v.get('is_minimized')]

    # --- where everything is
    def measure(self):
        """The rows of the open sheets, and how high all of it is (cached across 165Hz frames)."""
        k = self.bar.k
        room_px = self.room
        sh = self.bar.screen_high()
        mkey = (self.layout, len(self.windows), round(room_px, 1), k, sh,
                tuple((s.id, s.id == self.current, tuple(tuple(c) for c in s.columns)) for s in self.sheets.values()))
        if mkey == self._mkey and self._mtops is not None:
            return self._mtops
        room = room_px / k
        sizes = {i: ((v.get('layout') or {}).get('tile_size') or (v.get('layout') or {}).get('window_size') or (1200, 800)) for i, v in self.windows.items()}
        tall = max([sum(sizes[i][1] for i in col) for s in self.sheets.values() for col in s.columns] or [1000])
        full = sum(1 for s in self.sheets.values() if s.columns)
        th = min(THUMB, max(40.0, (sh * .82 - 60 - full * (2 * PAD + APART)) / max(1, full))) / k
        gap, pad = GAP / k, PAD / k
        for s in self.sheets.values():
            scale = th / tall
            wide = sum(max(sizes[i][0] for i in col) * scale for col in s.columns) + gap * max(0, len(s.columns) - 1)
            squeeze = min(1.0, (room - 2 * pad) / wide) if wide else 1.0
            s.rows, x = [], pad
            for col in s.columns:
                w, y = max(sizes[i][0] for i in col) * scale * squeeze, 0.0
                high = sum(sizes[i][1] for i in col) * scale * squeeze
                for i in col:
                    h = sizes[i][1] * scale * squeeze - (gap / 2 if len(col) > 1 else 0)
                    s.rows.append((i, x, y + (th - high) / 2, w - (gap * squeeze - gap if squeeze < 1 else 0), h))
                    y += sizes[i][1] * scale * squeeze
                x += w + gap * squeeze
            s.w = x - gap * squeeze + pad if s.columns else 150.0
        y, tops = TOP, []
        for n, s in enumerate(sorted(self.sheets.values(), key=lambda s: s.d.t)):
            h = (HIGH + 3 if n == 0 else pad) + th + pad if s.columns else HIGH
            tops.append((y, h))
            y += h + APART / k
        self.thumb, self.total = th, y
        self._mkey, self._mtops = mkey, tops
        return tops

    def peep(self):
        """How much of DOWN there is room for: the closed stack ends above the windows, in the free space below the bar."""
        s = self.bar.settings
        return clamp((s.air - .5) / s.zoom / DOWN[-1], 0, 1)

    def boxes(self):
        """[(sheet, x, y, w, h, radius, how far back, how far it has opened)], the one in front first."""
        k0, w, out = clamp(self.open.x, 0, 1.05), self.w.x, []
        tops = self.measure() if k0 > 0 or self.out else None
        n, peep = len(self.sheets), self.peep()
        for s in self.sheets.values():
            d = 0.0 if s.fly is not None else max(0.0, s.d.x)
            a = min(int(d), 1)
            low = mix(DOWN[a], DOWN[a + 1], min(1.0, d - a)) * peep
            ww, y, h, r, e = w - NARROW * min(d, 2.4), TOP + low, HIGH, F.ROUND, 0.0
            if tops:
                i = min(int(d), n - 1)
                j, f = min(i + 1, n - 1), d - int(d)
                e = clamp((k0 - d * .06) / (1 - d * .06) if d < 12 else k0, 0, 1.05)
                ww = mix(ww, max(s.w, w if d < .5 else 0.0), e)
                y, h, r = mix(y, mix(tops[i][0], tops[j][0], f), e), mix(h, mix(tops[i][1], tops[j][1], f), e), mix(F.ROUND, 21.0, clamp(e))
            y += s.up + s.y.x
            s.box = (-ww / 2, y, ww, h)
            out.append((s, -ww / 2, y, ww, h, r, d, e))
        return sorted(out, key=lambda b: (b[0].fly is None, b[6]))

    def shapes(self, boxes, melt=None):
        """The same as niri wants it: what is hidden behind the first three is left out while it is closed."""
        moving = clamp(abs(self.open.v) / 2.5)
        reach = 2.0 + 24.0 * moving if melt is None else melt
        return [(x, y, w, h, r, reach) for s, x, y, w, h, r, d, e in boxes if s.a.x > .15 and (d < 2.5 or e > .02)][:8]

    # --- drawing
    def paint(self, snap, scale, boxes=None, fill_solid=False):
        boxes = boxes or self.boxes()
        light, accent = self.light, self.bar.settings.colors['accent']
        surface_col = rgba(self.bar.settings.colors['surface']) if fill_solid else None
        above, rows, self.loose = -99.0, [], []
        for box in boxes:                                  # nothing shines through from below: the glass itself is not ours
            rows.append((box, above))
            above = max(above, box[2] + box[4])
        for (s, x, y, w, h, r, d, e), top in reversed(rows):
            seen = clamp(s.a.x) * (clamp(3.0 - d) if e < .02 else 1.0)
            if seen <= .01 or w < 2 or y + h < -2:
                continue
            shape, area, closed = rounded(x, y, w, h, r), rect(x, y, w, h), 1 - clamp(e)
            hidden = top > y + .5
            # Opaque solid sheets paint back-to-front so front sheets naturally occlude back sheets with zero offscreen FBO masks.
            mask = hidden and not fill_solid
            if mask:                                       # only what looks out from behind those in front of it
                snap.push_mask(Gsk.MaskMode.INVERTED_ALPHA)
                for (_s, x2, y2, w2, h2, r2, d2, _e), _t in rows:
                    if d2 < d and y2 + h2 > y:
                        snap.push_rounded_clip(rounded(x2, y2, w2, h2, r2))
                        snap.append_color(rgba('#000000', 1), rect(x2, y2, w2, h2))
                        snap.pop()
                snap.pop()
            if seen < .995:
                snap.push_opacity(seen)
            if fill_solid:
                if e > .02:
                    snap.append_outset_shadow(shape, rgba('#000000', round(.26 * clamp(e), 3)), 0, 4, 0, 10)
                snap.push_rounded_clip(shape)
                snap.append_color(surface_col, area)
                snap.pop()
            if d > .01 and closed > .01:
                snap.push_rounded_clip(shape)
                snap.append_color(rgba('#46558a' if light else '#96a5d2', round(min(d, 2) * (.13 if light else .10) * closed, 3)), area)
                snap.pop()
            if d < 2 and closed > .01 and len(boxes) > 1:                      # its shadow on the next one
                snap.append_outset_shadow(shape, rgba('#000000', round(.30 * closed, 3)), 0, 1, 0, 3)
            line = rgba('#ffffff', round((.75 if light else .20) * (.35 + .65 * closed), 3))
            snap.append_border(shape, [1 / self.bar.k] * 4, [line] * 4)
            if s.aim.x > .01:
                snap.append_border(shape, [2.4] * 4, [rgba(accent, round(clamp(s.aim.x), 3))] * 4)
            if mask and e < .02 and d < 1:
                snap.push_clip(rect(x, top, w, 900))
            said = clamp(1 - d * 1.3)
            if said > .01:
                snap.push_rounded_clip(shape)
                if said < .995:
                    snap.push_opacity(said)
                s.words.draw(snap, y + 15.6, scale)
                self.ticks(snap, s, y + 27.6, 1 - ease(e * 2.5))
                if said < .995:
                    snap.pop()
                snap.pop()
            if mask and e < .02 and d < 1:
                snap.pop()
            if e > .02:
                self.windows_of(snap, s, x, y, w, h, d, e, scale)
            if seen < .995:
                snap.pop()
            if mask:
                snap.pop()
        self.flip = False
        for i, t, k in self.loose:
            self.tile(snap, i, t, *t.place, k, scale, 1 + .06 * t.lift.x)
        if self.held is not None:
            self.carried(snap, scale)

    def ticks(self, snap, s, y, seen):
        """The columns of this workspace, very small; blue is where you are."""
        if seen <= .01 or not s.columns or s.id == self.current and self.said:
            return
        sizes = []
        for col in s.columns:
            size = (self.windows.get(col[0], {}).get('layout') or {}).get('tile_size') or (900, 1)
            sizes.append(max(4.0, min(14.0, 14.0 * size[0] / self.bar.screen[0])))
        k = min(1.0, (self.w.x - 40) / (sum(sizes) + 3 * len(sizes)))
        x = -(sum(sizes) + 3 * (len(sizes) - 1)) * k / 2
        for col, w in zip(s.columns, sizes):
            on = max([self.tiles[i].on.x if i in self.tiles else 0 for i in col] if s.id == self.current else [float(s.active in col)])
            color, area = rgba(self.bar.settings.colors['accent'] if on > .5 else self.ink, round(seen * mix(.32, 1, clamp(on)), 3)), (x, y, max(1.5, w * k), 2.6)
            snap.push_rounded_clip(rounded(*area, 1.3))
            snap.append_color(color, rect(*area))
            snap.pop()
            x += (w + 3) * k

    def windows_of(self, snap, s, x, y, w, h, d, e, scale):
        front = clamp(1 - d)
        top = y + mix(PAD / self.bar.k, HIGH + 3, front)
        left = x + (w - s.w) / 2
        if not s.columns:
            if d > .5:
                k = ease((e - .5) * 2)
                if k > .01:
                    snap.push_opacity(k)
                    put(snap, F.text('空工作区', 12.5, 700, self.bar.settings.colors['soft']), 0, y + h / 2, scale)
                    snap.pop()
            return
        snap.push_rounded_clip(rounded(x, y, w, h, 21.0))
        for n, (i, tx, ty, tw, th) in enumerate(s.rows):
            k = ease((e - .24 - .045 * min(n, 6)) / .5)
            t = self.tiles.get(i)
            if k <= .01 or t is None:
                continue
            place = (left + tx, top + ty)
            if self.flip and t.place is not None and self.open.x > .5:          # it has got another place: it travels there
                t.x.x, t.y.x = t.place[0] - place[0], t.place[1] - place[1]
            t.place = (place[0] + t.x.x, place[1] + t.y.x, tw, th)
            if self.held is not None and self.held[0] == i:
                continue
            if t.free:
                t.free = abs(t.x.x) + abs(t.y.x) > 1.5 or t.lift.x > .05
                self.loose.append((i, t, k))
                continue
            self.tile(snap, i, t, *t.place, k, scale)
        snap.pop()

    def tile(self, snap, i, t, x, y, w, h, k, scale, grow=1.0):
        size = mix(.84, 1, k) * grow
        snap.save()
        snap.translate(point(x + w / 2, y + h / 2 - (1 - k) * 20))
        snap.scale(size, size)
        snap.translate(point(-w / 2, -h / 2))
        if k < .995:
            snap.push_opacity(k)
        area, shape = rect(0, 0, w, h), rounded(0, 0, w, h, 7.5)
        if grow > 1.001:
            snap.append_outset_shadow(shape, rgba('#000000', .45), 0, 8, 0, 22)
        snap.push_rounded_clip(shape)
        seen = self.pictures.seen.get(i)
        if seen is not None:
            snap.append_scaled_texture(seen, Gsk.ScalingFilter.LINEAR, area)
        else:
            snap.append_color(rgba('#ffffff' if self.light else '#2a2d3a', .8), area)
            v = self.windows.get(i)
            if v:
                put(snap, self.icon(v.get('app_id') or 'window'), w / 2, h / 2, scale)
        snap.pop()
        snap.append_border(shape, [.8] * 4, [rgba('#000000' if self.light else '#ffffff', .13)] * 4)
        for on, color, far, thick in ((t.on.x, self.bar.settings.colors['accent'], 3.2, 2.8), (t.over.x * (1 - t.on.x), self.ink, 2.8, 1.8)):
            if on > .01:
                snap.append_border(rounded(-far, -far, w + 2 * far, h + 2 * far, 7.5 + far), [thick] * 4, [rgba(color, round(clamp(on), 3))] * 4)
        if k < .995:
            snap.pop()
        snap.restore()

    def carried(self, snap, scale):
        i, dx, dy, x, y = self.held
        t = self.tiles.get(i)
        if t is None or t.place is None:
            return
        t.place = (x - dx, y - dy, *t.place[2:])
        self.tile(snap, i, t, *t.place, 1.0, scale, 1 + .06 * t.lift.x)

    # --- the pointer; x, y as everything here
    def hit(self, x, y):
        """('window', id), ('space', id), ('head', id) or None."""
        for s in sorted(self.sheets.values(), key=lambda s: s.d.t):
            if s.box and s.box[0] <= x <= s.box[0] + s.box[2] and s.box[1] - 4 <= y <= s.box[1] + s.box[3] + 5:
                best = None
                for i, *_ in s.rows:
                    p = self.tiles[i].place if i in self.tiles else None
                    if p and p[0] - 5 <= x <= p[0] + p[2] + 5 and p[1] - 4 <= y <= p[1] + p[3] + 4:
                        dist = abs(x - (p[0] + p[2] / 2)) + abs(y - (p[1] + p[3] / 2))
                        if best is None or dist < best[0]:
                            best = (dist, i)
                if best is not None:
                    return 'window', best[1]
                return ('head' if s.id == self.current else 'space'), s.id
        return None

    def look_at(self, window):
        if window != self.point:
            self.point = window
            self.write()
            self.wake()

    def wake(self):
        if self.window is not None and self.out:
            self.window.wake()
        else:
            for one in self.bar.parts.get('center', ()):
                if getattr(one, 'deck', None) is self:
                    one.move_on()

    # --- opening and closing
    @property
    def room(self):
        """How wide it may become (pixels): between its neighbours (anchored while open to avoid layout jitter)."""
        if self._anchor_room is not None and (self.open.t or self.out):
            return self._anchor_room
        edges, half = self.bar.fuse.edges, self.bar.get_width() / 2
        k = self.bar.k
        left = edges.get(('start', 0), [None, Sp(0, 1, 1)])[1].t * k
        right = edges.get(('end', 0), [Sp(2 * half / k, 1, 1)])[0].t * k
        mid = self.middle * k
        return max(520.0, 2 * min(mid - left, right - mid) - 24)

    @property
    def middle(self):
        if self._anchor_mid is not None and (self.open.t or self.out):
            return self._anchor_mid
        one = next((v for v in self.bar.parts.get('center', ()) if getattr(v, 'deck', None) is self), None)
        return one.x + one.w / 2 if one is not None else self.bar.get_width() / 2 / self.bar.k

    def soon(self, ms=DWELL):
        self.never()
        if not self.shut_off and not self.open.t:
            self.timer = GLib.timeout_add(max(1, ms), self.now)

    def never(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def now(self):
        self.timer = 0
        if self.open.t or self.bar.edit or not self.sheets:
            return False
        self.read()
        self._anchor_mid = None
        self._anchor_room = None
        self._anchor_mid = self.middle
        self._anchor_room = self.room
        self.open.t = 1.0
        if self.window is None:
            self.window = Sheets(self)
        self.window.appear()
        return False

    def close(self, stay=False):
        """stay: the pointer is still on it; it has to leave before it opens again."""
        self.never()
        self.shut_off, self.held = stay, None
        for s in self.sheets.values():
            s.aim.t = 0.0
        if self.open.t:
            self.open.t = 0.0
            self.look_at(None)
            if self.window is not None:
                self.window.closing()
        self.wake()

    def stop(self):
        self.never()
        self.pictures.stop()
        if self.window is not None:
            self.window.end()
            self.window = None


# ------------------------------------------------------------------ the window that shows it while it is open
class Sheets:
    def __init__(self, deck):
        self.deck, self.lens, self.lent, self.tick, self.last, self.first, self.going, self.region = deck, None, (), 0, None, True, 0, None
        self.inside, self.leaving, self.read_at, self.warm_id, self.tuned = False, 0, 0.0, 0, False
        bar = deck.bar
        self.top = Gtk.Window(decorated=False, title='archipel windows')
        self.top.add_css_class('archipel')
        LS.init_for_window(self.top)
        LS.set_namespace(self.top, 'archipel-deck')
        LS.set_monitor(self.top, next((m for m in bar.host.monitors if (m.get_connector() or 'default') == bar.output), None))
        LS.set_layer(self.top, LS.Layer.OVERLAY)
        for edge in (LS.Edge.TOP, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(self.top, edge, True)
        LS.set_exclusive_zone(self.top, -1)
        LS.set_keyboard_mode(self.top, LS.KeyboardMode.NONE)
        self.field = Field(self)
        self.top.set_child(self.field)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.moved(x, y))
        motion.connect('motion', lambda _c, x, y: self.moved(x, y))
        motion.connect('leave', lambda _c: self.left())
        self.field.add_controller(motion)
        self.motion = motion
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self.taken)
        drag.connect('drag-update', self.carried)
        drag.connect('drag-end', self.dropped)
        self.field.add_controller(drag)
        rclick = Gtk.GestureClick(button=3)
        rclick.connect('pressed', self.right_clicked)
        self.field.add_controller(rclick)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect('scroll', self.scrolled)
        self.field.add_controller(wheel)
        self.sum = 0.0

    def units(self, x, y):
        bar = self.deck.bar
        return x / bar.k - self.deck.middle, (y - bar.off) / bar.k

    def appear(self):
        d = self.deck
        if self.going:
            GLib.source_remove(self.going)
            self.going = 0
        if self.warm_id:
            GLib.source_remove(self.warm_id)
            self.warm_id = 0
        vis = d.visible_ids()
        if d.pictures.proc is not None or not vis or not all(i in d.pictures.seen for i in vis):
            d.pictures.want(vis)
        else:
            # All thumbnails are already cached: let the 165Hz opening spring run with zero capture contention.
            def start_live():
                self.warm_id = 0
                if d.open.t:
                    d.pictures.want(d.visible_ids())
                return False
            self.warm_id = GLib.timeout_add(180, start_live)
        d.measure()
        self.field.high = max(self.field.high if self.top.get_mapped() else 0, math.ceil(d.total * d.bar.k + d.bar.off + 46))
        self.field.queue_resize()
        self.top.set_default_size(-1, self.field.high)
        if not self.top.get_mapped():
            self.first, self.region, self.inside, self.lent, self.tuned = True, None, False, (), False
            self.top.present()
        elif not d.out:                                    # it was about to go: it takes over again with its next picture
            self.first = True
        self.reach()
        self.wake()
        GLib.timeout_add(420, lambda: (None if self.inside or not d.open.t else d.close()) or False)      # the pointer had gone already

    def reach(self):
        """The part of the window that takes the pointer: the sheets as they are going to be."""
        surface, d = self.top.get_surface(), self.deck
        if surface is None:
            return
        import cairo
        k, mid = d.bar.k, d.middle
        if d.open.t:
            wide = max([s.w for s in d.sheets.values()] + [d.w.t]) + 16
            want = (int((mid - wide / 2) * k), 0, int(wide * k), int(d.total * k + d.bar.off + 4))
        else:
            want = (0, 0, 0, 0)
        if want != self.region:
            self.region = want
            surface.set_input_region(cairo.Region(cairo.RectangleInt(*want)))

    def wake(self):
        if not self.tick and self.top.get_mapped():
            self.last = None
            self.tick = self.field.add_tick_callback(self.step)
        self.field.queue_draw()

    def step(self, _w, clock):
        """While it is there it looks for new pictures of the windows; it draws only when something is new or moves."""
        d, t = self.deck, clock.get_frame_time() / 1e6
        dt = min(.05, t - self.last) if self.last is not None else 1 / 60
        self.last = t
        if t - self.read_at > .5 and d.open.t and not self.warm_id:
            self.read_at = t
            d.pictures.want(d.visible_ids())
        busy = d.step(dt) if d.out else True
        if not d.out:
            self.first = True                              # whatever happened: the next picture settles who shows it
        # Avoid uploading heavy livewin textures during the fast 165Hz open/close spring burst when cache exists.
        fast = abs(d.open.v) > .45
        got = False if (fast and d.pictures.seen) else d.pictures.look(budget=1 if fast else 4, min_gap=.10 if fast else .07)
        if got or busy:
            self.field.queue_draw()
        if d.out and not d.open.t and d.open.x < .004 and abs(d.open.v) < .05:
            self.vanish()
            return False
        return True

    def painted(self):
        """Its first picture is on its way: from here on the bar leaves this place empty."""
        d = self.deck
        if self.first:
            self.first, d.out = False, True
            self.reach()
            GLib.idle_add(lambda: d.bar.queue_draw() or False)

    def closing(self):
        self.reach()
        self.wake()

    def vanish(self):
        d = self.deck
        self.tick = 0
        if self.warm_id:
            GLib.source_remove(self.warm_id)
            self.warm_id = 0
        d.open.snap(0)
        d.out = False
        d._anchor_mid = None
        d._anchor_room = None
        d.write()
        d.pictures.stop_later(8000)
        d.wake()                                           # the bar shows it again, and a moment later this window goes
        self.going = GLib.timeout_add(60, self.gone)

    def unglass(self):
        if self.lens and self.lent:
            P.glass().lens_unset(self.lens)
        self.lent, self.tuned = (), False

    def gone(self):
        self.going = 0
        self.unglass()
        self.top.set_visible(False)
        return False

    def end(self):
        if self.tick:
            self.field.remove_tick_callback(self.tick)
            self.tick = 0
        for t in (self.going, self.leaving, self.warm_id):
            if t:
                GLib.source_remove(t)
        self.going = self.leaving = self.warm_id = 0
        self.unglass()
        self.top.destroy()

    # --- the glass, lent to the bar (only for translucent liquid glass; solid themes render directly with zero Kawase blur)
    def glass(self, boxes):
        d, bar = self.deck, self.deck.bar
        surface = self.top.get_surface()
        if surface is None or not P.melts() or bar.settings.glass not in ('light', 'dark'):
            self.unglass()
            return False
        lib, six, k = P.glass(), c.c_double * 6, bar.k
        mid = d.middle
        shapes = tuple(
            (round((x + mid) * k * 4) / 4, round((y * k + bar.off) * 4) / 4,
             round(w * k * 4) / 4, round(h * k * 4) / 4, round(r * k * 4) / 4, round(m * k * 4) / 4)
            for x, y, w, h, r, m in d.shapes(boxes)
        )
        if not shapes:
            self.unglass()
            return False
        if shapes == self.lent:
            return True
        self.lens = self.lens or lib.lens_new()
        light, smoke, edge, tune = P.clay(bar.settings.glass)
        l, t = min(s[0] for s in shapes), min(s[1] for s in shapes)
        r, b = max(s[0] + s[2] for s in shapes), max(s[1] + s[3] for s in shapes)
        if not lib.lens_set(self.lens, hash(surface), (c.c_double * 13)(l, t, r - l, b - t, 17, 1, light, smoke, 1, edge, 0, 0, 0), 0.0, 1, 1):
            return False
        if not self.tuned:
            lib.lens_tune(self.lens, (c.c_double * 8)(*tune))
            self.tuned = True
        for i in range(max(len(shapes), len(self.lent))):
            lib.lens_shape(self.lens, i, 1, six(*(shapes[i] if i < len(shapes) else (0,) * 6)))
        lib.lens_lend(self.lens, 1)
        self.lent = shapes
        return True

    # --- the pointer
    def moved(self, x, y):
        d = self.deck
        if not d.open.t:
            return
        self.inside = True
        if self.leaving:
            GLib.source_remove(self.leaving)
            self.leaving = 0
        if d.held is None and d.open.x > .45:
            at = d.hit(*self.units(x, y))
            d.look_at(at[1] if at and at[0] == 'window' else None)

    def left(self):
        self.inside = False
        if not self.leaving and self.deck.held is None and self.deck.open.t:
            self.leaving = GLib.timeout_add(LINGER, self.really)

    def really(self):
        self.leaving = 0
        if not self.inside:
            self.deck.close()
        return False

    def taken(self, gesture, x, y):
        self.start, self.moving = self.deck.hit(*self.units(x, y)), False

    def carried(self, gesture, dx, dy):
        d = self.deck
        if not self.moving and self.start and self.start[0] == 'window' and math.hypot(dx, dy) > 7:
            self.moving = True
        if not self.moving or self.start[1] not in d.tiles:
            return
        _ok, x0, y0 = gesture.get_start_point()
        x, y = self.units(x0 + dx, y0 + dy)
        if d.held is None:
            sx, sy = self.units(x0, y0)
            place = d.tiles[self.start[1]].place
            d.held = [self.start[1], sx - place[0], sy - place[1], x, y]
        d.held[3:] = [x, y]
        over = self.space_at(x, y)
        for s in d.sheets.values():
            s.aim.t = float(s.id == over and over != d.windows.get(self.start[1], {}).get('workspace_id'))
        d.wake()

    def space_at(self, x, y):
        d = self.deck
        rows = [s for s in d.sheets.values() if s.box and s.box[1] - 5 <= y <= s.box[1] + s.box[3] + 5]
        return min(rows, key=lambda s: abs(s.box[1] + s.box[3] / 2 - y)).id if rows else None

    def dropped(self, gesture, dx, dy):
        d = self.deck
        if self.moving:
            held, d.held = d.held, None
            for s in d.sheets.values():
                s.aim.t = 0.0
            if held is not None and held[0] in d.windows:
                i, t = held[0], d.tiles[held[0]]
                over = self.space_at(held[3], held[4])
                home = next((s for s in d.sheets.values() if any(r[0] == i for r in s.rows)), None)
                if home is not None:                       # it glides from the hand to its place, the old one or a new one
                    row = next(r for r in home.rows if r[0] == i)
                    front = home.id == d.current
                    px, py = home.box[0] + (home.box[2] - home.w) / 2 + row[1], home.box[1] + (HIGH + 3 if front else PAD / d.bar.k) + row[2]
                    t.free = True
                    t.x.x, t.y.x = held[3] - held[1] - px, held[4] - held[2] - py
                if over is not None and over != d.windows[i].get('workspace_id'):
                    t.wait = .3
                    d.news.act(MoveWindowToWorkspace=dict(window_id=i, reference=dict(Id=over), focus=False))
            self.moving = False
            if not self.motion.contains_pointer():
                self.left()
            d.wake()
            return
        at = self.start
        if at is None:
            return
        if at[0] == 'window':
            d.news.act(FocusWindow=dict(id=at[1]))
            d.close(stay=False)
        elif at[0] == 'space':
            d.news.act(FocusWorkspace=dict(reference=dict(Id=at[1])))
            d.close(stay=False)
        else:
            d.close(stay=True)

    def right_clicked(self, _gesture, _n, _x, _y):
        from components.base import toggle_control
        self.deck.close(stay=True)
        toggle_control(self.deck.bar.output)

    def scrolled(self, controller, dx, dy):
        smooth = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        side = abs(dx) > abs(dy)
        self.sum += dx if side else dy
        if abs(self.sum) >= (40 if smooth else 1):
            down, self.sum = self.sum > 0, 0.0
            self.deck.news.act(**({('FocusColumnRight' if down else 'FocusColumnLeft'): {}} if side else {('FocusWorkspaceDown' if down else 'FocusWorkspaceUp'): {}}))
        return True


class Field(Gtk.Widget):
    __gtype_name__ = 'DeskDeck'

    def __init__(self, sheets):
        super().__init__(hexpand=True, vexpand=True)
        self.sheets, self.high = sheets, 100

    def do_measure(self, orientation, _for):
        n = self.high if orientation == Gtk.Orientation.VERTICAL else 100
        return n, n, -1, -1

    def do_snapshot(self, snap):
        s = self.sheets
        d, bar = s.deck, s.deck.bar
        surface = s.top.get_surface()
        scale = (surface.get_scale() if surface else 1.0) * bar.k
        boxes = d.boxes()
        solid = bar.settings.glass in ('black', 'white', 'material')
        if solid:
            s.unglass()
        elif not s.glass(boxes):
            snap.save()
            self.go(snap, bar, d, scale)
            for x, y, w, h, r, _m in d.shapes(boxes):
                snap.push_rounded_clip(rounded(x, y, w, h, r))
                snap.append_color(rgba('#f7f8fc' if d.light else '#15161c', P.VEIL + .05), rect(x, y, w, h))
                snap.pop()
            snap.restore()
        snap.save()
        self.go(snap, bar, d, scale)
        d.paint(snap, scale, boxes, fill_solid=solid)
        snap.restore()
        s.painted()

    @staticmethod
    def go(snap, bar, d, scale):
        snap.translate(point(0, bar.off))
        snap.scale(bar.k, bar.k)
        snap.translate(point(round(d.middle * scale) / scale, 0))
