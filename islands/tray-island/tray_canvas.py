#!/usr/bin/env python3
"""Tray island bar capsule: a chevron that turns when the island is open, apps pinned from the island (pinned.json,
written by tray_island.py), and the input-method indicator. Cell positions go to status.json for widget.luau."""
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import sys as _sys
_sys.path.append(str(Path(__file__).resolve().parents[2] / 'islands/kit'))
from live import Bus, input_method, vol  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cairo  # noqa: E402

from spring import Spring, clamp  # noqa: E402
from stream_server import serve  # noqa: E402

STATE = Path((os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local/state'))) / 'tray-island'
import sys as _s;_s.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'kit'))
from pix import SCALE,follow,dots  # noqa: E402
W, H = 38, 28              # W: width with no pinned apps
CHEV_X, IME_X = 9.0, 29.0       # same footprint as Noctalia's own tray capsule; the chevron never moves (the island
                                # finds this capsule by it), pinned icons go between it and the input method
PIN_W, PIN_ICON, MAX_PINS = 24.0, 17.0, 8
MAX_W = int(W + PIN_W * MAX_PINS)
IME_NAMES = {'keyboard-us': '英', 'pinyin': '中'}


def read_json(p):
    try:
        v = json.loads(Path(p).read_text())
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def rgb(h, fb):
    try:
        return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except (TypeError, ValueError):
        return fb


class Tray:
    def __init__(self):
        STATE.mkdir(parents=True, exist_ok=True)
        self.input, self.input_t, self.alive_t = {}, 0.0, 0.0
        self.is_open = False
        self.turn = Spring(0, omega=22, zeta=.62)
        self.hov, self.press = {}, {}
        self.pins, self.pin_icons, self.pins_v, self.pins_t = [], {}, None, 0.0
        self.w = W
        self.cells = []
        self._layout()
        self.ime = '中'
        self.ime_flip = Spring(1, omega=26, zeta=.6)
        self._last_status = 0.0
        self.marker = None
        threading.Thread(target=self._ime_loop, daemon=True).start()

    def _ime_loop(self):
        bus = Bus()
        while True:
            try:
                out = input_method(bus)
                label = IME_NAMES.get(out, '中' if out and not out.startswith('keyboard') else '英')
                if label != self.ime:
                    self.ime = label
                    self.ime_flip.x, self.ime_flip.v, self.ime_flip.t = 0.0, 0.0, 1.0
            except (OSError, ImportError):
                pass
            time.sleep(.25)

    def _sp(self, store, key, omega, zeta):
        sp = store.get(key)
        if sp is None:
            sp = store[key] = Spring(0, omega=omega, zeta=zeta)
        return sp

    def _layout(self):
        """Cells left to right: (key, centre x, half width). Keys: 'chev', 'ime', or 'pin:<item key>'."""
        cells = [('chev', CHEV_X, 10.0)]
        x = CHEV_X + 10.0
        for p in self.pins:
            cells.append(('pin:' + p['key'], x + PIN_W / 2, PIN_W / 2))
            x += PIN_W
        cells.append(('ime', x + (IME_X - CHEV_X - 10.0), 10.0))
        self.cells = cells
        self.w = int(round(x - (CHEV_X + 10.0))) + W

    def _load_pins(self):
        d = read_json(STATE / 'pinned.json')
        if d.get('v') == self.pins_v:
            return False
        self.pins_v = d.get('v')
        pins = [p for p in d.get('items', []) if isinstance(p, dict) and p.get('key')][:MAX_PINS]
        icons = {}
        for p in pins:
            try:
                icons[p['key']] = cairo.ImageSurface.create_from_png(p['png']) if p.get('png') else None
            except (OSError, cairo.Error, MemoryError):
                icons[p['key']] = None
        self.pins, self.pin_icons = pins, icons
        self._layout()
        return True

    def step(self, delta, now):
        mono = time.monotonic()
        changed = False
        if mono - self.pins_t > .25:
            self.pins_t = mono
            changed = self._load_pins()
        if mono - self.input_t > .03:
            self.input_t = mono
            self.input = read_json(vol(STATE / 'input.json'))
        if mono - self.alive_t > .08:
            self.alive_t = mono
            self.is_open = bool(read_json(vol(STATE / 'island-alive.json')).get('open'))
        hx = self.input.get('x') if self.input.get('hovered') else None
        cell = self.cell_at(hx * self.w) if hx is not None else None
        for key, _, _ in self.cells:
            self._sp(self.hov, key, 24, .8).t = 1.0 if cell == key else 0.0
        cmd = self.input.get('press')
        if cmd and cmd != getattr(self, '_press_seen', None):
            self._press_seen = cmd
            key = str(self.input.get('press_cell') or ('chev' if str(cmd).startswith('c') else 'ime'))
            sp = self._sp(self.press, key, 30, .55)
            sp.x = 1.0
            sp.t = 0.0
        self.turn.t = 1.0 if self.is_open else 0.0
        moving = changed
        for sp in [self.turn, self.ime_flip] + list(self.hov.values()) + list(self.press.values()):
            sp.step(delta)
            moving = moving or not sp.settled
        return moving

    def cell_at(self, x):
        for key, cx, half in self.cells:
            if cx - half <= x < cx + half:
                return key
        return None

    def paint(self):
        text = rgb(self.input.get('text'), (.91, .91, .9))
        Wd = self.w
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, dots(Wd), dots(H))
        c = cairo.Context(surf)
        c.scale(SCALE, SCALE)
        # hover discs
        for key, cx, half in self.cells:
            h = clamp(self.hov[key].x) if key in self.hov else 0.0
            if h > .01:
                c.arc(cx, H / 2, 9.0 if not key.startswith('pin:') else 11.0, 0, math.tau)
                c.set_source_rgba(*text, .12 * h)
                c.fill()
        # pinned apps
        for key, cx, half in self.cells:
            if not key.startswith('pin:'):
                continue
            pk = key[4:]
            ps = 1 - .14 * (self.press[key].x if key in self.press else 0.0)
            icon = self.pin_icons.get(pk)
            c.save()
            c.translate(cx, H / 2)
            c.scale(ps, ps)
            if icon is not None:
                k = PIN_ICON / max(icon.get_width(), icon.get_height())
                c.scale(k, k)
                c.set_source_surface(icon, -icon.get_width() / 2, -icon.get_height() / 2)
                c.get_source().set_filter(cairo.FILTER_GOOD)
                c.paint()
            else:
                title = next((p.get('title') or '?' for p in self.pins if p['key'] == pk), '?')
                c.select_font_face('Noto Sans CJK SC', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                c.set_font_size(12)
                ext = c.text_extents(title[:1].upper())
                c.set_source_rgba(*text, .9)
                c.move_to(-ext.width / 2 - ext.x_bearing, -ext.height / 2 - ext.y_bearing)
                c.show_text(title[:1].upper())
            c.restore()
            if any(p['key'] == pk and p.get('attention') for p in self.pins):
                c.arc(cx + 7, H / 2 - 7, 2.6, 0, math.tau)
                c.set_source_rgba(1.0, .55, .36, 1)
                c.fill()
        # dropdown arrow (turns over when the island is open). It is drawn in the marker colour -- the icon colour
        # with two channels off by 1/255, invisible to the eye -- so the island can find this capsule on screen.
        mk = (max(0, round(text[0] * 255) - 1), max(0, round(text[1] * 255) - 1), round(text[2] * 255))
        self.marker = mk
        pr = self.press['chev'].x if 'chev' in self.press else 0.0
        c.save()
        c.translate(CHEV_X, H / 2 + .2)
        c.rotate(math.pi * self.turn.x)
        s = 1 - .12 * pr
        c.scale(s, s)
        c.set_source_rgb(mk[0] / 255, mk[1] / 255, mk[2] / 255)
        c.set_line_join(1)
        c.set_line_width(1.6)
        c.move_to(-3.4, -1.8)
        c.line_to(3.4, -1.8)
        c.line_to(0, 1.8)
        c.close_path()
        c.fill_preserve()
        c.stroke()
        c.restore()
        # input method
        c.save()
        c.translate(self.cells[-1][1], H / 2)
        k = clamp(self.ime_flip.x, 0, 1.2)
        c.scale(1, max(.05, k))
        ps = 1 - .1 * (self.press['ime'].x if 'ime' in self.press else 0.0)
        c.scale(ps, ps)
        c.select_font_face('Noto Sans CJK SC', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(13)
        ext = c.text_extents(self.ime)
        c.set_source_rgba(*text, 1)
        c.move_to(-ext.width / 2 - ext.x_bearing, -ext.height / 2 - ext.y_bearing)
        c.show_text(self.ime)
        c.restore()
        raw = memoryview(surf.get_data()).cast('B')
        out = bytearray(raw)
        out[0::4] = raw[2::4]
        out[2::4] = raw[0::4]
        t = time.time()
        cells = [dict(key=k, x0=round(cx - hw, 2), x1=round(cx + hw, 2),
                      title=next((p.get('title', '') for p in self.pins if 'pin:' + p['key'] == k), ''))
                 for k, cx, hw in self.cells]
        if t - self._last_status > .5 or cells != getattr(self, '_cells_sent', None):
            self._last_status = t
            self._cells_sent = cells
            tmp = vol(STATE / 'status.tmp')
            tmp.write_text(json.dumps(dict(updated=t, width=Wd, cells=cells, marker=list(mk), marker_x=7.4,
                                           tooltip='托盘 · 点 ∨ 展开'), ensure_ascii=False))
            os.replace(tmp, vol(STATE / 'status.json'))
        return Wd, bytes(out)


if __name__ == '__main__':
    serve(Tray, STATE, 'canvas', MAX_W, H, headless=True)
