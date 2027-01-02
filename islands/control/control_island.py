#!/usr/bin/env python3
"""Archipel Control Center (速控中心): appearance, wallpaper quick-switch, system toggles, power & tools.

Designed to complement — never duplicate — the dedicated Wi-Fi, Bluetooth, Volume, and Brightness bar controls.
Triggered by right-clicking the middle widget on the top bar (or via `archipel control`), growing cleanly out of
the center bar pill in `fused` mode with shared compositor liquid glass and zero extra idle memory inside host.py.
"""
import json
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _p in (ROOT / 'islands/kit', ROOT / 'notifd', ROOT / 'settings-app'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import kit  # noqa: E402

kit.start()

import cairo  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
from live import through  # noqa: E402
from gfx import INK, THEME, Spring, clamp, hex_rgb, lerp, mix, rrect  # noqa: E402

PW = 384.0
PAD = 36
TOP = 48.0
RADIUS = 26.0
PILL_W, PILL_H = 140.0, 34.0
INNER_X = 14.0
INNER_W = PW - INNER_X * 2  # 356.0
NOTIFD_STATE = Path.home() / '.local/state/notifd/state.json'
STYLE_FILE = Path.home() / '.local/state/desk-style/style.json'
RECORD_NOTE = kit.RUN / 'recording.json'

FACES = (
    ('fused', '连体玻璃'),
    ('capsules', '独立胶囊'),
    ('words', '只有字'),
    ('stickers', '趣味贴纸'),
)
FACE_NAMES = dict(FACES)

STYLES = (
    ('liquid', '液态'),
    ('black', '纯色'),
    ('material', 'Material'),
)

HONOR_FW_MODE = Path('/sys/devices/platform/huawei-wmi/firmware_power_mode')
HONOR_CTL = Path.home() / '.local/bin/honor-ctl'
HONOR_GUI = Path.home() / '.local/bin/honor-control-center'

PROFILES = (
    ('power-saver', '省电'),
    ('balanced', '智能'),
    ('performance', '高能'),
    ('hunter', '狂战'),
) if (HONOR_FW_MODE.exists() and HONOR_CTL.is_file()) else (
    ('power-saver', '省电'),
    ('balanced', '平衡'),
    ('performance', '性能'),
)

POWER_ITEMS = (
    ('lock', '锁屏', False, False),
    ('suspend', '睡眠', False, False),
    ('logout', '注销', True, False),
    ('reboot', '重启', True, False),
    ('poweroff', '关机', True, True),
)

# 7 curated swatches from theme_engine.PALETTES (id, accent hex, label)
SWATCHES = (
    ('default', '#3584e4', '默认蓝'),
    ('catppuccin', '#cba6f7', 'Catppuccin'),
    ('tokyonight', '#7aa2f7', 'Tokyo'),
    ('gruvbox', '#fabd2f', 'Gruvbox'),
    ('nord', '#88c0d0', 'Nord'),
    ('rosepine', '#ebbcba', 'Rosé'),
    ('everforest', '#a7c080', 'Forest'),
)


def _spawn(argv, env=None):
    try:
        subprocess.Popen([str(a) for a in argv], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=env)
    except OSError:
        pass


def _ctl(cmd, timeout=0.8):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(timeout)
            s.connect(str(kit.RUN / 'ctl.sock'))
            s.sendall((cmd + '\n').encode())
            return json.loads(s.makefile().readline())
    except (OSError, ValueError):
        return None


def _load_preview_surface(path, target_w, target_h):
    """Load and center-crop an image file into a crisp ARGB32 Cairo surface (safe in worker thread)."""
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.is_file():
        return None
    try:
        # Scale by 2x for crisp HiDPI rendering inside the preview card
        pw, ph = int(target_w * 2), int(target_h * 2)
        try:
            from PIL import Image
            with Image.open(p) as im:
                im = im.convert('RGBA')
                src_r = im.width / max(1, im.height)
                dst_r = pw / max(1, ph)
                if src_r > dst_r:
                    nw = max(1, round(im.height * dst_r))
                    x0 = (im.width - nw) // 2
                    im = im.crop((x0, 0, x0 + nw, im.height))
                else:
                    nh = max(1, round(im.width / dst_r))
                    y0 = (im.height - nh) // 2
                    im = im.crop((0, y0, im.width, y0 + nh))
                im = im.resize((pw, ph), Image.Resampling.LANCZOS)
                # Convert RGBA -> premultiplied BGRA for Cairo ARGB32 (little-endian)
                r, g, b, a = im.split()
                bgra = Image.merge('RGBA', (b, g, r, a)).tobytes()
                buf = bytearray(bgra)
                return cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, pw, ph, pw * 4), buf
        except Exception:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(p), pw, ph, True)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, pw, ph)
            cr = cairo.Context(surf)
            iw, ih = pb.get_width(), pb.get_height()
            k = max(pw / max(1, iw), ph / max(1, ih))
            cr.translate((pw - iw * k) / 2, (ph - ih * k) / 2)
            cr.scale(k, k)
            Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
            cr.paint()
            return surf, None
    except Exception:
        return None, None


# ------------------------------------------------------------------ crisp Cairo vector icons
def _pen(cr, col, width=1.6):
    cairo.Context.set_source_rgba(cr, *col)
    cr.set_line_width(width)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)


def draw_gear(cr, cx, cy, s, col):
    _pen(cr, col, 1.45)
    r_in, r_mid, r_out = s * .14, s * .30, s * .41
    cr.new_path()
    cr.arc(cx, cy, r_in, 0, math.tau)
    cairo.Context.stroke(cr)
    cr.new_path()
    cr.arc(cx, cy, r_mid, 0, math.tau)
    cairo.Context.stroke(cr)
    for i in range(8):
        a = i * math.tau / 8
        cr.move_to(cx + math.cos(a) * r_mid, cy + math.sin(a) * r_mid)
        cr.line_to(cx + math.cos(a) * r_out, cy + math.sin(a) * r_out)
    cairo.Context.stroke(cr)


def draw_power_icon(cr, cx, cy, s, col):
    _pen(cr, col, 1.65)
    r = s * .38
    cr.new_path()
    cr.arc(cx, cy + .6, r, -math.pi * .28, math.pi * 1.28)
    cairo.Context.stroke(cr)
    cr.move_to(cx, cy - r - .8)
    cr.line_to(cx, cy + .2)
    cairo.Context.stroke(cr)


def draw_moon(cr, cx, cy, s, col):
    _pen(cr, col, 1.6)
    r = s * .38
    cr.new_path()
    cr.arc(cx, cy, r, math.radians(35), math.radians(245))
    cr.arc_negative(cx + r * .46, cy - r * .28, r * .76, math.radians(225), math.radians(55))
    cr.close_path()
    cairo.Context.stroke(cr)


def draw_sun(cr, cx, cy, s, col):
    _pen(cr, col, 1.5)
    r = s * .22
    cr.new_path()
    cr.arc(cx, cy, r, 0, math.tau)
    cairo.Context.stroke(cr)
    for i in range(8):
        a = i * math.tau / 8
        cr.move_to(cx + math.cos(a) * (r + 2.0), cy + math.sin(a) * (r + 2.0))
        cr.line_to(cx + math.cos(a) * (r + 3.8), cy + math.sin(a) * (r + 3.8))
    cairo.Context.stroke(cr)


def draw_bell_slash(cr, cx, cy, s, col, slashed=True):
    _pen(cr, col, 1.55)
    r = s * .28
    cr.new_path()
    cr.arc(cx, cy - s * .08, r, math.pi, 0)
    cr.line_to(cx + r, cy + s * .14)
    cr.line_to(cx + r * 1.32, cy + s * .24)
    cr.line_to(cx - r * 1.32, cy + s * .24)
    cr.line_to(cx - r, cy + s * .14)
    cr.close_path()
    cairo.Context.stroke(cr)
    cr.move_to(cx - s * .1, cy + s * .36)
    cr.line_to(cx + s * .1, cy + s * .36)
    if slashed:
        cr.move_to(cx - s * .38, cy - s * .34)
        cr.line_to(cx + s * .38, cy + s * .36)
    cairo.Context.stroke(cr)


def draw_coffee(cr, cx, cy, s, col):
    _pen(cr, col, 1.55)
    w, h = s * .56, s * .42
    x0, y0 = cx - w / 2 - 1, cy - h / 2 + 2
    cr.new_path()
    cr.move_to(x0, y0)
    cr.line_to(x0 + w, y0)
    cr.line_to(x0 + w * .88, y0 + h)
    cr.line_to(x0 + w * .12, y0 + h)
    cr.close_path()
    cairo.Context.stroke(cr)
    cr.new_path()
    cr.arc(x0 + w, y0 + h * .42, h * .28, -math.pi / 2, math.pi / 2)
    cairo.Context.stroke(cr)
    for dx in (-2.4, 1.4):
        cr.move_to(cx + dx - 1, y0 - 2.2)
        cr.line_to(cx + dx - 1, y0 - 4.8)
    cairo.Context.stroke(cr)


def draw_layers(cr, cx, cy, s, col):
    _pen(cr, col, 1.55)
    dx, dy = s * .42, s * .16
    cr.move_to(cx, cy - dy * 1.9)
    cr.line_to(cx + dx, cy - dy * .6)
    cr.line_to(cx, cy + dy * .7)
    cr.line_to(cx - dx, cy - dy * .6)
    cr.close_path()
    cairo.Context.stroke(cr)
    cr.move_to(cx - dx, cy + dy * .7)
    cr.line_to(cx, cy + dy * 2.0)
    cr.line_to(cx + dx, cy + dy * .7)
    cairo.Context.stroke(cr)


def draw_camera(cr, cx, cy, s, col):
    _pen(cr, col, 1.45)
    w, h = s * .72, s * .50
    rrect(cr, cx - w / 2, cy - h / 2 + 1, w, h, 2.5)
    cairo.Context.stroke(cr)
    cr.new_path()
    cr.arc(cx, cy + 1, s * .15, 0, math.tau)
    cairo.Context.stroke(cr)


def draw_rec(cr, cx, cy, s, col, active=False):
    _pen(cr, col, 1.5)
    cr.new_path()
    cr.arc(cx, cy, s * .36, 0, math.tau)
    cairo.Context.stroke(cr)
    cairo.Context.set_source_rgba(cr, *col)
    if active:
        rrect(cr, cx - s * .15, cy - s * .15, s * .30, s * .30, 1.5)
    else:
        cr.arc(cx, cy, s * .16, 0, math.tau)
    cairo.Context.fill(cr)


def draw_dropper(cr, cx, cy, s, col):
    _pen(cr, col, 1.45)
    d = s * .34
    # Pipette stem + diagonal collar
    cr.move_to(cx - d, cy + d)
    cr.line_to(cx + d * .35, cy - d * .35)
    cr.move_to(cx + d * .02, cy - d * .78)
    cr.line_to(cx + d * .78, cy - d * .02)
    cairo.Context.stroke(cr)
    # Filled bulb at top-right
    cr.new_path()
    cr.arc(cx + d * .62, cy - d * .62, s * .17, 0, math.tau)
    cairo.Context.set_source_rgba(cr, *col)
    cairo.Context.fill(cr)


def draw_grid_icon(cr, cx, cy, s, col):
    _pen(cr, col, 1.45)
    g = s * .16
    for dx in (-g, g):
        for dy in (-g, g):
            rrect(cr, cx + dx - 2.3, cy + dy - 2.3, 4.6, 4.6, 1.2)
            cairo.Context.stroke(cr)


def draw_honor(cr, cx, cy, s, col):
    _pen(cr, col, 1.55)
    dx, dy = s * .25, s * .32
    cr.move_to(cx - dx, cy - dy)
    cr.line_to(cx - dx, cy + dy)
    cr.move_to(cx + dx, cy - dy)
    cr.line_to(cx + dx, cy + dy)
    cr.move_to(cx - dx, cy)
    cr.line_to(cx + dx, cy)
    cairo.Context.stroke(cr)


class ControlIsland:
    def __init__(self, app):
        self.app = app
        self.win = self.catcher = self.da = None
        self.is_open = False
        self.output = 'eDP-1'
        self.screen_w = 1755.0
        self.left = 0
        self.seat, self.small, self.top = None, (PILL_W, PILL_H), TOP
        self.w = Spring(PILL_W, omega=16.0, zeta=.76)
        self.h = Spring(PILL_H, omega=15.0, zeta=.78)
        self.power_s = Spring(0.0, omega=22.0, zeta=.86)
        self.power_open = False
        self.confirm = ('', 0.0)       # (power_key, until_mono)
        self.pointer = None
        self.zones = []
        self.region = None
        self.shown_at = self.closed_at = None
        self.touched = 0.0
        self.toast_text, self.toast_until = '', 0.0

        # Live desktop state (refreshed asynchronously on open and updated optimistically on click)
        self.st = dict(
            dark=False,
            style='black',
            palette='default',
            dnd=False,
            night=False,
            night_k=4000,
            awake=False,
            face='fused',
            profile='balanced',
            has_profiles=False,
            recording=False,
            wall_mode='static',   # 'we' | 'static'
            wall_title='壁纸',
            wall_thumb=None,      # path string
            wall_id='',           # WE id or static path
            we_count=0,
            wall_busy=False,
        )
        self._thumb_path = None
        self._thumb_surf = None
        self._thumb_buf = None
        self._thumb_seq = 0
        self._last_we_id = ''

        self.frames = None
        self.listener = kit.Listener('control', self.heard)

    # ------------------------------------------------------------------ lifecycle & IPC
    def stop(self):
        if self.listener:
            self.listener.close()
            self.listener = None
        if self.is_open:
            self.is_open = False
            gfx.leave()
            gfx.glass_gone()
        for w in (self.win, self.catcher):
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
        self.win = self.catcher = self.da = None

    def heard(self, msg):
        if not isinstance(msg, dict):
            return
        if msg.get('output'):
            self.output = str(msg['output'])
        if msg.get('toggle'):
            self.close() if self.is_open else self.open()
        elif msg.get('open'):
            self.open()
        elif msg.get('close'):
            self.close()

    def build(self):
        if self.win is not None:
            return
        self.catcher = kit.layer(self.app, 'control-island-catcher', 'tblr', level='TOP', keys='NONE', zone=-1, clicks=True)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        cc = Gtk.GestureClick(button=0)
        cc.connect('pressed', lambda _g, _n, x, y: (through(self.catcher, x, y, 'ruler'), self.close()))
        blank.add_controller(cc)
        self.catcher.set_child(blank)

        self.win = kit.layer(self.app, 'control-island', 'tl', level='OVERLAY', keys='ON_DEMAND', zone=-1)
        self.da = Gtk.DrawingArea()
        self.da.set_draw_func(self.draw)

        motion = Gtk.EventControllerMotion()
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        self.da.add_controller(motion)

        click = Gtk.GestureClick(button=1)
        click.connect('released', lambda _g, _n, x, y: self.click(x, y))
        self.da.add_controller(click)

        right = Gtk.GestureClick(button=3)
        right.connect('released', lambda *_: self.close())
        self.da.add_controller(right)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)

        self.win.set_child(self.da)
        self.frames = kit.Frames(self.da, self.step, self._calm_gap)

    def _calm_gap(self):
        moving = (not (self.w.settled and self.h.settled and self.power_s.settled)
                  or not self.is_open
                  or time.monotonic() - (self.shown_at or time.monotonic()) < 0.45
                  or (self.toast_until and time.monotonic() < self.toast_until + 0.1)
                  or (self.confirm[1] and time.monotonic() < self.confirm[1] + 0.1))
        if moving or gfx.changing() or gfx.fresh():
            return 0.0
        return 0.04 if time.monotonic() - self.touched < 2.0 else 0.12

    def _sections_enabled(self):
        return (
            bool(kit.option('control.show_wallpaper', True)),
            bool(kit.option('control.show_appearance', True)),
            bool(kit.option('control.show_toggles', True)),
            bool(kit.option('control.show_power_profile', True)) and self.st['has_profiles'],
            bool(kit.option('control.show_tools', True)),
        )

    def target_height(self):
        show_wall, show_app, show_tog, show_prof, show_tools = self._sections_enabled()
        h = 12.0 + 34.0  # top pad + header
        h += 44.0 * clamp(self.power_s.x)
        if show_wall:
            h += 10.0 + 122.0
        if show_app:
            h += 10.0 + 132.0
        if show_tog:
            h += 10.0 + 104.0
        if show_prof:
            h += 10.0 + 36.0
        if show_tools:
            h += 10.0 + 34.0
        h += 14.0  # bottom pad
        return h

    def open(self):
        if self.is_open:
            return
        self.build()
        out_name, sw, _sh = barpos.screen_info()
        if out_name:
            self.output = out_name
        self.screen_w = float(sw or 1755)
        self.is_open = True
        self.power_open = False
        self.power_s.snap(0.0)
        self.confirm = ('', 0.0)
        self.shown_at = None
        self.touched = time.monotonic()

        self.seat = gfx.join('ruler', PW)
        s = self.seat
        if s:
            self.small = (max(60.0, s['r'] - s['l']), max(26.0, s['high']))
            self.top = s['top']
            panel_x = s['x']
        else:
            self.small = (PILL_W, PILL_H)
            self.top = TOP
            panel_x = (self.screen_w - PW) / 2.0
        self.left = int(max(0, panel_x - PAD))
        self.w.snap(self.small[0])
        self.h.snap(self.small[1])
        self.w.o, self.w.z = 16.5, .74
        self.h.o, self.h.z = 15.0, .76

        LS.set_margin(self.win, LS.Edge.LEFT, self.left)
        self.da.set_content_width(int(PW + 2 * PAD))
        self.da.set_content_height(int(self.top + 610 + PAD))
        THEME.refresh(force=True)
        gfx.glass_prepare()
        self.refresh_state_async()
        self.catcher.present()
        self.win.present()
        self.frames.wake()

    def close(self):
        if not self.is_open:
            return
        self.is_open = False
        self.closed_at = time.monotonic()
        self.confirm = ('', 0.0)
        gfx.leave()
        self.w.o, self.w.z = 25.0, .92
        self.h.o, self.h.z = 23.0, .92
        if self.catcher is not None:
            self.catcher.set_visible(False)
        if self.frames is not None:
            self.frames.wake()

    def step(self, dt):
        THEME.refresh()
        now = time.monotonic()
        if self.confirm[1] and now >= self.confirm[1]:
            self.confirm = ('', 0.0)
        if self.toast_until and now >= self.toast_until:
            self.toast_text, self.toast_until = '', 0.0
        self.power_s.t = 1.0 if (self.is_open and self.power_open) else 0.0
        self.power_s.step(dt)
        if self.is_open:
            self.w.t = PW
            self.h.t = self.target_height()
        else:
            self.w.t, self.h.t = self.small
            if self.w.x < self.small[0] + 45:
                gfx.back()
        self.w.step(dt)
        self.h.step(dt)
        self.da.queue_draw()
        self._input_region()
        if not self.is_open and ((self.w.settled and self.h.settled)
                                 or now - (self.closed_at or now) > 0.75
                                 or (self.w.x < self.small[0] + 5 and self.h.x < self.small[1] + 5)):
            self.win.set_visible(False)
            gfx.glass_gone()
            self.region = None
            return False
        return True

    def rect(self):
        w, h = max(8.0, self.w.x), max(8.0, self.h.x)
        # Keep horizontally centered inside the window canvas
        cx = PAD + PW / 2.0
        return cx - w / 2.0, self.top, w, h

    def _input_region(self):
        surface = self.win.get_surface() if self.win else None
        if surface is None:
            return
        key = tuple(int(v) for v in self.rect()) if self.is_open else None
        if key != self.region:
            self.region = key
            surface.set_input_region(cairo.Region([cairo.RectangleInt(*key)]) if key else cairo.Region())

    # ------------------------------------------------------------------ state reading & actions
    def toast(self, text, ttl=2.2):
        self.toast_text = text
        self.toast_until = time.monotonic() + ttl
        self.touched = time.monotonic()
        if self.frames is not None:
            self.frames.wake()

    def _set_thumb(self, path):
        if path == self._thumb_path and self._thumb_surf is not None:
            return
        self._thumb_path = path
        self._thumb_seq += 1
        seq = self._thumb_seq
        if not path:
            self._thumb_surf = self._thumb_buf = None
            return

        def work():
            surf, buf = _load_preview_surface(path, INNER_W, 122.0)

            def apply():
                if seq == self._thumb_seq:
                    self._thumb_surf = surf
                    self._thumb_buf = buf
                    self.touched = time.monotonic()
                    if self.frames is not None:
                        self.frames.wake()
                return False

            GLib.idle_add(apply)

        threading.Thread(target=work, daemon=True).start()

    def refresh_state_async(self):
        out = self.output

        def work():
            import backend as B
            import theme_engine as TE

            st = {}
            st['dark'] = TE.system_scheme_get() == 'dark'
            raw_style = B.json_get(STYLE_FILE, 'style', 'black')
            st['style'] = 'liquid' if raw_style in ('liquid', 'glass') else ('material' if raw_style == 'material' else 'black')
            st['palette'] = TE.current_palette_id()
            try:
                st['dnd'] = bool(json.loads(NOTIFD_STATE.read_text()).get('dnd'))
            except (OSError, ValueError):
                st['dnd'] = False
            st['night'] = bool(B.ncfg_get('nightlight.enabled', False) or B.ncfg_get('nightlight.force', False))
            st['night_k'] = int(B.ncfg_get('nightlight.temperature_night', 4000) or 4000)
            aw = _ctl('awake state')
            st['awake'] = bool(aw and aw.get('awake'))
            face = B.ncfg_get('bar.default.face', 'fused')
            st['face'] = face if face in FACE_NAMES else 'fused'

            if shutil.which('powerprofilesctl'):
                try:
                    r = subprocess.run(['powerprofilesctl', 'get'], capture_output=True, text=True, timeout=1.5)
                    prof = r.stdout.strip()
                    st['has_profiles'] = r.returncode == 0 and prof in ('power-saver', 'balanced', 'performance')
                    if st['has_profiles']:
                        fw = ''
                        try:
                            if HONOR_FW_MODE.exists():
                                fw = HONOR_FW_MODE.read_text().strip()
                        except OSError:
                            fw = ''
                        if fw == 'hunter':
                            st['profile'] = 'hunter'
                        elif prof == 'power-saver':
                            st['profile'] = 'power-saver'
                        elif fw == 'performance':
                            st['profile'] = 'performance'
                        elif fw == 'smart':
                            st['profile'] = 'balanced'
                        else:
                            st['profile'] = prof
                    else:
                        st['profile'] = 'balanced'
                except (OSError, subprocess.SubprocessError):
                    st['has_profiles'] = False
            else:
                st['has_profiles'] = False

            rec = False
            try:
                rpid = int(json.loads(RECORD_NOTE.read_text()).get('pid') or 0)
                if rpid > 0:
                    os.kill(rpid, 0)
                    rec = True
            except (OSError, ValueError, TypeError):
                pass
            st['recording'] = rec

            # Wallpaper state (Wallpaper Engine vs Static)
            we_id = B.we_current(out)
            we_items = B.we_list()
            st['we_count'] = len(we_items)
            if we_id:
                st['wall_mode'] = 'we'
                st['wall_id'] = we_id
                self._last_we_id = we_id
                found = next((x for x in we_items if x['id'] == we_id), None)
                st['wall_title'] = (found['title'] if found else we_id)
                st['wall_thumb'] = (found['thumb'] if found else None)
            else:
                wp = B.wall_get(out) or B.wall_get()
                st['wall_mode'] = 'static'
                st['wall_id'] = wp or ''
                st['wall_title'] = Path(wp).stem if wp else '未设置壁纸'
                st['wall_thumb'] = wp if wp and Path(wp).expanduser().is_file() else None

            def apply():
                self.st.update(st)
                self._set_thumb(st.get('wall_thumb'))
                self.touched = time.monotonic()
                if self.frames is not None:
                    self.frames.wake()
                return False

            GLib.idle_add(apply)

        threading.Thread(target=work, daemon=True).start()

    def _run_bg(self, fn, on_done=None):
        def work():
            res = None
            try:
                res = fn()
            except Exception:
                kit.report('control')
            if on_done is not None:
                GLib.idle_add(lambda: on_done(res) or False)
        threading.Thread(target=work, daemon=True).start()

    def _step_wallpaper(self, how):
        if self.st['wall_busy']:
            return
        self.st['wall_busy'] = True
        self.toast('切换壁纸中…', 3.0)
        out = self.output
        mode = self.st['wall_mode']

        def work():
            import backend as B
            if mode == 'we':
                items = B.we_list()
                if not items:
                    return None
                cur = B.we_current(out)
                ids = [x['id'] for x in items]
                if how == 'random':
                    pick_id = random.choice([i for i in ids if i != cur] or ids)
                else:
                    idx = ids.index(cur) if cur in ids else -1
                    pick_id = ids[(idx + (1 if how == 'next' else -1)) % len(ids)]
                item = next((x for x in items if x['id'] == pick_id), None)
                if item:
                    GLib.idle_add(lambda: (self.st.update(wall_id=pick_id, wall_title=item['title'], wall_thumb=item['thumb']),
                                           self._set_thumb(item['thumb'])) and False)
                ok = B.we_apply(pick_id, out)
                return ('we', ok, item['title'] if item else pick_id)
            else:
                new_path = B.wall_step(how, out)
                if not new_path:
                    new_path = B.wall_step(how, None)
                if new_path:
                    title = Path(new_path).stem
                    GLib.idle_add(lambda: (self.st.update(wall_id=new_path, wall_title=title, wall_thumb=new_path),
                                           self._set_thumb(new_path)) and False)
                return ('static', bool(new_path), Path(new_path).stem if new_path else '')

        def done(res):
            self.st['wall_busy'] = False
            if res and res[1]:
                self.toast('已切换：' + str(res[2])[:14], 2.0)
            else:
                self.toast('没有找到可切换的壁纸', 2.2)

        self._run_bg(work, done)

    def _toggle_wall_mode(self):
        if self.st['wall_busy']:
            return
        self.st['wall_busy'] = True
        out = self.output
        to_static = self.st['wall_mode'] == 'we'
        self.toast('切换为静态壁纸…' if to_static else '启动动态壁纸…', 3.0)

        def work():
            import backend as B
            if to_static:
                ok = B.we_stop(out)
                return ('static', ok)
            items = B.we_list()
            if not items:
                return ('we', False)
            cur_map = B.json_get(B.WE_DATA / 'data.json', 'current', {})
            saved = (self._last_we_id
                     or (cur_map.get(out) if isinstance(cur_map, dict) else '')
                     or B.json_get(B.WE_DATA / 'data.json', 'last', '')
                     or items[0]['id'])
            wid = saved if any(x['id'] == saved for x in items) else items[0]['id']
            ok = B.we_apply(wid, out)
            return ('we', ok)

        def done(res):
            self.st['wall_busy'] = False
            self.refresh_state_async()
            if res and res[1]:
                self.toast('已切至静态壁纸' if res[0] == 'static' else '已切至动态壁纸', 2.0)
            else:
                self.toast('切换失败', 2.0)

        self._run_bg(work, done)

    # ------------------------------------------------------------------ input
    def key(self, _c, key, _code, _mods):
        if key == Gdk.KEY_Escape:
            if self.power_open:
                self.power_open = False
                self.confirm = ('', 0.0)
                self.frames.wake()
            else:
                self.close()
            return True
        return False

    def point(self, at):
        self.pointer = at
        self.touched = time.monotonic()
        hot = self.hit(*at) if at else None
        self.da.set_cursor_from_name('pointer' if hot else None)
        if self.frames is not None:
            self.frames.wake()

    def hit(self, x, y):
        for key, zx, zy, zw, zh in reversed(self.zones):
            if zx <= x <= zx + zw and zy <= y <= zy + zh:
                return key
        return None

    def click(self, x, y):
        key = self.hit(x, y)
        if not key or not self.is_open:
            return
        self.touched = time.monotonic()
        kind, _, arg = key.partition(':')

        if kind == 'settings':
            self.close()
            _spawn(['python3', ROOT / 'settings-app/ds_app.py'])
        elif kind == 'power_toggle':
            self.power_open = not self.power_open
            self.confirm = ('', 0.0)
        elif kind == 'pwr':
            item = next((p for p in POWER_ITEMS if p[0] == arg), None)
            if item is None:
                return
            pid, label, need_confirm, _danger = item
            now = time.monotonic()
            if need_confirm and not (self.confirm[0] == pid and now < self.confirm[1]):
                self.confirm = (pid, now + 3.2)
                self.toast('再次点击「%s」确认' % label, 3.0)
                return
            self.close()
            cmds = {
                'lock': [ROOT / 'bin/archipel-lock'],
                'suspend': ['systemctl', 'suspend'],
                'logout': ['niri', 'msg', 'action', 'quit', '-s'],
                'reboot': ['systemctl', 'reboot'],
                'poweroff': ['systemctl', 'poweroff'],
            }
            _spawn(cmds[pid])
        elif kind == 'wall_step':
            self._step_wallpaper(arg)
        elif kind == 'wall_mode':
            self._toggle_wall_mode()
        elif kind == 'wall_lib':
            self.close()
            _spawn(['python3', ROOT / 'settings-app/ds_app.py'], env=dict(os.environ, DS_PAGE='wallpaper'))
        elif kind == 'scheme':
            dark = arg == 'dark'
            self.st['dark'] = dark
            self.toast('已切至深色模式' if dark else '已切至浅色模式', 2.0)

            def _do_scheme():
                import theme_engine as TE
                TE.system_scheme_set('dark' if dark else 'light')
            self._run_bg(_do_scheme, lambda _: THEME.refresh(force=True))
        elif kind == 'style':
            self.st['style'] = arg
            lbl = dict(STYLES).get(arg, arg)
            self.toast('全局材质：' + lbl, 2.0)

            def _do_style():
                import backend as B
                import theme_engine as TE
                B.json_set(TE.STYLE_FILE, 'style', arg)
                if TE.part_style_get('bar') == 'auto':
                    B.ncfg_set('bar.default.capsule_opacity', .5 if arg == 'liquid' else 1.0)
            self._run_bg(_do_style, lambda _: THEME.refresh(force=True))
        elif kind == 'palette':
            self.st['palette'] = arg
            name = next((s[2] for s in SWATCHES if s[0] == arg), arg)
            self.toast('配色：' + name, 2.0)

            def _do_pal():
                import theme_engine as TE
                TE.apply_palette(arg)
            self._run_bg(_do_pal, lambda _: THEME.refresh(force=True))
        elif kind == 'extract':
            self.toast('正在从壁纸提取配色…', 3.0)

            def _do_extract():
                import theme_engine as TE
                return TE.extract_wallpaper_palette()

            def _extracted(hx):
                THEME.refresh(force=True)
                self.toast(('已取色 ' + hx.upper()) if hx else '未能提取壁纸配色', 2.2)

            self._run_bg(_do_extract, _extracted)
        elif kind == 'dnd':
            want = not self.st['dnd']
            self.st['dnd'] = want
            self.toast('勿扰模式已开启' if want else '勿扰模式已关闭', 2.0)
            self._run_bg(lambda: subprocess.run(
                ['busctl', '--user', 'call', 'dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', 'SetDND', 'b', 'true' if want else 'false'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2))
        elif kind == 'night':
            want = not self.st['night']
            self.st['night'] = want
            self.toast('护眼夜览已开启 (%dK)' % self.st['night_k'] if want else '护眼夜览已关闭', 2.0)

            def _do_night():
                import backend as B
                B.ncfg_set('nightlight.enabled', want)
                B.ncfg_set('nightlight.force', want)
            self._run_bg(_do_night)
        elif kind == 'awake':
            want = not self.st['awake']
            self.st['awake'] = want
            self.toast('防息屏已开启' if want else '防息屏已关闭', 2.0)
            self._run_bg(lambda: _ctl('awake ' + ('on' if want else 'off')))
        elif kind == 'face':
            ids = [f[0] for f in FACES]
            nxt = ids[(ids.index(self.st['face']) + 1) % len(ids)] if self.st['face'] in ids else 'fused'
            self.st['face'] = nxt
            self.toast('顶栏形态：' + FACE_NAMES[nxt], 2.0)

            def _do_face():
                import backend as B
                B.ncfg_set('bar.default.face', nxt)
            self._run_bg(_do_face)
        elif kind == 'profile':
            self.st['profile'] = arg
            self.toast('性能模式：' + dict(PROFILES).get(arg, arg), 2.0)
            if HONOR_CTL.is_file():
                def _do_honor_profile():
                    r = subprocess.run([str(HONOR_CTL), 'power', arg],
                                       capture_output=True, text=True, timeout=5)
                    return r.returncode == 0, (r.stdout or r.stderr).strip()

                def _after_honor_profile(res):
                    if res and not res[0]:
                        self.toast(res[1][:26] if res[1] else '切换失败（需插电）', 2.8)
                    self.refresh_state_async()

                self._run_bg(_do_honor_profile, _after_honor_profile)
            else:
                self._run_bg(lambda: subprocess.run(['powerprofilesctl', 'set', arg],
                                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2))
        elif kind == 'tool':
            self.close()
            if arg == 'shot':
                GLib.timeout_add(140, lambda: _spawn([ROOT / 'bin/archipel-screenshot']) or False)
            elif arg == 'rec':
                GLib.timeout_add(100, lambda: _spawn([ROOT / 'bin/archipel', 'record']) or False)
            elif arg == 'pick':
                GLib.timeout_add(140, lambda: _spawn([ROOT / 'bin/archipel', 'pick']) or False)
            elif arg == 'arrange':
                GLib.timeout_add(80, lambda: _spawn([ROOT / 'bin/archipel', 'arrange']) or False)
            elif arg == 'honor':
                GLib.timeout_add(80, lambda: _spawn([HONOR_GUI]) or False)

        if self.frames is not None:
            self.frames.wake()

    # ------------------------------------------------------------------ drawing helpers
    def zone(self, key, x, y, w, h):
        self.zones.append((key, x, y, w, h))
        p = self.pointer
        return p is not None and x <= p[0] <= x + w and y <= p[1] <= y + h

    def label(self, cr, text, size, x, y, col, bold=False, align=0.0, width=None):
        lay = gfx.text_layout(text, size, bold) if width is None else gfx.make_layout(text, size, bold, width, 1)
        tw, th = gfx.text_size(lay)
        gfx.draw_layout(cr, lay, x - tw * align, y, col)
        return tw, th

    def draw(self, _area, cr, _w, _h):
        try:
            self.paint(gfx.skin(cr, _area))
        except Exception:
            kit.report('control')

    def paint(self, cr):
        x, y, w, h = self.rect()
        a = 1.0 if self.seat else clamp((w - PILL_W) / max(1.0, PW - PILL_W) * 3.5)
        self.zones = []
        if a < .01:
            return
        gfx.glass_origin(self.left, 0)
        gfx.fade_begin(cr, a)
        r = min(RADIUS, h / 2.0)

        full_h = max(100.0, self.target_height())
        cr.save()
        cr.translate(x, y)
        cr.scale(w / PW, h / full_h)
        gfx.shadow(cr, 0, 0, PW, full_h, RADIUS, 1.1, 8, 1)
        cr.restore()

        rrect(cr, x, y, w, h, r)
        gfx.panel_fill(cr)

        pw = (w - self.small[0]) / max(1.0, PW - self.small[0])
        ph = (h - self.small[1]) / max(1.0, full_h - self.small[1])
        ca = clamp((min(pw, ph) - .78) / .16)
        if not self.is_open:
            ca = min(ca, 1.0 - clamp((time.monotonic() - (self.closed_at or time.monotonic())) / .12))
        if ca > .004:
            if self.shown_at is None:
                self.shown_at = time.monotonic()
            cr.save()
            rrect(cr, x, y, w, h, r)
            cr.clip()
            gfx.fade_begin(cr, ca)
            self._paint_body(cr, x + (w - PW) / 2.0, y)
            gfx.fade_end(cr, ca)
            cr.restore()
        gfx.fade_end(cr, a)

    def _card_bg(self, cr, x, y, w, h, r=16.0, hot=False):
        rrect(cr, x, y, w, h, r)
        if hot:
            c = gfx.two((1, 1, 1, .14), (0, 0, 0, .09))
        else:
            c = gfx.two((1, 1, 1, .085), (0, 0, 0, .052))
        cairo.Context.set_source_rgba(cr, *c)
        cairo.Context.fill(cr)
        rrect(cr, x, y, w, h, r)
        cr.set_line_width(1.0)
        cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .10), (0, 0, 0, .06)))
        cairo.Context.stroke(cr)

    def _paint_body(self, cr, left, top):
        txt = THEME.text
        acc = THEME.accent
        ix = left + INNER_X
        cy = top + 12.0
        show_wall, show_app, show_tog, show_prof, show_tools = self._sections_enabled()

        # ── 1. Header ────────────────────────────────────────────────────────
        tw, _ = self.label(cr, '速控中心', 14.5, ix + 2, cy + 7, (*txt, 1.0), bold=True)
        if self.toast_text:
            self.label(cr, self.toast_text, 11.0, ix + tw + 12, cy + 10, (*acc, .96), bold=True, width=INNER_W - tw - 84)

        # Right icon buttons: Power + Settings
        for idx, (zkey, draw_fn, active) in enumerate((
            ('power_toggle', draw_power_icon, self.power_open),
            ('settings', draw_gear, False),
        )):
            bx = ix + INNER_W - 28.0 - idx * 34.0
            by = cy + 3.0
            hot = self.zone(zkey, bx, by, 28.0, 28.0)
            rrect(cr, bx, by, 28.0, 28.0, 14.0)
            if active:
                cairo.Context.set_source_rgba(cr, *acc, .94)
                ic = (1, 1, 1, 1)
            else:
                cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .16 if hot else .10), (0, 0, 0, .11 if hot else .06)))
                ic = (*txt, .92)
            cairo.Context.fill(cr)
            draw_fn(cr, bx + 14.0, by + 14.0, 18.0, ic)
        cy += 34.0

        # Inline expanding Power Strip
        pk = clamp(self.power_s.x)
        if pk > .02:
            ph = 44.0 * pk
            cr.save()
            cr.rectangle(ix - 2, cy, INNER_W + 4, ph)
            cr.clip()
            gfx.fade_begin(cr, clamp(pk * 1.4 - .2))
            py = cy + 6.0
            gap = 6.0
            bw = (INNER_W - gap * (len(POWER_ITEMS) - 1)) / len(POWER_ITEMS)
            now = time.monotonic()
            for i, (pid, lbl, _conf, danger) in enumerate(POWER_ITEMS):
                bx = ix + i * (bw + gap)
                confirming = self.confirm[0] == pid and now < self.confirm[1]
                hot = self.zone('pwr:' + pid, bx, py, bw, 32.0) if pk > .6 else False
                rrect(cr, bx, py, bw, 32.0, 12.0)
                if confirming:
                    cairo.Context.set_source_rgba(cr, .94, .27, .31, 1.0)
                    col = (1, 1, 1, 1)
                elif danger:
                    cairo.Context.set_source_rgba(cr, .94, .27, .31, .28 if hot else .18)
                    col = (1.0, .46, .48, 1.0) if not gfx.is_light() else (.82, .14, .18, 1.0)
                else:
                    cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .16 if hot else .10), (0, 0, 0, .11 if hot else .06)))
                    col = (*txt, .95)
                cairo.Context.fill(cr)
                self.label(cr, '确认?' if confirming else lbl, 11.5, bx + bw / 2.0, py + 8.5, col, bold=confirming or danger, align=.5)
            gfx.fade_end(cr, clamp(pk * 1.4 - .2))
            cr.restore()
            cy += ph

        # ── 2. Wallpaper Hero Card ───────────────────────────────────────────
        if show_wall:
            cy += 10.0
            wh = 122.0
            cr.save()
            rrect(cr, ix, cy, INNER_W, wh, 18.0)
            cr.clip()
            if self._thumb_surf is not None:
                cr.save()
                cr.translate(ix, cy)
                cr.scale(INNER_W / max(1, self._thumb_surf.get_width()), wh / max(1, self._thumb_surf.get_height()))
                cr.set_source_surface(self._thumb_surf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_BILINEAR)
                cr.paint()
                cr.restore()
            else:
                g = cairo.LinearGradient(ix, cy, ix + INNER_W, cy + wh)
                g.add_color_stop_rgba(0, *acc, .45)
                g.add_color_stop_rgba(1, .12, .14, .22, .85)
                cairo.Context.set_source(cr, g)
                cr.rectangle(ix, cy, INNER_W, wh)
                cairo.Context.fill(cr)

            # Top & bottom readability scrims
            scrim = cairo.LinearGradient(0, cy, 0, cy + wh)
            scrim.add_color_stop_rgba(0.0, 0, 0, 0, .54)
            scrim.add_color_stop_rgba(0.42, 0, 0, 0, .06)
            scrim.add_color_stop_rgba(0.60, 0, 0, 0, .14)
            scrim.add_color_stop_rgba(1.0, 0, 0, 0, .70)
            cairo.Context.set_source(cr, scrim)
            cr.rectangle(ix, cy, INNER_W, wh)
            cairo.Context.fill(cr)

            # Top-left badge: 动态壁纸 / 静态壁纸 + title
            is_we = self.st['wall_mode'] == 'we'
            badge_txt = '动态' if is_we else '静态'
            blay = gfx.text_layout(badge_txt, 10.0, True)
            btw, bth = gfx.text_size(blay)
            rrect(cr, ix + 10, cy + 9, btw + 18, 20, 10)
            cairo.Context.set_source_rgba(cr, 0, 0, 0, .48)
            cairo.Context.fill(cr)
            cr.arc(ix + 18, cy + 19, 3.0, 0, math.tau)
            cairo.Context.set_source_rgba(cr, *(acc if is_we else (.45, .92, .65)), 1.0)
            cairo.Context.fill(cr)
            gfx.draw_layout_raw(cr, blay, ix + 24, cy + 19 - bth / 2.0, (1, 1, 1, .96))

            # Top-right buttons: 图库 ↗  and optional 切静态/切动态
            rx = ix + INNER_W - 10.0
            for zkey, blbl in [('wall_lib', '壁纸库 ↗')] + ([('wall_mode', '切静态' if is_we else '切动态')] if self.st['we_count'] > 0 else []):
                tl = gfx.text_layout(blbl, 10.0, True)
                tw_, th_ = gfx.text_size(tl)
                bw_ = tw_ + 14.0
                rx -= bw_
                hot = self.zone(zkey, rx, cy + 9, bw_, 22.0)
                rrect(cr, rx, cy + 9, bw_, 22.0, 11.0)
                cairo.Context.set_source_rgba(cr, 1, 1, 1, .28 if hot else .16)
                cairo.Context.fill(cr)
                gfx.draw_layout_raw(cr, tl, rx + 7.0, cy + 20.0 - th_ / 2.0, (1, 1, 1, .96))
                rx -= 6.0

            # Title above bottom bar
            title_max = max(80.0, rx - (ix + btw + 36))
            self.label(cr, self.st['wall_title'], 11.0, ix + btw + 34, cy + 12, (1, 1, 1, .92), bold=True, width=title_max)

            # Bottom frosted stepper strip: ◀ 上一张 | 随机换 | 下一张 ▶
            by = cy + wh - 38.0
            gap = 6.0
            bw = (INNER_W - 20.0 - gap * 2) / 3.0
            for idx, (cmd, lbl) in enumerate((('previous', '◀ 上一张'), ('random', '随机换'), ('next', '下一张 ▶'))):
                bx = ix + 10.0 + idx * (bw + gap)
                hot = self.zone('wall_step:' + cmd, bx, by, bw, 28.0)
                rrect(cr, bx, by, bw, 28.0, 12.0)
                cairo.Context.set_source_rgba(cr, 1, 1, 1, .30 if hot else .18)
                cairo.Context.fill(cr)
                self.label(cr, lbl, 11.0, bx + bw / 2.0, by + 6.5, (1, 1, 1, .98), bold=True, align=.5)
            cr.restore()

            # Outer subtle border on wallpaper card
            rrect(cr, ix, cy, INNER_W, wh, 18.0)
            cr.set_line_width(1.0)
            cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .14), (0, 0, 0, .10)))
            cairo.Context.stroke(cr)
            cy += wh

        # ── 3. Appearance & Theme Card ───────────────────────────────────────
        if show_app:
            cy += 10.0
            ah = 132.0
            self._card_bg(cr, ix, cy, INNER_W, ah, 16.0)

            # Row 1: 深浅色模式
            r1y = cy + 10.0
            self.label(cr, '外观', 12.0, ix + 14, r1y + 8, (*txt, .80), bold=True)
            sx, sw = ix + 64.0, INNER_W - 76.0
            self._paint_seg(cr, sx, r1y, sw, 30.0,
                            [('light', '浅色'), ('dark', '深色')],
                            'dark' if self.st['dark'] else 'light', 'scheme')

            # Row 2: 全局材质
            r2y = cy + 50.0
            self.label(cr, '材质', 12.0, ix + 14, r2y + 8, (*txt, .80), bold=True)
            self._paint_seg(cr, sx, r2y, sw, 30.0, STYLES, self.st['style'], 'style')

            # Row 3: 配色圆点 + 壁纸取色
            r3y = cy + 92.0
            self.label(cr, '配色', 12.0, ix + 14, r3y + 7, (*txt, .80), bold=True)
            dot_x = sx + 11.0
            for pid, hx, _name in SWATCHES:
                active = self.st['palette'] == pid
                hot = self.zone('palette:' + pid, dot_x - 11, r3y + 3, 22, 22)
                if active or hot:
                    cr.new_path()
                    cr.arc(dot_x, r3y + 14, 10.5, 0, math.tau)
                    cairo.Context.set_source_rgba(cr, *txt, .92 if active else .45)
                    cr.set_line_width(1.8 if active else 1.2)
                    cairo.Context.stroke(cr)
                cr.new_path()
                cr.arc(dot_x, r3y + 14, 7.6, 0, math.tau)
                cairo.Context.set_source_rgba(cr, *hex_rgb(hx, (.21, .52, .89)), 1.0)
                cairo.Context.fill(cr)
                dot_x += 27.0

            # Right-aligned "取壁纸色" pill
            ex_lay = gfx.text_layout('取壁纸色', 10.5, True)
            etw, eth = gfx.text_size(ex_lay)
            ew = etw + 16.0
            ex = ix + INNER_W - 12.0 - ew
            ehot = self.zone('extract', ex, r3y + 2, ew, 24.0)
            rrect(cr, ex, r3y + 2, ew, 24.0, 12.0)
            cairo.Context.set_source_rgba(cr, *acc, .28 if ehot else .18)
            cairo.Context.fill(cr)
            gfx.draw_layout_raw(cr, ex_lay, ex + 8.0, r3y + 14.0 - eth / 2.0, (*acc, 1.0) if gfx.is_light() else (1, 1, 1, .95))
            cy += ah

        # ── 4. 2x2 System Quick Toggles ──────────────────────────────────────
        if show_tog:
            cy += 10.0
            gap = 8.0
            tw_ = (INNER_W - gap) / 2.0
            th_ = 48.0
            tiles = (
                ('dnd', '勿扰模式', '已开启' if self.st['dnd'] else '关闭', self.st['dnd'],
                 lambda c, x_, y_, s_, col: draw_bell_slash(c, x_, y_, s_, col, True)),
                ('night', '护眼夜览', ('%d K' % self.st['night_k']) if self.st['night'] else '关闭', self.st['night'],
                 draw_moon),
                ('awake', '防息屏', '屏幕常亮' if self.st['awake'] else '自动息屏', self.st['awake'],
                 draw_coffee),
                ('face', '顶栏形态', FACE_NAMES.get(self.st['face'], '连体玻璃') + ' ›', False,
                 draw_layers),
            )
            for idx, (zkey, title, sub, active, icon_fn) in enumerate(tiles):
                row, col_i = divmod(idx, 2)
                tx = ix + col_i * (tw_ + gap)
                ty = cy + row * (th_ + gap)
                hot = self.zone(zkey, tx, ty, tw_, th_)
                if active:
                    rrect(cr, tx, ty, tw_, th_, 15.0)
                    cairo.Context.set_source_rgba(cr, *acc, .96 if hot else .88)
                    cairo.Context.fill(cr)
                    t_ink = (1, 1, 1, 1)
                    s_ink = (1, 1, 1, .82)
                    b_bg = (1, 1, 1, .22)
                else:
                    self._card_bg(cr, tx, ty, tw_, th_, 15.0, hot=hot)
                    t_ink = (*txt, .96)
                    s_ink = (*txt, .60)
                    b_bg = gfx.two((1, 1, 1, .12), (0, 0, 0, .07))
                # Circular icon badge
                cr.new_path()
                cr.arc(tx + 24.0, ty + th_ / 2.0, 14.0, 0, math.tau)
                cairo.Context.set_source_rgba(cr, *b_bg)
                cairo.Context.fill(cr)
                icon_fn(cr, tx + 24.0, ty + th_ / 2.0, 17.0, t_ink)
                self.label(cr, title, 12.0, tx + 46.0, ty + 9.0, t_ink, bold=True)
                self.label(cr, sub, 10.5, tx + 46.0, ty + 26.5, s_ink, width=tw_ - 54.0)
            cy += th_ * 2 + gap

        # ── 5. Performance Profile Strip ─────────────────────────────────────
        if show_prof:
            cy += 10.0
            self._card_bg(cr, ix, cy, INNER_W, 36.0, 14.0)
            self.label(cr, '性能', 12.0, ix + 14, cy + 10.5, (*txt, .80), bold=True)
            self._paint_seg(cr, ix + 64.0, cy + 3.0, INNER_W - 68.0, 30.0, PROFILES, self.st['profile'], 'profile')
            cy += 36.0

        # ── 6. Bottom Quick Tools Row ────────────────────────────────────────
        if show_tools:
            cy += 10.0
            gap = 6.0
            tools = [
                ('shot', '截屏', draw_camera, False),
                ('rec', '停录' if self.st['recording'] else '录屏', lambda c, x_, y_, s_, col: draw_rec(c, x_, y_, s_, col, self.st['recording']), self.st['recording']),
                ('pick', '取色', draw_dropper, False),
                ('arrange', '排顶栏', draw_grid_icon, False),
            ]
            if HONOR_GUI.is_file():
                tools.append(('honor', '荣耀', draw_honor, False))
            bw = (INNER_W - gap * (len(tools) - 1)) / len(tools)
            for idx, (tid, lbl, icon_fn, active) in enumerate(tools):
                bx = ix + idx * (bw + gap)
                hot = self.zone('tool:' + tid, bx, cy, bw, 34.0)
                if active:
                    rrect(cr, bx, cy, bw, 34.0, 12.0)
                    cairo.Context.set_source_rgba(cr, .94, .27, .31, .95 if hot else .85)
                    cairo.Context.fill(cr)
                    ink = (1, 1, 1, 1)
                else:
                    self._card_bg(cr, bx, cy, bw, 34.0, 12.0, hot=hot)
                    ink = (*txt, .92)
                lay = gfx.text_layout(lbl, 11.5, True)
                ltw, lth = gfx.text_size(lay)
                total_w = 18.0 + ltw
                sx_ = bx + (bw - total_w) / 2.0
                icon_fn(cr, sx_ + 6.5, cy + 17.0, 14.5, ink)
                gfx.draw_layout_raw(cr, lay, sx_ + 18.0, cy + 17.0 - lth / 2.0, ink)

    def _paint_seg(self, cr, x, y, w, h, options, current, prefix):
        rrect(cr, x, y, w, h, 11.0)
        cairo.Context.set_source_rgba(cr, *gfx.two((0, 0, 0, .24), (0, 0, 0, .06)))
        cairo.Context.fill(cr)
        n = len(options)
        pad = 2.5
        sw = (w - pad * 2) / max(1, n)
        for idx, (val, lbl) in enumerate(options):
            ox = x + pad + idx * sw
            oy = y + pad
            oh = h - pad * 2
            active = current == val
            hot = self.zone('%s:%s' % (prefix, val), ox, oy, sw, oh)
            if active:
                rrect(cr, ox, oy, sw, oh, 8.5)
                if prefix == 'profile' and val == 'hunter':
                    cairo.Context.set_source_rgba(cr, .88, .11, .14, .96)
                else:
                    cairo.Context.set_source_rgba(cr, *THEME.accent, .96)
                cairo.Context.fill(cr)
                ink = (1, 1, 1, 1)
            else:
                if hot:
                    rrect(cr, ox, oy, sw, oh, 8.5)
                    cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .10), (0, 0, 0, .06)))
                    cairo.Context.fill(cr)
                ink = (*THEME.text, .84 if hot else .68)
            self.label(cr, lbl, 11.5, ox + sw / 2.0, oy + (oh - 15.0) / 2.0, ink, bold=active, align=.5)


if __name__ == '__main__':
    gfx.by_cpu()
    kit.run_app('control', ControlIsland)
