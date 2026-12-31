#!/usr/bin/env python3
"""Status island: Bluetooth / Wi-Fi / volume / brightness in one dynamic island that grows out of the capsule.

Opens on the cell you clicked; the four tabs at the top switch pages and the island morphs to each page's size.
Commands arrive in ~/.local/state/status-capsule/island-cmd.json (written by widget.luau).
"""
import fcntl
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
import sys as _sys
_sys.path.append(str(Path(__file__).resolve().parents[2] / 'islands/kit'))
from live import Bus as LiveBus, awake, bluetooth as live_bt, framed, on_change, through, vol, wifi as live_wifi  # noqa: E402

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if 'gi.repository.Gtk4LayerShell' not in sys.modules and _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    _env.setdefault('GSK_RENDERER', 'gl')
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[2] / 'islands/kit/run.py')] + sys.argv, _env)
os.environ.setdefault('GSK_RENDERER', 'gl')

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'clock-island'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'notifd'))

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
import light as LIGHT  # noqa: E402
from clock_island import dl, ease_back, ctext, live  # noqa: E402
from gfx import THEME, Spring, clamp, lerp, rrect  # noqa: E402

STATE = Path((os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local/state'))) / 'status-capsule'
BLACK = (.012, .012, .018)
CAP_H, CAP_Y = 26.0, 7.0
CANVAS_IN_CAPSULE = 9.3          # the capsule canvas starts this far inside the capsule
WIN_W, WIN_H = 520, 640
PAGES = ('bluetooth', 'wifi', 'volume', 'brightness')
PAGE_W = {'bluetooth': 348.0, 'wifi': 348.0, 'volume': 372.0, 'brightness': 372.0}
TAB_LABEL = {'bluetooth': '蓝牙', 'wifi': 'Wi-Fi', 'volume': '音量', 'brightness': '亮度'}
ROW_H = 52.0
MIC_ROWS = 2
APP_ROW_H = 64.0   # per-app volume rows in the "应用音量" sub-page
APP_ROWS = 5       # visible before the list scrolls
APP_TOP = 122.0
UI = 0.84          # the whole island is drawn at this scale (content is laid out at 1.0)


def read_json(p):
    try:
        v = json.loads(Path(p).read_text())
        return v if isinstance(v, (dict, list)) else {}
    except (OSError, ValueError):
        return {}


def run(cmd, timeout=6, shell=False):
    try:
        r = subprocess.run(cmd, shell=shell, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError):
        return 1, '', ''


def spawn(cmd):
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=p.wait, daemon=True).start()
    except OSError:
        pass


def notify(title, body):
    spawn(['notify-send', '-a', '状态', '-i', 'dialog-warning', title, body])


# ---------------------------------------------------------------------- icons
def draw_bt_icon(cr, cx, cy, s, col):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col)
    cr.set_line_width(max(1.4, s * .13))
    cr.set_line_cap(1)
    cr.set_line_join(1)
    cr.move_to(-s * .3, -s * .28)
    cr.line_to(s * .3, s * .3)
    cr.line_to(0, s * .56)
    cr.line_to(0, -s * .56)
    cr.line_to(s * .3, -s * .3)
    cr.line_to(-s * .3, s * .28)
    cr.stroke()
    cr.restore()


def draw_wifi_icon(cr, cx, cy, s, col, level=3):
    cr.save()
    cr.translate(cx, cy + s * .32)
    cr.set_source_rgba(*col)
    cr.set_line_cap(1)
    cr.set_line_width(max(1.4, s * .13))
    for i, r in enumerate((.3, .62, .94)):
        cr.set_source_rgba(*col[:3], col[3] * (1.0 if i < level else .25))
        cr.new_path()
        cr.arc(0, 0, s * r, -math.radians(130), -math.radians(50))
        cr.stroke()
    cr.set_source_rgba(*col)
    cr.arc(0, 0, s * .08, 0, math.tau)
    cr.fill()
    cr.restore()


def draw_vol_icon(cr, cx, cy, s, col, level, muted=False):
    cr.save()
    cr.translate(cx - s * .18, cy)
    cr.set_source_rgba(*col[:3], col[3] * (.55 if muted else 1))
    cr.move_to(-s * .5, -s * .2)
    cr.line_to(-s * .25, -s * .2)
    cr.line_to(s * .05, -s * .48)
    cr.line_to(s * .05, s * .48)
    cr.line_to(-s * .25, s * .2)
    cr.line_to(-s * .5, s * .2)
    cr.close_path()
    cr.fill()
    cr.set_line_width(max(1.3, s * .12))
    cr.set_line_cap(1)
    if muted:
        cr.set_source_rgba(*col[:3], col[3])
        cr.move_to(s * .3, -s * .2)
        cr.line_to(s * .7, s * .2)
        cr.move_to(s * .7, -s * .2)
        cr.line_to(s * .3, s * .2)
        cr.stroke()
    else:
        for i, r in enumerate((.3, .56)):
            a = clamp((level - i * .45) / .2)
            cr.set_source_rgba(*col[:3], col[3] * (.2 + .8 * a))
            cr.new_path()
            cr.arc(s * .05, 0, s * r, -.75, .75)
            cr.stroke()
    cr.restore()


def draw_sun_icon(cr, cx, cy, s, col, level):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col)
    cr.arc(0, 0, s * (.2 + .08 * level), 0, math.tau)
    cr.fill()
    cr.set_line_width(max(1.3, s * .11))
    cr.set_line_cap(1)
    for i in range(8):
        a = i * math.tau / 8
        r0, r1 = s * (.36 + .04 * level), s * (.46 + .2 * level)
        cr.move_to(math.cos(a) * r0, math.sin(a) * r0)
        cr.line_to(math.cos(a) * r1, math.sin(a) * r1)
        cr.stroke()
    cr.restore()


def draw_mic_icon(cr, cx, cy, s, col, muted=False):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col[:3], col[3] * (.55 if muted else 1))
    rrect(cr, -s * .17, -s * .5, s * .34, s * .64, s * .17)
    cr.fill()
    cr.set_line_width(max(1.3, s * .1))
    cr.set_line_cap(1)
    cr.new_path()
    cr.arc(0, s * .04, s * .34, 0, math.pi)
    cr.stroke()
    cr.move_to(0, s * .38)
    cr.line_to(0, s * .56)
    cr.stroke()
    if muted:
        cr.set_source_rgba(*col)
        cr.move_to(-s * .4, -s * .4)
        cr.line_to(s * .4, s * .5)
        cr.stroke()
    cr.restore()


def draw_device_icon(cr, cx, cy, s, col, kind):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col)
    cr.set_line_width(max(1.4, s * .12))
    cr.set_line_cap(1)
    cr.set_line_join(1)
    if kind == 'headphones':
        cr.new_path()
        cr.arc(0, s * .05, s * .4, math.pi, 0)
        cr.stroke()
        for sx in (-1, 1):
            rrect(cr, sx * s * .4 - s * .1, s * .05, s * .2, s * .34, s * .08)
            cr.fill()
    elif kind == 'keyboard':
        rrect(cr, -s * .5, -s * .28, s, s * .56, s * .1)
        cr.stroke()
        for r in range(2):
            for c in range(4):
                cr.arc(-s * .3 + c * s * .2, -s * .08 + r * s * .2, s * .03, 0, math.tau)
                cr.fill()
    elif kind == 'mouse':
        rrect(cr, -s * .26, -s * .46, s * .52, s * .92, s * .26)
        cr.stroke()
        cr.move_to(0, -s * .46)
        cr.line_to(0, -s * .12)
        cr.stroke()
    elif kind == 'gamepad':
        rrect(cr, -s * .5, -s * .26, s, s * .52, s * .22)
        cr.stroke()
        cr.arc(-s * .24, 0, s * .05, 0, math.tau)
        cr.fill()
        cr.arc(s * .2, -s * .06, s * .05, 0, math.tau)
        cr.fill()
        cr.arc(s * .3, s * .08, s * .05, 0, math.tau)
        cr.fill()
    elif kind == 'speaker':
        rrect(cr, -s * .3, -s * .46, s * .6, s * .92, s * .14)
        cr.stroke()
        cr.arc(0, s * .18, s * .12, 0, math.tau)
        cr.stroke()
        cr.arc(0, -s * .2, s * .05, 0, math.tau)
        cr.fill()
    else:
        draw_bt_icon(cr, 0, 0, s * .9, col)
    cr.restore()


def device_kind(name):
    n = (name or '').lower()
    if 'mouse' in n:
        return 'mouse'
    if 'controller' in n or 'gamepad' in n:
        return 'gamepad'
    if 'keyboard' in n or 'qinglong' in n:
        return 'keyboard'
    if any(k in n for k in ('fit', 'buds', 'pods', 'head', 'edifier')):
        return 'headphones'
    if any(k in n for k in ('speaker', 'sound', 'jbl')):
        return 'speaker'
    return 'other'


def sink_kind(name, desc):
    n = (name + ' ' + desc).lower()
    if 'bluez' in n or 'head' in n:
        return 'headphones'
    if 'hdmi' in n or 'display' in n:
        return 'hdmi'
    return 'speaker'


def draw_apps_icon(cr, cx, cy, s, col):
    """Three mixer faders: the per-app volume entry."""
    cr.save()
    cr.set_source_rgba(*col)
    cr.set_line_width(s * .11)
    cr.set_line_cap(1)
    for i, k in enumerate((.25, -.2, .1)):
        x = cx + (i - 1) * s * .36
        cr.move_to(x, cy - s * .42)
        cr.line_to(x, cy + s * .42)
        cr.stroke()
        cr.arc(x, cy + k * s, s * .14, 0, math.tau)
        cr.fill()
    cr.restore()


def draw_chevron(txt):
    def draw(cr, x, y):
        cr.set_source_rgba(*txt, .5)
        cr.set_line_width(2)
        cr.set_line_cap(1)
        cr.set_line_join(1)
        cr.move_to(x - 3, y - 6)
        cr.line_to(x + 3, y)
        cr.line_to(x - 3, y + 6)
        cr.stroke()
    return draw


class StatusIsland:
    def __init__(self, app):
        self.app = app
        self.win = self.catcher = None
        self.is_open = False
        self.page = 'wifi'
        self.prev_page = None
        self.page_t0 = 0.0
        self.s = {}
        self.cells = [[4, 36], [40, 36], [76, 36], [112, 36]]
        self.cap_x, self.cap_w, self.cap_y, self.cap_h = 1475.0, 163.0, CAP_Y, CAP_H
        self.seat = None                                 # what the bar says about its place there, see gfx.join
        self.marker_cap = None
        self.marker_t = 0.0
        self.locating = False
        self.L = 0.0
        _, self.screen_w, _ = barpos.screen_info()
        self.mic, self.mic_muted = 0.0, False
        self.sinks, self.default_sink = [], ''
        self.sources, self.default_source = None, ''
        self.reading_sources, self.switching_source = False, False
        self.source_generation = 0
        self.bt_list, self.bt_busy, self.scanning = [], {}, False
        self.wifi_list, self.known, self.wifi_busy = [], {}, {}
        self.pw_for = None
        self.hold = {}
        self.last_sent = {}
        self.sx, self.sy = Spring(1500, omega=15, zeta=.7), Spring(self.cap_y, omega=15, zeta=.7)
        self.sw, self.sh = Spring(36, omega=16, zeta=.62), Spring(self.cap_h, omega=12.5, zeta=.68)
        self.ca = Spring(0, omega=18, zeta=1.0)
        self.page_f = Spring(1, omega=18, zeta=.9)
        self.tab_x = Spring(2, omega=20, zeta=.75)
        self.tog = {}
        self.disp = {'vol': Spring(0, omega=22, zeta=.7), 'mic': Spring(0, omega=22, zeta=.7),
                     'bright': Spring(0, omega=22, zeta=.7)}
        self.press_pop = {}
        self.t = 0.0
        self.open_t = 0.0
        self.pointer = None
        self.zones = []
        self.local = None
        self.drag = None
        self.grab = 0.0             # how far from the knob's middle it was taken
        self.press = None
        self.frame_tick = None
        self._fl = None
        self._busy = True
        self.region_key = None
        self.entry_rect = None
        self.lscroll = {key: Spring(0, omega=20, zeta=.95) for key in ('wifi', 'bt', 'sources', 'apps')}
        # per-app volume sub-page of the volume page
        self.vol_sub = False
        self.apps = None
        self.reading_apps = False
        self.app_icons = {}
        self.ltarget = dict.fromkeys(self.lscroll, 0.0)
        self.source_view = (0, 0)
        self.scroll_info = {}
        self.view = None
        self.rows_a = 0.0
        self._row_t0 = time.monotonic()
        self._direct_busy = False
        self._direct_last = 0.0
        self._direct_bus = None
        self._vol_lock = threading.Lock()
        self._vol_wake = threading.Event()
        self._vol_jobs = {}
        self._vol_worker_on = False
        cmd = read_json(STATE / 'island-cmd.json')
        self.cmd_seq = cmd.get('seq') if isinstance(cmd, dict) else None
        self._hovered_before = False
        self.read_status()
        on_change(vol(STATE / 'input.json'), self._hover_watch)
        GLib.timeout_add(3000, lambda: self.locate() or False)
        GLib.timeout_add(1500, self._prewarm)
        on_change(STATE / 'island-cmd.json', self._poll)
        gfx.warm_on(vol(STATE / 'near.json'))
        GLib.timeout_add(1000, self._beat)
        GLib.timeout_add(400, self._read_tick)
        GLib.timeout_add(1500, self._refresh_sources)
        GLib.timeout_add(800, self._refresh_apps)
        self._beat()

    # ---------------------------------------------------------------- plumbing
    def _beat(self):
        try:
            tmp = vol(STATE / 'island-alive.tmp')
            tmp.write_text(json.dumps(dict(t=time.time(), open=self.is_open)))
            os.replace(tmp, vol(STATE / 'island-alive.json'))
        except OSError:
            pass
        return True

    def _poll(self):
        try:
            d = json.loads((STATE / 'island-cmd.json').read_text())
        except (OSError, ValueError):
            return True
        seq = d.get('seq')
        if seq is None or seq == self.cmd_seq:
            return True
        self.cmd_seq = seq
        awake(self)
        cmd = d.get('cmd')
        cell = d.get('cell')
        if cmd == 'open':
            if self.is_open and cell in PAGES:
                self.set_page(cell)
            else:
                self.open(cell if cell in PAGES else 'wifi')
        elif cmd == 'toggle':
            if self.is_open:
                self.close()
            else:
                self.open(cell if cell in PAGES else self.page)
        elif cmd == 'close':
            self.close()
        return True

    def _prewarm(self):
        if self.is_open or self.win is not None:
            return False
        self._ensure_windows()
        self.win.present()

        def hush():
            surface = self.win.get_surface()
            if surface is not None:
                surface.set_input_region(cairo.Region())
        GLib.timeout_add(30, lambda: hush() or False)
        GLib.timeout_add(700, lambda: (self.win.set_visible(False) if not self.is_open else None) or False)
        return False

    def _canvas_alive(self, st=None):
        st = read_json(vol(STATE / 'status.json')) if st is None else st
        if not isinstance(st, dict):
            return False
        try:
            return (time.time() - float(st.get('updated', 0))) < 4.0
        except (TypeError, ValueError):
            return False

    def _poll_direct_status(self, force=False):
        """Lightweight direct status read when capsule_canvas.py isn't running (fused/words/stickers)."""
        now = time.monotonic()
        if self._direct_busy or (not force and now - self._direct_last < 0.7):
            return
        self._direct_busy = True
        self._direct_last = now

        def work():
            try:
                dev, bl_path, max_raw = LIGHT.backlight_info()
                raw = LIGHT.read_raw(bl_path)
                bright = round(100.0 * raw / max_raw, 1) if raw is not None else None
                rc, out, _ = run(['wpctl', 'get-volume', '@DEFAULT_AUDIO_SINK@'], timeout=1.5)
                vol_val = muted_val = None
                if rc == 0 and out:
                    parts = out.split()
                    if len(parts) >= 2:
                        try:
                            vol_val = round(float(parts[1]) * 100.0, 1)
                            muted_val = '[MUTED]' in out
                        except ValueError:
                            pass
                bt_on = wifi_on = wifi_sig = ssid = None
                bt_n = None
                try:
                    if self._direct_bus is None:
                        self._direct_bus = LiveBus(system=True)
                    bt_on, bt_names = live_bt(self._direct_bus)
                    bt_n = len(bt_names)
                    wifi_on, wifi_sig, ssid = live_wifi(self._direct_bus)
                except OSError:
                    pass

                def apply():
                    t = time.monotonic()
                    if dev:
                        self.s['device'] = dev
                        self.s['max_raw'] = max_raw
                    if bright is not None and t > self.hold.get('bright', 0):
                        self.s['bright'] = bright
                    if vol_val is not None and t > self.hold.get('vol', 0):
                        self.s['vol'] = vol_val
                        self.s['muted'] = muted_val
                    if bt_on is not None and t > self.hold.get('bt', 0):
                        self.s['bt_on'] = bool(bt_on)
                        self.s['bt_n'] = bt_n
                    if wifi_on is not None and t > self.hold.get('wifi', 0):
                        self.s['wifi_on'] = bool(wifi_on)
                        self.s['wifi'] = wifi_sig
                        self.s['ssid'] = ssid or ''
                    return False

                GLib.idle_add(apply)
            finally:
                self._direct_busy = False

        threading.Thread(target=work, daemon=True).start()

    def read_status(self):
        st = read_json(vol(STATE / 'status.json'))
        if isinstance(st, dict) and self._canvas_alive(st):
            s = st.get('state') or {}
            now = time.monotonic()
            if now > self.hold.get('vol', 0):
                self.s['vol'], self.s['muted'] = s.get('vol', self.s.get('vol', 0)), bool(s.get('muted', False))
            if now > self.hold.get('bright', 0):
                self.s['bright'] = s.get('bright', self.s.get('bright', 100))
            if now > self.hold.get('bt', 0):
                self.s['bt_on'] = bool(s.get('bt_on'))
            if now > self.hold.get('wifi', 0):
                self.s['wifi_on'] = s.get('wifi_on') is not False
            for k in ('bt_n', 'wifi', 'ssid', 'device', 'max_raw'):
                self.s[k] = s.get(k, self.s.get(k))
            if st.get('cells'):
                self.cells = st['cells']
            self.status_raw = st
            return
        if self.is_open:
            self._poll_direct_status()

    def _read_tick(self):
        if self.is_open or self._canvas_alive():
            self.read_status()
        return True

    # ----------------------------------------------------- capsule position
    def locate(self):
        if self.locating:
            return
        self.locating = True

        def work():
            GLib.idle_add(self._located, self._find())
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _find(timeout=10):
        try:
            st = read_json(vol(STATE / 'status.json'))
            mk = st.get('marker') if isinstance(st, dict) else None
            mx = st.get('marker_x') if isinstance(st, dict) else None
            if mk and mx is not None:
                r = barpos.find_marker(tuple(int(v) for v in mk), min_run=3, timeout=timeout)
                if r:
                    return r[0] - float(mx) - CANVAS_IN_CAPSULE
        except (OSError, ValueError, TypeError):
            pass
        return None

    def locate_now(self):
        """Measure right before opening: the bar's capsules move whenever a neighbour changes its width."""
        res = self._find(.25)
        if res is not None:
            self.marker_t = time.monotonic()
            self.marker_cap = res

    def _located(self, x):
        self.locating = False
        self.marker_t = time.monotonic()
        if x is not None:
            self.marker_cap = x
            if not self.is_open:         # an open island stays where it opened: its window can't follow
                self._measure()
        return False

    def _hover_watch(self):
        v = read_json(vol(STATE / 'input.json'))
        hov = bool(v.get('hovered')) if isinstance(v, dict) else False
        if hov and not self._hovered_before and time.monotonic() - self.marker_t > 1.5:
            self.locate()
        self._hovered_before = hov
        return True

    def _measure(self):
        if self.marker_cap is not None and time.monotonic() - self.marker_t < 600:
            self.cap_x = self.marker_cap
        else:
            self.cap_x = self.screen_w - 280.0
        self.word = None if framed() else barpos.words('status')
        if self.word:
            self.cap_x, self.cap_w = self.word[0] - 10, self.word[1] - self.word[0] + 20
            self.word_cells = {p: barpos.words('status', p) for p in PAGES}
        elif self.cap_w != 163.0:
            self.cap_w = 163.0
        self.cap_y, self.cap_h = CAP_Y, CAP_H
        self.seat = gfx.join('status', self.page_size()[0] * UI, True) if self.is_open and not framed() else None
        if self.seat:
            self.cap_y, self.cap_h = self.seat['top'], self.seat['high']

    def _cell_rect(self, page):
        if framed():
            return self.screen_w / 2 - 59, self.cap_y, 118.0, self.cap_h
        if self.seat:
            a, b = self.seat['spots'].get(page) or (self.seat['l'], self.seat['r'])
            return a - 6, self.cap_y, b - a + 12, self.cap_h
        if getattr(self, 'word', None):
            a, b, _w = self.word_cells.get(page) or self.word
            return a - 7, self.cap_y, b - a + 14, self.cap_h
        i = PAGES.index(page)
        x, w = (self.cells[i] if i < len(self.cells) else (4 + 36 * i, 36))
        return self.cap_x + CANVAS_IN_CAPSULE + x, self.cap_y, float(w), self.cap_h

    # ------------------------------------------------------------ geometry
    def page_size(self, page=None):
        page = page or self.page
        w = PAGE_W[page]
        if page == 'bluetooth':
            rows = max(1, min(6, len(self.bt_list) + (1 if any(not d['paired'] for d in self.bt_list) else 0)))
            if not self.s.get('bt_on'):
                rows = 0
            h = 128 + (rows * ROW_H if rows else 24) + 18
        elif page == 'wifi':
            rows = max(1, min(6, len(self.wifi_list)))
            if not self.s.get('wifi_on', True):
                rows = 0
            h = 128 + (rows * ROW_H if rows else 24) + (56 if self.pw_for else 0) + 18
        elif page == 'volume' and self.vol_sub:
            h = APP_TOP + max(1, min(APP_ROWS, len(self.apps or []))) * APP_ROW_H + 16
        elif page == 'volume':
            rows = max(1, min(5, len(self.sinks)))
            h = 70 + 108 + 30 + ROW_H + rows * ROW_H + 86 + 24 + self._source_height()
        else:
            h = 70 + 108 + 22
        return w, h

    def _target_rect(self):
        if not self.is_open:
            return self._cell_rect(self.page)
        w, h = self.page_size()
        w, h = w * UI, h * UI
        if self.seat:
            self.seat = gfx.join('status', w, True) or self.seat
            return self.seat['x'], self.seat['top'], w, h
        x = max(10.0, min(self.screen_w - w - 12, (self.screen_w - w) / 2 if framed() else self.cap_x + self.cap_w - w))
        return x, 4.0, w, h

    # ------------------------------------------------------------ open/close
    def open(self, page):
        if self.is_open:
            return
        self.page = page
        self.prev_page = None
        self.vol_sub = False
        self.is_open = True
        self.open_t = time.monotonic()
        self.locate_now()
        self._measure()
        r = self._cell_rect(page)
        self.sx.snap(r[0])
        self.sy.snap(r[1])
        self.sw.snap(r[2])
        self.sh.snap(r[3])
        self.ca.snap(0)
        self.tab_x.snap(PAGES.index(page))
        self.page_f.snap(1)
        self.pw_for = None
        for k in self.ltarget:
            self.ltarget[k] = 0.0
            self.lscroll[k].snap(0)
        self._ensure_windows()
        fx = self._target_rect()[0]
        self.L = max(0.0, min(fx - 40.0, self.screen_w - WIN_W))
        LS.set_margin(self.win, LS.Edge.LEFT, int(self.L))
        THEME.refresh(force=True)
        gfx.glass_prepare()
        # what catches a click outside comes a moment later: the island is not to wait for it
        GLib.timeout_add(45, lambda: (self.catcher.present() if self.is_open else None) or False)
        self.win.present()
        if not self._canvas_alive():
            self._poll_direct_status(force=True)
        self.refresh_page(first=True)
        self._start_frames()

    def close(self):
        if not self.is_open:
            return
        self.is_open = False
        if self.catcher is not None:
            self.catcher.set_visible(False)         # at once: it would take the next click, for example on the bar
        self.drag = None
        self.pw_for = None
        gfx.leave()
        self._start_frames()

    def set_page(self, page):
        if page == self.page:
            return
        self.prev_page = self.page
        self.page = page
        self.vol_sub = False
        self.page_f.x, self.page_f.v, self.page_f.t = 0.0, 0.0, 1.0
        self.page_t0 = time.monotonic()
        self._row_t0 = time.monotonic()
        self.pw_for = None
        for k in self.ltarget:
            self.ltarget[k] = 0.0
        self.tab_x.t = float(PAGES.index(page))
        self.refresh_page()
        self._start_frames()

    # ------------------------------------------------------------------- data
    def refresh_page(self, first=False):
        p = self.page
        self._row_t0 = time.monotonic()
        if p == 'bluetooth':
            self.load_bt()
        elif p == 'wifi':
            self.load_known()
            self.load_wifi(False)
            if first:
                self.load_wifi(True)
        elif p == 'volume':
            self.load_sinks()
            self.load_sources()
            self.load_apps()

    def thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def load_bt(self):
        def work():
            def devs(text):
                out = []
                for line in (text or '').splitlines():
                    parts = line.split(' ', 2)
                    if len(parts) == 3 and parts[0] == 'Device':
                        out.append((parts[1], parts[2]))
                return out
            _, paired, _ = run('bluetoothctl devices Paired', shell=True)
            _, conn, _ = run('bluetoothctl devices Connected', shell=True)
            _, allv, _ = run('bluetoothctl devices', shell=True)
            connected = {m for m, _ in devs(conn)}
            pairedl = devs(paired)
            ps = {m for m, _ in pairedl}
            items = [dict(mac=m, name=n, connected=m in connected, paired=True) for m, n in pairedl]
            items.sort(key=lambda d: (not d['connected'], d['name']))
            for m, n in devs(allv):
                if m not in ps and not re.fullmatch(r'([0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}', n):
                    items.append(dict(mac=m, name=n, connected=False, paired=False))
            GLib.idle_add(self._set_bt, items)
        self.thread(work)

    def _set_bt(self, items):
        self.bt_list = items
        return False

    def bt_action(self, item):
        mac = item['mac']
        if self.bt_busy.get(mac):
            return
        self.bt_busy[mac] = True

        def work():
            if item['connected']:
                rc, out, err = run(['bluetoothctl', 'disconnect', mac], 15)
                what = '断开蓝牙'
            elif item['paired']:
                rc, out, err = run(['bluetoothctl', 'connect', mac], 20)
                what = '连接蓝牙'
            else:
                rc, out, err = run('bluetoothctl pair %s && bluetoothctl trust %s && bluetoothctl connect %s' % (mac, mac, mac), 40, shell=True)
                what = '配对蓝牙'
            if rc != 0:
                notify(what + '失败', item['name'])
            self.bt_busy.pop(mac, None)
            self.load_bt()
        self.thread(work)

    def scan_bt(self):
        if self.scanning or not self.s.get('bt_on'):
            return
        self.scanning = True

        def work():
            run(['bluetoothctl', '--timeout', '8', 'scan', 'on'], 14)
            self.scanning = False
            self.load_bt()
        self.thread(work)

    def toggle_bt(self):
        on = not self.s.get('bt_on')
        self.s['bt_on'] = on
        self.hold['bt'] = time.monotonic() + 1.2
        self.thread(lambda: (run(['sh', '-c', 'rfkill unblock bluetooth; bluetoothctl power "$1"', 'sh', 'on' if on else 'off']), self.load_bt()))

    def load_known(self):
        def work():
            _, out, _ = run(['nmcli', '-t', '-e', 'no', '-f', 'NAME,TYPE', 'connection', 'show'])
            known = {}
            for line in out.splitlines():
                name, _, kind = line.rpartition(':')
                if kind == '802-11-wireless':
                    known[name] = True
            GLib.idle_add(self._set_known, known)
        self.thread(work)

    def _set_known(self, k):
        self.known = k
        return False

    def load_wifi(self, rescan):
        def work():
            rc, out, _ = run(['nmcli', '-t', '-e', 'no', '-f', 'IN-USE,SIGNAL,SECURITY,SSID', 'dev', 'wifi', 'list',
                              '--rescan', 'yes' if rescan else 'no'], 20 if rescan else 6)
            if rc != 0:
                return
            best, order = {}, []
            for line in out.splitlines():
                parts = line.split(':', 3)
                if len(parts) < 4 or not parts[3]:
                    continue
                use, sig, sec, ssid = parts
                item = dict(ssid=ssid, signal=int(sig or 0), secure=sec not in ('', '--'), active=use == '*')
                cur = best.get(ssid)
                if cur is None:
                    best[ssid] = item
                    order.append(ssid)
                elif item['active'] or (not cur['active'] and item['signal'] > cur['signal']):
                    best[ssid] = item
            GLib.idle_add(self._set_wifi, [best[s] for s in order])
        self.thread(work)

    def _set_wifi(self, items):
        self.wifi_list = items
        return False

    def wifi_action(self, item):
        ssid = item['ssid']
        if self.wifi_busy.get(ssid):
            return
        if item['active']:
            cmd, what = ['nmcli', 'connection', 'down', 'id', ssid], '断开 Wi-Fi'
        elif self.known.get(ssid):
            cmd, what = ['nmcli', 'connection', 'up', 'id', ssid], '连接 Wi-Fi'
        elif item['secure']:
            self.pw_for = ssid
            self._focus_entry = True
            return
        else:
            cmd, what = ['nmcli', 'dev', 'wifi', 'connect', ssid], '连接 Wi-Fi'
        self._wifi_run(ssid, cmd, what)

    def _wifi_run(self, ssid, cmd, what):
        self.wifi_busy[ssid] = True

        def work():
            rc, out, err = run(cmd, 30)
            if rc != 0:
                notify(what + '失败', (err or out).strip().splitlines()[0] if (err or out).strip() else ssid)
            self.wifi_busy.pop(ssid, None)
            self.load_wifi(False)
            self.load_known()
        self.thread(work)

    def toggle_wifi(self):
        on = not self.s.get('wifi_on', True)
        self.s['wifi_on'] = on
        self.hold['wifi'] = time.monotonic() + 1.2
        if not on:
            self.wifi_list = []
        self.thread(lambda: (run(['nmcli', 'radio', 'wifi', 'on' if on else 'off']), self.load_wifi(True) if on else None))

    def _source_height(self):
        return max(1, min(MIC_ROWS, len(self.sources or []))) * ROW_H

    def _refresh_sources(self):
        if self.is_open and self.page == 'volume':
            self.load_sources()
        return True

    def load_sources(self, selected=None):
        if selected is None:
            if self.reading_sources or self.switching_source:
                return
            self.reading_sources = True
        generation = self.source_generation

        def work():
            failed = False
            if selected is not None:
                rc, _, _ = run(['pactl', 'set-default-source', selected], 4)
                failed = rc != 0
            rc, default, _ = run(['pactl', 'get-default-source'], 4)
            default = default.strip() if rc == 0 else ''
            rc, out, _ = run(['pactl', '--format=json', 'list', 'sources'], 4)
            try:
                sources = [
                    s for s in json.loads(out) if s.get('name') and not s.get('monitor_source')
                    and not s['name'].endswith('.monitor') and not s['name'].startswith('wbox_')
                ] if rc == 0 else None
            except ValueError:
                sources = None
            GLib.idle_add(self._set_sources, sources, default, selected, failed, generation)
        self.thread(work)

    def _set_sources(self, sources, default, selected, failed, generation):
        if selected is None:
            self.reading_sources = False
            if generation != self.source_generation:
                return False
        else:
            self.switching_source = False
            if failed or default != selected:
                notify('切换麦克风失败', '请确认设备仍然连接，然后重试。')
        if sources is not None:
            self.sources = sources
            self.default_source = default
            source = next((s for s in sources if s['name'] == default), None)
            adjusting_mic = (self.drag and self.drag[0] == 'mic') or time.monotonic() < self.hold.get('mic', 0)
            if source and (selected is not None or not adjusting_mic):
                channels = [v['value'] for v in source.get('volume', {}).values()]
                self.mic = sum(channels) / len(channels) * 100 / 65536 if channels else 0
                self.mic_muted = source.get('mute', False)
        return False

    def pick_source(self, name):
        if self.switching_source or name == self.default_source:
            return
        if any(s['name'] == name for s in self.sources or []):
            self.switching_source = True
            self.source_generation += 1
            self.load_sources(selected=name)

    def load_sinks(self):
        def work():
            _, default, _ = run(['pactl', 'get-default-sink'])
            default = default.strip()
            _, out, _ = run(['pactl', '--format=json', 'list', 'sinks'], 4)
            try:
                data = json.loads(out or '[]')
            except ValueError:
                return
            items = []
            for s in data:
                name = s.get('name', '')
                if not name or name.startswith('wbox_'):
                    continue
                ports = s.get('ports') or []
                if ports and all(p.get('availability') == 'not available' for p in ports) and name != default:
                    continue
                items.append(dict(name=name, desc=s.get('description', name)))
            items.sort(key=lambda it: 0 if 'bluez' in it['name'] else 1)
            GLib.idle_add(self._set_sinks, items, default)
        self.thread(work)

    def _set_sinks(self, items, default):
        self.sinks, self.default_sink = items, default
        return False

    # --- per-app volume (PulseAudio/PipeWire sink inputs, grouped by application)
    def _refresh_apps(self):
        if self.is_open and self.page == 'volume':
            self.load_apps()
        return True

    def load_apps(self):
        if self.reading_apps:
            return
        self.reading_apps = True

        def work():
            rc, out, _ = run(['pactl', '--format=json', 'list', 'sink-inputs'], 4)
            groups = None
            if rc == 0:
                try:
                    data = json.loads(out or '[]')
                except ValueError:
                    data = None
                if data is not None:
                    groups = {}
                    for it in data:
                        p = it.get('properties') or {}
                        if p.get('media.role') == 'event' or p.get('application.id') == 'org.PulseAudio.pavucontrol':
                            continue
                        name = p.get('application.name') or p.get('application.process.binary') or p.get('media.name') or '未知应用'
                        binary = p.get('application.process.binary') or ''
                        gid = (binary or name).lower()
                        chans = [c.get('value', 0) for c in (it.get('volume') or {}).values()]
                        vol = (sum(chans) / len(chans) * 100 / 65536) if chans else 0
                        g = groups.setdefault(gid, dict(gid=gid, name=name, binary=binary,
                                                       icon=p.get('application.icon_name') or '',
                                                       idx=[], vol=0.0, mute=True, corked=True))
                        g['idx'].append(it.get('index'))
                        g['vol'] = max(g['vol'], vol)
                        g['mute'] = g['mute'] and bool(it.get('mute'))
                        g['corked'] = g['corked'] and bool(it.get('corked'))
                    groups = sorted(groups.values(), key=lambda g: (g['corked'], g['name'].lower()))
            GLib.idle_add(self._set_apps, groups)
        self.thread(work)

    def _set_apps(self, groups):
        self.reading_apps = False
        if groups is None:
            return False
        now = time.monotonic()
        old = {g['gid']: g for g in self.apps or []}
        for g in groups:
            prev = old.get(g['gid'])
            dragging = self.drag and self.drag[0] == 'app:' + g['gid']
            if prev and (dragging or now < self.hold.get('app:' + g['gid'], 0)):
                g['vol'], g['mute'] = prev['vol'], prev['mute']
        self.apps = groups
        return False

    def _app(self, gid):
        return next((g for g in self.apps or [] if g['gid'] == gid), None)

    def toggle_app_mute(self, gid):
        g = self._app(gid)
        if not g:
            return
        g['mute'] = not g['mute']
        self.hold['app:' + gid] = time.monotonic() + .9
        for i in g['idx']:
            spawn(['pactl', 'set-sink-input-mute', str(i), '1' if g['mute'] else '0'])

    def open_apps(self, on):
        self.vol_sub = on
        self._row_t0 = time.monotonic()
        self.ltarget['apps'] = 0.0
        self.lscroll['apps'].snap(0)
        if on:
            self.load_apps()
        self._start_frames()

    def _app_icon(self, g):
        """A themed icon for the app as a GdkPixbuf (cached), or None to fall back to a letter."""
        gid = g['gid']
        if gid in self.app_icons:
            return self.app_icons[gid]
        pb = None
        try:
            gi.require_version('GdkPixbuf', '2.0')
            from gi.repository import GdkPixbuf
            names = [g['icon'], g['binary'], g['name'].lower(), g['name'].lower().replace(' ', '-')]
            for term in (g['binary'], g['name']):
                for hits in (Gio.DesktopAppInfo.search(term) if term else []):
                    for did in hits[:1]:
                        info = Gio.DesktopAppInfo.new(did)
                        icon = info.get_icon() if info else None
                        if icon is not None:
                            names.insert(0, icon.to_string())
                    break
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            for n in names:
                if not n:
                    continue
                path = n if n.startswith('/') and os.path.exists(n) else None
                if path is None and theme.has_icon(n):
                    paint = theme.lookup_icon(n, None, 64, 1, Gtk.TextDirection.NONE, 0)
                    fobj = paint.get_file() if paint else None
                    path = fobj.get_path() if fobj else None
                if path:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 64, 64, True)
                    break
        except Exception:
            pb = None
        self.app_icons[gid] = pb
        return pb

    def _queue_audio(self, key, fn):
        """Coalesced single-thread worker for audio slider drags (latest value wins, zero fork storms)."""
        with self._vol_lock:
            self._vol_jobs[key] = fn
            if not self._vol_worker_on:
                self._vol_worker_on = True
                threading.Thread(target=self._audio_worker, daemon=True).start()
            self._vol_wake.set()

    def _audio_worker(self):
        while True:
            self._vol_wake.wait()
            while True:
                with self._vol_lock:
                    if not self._vol_jobs:
                        self._vol_wake.clear()
                        break
                    key, fn = self._vol_jobs.popitem()
                try:
                    fn()
                except Exception:
                    pass

    # --- slider actions
    def send(self, key, v, final=False):
        now = time.monotonic()
        if not final and now - self.last_sent.get(key, 0) < .016:
            return
        self.last_sent[key] = now
        self.hold[key] = now + .9
        if key == 'vol':
            v = clamp(v, 0, 100)
            self.s['vol'] = v
            unmute = bool(self.s.get('muted') and v > 0)
            if unmute:
                self.s['muted'] = False
            self._queue_audio('vol', lambda val=v, um=unmute: (
                run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', '0'], timeout=2) if um else None,
                run(['wpctl', 'set-volume', '@DEFAULT_AUDIO_SINK@', '%.3f' % (val / 100)], timeout=2),
            ))
        elif key == 'mic':
            if self.switching_source:
                return
            v = clamp(v, 0, 100)
            self.mic = v
            unmute = bool(self.mic_muted and v > 0)
            if unmute:
                self.mic_muted = False
            self._queue_audio('mic', lambda val=v, um=unmute: (
                run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SOURCE@', '0'], timeout=2) if um else None,
                run(['wpctl', 'set-volume', '@DEFAULT_AUDIO_SOURCE@', '%.3f' % (val / 100)], timeout=2),
            ))
        elif key.startswith('app:'):
            g = self._app(key[4:])
            if not g:
                return
            v = clamp(v, 0, 100)
            g['vol'] = v
            idxs = list(g['idx'])
            unmute = bool(g['mute'] and v > 0)
            if unmute:
                g['mute'] = False
            self._queue_audio(key, lambda val=v, ids=idxs, um=unmute: [
                (run(['pactl', 'set-sink-input-mute', str(i), '0'], timeout=2) if um else None,
                 run(['pactl', 'set-sink-input-volume', str(i), '%d%%' % round(val)], timeout=2))
                for i in ids
            ])
        elif key == 'bright':
            v = clamp(v, 1, 100)
            self.s['bright'] = v
            dev = self.s.get('device')
            max_raw = self.s.get('max_raw')
            if not dev:
                dev, _, max_raw = LIGHT.backlight_info()
                if dev:
                    self.s['device'], self.s['max_raw'] = dev, max_raw
            if dev:
                raw = max(1, round(v / 100 * float(max_raw or 1)))
                LIGHT.set_light(dev, raw)

    def toggle_mute(self, which):
        if which == 'vol':
            self.s['muted'] = not self.s.get('muted')
            self.hold['vol'] = time.monotonic() + .9
            spawn(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', '1' if self.s['muted'] else '0'])
        elif not self.switching_source:
            self.mic_muted = not self.mic_muted
            self.hold['mic'] = time.monotonic() + .9
            spawn(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SOURCE@', '1' if self.mic_muted else '0'])

    def pick_sink(self, i):
        if i < len(self.sinks):
            self.default_sink = self.sinks[i]['name']
            spawn(['pactl', 'set-default-sink', self.default_sink])

    # ----------------------------------------------------------------- windows
    def _ensure_windows(self):
        if self.win is not None:
            return
        catcher = Gtk.Window(application=self.app)
        catcher.set_decorated(False)
        catcher.add_css_class('si-catcher')
        LS.init_for_window(catcher)
        LS.set_layer(catcher, LS.Layer.TOP)
        LS.set_namespace(catcher, 'status-island-catcher')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(catcher, e, True)
        LS.set_exclusive_zone(catcher, -1)
        LS.set_keyboard_mode(catcher, LS.KeyboardMode.NONE)
        blank = Gtk.Box()
        blank.set_hexpand(True)
        blank.set_vexpand(True)
        click = Gtk.GestureClick()
        click.connect('pressed', lambda g, n, x, y: (through(catcher, x, y, 'status'), self.close()))
        blank.add_controller(click)
        catcher.set_child(blank)
        self.catcher = catcher

        win = Gtk.Window(application=self.app)
        win.set_decorated(False)
        win.add_css_class('si-island')
        LS.init_for_window(win)
        LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_namespace(win, 'status-island')
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_anchor(win, LS.Edge.LEFT, True)
        LS.set_exclusive_zone(win, -1)
        LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        win.set_default_size(WIN_W, WIN_H)
        da = Gtk.DrawingArea()
        da.set_content_width(WIN_W)
        da.set_content_height(WIN_H)
        da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        da.add_controller(motion)
        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect('drag-begin', self._drag_begin)
        drag.connect('drag-update', self._drag_update)
        drag.connect('drag-end', self._drag_end)
        da.add_controller(drag)
        rclick = Gtk.GestureClick()
        rclick.set_button(3)
        rclick.connect('released', lambda g, n, x, y: self.close())
        da.add_controller(rclick)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._on_scroll)
        da.add_controller(scroll)
        # password entry (Wi-Fi) floats over the drawing area
        overlay = Gtk.Overlay()
        overlay.set_child(da)
        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_placeholder_text('输入密码，回车连接')
        entry.set_halign(Gtk.Align.START)
        entry.set_valign(Gtk.Align.START)
        entry.set_visible(False)
        entry.add_css_class('si-entry')
        entry.connect('activate', self._on_password)
        overlay.add_overlay(entry)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._on_key)
        win.add_controller(keys)
        win.set_child(overlay)
        css = Gtk.CssProvider()
        css.load_from_string("""
            window.si-island { background: transparent; } window.si-catcher { background: rgba(0,0,0,.004); }
            entry.si-entry { background: #17181d; color: #f2f2f5; border: 1px solid #3a3d48; border-radius: 14px;
                             padding: 6px 12px; min-height: 22px; font-size: 13px; }
            entry.si-entry.light { background: #eef0f4; color: #17171c; caret-color: #17171c; border-color: rgba(0,0,0,.15); }
            entry.si-entry:focus { border-color: #3584e4; }
        """)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win, self.da, self.entry = win, da, entry

    # ------------------------------------------------------------------ frames
    def _start_frames(self):
        if self.win is not None and self.frame_tick is None:
            self._fl = None
            self.frame_tick = self.da.add_tick_callback(self._frame)

    def _frame(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        gap = 0 if gfx.fresh() else .0155 if self._busy or self.drag or gfx.flowing() else .033
        if self._fl and now - self._fl < gap:
            return GLib.SOURCE_CONTINUE
        dt_ = min(.05, now - self._fl) if self._fl else 1 / 60
        self._fl = now
        THEME.refresh()
        self.t += dt_
        tx, ty, tw, th = self._target_rect()
        self.sx.t, self.sy.t, self.sw.t, self.sh.t = tx, ty, tw, th
        closing = not self.is_open
        for sp, (zo, wo) in ((self.sx, (.7, 15.0)), (self.sy, (.7, 15.0)), (self.sw, (.62, 16.0)), (self.sh, (.7, 13.0))):
            sp.z, sp.o = (zo, wo) if not closing else (.9, wo * 1.7)
        cr_ = self._cell_rect(self.page)
        pw = (self.sw.x - cr_[2]) / max(1.0, PAGE_W[self.page] * UI - cr_[2])
        ph = (self.sh.x - self.cap_h) / max(1.0, self.page_size()[1] * UI - self.cap_h)
        self.ca.t = 1.0 if (self.is_open and min(pw, ph) > .78) else 0.0
        self.ca.o = 18.0 if self.is_open else 34.0
        # displayed slider values ease toward the real ones
        self.disp['vol'].t = 0 if self.s.get('muted') else float(self.s.get('vol') or 0)
        self.disp['mic'].t = 0 if self.mic_muted else float(self.mic or 0)
        self.disp['bright'].t = float(self.s.get('bright') or 0)
        if self.drag and self.drag[0] in self.disp:          # under the finger: no easing
            self.disp[self.drag[0]].snap(max(1.0, self.drag[1]) if self.drag[0] == 'bright' else self.drag[1])
        for k, sp in self.lscroll.items():
            sp.t = self.ltarget[k]
        busy = False
        for sp in (self.sx, self.sy, self.sw, self.sh, self.ca, self.page_f, self.tab_x) + tuple(self.press_pop.values()) \
                + tuple(self.tog.values()) + tuple(self.disp.values()) + tuple(self.lscroll.values()):
            sp.step(dt_)
            busy = busy or not sp.settled
        self._busy = busy or not self.is_open               # settled: 30 pictures a second are enough
        self._place_entry()
        if not self.is_open and pw < .02:
            gfx.back()
        self.da.queue_draw()
        self._update_region()
        # keep data fresh while open
        if self.is_open and int(self.t * 10) % 120 == 0 and self.page in ('volume',):
            pass
        if closing and (not busy or (abs(self.sw.x - cr_[2]) < .5 and abs(self.sh.x - self.cap_h) < .5
                                     and abs(self.sx.x - tx) < .5 and self.ca.x < .02)):
            self.win.set_visible(False)
            gfx.glass_gone()
            self.catcher.set_visible(False)
            self.entry.set_visible(False)
            self.frame_tick = None
            self.region_key = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _rect(self):
        return self.sx.x, self.sy.x, max(8.0, self.sw.x), max(8.0, self.sh.x)

    def _update_region(self):
        surface = self.win.get_surface()
        if surface is None:
            return
        key = None
        if self.is_open:
            x, y, w, h = self._rect()
            key = (int(x - self.L), int(y), int(w), int(h))
        if key == self.region_key:
            return
        self.region_key = key
        surface.set_input_region(cairo.Region([cairo.RectangleInt(*key)]) if key else cairo.Region())

    def _place_entry(self):
        r = self.entry_rect
        if self.pw_for and r and self.is_open and self.ca.x > .8:
            x, y, w, h = r
            bx, by, _, _ = self._rect()
            self.entry.set_margin_start(int(bx + x * UI - self.L))
            self.entry.set_margin_top(int(by + y * UI))
            self.entry.set_size_request(int(w * UI), int(h * UI))
            (self.entry.add_css_class if gfx.is_light() else self.entry.remove_css_class)('light')
            if not self.entry.get_visible():
                self.entry.set_text('')
                self.entry.set_visible(True)
                self.entry.grab_focus()
        elif self.entry.get_visible():
            self.entry.set_visible(False)

    # ------------------------------------------------------------------- draw
    def draw(self, area, cr, W, H):
        cr = gfx.skin(cr, area)
        try:
            self._draw_outer(cr)
        except Exception:
            import traceback
            try:
                (STATE / 'island-error.txt').write_text(traceback.format_exc())
            except OSError:
                pass

    def _draw_outer(self, cr):
        cr.translate(-self.L, 0)
        cell = self._cell_rect(self.page)
        pw = (self.sw.x - cell[2]) / max(1.0, PAGE_W[self.page] * UI - cell[2])
        fa = 1.0 if self.seat else clamp(pw * 4.0)
        if fa < .01:
            return
        if fa < .995:
            gfx.fade_begin(cr, fa)
            self._draw(cr)
            gfx.fade_end(cr, fa)
        else:
            self._draw(cr)

    def _draw(self, cr):
        x, y, w, h = self._rect()
        fh = self.page_size()[1]
        ph = clamp((self.sh.x - self.cap_h) / max(1.0, fh * UI - self.cap_h))
        rad = lerp(13.0, 30.0, ph)
        sa = clamp(ph * 1.4)
        fw = PAGE_W[self.page]
        if sa > .02:
            cr.save()
            cr.translate(x, y)
            cr.scale(w / fw, h / max(1.0, fh))
            gfx.shadow(cr, 0, 0, fw, fh, 30, 1.5, 10, sa)
            cr.restore()
        rrect(cr, x, y, w, h, rad)
        gfx.glass_origin(self.L, 0)
        gfx.panel_fill(cr, BLACK, .07)
        self.zones = []
        if self.seat:
            self.local = None if self.pointer is None else ((self.pointer[0] - x) / UI, (self.pointer[1] - y) / UI)
            self._glide(cr, x, y, w)
        ca = clamp(self.ca.x)
        if ca > .01:
            cr.save()
            rrect(cr, x, y, w, h, rad)
            cr.clip()
            cr.translate(x, y)
            self.entry_rect = None
            self.local = None if self.pointer is None else ((self.pointer[0] - x) / UI, (self.pointer[1] - y) / UI)
            cr.scale(UI, UI)
            cr.translate(0, (1 - ca) * 8)
            gfx.fade_begin(cr, ca)
            self._content(cr)
            gfx.fade_end(cr, ca)
            cr.restore()

    # --- zones
    def _zone(self, key, shape, *a):
        self.zones.append((key, shape, a))
        p = self.local
        return p is not None and self._inside(shape, a, p)

    @staticmethod
    def _inside(shape, a, p):
        if shape == 'c':
            cx, cy, r = a
            return (p[0] - cx) ** 2 + (p[1] - cy) ** 2 <= r * r
        x, y, w, h = a
        return x <= p[0] <= x + w and y <= p[1] <= y + h

    def _pop(self, key):
        sp = self.press_pop.get(key)
        return 1.0 + (sp.x if sp else 0.0)

    def _press(self, key):
        sp = self.press_pop.get(key)
        if sp is None:
            sp = self.press_pop[key] = Spring(0, omega=26, zeta=.35)
        sp.x, sp.v, sp.t = -.12, 0.0, 0.0

    def _tog(self, key, on):
        sp = self.tog.get(key)
        if sp is None:
            sp = self.tog[key] = Spring(1.0 if on else 0.0, omega=26, zeta=.6)
        sp.t = 1.0 if on else 0.0
        return clamp(sp.x)

    # ---------------------------------------------------------------- content
    def _content(self, cr):
        th = THEME
        txt, acc = th.text, th.accent
        w = PAGE_W[self.page]
        if not self.seat:
            self._tabs(cr, w, txt, acc)
        f = clamp(self.page_f.x)
        draw = {'bluetooth': self._page_bt, 'wifi': self._page_wifi, 'volume': self._page_vol,
                'brightness': self._page_bright}
        if self.prev_page and f < .98:
            keep = self.zones
            gfx.fade_begin(cr, 1 - f)
            draw[self.prev_page](cr, txt, acc, w, readonly=True)
            gfx.fade_end(cr, 1 - f)
            self.zones = keep
        gfx.fade_begin(cr, f if self.prev_page else 1.0)
        cr.translate((1 - f) * 18, 0)
        draw[self.page](cr, txt, acc, w)
        gfx.fade_end(cr, f if self.prev_page else 1.0)

    def _glide(self, cr, x, y, w):
        """The four signs of the bar become the tabs: they move there while the island grows, and back when it shrinks."""
        txt, acc, s = THEME.text, THEME.accent, self.seat
        cell = self._cell_rect(self.page)
        k = clamp((self.sw.x - cell[2]) / max(1.0, PAGE_W[self.page] * UI - cell[2]))
        k, z = k * k * (3 - 2 * k), s['k']
        tw, cw, my = (w - 32 * UI), (w - 32 * UI) / 4, s['top'] + s['high'] / 2
        if k > .02:
            gfx.fade_begin(cr, k)
            rrect(cr, x + 16 * UI, y + 14 * UI, tw, 36 * UI, 18 * UI)
            cr.set_source_rgba(*txt, .07)
            cr.fill()
            gfx.fade_end(cr, k)
        ends = [(lerp(sum(s['spots'][p]) / 2 if p in s['spots'] else s['l'], x + 16 * UI + cw * (i + .5), k)) for i, p in enumerate(PAGES)]
        cy = lerp(my, y + 32 * UI, k)
        i = min(2, max(0, int(self.tab_x.x)))
        px = lerp(ends[i], ends[i + 1], self.tab_x.x - i)
        dw, dh = lerp(30 * z, cw - 6 * UI, k), lerp(26 * z, 30 * UI, k)
        rrect(cr, px - dw / 2, cy - dh / 2, dw, dh, dh / 2)
        cr.set_source_rgba(*acc, .3)
        cr.fill()
        drawers = (draw_bt_icon, lambda c, a, b, q, col: draw_wifi_icon(c, a, b, q, col, 3),
                   lambda c, a, b, q, col: draw_vol_icon(c, a, b, q, col, .8, bool(self.s.get('muted'))), lambda c, a, b, q, col: draw_sun_icon(c, a, b, q, col, .6))
        for n, page in enumerate(PAGES):
            hot = self._zone('tab:' + page, 'r', 16 + cw / UI * n, 14, cw / UI, 36) if k > .9 else False
            act = 1 - clamp(abs(n - self.tab_x.x))
            drawers[n](cr, ends[n], cy, lerp(15 * z, 17 * UI, k), (*(acc if act > .5 else txt), .55 + .45 * act + (.12 if hot else 0) + .45 * (1 - act) * (1 - k)))

    def _tabs(self, cr, w, txt, acc):
        x0, y0, tw, h = 16.0, 14.0, w - 32.0, 36.0
        rrect(cr, x0, y0, tw, h, 18)
        cr.set_source_rgba(*txt, .07)
        cr.fill()
        cw = tw / 4
        px = self.tab_x.x
        rrect(cr, x0 + 3 + cw * px, y0 + 3, cw - 6, h - 6, 15)
        cr.set_source_rgba(*acc, .3)
        cr.fill()
        drawers = (lambda c, x, y, s, col: draw_bt_icon(c, x, y, s, col),
                   lambda c, x, y, s, col: draw_wifi_icon(c, x, y, s, col, 3),
                   lambda c, x, y, s, col: draw_vol_icon(c, x, y, s, col, .8, bool(self.s.get('muted'))),
                   lambda c, x, y, s, col: draw_sun_icon(c, x, y, s, col, .6))
        for i, page in enumerate(PAGES):
            hot = self._zone('tab:' + page, 'r', x0 + cw * i, y0, cw, h)
            act = 1 - clamp(abs(i - px))
            col = (*(acc if act > .5 else txt), .55 + .45 * act + (.12 if hot else 0))
            drawers[i](cr, x0 + cw * (i + .5), y0 + h / 2, 17, col)

    # ---- shared widgets
    def _switch(self, cr, key, x, y, on, acc, txt):
        k = self._tog(key, on)
        hot = self._zone(key, 'r', x - 6, y - 6, 58, 36)
        if gfx.paper():
            return gfx.paper_switch(cr, x, y, 46, 24, k, .8 if hot else 0)
        rrect(cr, x, y, 46, 24, 12)
        cr.set_source_rgba(*[lerp(txt[i] * .3, acc[i], k) for i in range(3)], 1)
        cr.fill()
        cr.arc(x + 12 + 22 * k, y + 12, 9.2 + (.8 if hot else 0), 0, math.tau)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.fill()

    def _head(self, cr, w, title, status, y, txt, acc):
        dl(cr, gfx.text_layout(title, 19, True), 22, y, (*txt, 1))
        dl(cr, gfx.text_layout(status, 12), 23, y + 28, (*txt, .55))

    def _row(self, cr, key, x, y, w, h, hot, active, acc, txt, since, idx):
        rev = ease_back((since - .06 - idx * .035) / .34)
        return rev

    def _slider(self, cr, key, y, label, value, icon, acc, txt, since, big=True):
        x0, x1 = 22.0, PAGE_W[self.page] - 22.0
        h = 56.0 if big else 40.0
        v = value / 100.0
        hot = self._zone(key, 'r', x0 - 8, y - 8, x1 - x0 + 16, h + 16)
        dragging = self.drag and self.drag[0] == key
        rev = ease_back((since - .1) / .4)
        cr.save()
        cr.translate((x0 + x1) / 2, y + h / 2)
        cr.scale(max(.01, rev), max(.01, rev))
        cr.translate(-(x0 + x1) / 2, -(y + h / 2))
        if gfx.style() == 'liquid':                # a thin line with a round knob; same hit area
            my, ir = y + h / 2, min(20.0, h / 2)
            cr.arc(x0 + ir, my, ir, 0, math.tau)
            cr.set_source_rgba(*txt, .08)
            cr.fill()
            icon(cr, x0 + ir, my, ir * .95, (*txt, .95))
            lx0, lx1 = self._track(key)
            kx = lx0 + (lx1 - lx0) * v
            if gfx.paper():
                gfx.paper_slider(cr, lx0, lx1, my, v, 1.0 if dragging else 0.0)
                live(cr, '%d' % round(value), 15, True, x1 - 16, my, (*txt, .95))
                cr.restore()
                dl(cr, gfx.text_layout(label, 12, True), x0 + 6, y - 22, (*txt, .6))
                return
            cr.plain = True
            for a_, b_, c_ in ((lx0, lx1, gfx.two((*txt, .22), (0, 0, 0, .16))), (lx0, max(lx0 + 5, kx), (*acc, 1))):
                rrect(cr, a_, my - 2.5, b_ - a_, 5, 2.5)
                cr.set_source_rgba(*c_)
                cr.fill()
            kr = 9.5 + (1.5 if (hot or dragging) else 0)
            for r_, c_ in ((kr + 1.5, (0, 0, 0, .18)), (kr, (1, 1, 1, 1))):
                cr.arc(kx, my, r_, 0, math.tau)
                cr.set_source_rgba(*c_)
                cr.fill()
            cr.plain = False
            live(cr, '%d' % round(value), 15, True, x1 - 16, my, (*txt, .95))
            cr.restore()
            dl(cr, gfx.text_layout(label, 12, True), x0 + 6, y - 22, (*txt, .6))
            return
        rrect(cr, x0, y, x1 - x0, h, h / 2)
        cr.set_source_rgba(*txt, .1)
        cr.fill()
        fw = max(h, (x1 - x0) * v)
        cr.save()
        rrect(cr, x0, y, x1 - x0, h, h / 2)
        cr.clip()
        g = cairo.LinearGradient(x0, 0, x1, 0)
        g.add_color_stop_rgba(0, *[min(1, c_ + .15) for c_ in acc], 1)
        g.add_color_stop_rgba(1, *acc, 1)
        rrect(cr, x0, y, fw, h, h / 2)
        cr.set_source(g)
        cr.fill()
        # soft shine that drifts along the fill
        shine = (self.t * 80) % (fw + 60) - 30
        sg = cairo.LinearGradient(x0 + shine - 24, 0, x0 + shine + 24, 0)
        sg.add_color_stop_rgba(0, 1, 1, 1, 0)
        sg.add_color_stop_rgba(.5, 1, 1, 1, .14)
        sg.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(sg)
        cr.rectangle(x0, y, fw, h)
        cr.fill()
        cr.restore()
        icon(cr, x0 + h / 2, y + h / 2, h * .42, (1, 1, 1, 1) if v > .08 else (*txt, .85))
        live(cr, '%d' % round(value), 18, True, x1 - 30, y + h / 2, (1, 1, 1, 1) if v > .86 else (*txt, .95))
        kx = x0 + fw - 4
        cr.arc(kx, y + h / 2, 3.2 + (1.6 if (hot or dragging) else 0), 0, math.tau)
        cr.set_source_rgba(1, 1, 1, .95)
        cr.fill()
        cr.restore()
        dl(cr, gfx.text_layout(label, 12, True), x0 + 6, y - 22, (*txt, .6))

    def _list_row(self, cr, key, y, w, title, sub, active, acc, txt, drawer, right, since, idx, enabled=True):
        rev = ease_back((since - .05 - idx * .04) / .34)
        if rev <= .01:
            return
        x0, rh = 16.0, ROW_H - 4
        if self.view is not None and (y + rh < self.view[0] or y > self.view[1]):
            return
        if self.view is not None:
            zt, zb = max(y, self.view[0]), min(y + rh, self.view[1])
            hot = enabled and self._zone(key, 'r', x0, zt, w - 32, max(0.0, zb - zt))
        else:
            hot = enabled and self._zone(key, 'r', x0, y, w - 32, rh)
        cr.save()
        cr.translate(w / 2, y + rh / 2)
        cr.scale(1, max(.01, rev))
        cr.translate(-w / 2, -(y + rh / 2))
        rrect(cr, x0, y, w - 32, rh, 16)
        cr.set_source_rgba(*(acc if active else txt), .22 if active else (.1 if hot else .04))
        cr.fill()
        drawer(cr, x0 + 26, y + rh / 2, 18, (*(acc if active else txt), 1.0 if active else .85))
        dl(cr, gfx.make_layout(title, 14, True, width=w - 150, lines=1), x0 + 52, y + 8, (*txt, 1))
        if sub:
            dl(cr, gfx.make_layout(sub, 11, False, width=w - 150, lines=1), x0 + 52, y + 27, (*(acc if active else txt), .6))
        right(cr, w - 16 - 14, y + rh / 2)
        cr.restore()

    # ---- scrolling list viewport
    def _begin_list(self, cr, w, key, top, content_h, view_h):
        """Clip to the list area and return the current scroll offset (springy, clamped)."""
        limit = max(0.0, content_h - view_h)
        self.scroll_info[key] = (content_h, view_h)
        self.ltarget[key] = clamp(self.ltarget[key], 0.0, limit)
        off = clamp(self.lscroll[key].x, -14.0, limit + 14.0) if limit > 0 else 0.0
        cr.save()
        cr.rectangle(0, top - 4, w, view_h + 8)
        cr.clip()
        self.view = (top, top + view_h)
        return off

    def _end_list(self, cr, w, key, top, view_h, off, txt):
        cr.restore()
        self.view = None
        content_h, _ = self.scroll_info[key]
        if content_h > view_h + 1:
            th = max(26.0, view_h * view_h / content_h)
            ty = top + (view_h - th) * clamp(off / max(1.0, content_h - view_h))
            rrect(cr, w - 9, ty, 3.5, th, 1.75)
            cr.set_source_rgba(*txt, .22)
            cr.fill()

    # ---- bluetooth
    def _page_bt(self, cr, txt, acc, w, readonly=False):
        since = time.monotonic() - self._row_t0
        on = bool(self.s.get('bt_on'))
        n = self.s.get('bt_n') or 0
        self._head(cr, w, '蓝牙', ('已连接 %d 台' % n) if (on and n) else ('未连接设备' if on else '已关闭'), 66, txt, acc)
        self._switch(cr, 'bt:toggle', w - 70, 70, on, acc, txt)
        if on:
            hot = self._zone('bt:scan', 'c', w - 100, 82, 16)
            cr.arc(w - 100, 82, 15, 0, math.tau)
            cr.set_source_rgba(*txt, .16 if hot else .08)
            cr.fill()
            spin = self.t * 6 if self.scanning else 0.0
            cr.save()
            cr.translate(w - 100, 82)
            cr.rotate(spin)
            cr.set_source_rgba(*txt, .9)
            cr.set_line_width(1.6)
            cr.set_line_cap(1)
            cr.new_path()
            cr.arc(0, 0, 6, .6, math.tau - .6)
            cr.stroke()
            cr.restore()
        y = 124.0
        if not on:
            ctext(cr, '蓝牙已关闭', 13, False, w / 2, y + 12, (*txt, .4))
            return
        sawnew = False
        idx = 0
        if not self.bt_list:
            ctext(cr, '没有已配对的设备，点右上角搜索', 12.5, False, w / 2, y + 14, (*txt, .45))
        has_new = any(not d['paired'] for d in self.bt_list)
        n_rows = len(self.bt_list) + (1 if has_new else 0)
        view_h = max(1, min(6, n_rows)) * ROW_H
        content_h = len(self.bt_list) * ROW_H + (22 if has_new else 0)
        top = y
        off = self._begin_list(cr, w, 'bt', top, content_h, view_h)
        y = top - off
        for item in self.bt_list:
            if not item['paired'] and not sawnew:
                sawnew = True
                dl(cr, gfx.text_layout('可配对的新设备', 11), 24, y + 2, (*txt, .45))
                y += 22
            sub = '已连接 · 点击断开' if item['connected'] else ('已配对' if item['paired'] else '点击配对')
            busy = self.bt_busy.get(item['mac'])
            kind = device_kind(item['name'])

            def right(c, rx, ry, item=item, busy=busy):
                if busy:
                    for k in range(3):
                        a = .3 + .7 * (.5 + .5 * math.sin(self.t * 8 - k * 1.1))
                        c.arc(rx - 16 + k * 8, ry, 2.2, 0, math.tau)
                        c.set_source_rgba(*acc, a)
                        c.fill()
                elif item['connected']:
                    c.set_source_rgba(*acc, 1)
                    c.set_line_width(2)
                    c.set_line_cap(1)
                    c.move_to(rx - 6, ry)
                    c.line_to(rx - 2, ry + 4)
                    c.line_to(rx + 6, ry - 4)
                    c.stroke()
            self._list_row(cr, 'bt:' + item['mac'], y, w, item['name'], sub, item['connected'], acc, txt,
                           lambda c, x, yy, s, col, kind=kind: draw_device_icon(c, x, yy, s, col, kind), right, since, idx)
            y += ROW_H
            idx += 1
        self._end_list(cr, w, 'bt', top, view_h, off, txt)

    # ---- wifi
    def _page_wifi(self, cr, txt, acc, w, readonly=False):
        since = time.monotonic() - self._row_t0
        on = self.s.get('wifi_on', True) is not False
        sig, ssid = self.s.get('wifi'), self.s.get('ssid') or ''
        status = '已关闭' if not on else ((('%s · %d%%' % (ssid or '已连接', sig)) if sig is not None else '未连接'))
        self._head(cr, w, 'Wi-Fi', status, 66, txt, acc)
        self._switch(cr, 'wifi:toggle', w - 70, 70, on, acc, txt)
        if on:
            hot = self._zone('wifi:scan', 'c', w - 100, 82, 16)
            cr.arc(w - 100, 82, 15, 0, math.tau)
            cr.set_source_rgba(*txt, .16 if hot else .08)
            cr.fill()
            cr.set_source_rgba(*txt, .9)
            cr.set_line_width(1.6)
            cr.set_line_cap(1)
            cr.new_path()
            cr.arc(w - 100, 82, 6, .6, math.tau - .6)
            cr.stroke()
        y = 124.0
        if not on:
            ctext(cr, 'Wi-Fi 已关闭', 13, False, w / 2, y + 12, (*txt, .4))
            return
        items = sorted(self.wifi_list, key=lambda a: (not a['active'], not self.known.get(a['ssid'], False), -a['signal']))
        if not items:
            ctext(cr, '正在扫描网络…', 12.5, False, w / 2, y + 14, (*txt, .45))
        extra = 56.0 if self.pw_for else 0.0
        view_h = max(1, min(6, len(items))) * ROW_H + extra
        content_h = len(items) * ROW_H + extra
        top = y
        off = self._begin_list(cr, w, 'wifi', top, content_h, view_h)
        y = top - off
        for idx, item in enumerate(items):
            sub = '已连接 · 点击断开' if item['active'] else ('已保存' if self.known.get(item['ssid']) else '')
            busy = self.wifi_busy.get(item['ssid'])
            level = 3 if item['signal'] >= 66 else (2 if item['signal'] >= 36 else 1)

            def right(c, rx, ry, item=item, busy=busy):
                if busy:
                    for k in range(3):
                        a = .3 + .7 * (.5 + .5 * math.sin(self.t * 8 - k * 1.1))
                        c.arc(rx - 16 + k * 8, ry, 2.2, 0, math.tau)
                        c.set_source_rgba(*acc, a)
                        c.fill()
                    return
                if item['secure']:
                    c.set_source_rgba(*txt, .5)
                    rrect(c, rx - 20, ry - 3, 8, 7, 2)
                    c.fill()
                    c.set_line_width(1.3)
                    c.new_path()
                    c.arc(rx - 16, ry - 3, 2.6, math.pi, 0)
                    c.stroke()
                if item['active']:
                    c.set_source_rgba(*acc, 1)
                    c.set_line_width(2)
                    c.set_line_cap(1)
                    c.move_to(rx - 6, ry)
                    c.line_to(rx - 2, ry + 4)
                    c.line_to(rx + 6, ry - 4)
                    c.stroke()
            self._list_row(cr, 'wifi:' + item['ssid'], y, w, item['ssid'], sub, item['active'], acc, txt,
                           lambda c, x, yy, s, col, lv=level: draw_wifi_icon(c, x, yy, s, col, lv), right, since, idx)
            y += ROW_H
            if self.pw_for == item['ssid']:
                self.entry_rect = (22.0, y, w - 44.0 - 40.0, 36.0)
                self._zone('pw:cancel', 'c', w - 38, y + 18, 15)
                cr.arc(w - 38, y + 18, 14, 0, math.tau)
                cr.set_source_rgba(*txt, .1)
                cr.fill()
                cr.set_source_rgba(*txt, .8)
                cr.set_line_width(1.6)
                cr.set_line_cap(1)
                for s_ in (-1, 1):
                    cr.move_to(w - 38 - 4, y + 18 - 4 * s_)
                    cr.line_to(w - 38 + 4, y + 18 + 4 * s_)
                cr.stroke()
                y += 56
        self._end_list(cr, w, 'wifi', top, view_h, off, txt)

    # ---- volume
    def _page_vol(self, cr, txt, acc, w, readonly=False):
        if self.vol_sub:
            return self._page_apps(cr, txt, acc, w)
        since = time.monotonic() - self._row_t0
        muted = bool(self.s.get('muted'))
        self._head(cr, w, '音量', '静音' if muted else '%d%%' % round(self.disp['vol'].x), 66, txt, acc)
        # speaker icon button doubles as mute toggle
        hotm = self._zone('mute:vol', 'c', w - 36, 82, 18)
        cr.arc(w - 36, 82, 17, 0, math.tau)
        cr.set_source_rgba(*(acc if not muted else txt), .22 if not muted else .1)
        cr.fill()
        draw_vol_icon(cr, w - 36, 82, 18, (*(acc if not muted else txt), 1), clamp(self.disp['vol'].x / 100), muted)
        self._slider(cr, 'vol', 122.0, '', self.disp['vol'].x,
                     lambda c, x, y, s, col: draw_vol_icon(c, x, y, s, col, clamp(self.disp['vol'].x / 100), muted),
                     acc, txt, since)
        # entry to the per-app volume sub-page
        apps = self.apps or []
        playing = sum(1 for g in apps if not g['corked'])
        sub_ = ('%d 个应用正在播放' % playing) if playing else (('%d 个应用' % len(apps)) if apps else '没有应用在播放声音')
        self._list_row(cr, 'vol:apps', 192.0, w, '应用音量', sub_, False, acc, txt,
                       draw_apps_icon, draw_chevron(txt), since, 0)
        y = 196.0 + ROW_H
        dl(cr, gfx.text_layout('输出设备', 12, True), 24, y, (*txt, .55))
        y += 24
        rows = self.sinks[:5]
        if not rows:
            ctext(cr, '正在读取输出设备…', 12.5, False, w / 2, y + 14, (*txt, .45))
        for idx, s_ in enumerate(rows):
            active = s_['name'] == self.default_sink
            kind = sink_kind(s_['name'], s_['desc'])
            name = self._nice(s_['desc'])

            self._list_row(cr, 'sink:%d' % idx, y, w, name, '当前输出' if active else '', active, acc, txt,
                           lambda c, x, yy, sz, col, kind=kind: draw_device_icon(c, x, yy, sz, col, 'headphones' if kind == 'headphones' else 'speaker'),
                           self._device_check(acc, active), since, idx)
            y += ROW_H
        y = 220 + ROW_H + max(1, len(rows)) * ROW_H + 6
        dl(cr, gfx.text_layout('输入设备', 12, True), 24, y, (*txt, .55))
        y += 24
        view_h = self._source_height()
        self.source_view = (y, y + view_h)
        sources = self.sources or []
        off = self._begin_list(cr, w, 'sources', y, len(sources) * ROW_H, view_h)
        if not sources:
            message = '正在读取输入设备…' if self.sources is None else '没有可用的麦克风'
            ctext(cr, message, 12.5, False, w / 2, y + 14, (*txt, .45))
        for idx, source in enumerate(sources):
            name = source['name']
            desc = source.get('description', name)
            if desc == 'Meteor Lake-P HD Audio Controller Digital Microphone':
                desc = '内置麦克风'
            active = name == self.default_source
            self._list_row(cr, 'source:' + name, y + idx * ROW_H - off, w, self._nice(desc),
                           '当前输入' if active else '', active, acc, txt,
                           draw_mic_icon, self._device_check(acc, active), since, min(idx, MIC_ROWS),
                           enabled=not self.switching_source)
        self._end_list(cr, w, 'sources', y, view_h, off, txt)
        y += view_h + 6
        mic_muted = self.mic_muted
        hotmic = self._zone('mute:mic', 'c', 34, y + 20, 16)
        cr.arc(34, y + 20, 15, 0, math.tau)
        cr.set_source_rgba(*(acc if not mic_muted else txt), .22 if not mic_muted else .1)
        cr.fill()
        draw_mic_icon(cr, 34, y + 20, 15, (*(acc if not mic_muted else txt), 1), mic_muted)
        self._mini_slider(cr, 'mic', 58.0, w - 70.0, y + 20, self.disp['mic'].x, acc, txt)

    def _page_apps(self, cr, txt, acc, w):
        since = time.monotonic() - self._row_t0
        apps = self.apps or []
        # back button + title
        hot = self._zone('apps:back', 'c', 36, 82, 18)
        cr.arc(36, 82, 17, 0, math.tau)
        cr.set_source_rgba(*txt, .14 if hot else .08)
        cr.fill()
        cr.set_source_rgba(*txt, .9)
        cr.set_line_width(2.4)
        cr.set_line_cap(1)
        cr.set_line_join(1)
        cr.move_to(39, 75)
        cr.line_to(32, 82)
        cr.line_to(39, 89)
        cr.stroke()
        dl(cr, gfx.text_layout('应用音量', 19, True), 62, 66, (*txt, 1))
        playing = sum(1 for g in apps if not g['corked'])
        status = ('%d 个应用正在播放' % playing) if playing else ('%d 个应用已暂停' % len(apps) if apps else '没有应用在播放声音')
        dl(cr, gfx.text_layout(status, 12), 63, 94, (*txt, .55))
        top = APP_TOP
        view_h = max(1, min(APP_ROWS, len(apps))) * APP_ROW_H
        off = self._begin_list(cr, w, 'apps', top, len(apps) * APP_ROW_H, view_h)
        if not apps:
            msg = '正在读取…' if self.apps is None else '播放音乐或视频后会出现在这里'
            ctext(cr, msg, 12.5, False, w / 2, top + 26, (*txt, .45))
        x0, rh = 16.0, APP_ROW_H - 6
        for idx, g in enumerate(apps):
            y = top + idx * APP_ROW_H - off
            if y + rh < top or y > top + view_h:
                continue
            rev = ease_back((since - .05 - min(idx, APP_ROWS) * .04) / .34)
            if rev <= .01:
                continue
            cr.save()
            cr.translate(w / 2, y + rh / 2)
            cr.scale(1, max(.01, rev))
            cr.translate(-w / 2, -(y + rh / 2))
            rrect(cr, x0, y, w - 32, rh, 16)
            cr.set_source_rgba(*txt, .05)
            cr.fill()
            muted = g['mute']
            cx, cy = x0 + 30, y + rh / 2
            hotm = self._zone('appmute:' + g['gid'], 'c', cx, cy, 20)
            cr.save()
            cr.translate(cx, cy)
            s_ = self._pop('appmute:' + g['gid'])
            cr.scale(s_, s_)
            cr.arc(0, 0, 18, 0, math.tau)
            cr.set_source_rgba(*txt, .14 if hotm else .08)
            cr.fill()
            pb = self._app_icon(g)
            gfx.fade_begin(cr, .35 if muted else 1.0)
            drawn = False
            if pb is not None:
                sz = 26.0
                cr.save()
                try:
                    cr.translate(-sz / 2, -sz / 2)
                    cr.scale(sz / pb.get_width(), sz / pb.get_height())
                    Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                    cr.paint()
                    drawn = True
                except Exception:
                    self.app_icons[g['gid']] = None
                cr.restore()
            if not drawn:
                ctext(cr, (g['name'][:1] or '?').upper(), 15, True, 0, 0, (*acc, 1))
            gfx.fade_end(cr, .35 if muted else 1.0)
            if muted:
                cr.set_source_rgba(*txt, .9)
                cr.set_line_width(2.4)
                cr.move_to(-11, -11)
                cr.line_to(11, 11)
                cr.stroke()
            cr.restore()
            title = g['name'] + ('（已暂停）' if g['corked'] else '')
            dl(cr, gfx.make_layout(title, 13.5, True, width=w - 150, lines=1), x0 + 58, y + 7, (*txt, .55 if muted else 1))
            self._mini_slider(cr, 'app:' + g['gid'], x0 + 58, w - 74.0, y + 39, 0 if muted else g['vol'], acc, txt)
            cr.restore()
        self._end_list(cr, w, 'apps', top, view_h, off, txt)

    @staticmethod
    def _device_check(acc, active):
        def draw(cr, x, y):
            if active:
                cr.set_source_rgba(*acc, 1)
                cr.set_line_width(2)
                cr.set_line_cap(1)
                cr.move_to(x - 6, y)
                cr.line_to(x - 2, y + 4)
                cr.line_to(x + 6, y - 4)
                cr.stroke()
        return draw

    def _mini_slider(self, cr, key, x0, x1, y, value, acc, txt):
        v = clamp(value / 100)
        hot = self._zone(key, 'r', x0 - 6, y - 12, x1 - x0 + 12, 24)
        dragging = self.drag and self.drag[0] == key
        cr.set_line_width(5)
        cr.set_line_cap(1)
        cr.set_source_rgba(*txt, .14)
        cr.move_to(x0, y)
        cr.line_to(x1, y)
        cr.stroke()
        px = x0 + (x1 - x0) * v
        cr.set_source_rgba(*acc, 1)
        cr.move_to(x0, y)
        cr.line_to(px, y)
        cr.stroke()
        cr.arc(px, y, 6 + (2 if (hot or dragging) else 0), 0, math.tau)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.fill()
        live(cr, '%d' % round(value), 11.5, False, x1 + 24, y, (*txt, .55))

    @staticmethod
    def _nice(desc):
        d = desc.replace('Family 17h/19h/1ah HD Audio Controller', '').replace('Analog Stereo', '').strip()
        return d[:28] if d else desc

    # ---- brightness
    def _page_bright(self, cr, txt, acc, w, readonly=False):
        since = time.monotonic() - self._row_t0
        b = self.disp['bright'].x
        self._head(cr, w, '亮度', '%d%%' % round(b), 66, txt, acc)
        draw_sun_icon(cr, w - 36, 82, 24, (*acc, 1), clamp(b / 100))
        self._slider(cr, 'bright', 122.0, '', b, lambda c, x, y, s, col: draw_sun_icon(c, x, y, s, col, clamp(b / 100)),
                     acc, txt, since)

    # ------------------------------------------------------------------ input
    def _on_motion(self, ctl, x, y):
        self.pointer = (x + self.L, y)
        self._start_frames()

    def _on_leave(self, ctl):
        self.pointer = None
        self._start_frames()

    def _local(self, x, y):
        bx, by, _, _ = self._rect()
        return (x + self.L - bx) / UI, (y - by) / UI

    def _hit(self, p):
        for key, shape, a in reversed(self.zones):
            if self._inside(shape, a, p):
                return key
        return None

    SLIDER_RANGE = {'vol': (22.0, -22.0), 'bright': (22.0, -22.0), 'mic': (58.0, -70.0)}

    def _track(self, key):
        """Where the line of a slider starts and ends: both the drawing and the pointer go by this."""
        a, b = (74.0, -74.0) if key.startswith('app:') else self.SLIDER_RANGE[key]
        if key in ('vol', 'bright') and gfx.style() == 'liquid':      # between the round icon and the number
            a, b = 76.0, -66.0
        return a, PAGE_W[self.page] + b

    def _shown(self, key):
        if key.startswith('app:'):
            g = self._app(key[4:])
            return 0.0 if not g or g['mute'] else float(g['vol'])
        return self.disp[key].x

    def _frac(self, key, px):
        x0, x1 = self._track(key)
        return clamp((px - x0) / max(1.0, x1 - x0))

    def _drag_begin(self, g, x, y):
        p = self._local(x, y)
        key = self._hit(p)
        self.press = (p, key)
        if key in ('vol', 'bright', 'mic') or (key or '').startswith('app:'):
            x0, x1 = self._track(key)
            if key in ('vol', 'bright') and gfx.style() == 'liquid' and not x0 - 16 <= p[0] <= x1 + 16:
                self.press = (p, None)                   # on the icon or the number, not on the line
                self._start_frames()
                return
            # taken by the knob: it stays under the finger exactly as it was; anywhere else it jumps there
            off = p[0] - (x0 + (x1 - x0) * clamp(self._shown(key) / 100))
            knob = gfx.style() == 'liquid' or key not in ('vol', 'bright')
            self.grab = off if knob and abs(off) <= 13 else 0.0
            v = self._frac(key, p[0] - self.grab) * 100
            self.drag = (key, v)
            self.send(key, v)
        self._start_frames()

    def _drag_update(self, g, dx, dy):
        if self.drag and self.press:
            key = self.drag[0]
            v = self._frac(key, self.press[0][0] + dx / UI - self.grab) * 100
            self.drag = (key, v)
            self.send(key, v)
            self._start_frames()

    def _drag_end(self, g, dx, dy):
        press, self.press = self.press, None
        d, self.drag = self.drag, None
        if press is None:
            return
        if d:
            self.send(d[0], d[1], final=True)
        elif abs(dx) < 8 and abs(dy) < 8 and press[1]:
            self._act(press[1])
        self._start_frames()

    def _act(self, key):
        self._press(key)
        if key.startswith('tab:'):
            self.set_page(key[4:])
        elif key == 'bt:toggle':
            self.toggle_bt()
        elif key == 'bt:scan':
            self.scan_bt()
        elif key.startswith('bt:'):
            mac = key[3:]
            for it in self.bt_list:
                if it['mac'] == mac:
                    self.bt_action(it)
        elif key == 'wifi:toggle':
            self.toggle_wifi()
        elif key == 'wifi:scan':
            self.load_wifi(True)
        elif key.startswith('wifi:'):
            ssid = key[5:]
            for it in self.wifi_list:
                if it['ssid'] == ssid:
                    self.wifi_action(it)
        elif key == 'pw:cancel':
            self.pw_for = None
        elif key.startswith('mute:'):
            self.toggle_mute(key[5:])
        elif key == 'vol:apps':
            self.open_apps(True)
        elif key == 'apps:back':
            self.open_apps(False)
        elif key.startswith('appmute:'):
            self.toggle_app_mute(key[8:])
        elif key.startswith('sink:'):
            self.pick_sink(int(key[5:]))
        elif key.startswith('source:'):
            self.pick_source(key[7:])

    def _on_password(self, entry):
        text = entry.get_text()
        ssid = self.pw_for
        if ssid and text:
            self.pw_for = None
            self._wifi_run(ssid, ['nmcli', 'dev', 'wifi', 'connect', ssid, 'password', text], '连接 Wi-Fi')

    def _on_scroll(self, ctl, dx, dy):
        if not self.is_open or abs(dy) < .01:
            return True
        step = -dy * 3
        key = {'wifi': 'wifi', 'bluetooth': 'bt'}.get(self.page)
        if self.page == 'volume' and self.vol_sub:
            key = 'apps'
        elif self.page == 'volume' and self.local:
            top, bottom = self.source_view
            if top <= self.local[1] <= bottom:
                key = 'sources'
        if key:
            info = self.scroll_info.get(key)
            if info:
                limit = max(0.0, info[0] - info[1])
                self.ltarget[key] = clamp(self.ltarget[key] + dy * ROW_H * .9, 0.0, limit)
            self._start_frames()
            return True
        if self.page == 'volume':
            self.send('vol', clamp(float(self.s.get('vol') or 0) + step, 0, 100), final=True)
        elif self.page == 'brightness':
            self.send('bright', clamp(float(self.s.get('bright') or 0) + step, 1, 100), final=True)
        self._start_frames()
        return True

    def _on_key(self, ctl, keyval, keycode, state):
        name = Gdk.keyval_name(keyval)
        if name == 'Escape':
            if self.pw_for:
                self.pw_for = None
            elif self.vol_sub:
                self.open_apps(False)
            else:
                self.close()
            return True
        if self.pw_for:
            return False
        if name in ('1', '2', '3', '4'):
            self.set_page(PAGES[int(name) - 1])
        elif name == 'Tab':
            self.set_page(PAGES[(PAGES.index(self.page) + 1) % 4])
        elif name in ('Left', 'Right') and self.page in ('volume', 'brightness'):
            d = 3 if name == 'Right' else -3
            key = 'vol' if self.page == 'volume' else 'bright'
            cur = float(self.s.get('vol' if key == 'vol' else 'bright') or 0)
            self.send(key, cur + d, final=True)
        else:
            return False
        self._start_frames()
        return True


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / 'island.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    app = Gtk.Application(application_id='dev.pr.StatusIsland', flags=Gio.ApplicationFlags.FLAGS_NONE)
    holder = {}

    def on_activate(a):
        a.hold()
        holder['island'] = StatusIsland(a)

    app.connect('activate', on_activate)
    app.run([])


if __name__ == '__main__':
    gfx.by_cpu()
    main()
