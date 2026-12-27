#!/usr/bin/env python3
"""Desktop settings, in the same visual language as the islands: black, springy, cairo-drawn.

A centered layer-shell window with a sidebar of categories and animated pages; opens/closes with a spring.
"""
import math
import os
import sys
import threading
import time
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    _env.setdefault('GSK_RENDERER', 'gl')
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[1] / 'islands/kit/run.py')] + sys.argv, _env)
os.environ.setdefault('GSK_RENDERER', 'gl')

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'islands/clock-island'))
sys.path.insert(0, str(HERE.parent / 'notifd'))

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import backend  # noqa: E402
import ds_map
import ds_pages  # noqa: E402
import gfx  # noqa: E402
from clock_island import dl, ease_back  # noqa: E402
from ds_ui import PAD, Group, Ui  # noqa: E402
from gfx import THEME, Spring, clamp, lerp, rrect  # noqa: E402

PW, PH = 980.0, 740.0
ITEM_H, HEAD_H, GROUP_GAP, SIDE_TOP = 34.0, 24.0, 8.0, 118.0   # sidebar rhythm (the list scrolls when it is longer)
SEARCH_Y, SEARCH_H = 64.0, 34.0
SIDE_W = 236.0
CX0 = SIDE_W + 24
CW = PW - CX0 - 28
VIEW_TOP0, VIEW_BOT = 92.0, PH - 14.0
VIEW_TOP = VIEW_TOP0
CAT_H = 46.0                       # sidebar category row
TAB_Y, TAB_H = 80.0, 32.0          # tab bar under the category title
PAD_WIN = 30                       # room around the panel for its shadow
BLACK = (.016, .016, .022)
WINDOW = backend.ncfg_get('settings.window', False) is True     # an ordinary window among the others, instead of a panel
MIN_W, MIN_H, WIDEST = 780, 480, 900.0
if WINDOW:
    PAD_WIN = 0


def fit(w, h):
    """An ordinary window has the size that it is given: arrange everything in it. True when that has changed."""
    global PW, PH, CW, CX0, VIEW_BOT, CAT_H
    w, h = float(max(w, MIN_W)), float(max(h, MIN_H))
    if (w, h) == (PW, PH):
        return False
    room = w - SIDE_W - 52
    PW, PH, VIEW_BOT, CW = w, h, h - 14.0, min(room, WIDEST)
    CAT_H = max(28.0, min(46.0, (h - SIDE_TOP - 44) / len(ds_pages.CATEGORIES)))
    CX0 = SIDE_W + 24 + (room - CW) / 2
    return True


def draw_icon(cr, name, cx, cy, s, col):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col)
    cr.set_line_width(1.6)
    cr.set_line_cap(1)
    cr.set_line_join(1)
    if name == 'image':
        rrect(cr, -s * .5, -s * .4, s, s * .8, s * .12)
        cr.stroke()
        cr.arc(-s * .18, -s * .12, s * .09, 0, math.tau)
        cr.fill()
        cr.move_to(-s * .5, s * .28)
        cr.line_to(-s * .15, s * .02)
        cr.line_to(s * .12, s * .24)
        cr.line_to(s * .26, s * .12)
        cr.line_to(s * .5, s * .32)
        cr.stroke()
    elif name == 'bell':
        cr.move_to(-s * .42, s * .3)
        cr.curve_to(-s * .28, s * .22, -s * .24, s * .06, -s * .24, -s * .12)
        cr.curve_to(-s * .24, -s * .34, -s * .12, -s * .44, 0, -s * .44)
        cr.curve_to(s * .12, -s * .44, s * .24, -s * .34, s * .24, -s * .12)
        cr.curve_to(s * .24, s * .06, s * .28, s * .22, s * .42, s * .3)
        cr.close_path()
        cr.stroke()
        cr.arc(0, s * .44, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'clock':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.move_to(0, -s * .26)
        cr.line_to(0, 0)
        cr.line_to(s * .2, s * .12)
        cr.stroke()
    elif name == 'calendar':
        rrect(cr, -s * .46, -s * .4, s * .92, s * .84, s * .12)
        cr.stroke()
        cr.move_to(-s * .46, -s * .12)
        cr.line_to(s * .46, -s * .12)
        cr.stroke()
        for sx in (-.22, .22):
            cr.move_to(s * sx, -s * .52)
            cr.line_to(s * sx, -s * .28)
            cr.stroke()
    elif name == 'play':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .12, -s * .24)
        cr.line_to(s * .26, 0)
        cr.line_to(-s * .12, s * .24)
        cr.close_path()
        cr.fill()
    elif name == 'window':
        rrect(cr, -s * .48, -s * .4, s * .96, s * .8, s * .12)
        cr.stroke()
        cr.move_to(-s * .48, -s * .14)
        cr.line_to(s * .48, -s * .14)
        cr.stroke()
    elif name == 'bar':
        rrect(cr, -s * .5, -s * .34, s, s * .24, s * .12)
        cr.stroke()
        rrect(cr, -s * .5, s * .06, s * .56, s * .24, s * .12)
        cr.stroke()
    elif name == 'grid':
        for dx in (-1, 1):
            for dy in (-1, 1):
                rrect(cr, dx * s * .24 - s * .17, dy * s * .24 - s * .17, s * .34, s * .34, s * .07)
                cr.stroke()
    elif name == 'palette':
        cr.move_to(s * .08, s * .46)
        cr.curve_to(-s * .5, s * .46, -s * .56, -s * .46, s * .04, -s * .46)
        cr.curve_to(s * .5, -s * .46, s * .58, s * .02, s * .26, s * .1)
        cr.curve_to(s * .06, s * .16, s * .04, s * .3, s * .14, s * .36)
        cr.curve_to(s * .2, s * .42, s * .16, s * .46, s * .08, s * .46)
        cr.stroke()
        for dx, dy in ((-.22, -.08), (-.06, -.26), (.18, -.2)):
            cr.arc(s * dx, s * dy, s * .065, 0, math.tau)
            cr.fill()
    elif name == 'film':
        rrect(cr, -s * .48, -s * .36, s * .96, s * .72, s * .1)
        cr.stroke()
        for dx in (-.34, .34):
            for dy in (-.2, 0, .2):
                cr.rectangle(s * dx - s * .04, s * dy - s * .04, s * .08, s * .08)
        cr.fill()
        cr.move_to(-s * .06, -s * .14)
        cr.line_to(s * .14, 0)
        cr.line_to(-s * .06, s * .14)
        cr.close_path()
        cr.fill()
    elif name == 'music':
        cr.move_to(-s * .1, s * .3)
        cr.line_to(-s * .1, -s * .38)
        cr.line_to(s * .34, -s * .46)
        cr.line_to(s * .34, s * .2)
        cr.stroke()
        for cx_, cy_ in ((-.22, .32), (.22, .22)):
            cr.save()
            cr.translate(s * cx_, s * cy_)
            cr.scale(1.25, 1)
            cr.arc(0, 0, s * .1, 0, math.tau)
            cr.restore()
            cr.fill()
    elif name == 'tray':
        rrect(cr, -s * .48, -s * .38, s * .96, s * .76, s * .14)
        cr.stroke()
        for dx in (-.24, 0, .24):
            rrect(cr, s * dx - s * .08, -s * .08, s * .16, s * .16, s * .04)
            cr.fill()
    elif name == 'sliders':
        for dy, kx in ((-.26, .16), (0, -.18), (.26, .06)):
            cr.move_to(-s * .46, s * dy)
            cr.line_to(s * .46, s * dy)
            cr.stroke()
            cr.arc(s * kx, s * dy, s * .09, 0, math.tau)
            cr.fill()
    elif name == 'bot':
        rrect(cr, -s * .44, -s * .3, s * .88, s * .7, s * .26)
        cr.stroke()
        for dx in (-.16, .16):
            rrect(cr, s * dx - s * .05, -s * .08, s * .1, s * .2, s * .05)
            cr.fill()
        cr.move_to(0, -s * .3)
        cr.line_to(0, -s * .44)
        cr.stroke()
    elif name == 'power':
        cr.arc(0, s * .04, s * .4, -math.pi * .5 + .62, math.pi * 1.5 - .62)
        cr.stroke()
        cr.move_to(0, -s * .48)
        cr.line_to(0, -s * .02)
        cr.stroke()
    elif name == 'cup':
        cr.move_to(-s * .42, -s * .2)
        cr.line_to(-s * .34, s * .36)
        cr.line_to(s * .18, s * .36)
        cr.line_to(s * .26, -s * .2)
        cr.close_path()
        cr.stroke()
        cr.arc(s * .27, s * .04, s * .15, -math.pi * .5, math.pi * .5)
        cr.stroke()
    elif name == 'drop':
        cr.move_to(0, -s * .48)
        cr.curve_to(s * .2, -s * .16, s * .36, 0, s * .36, s * .14)
        cr.arc(0, s * .14, s * .36, 0, math.pi)
        cr.curve_to(-s * .36, 0, -s * .2, -s * .16, 0, -s * .48)
        cr.close_path()
        cr.stroke()
    elif name == 'camera':
        rrect(cr, -s * .48, -s * .26, s * .96, s * .66, s * .14)
        cr.stroke()
        cr.arc(0, s * .07, s * .17, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .16, -s * .4)
        cr.line_to(s * .16, -s * .4)
        cr.stroke()
    elif name == 'pulse':
        cr.move_to(-s * .5, 0)
        cr.line_to(-s * .22, 0)
        cr.line_to(-s * .1, -s * .34)
        cr.line_to(s * .06, s * .36)
        cr.line_to(s * .18, 0)
        cr.line_to(s * .5, 0)
        cr.stroke()
    elif name == 'search':
        cr.arc(-s * .08, -s * .08, s * .3, 0, math.tau)
        cr.stroke()
        cr.move_to(s * .14, s * .14)
        cr.line_to(s * .42, s * .42)
        cr.stroke()
    elif name == 'wifi':
        for i, r in enumerate((s * .18, s * .36, s * .54)):
            cr.arc(0, s * .32, r, math.pi * 1.22, math.pi * 1.78)
            cr.stroke()
        cr.arc(0, s * .32, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'bluetooth':
        a = s * .45
        cr.move_to(-s * .25, -a * .5)
        cr.line_to(s * .25, a * .5)
        cr.line_to(0, a)
        cr.line_to(0, -a)
        cr.line_to(s * .25, -a * .5)
        cr.line_to(-s * .25, a * .5)
        cr.stroke()
    elif name == 'speaker':
        cr.move_to(-s * .45, -s * .15)
        cr.line_to(-s * .22, -s * .15)
        cr.line_to(s * .05, -s * .4)
        cr.line_to(s * .05, s * .4)
        cr.line_to(-s * .22, s * .15)
        cr.line_to(-s * .45, s * .15)
        cr.close_path()
        cr.stroke()
        cr.arc(s * .05, 0, s * .28, -math.pi * .3, math.pi * .3)
        cr.stroke()
        cr.arc(s * .05, 0, s * .46, -math.pi * .3, math.pi * .3)
        cr.stroke()
    elif name == 'monitor':
        rrect(cr, -s * .5, -s * .4, s, s * .62, s * .1)
        cr.stroke()
        cr.move_to(-s * .2, s * .42)
        cr.line_to(s * .2, s * .42)
        cr.move_to(0, s * .22)
        cr.line_to(0, s * .42)
        cr.stroke()
    elif name == 'keyboard':
        rrect(cr, -s * .52, -s * .3, s * 1.04, s * .6, s * .1)
        cr.stroke()
        for row, y in ((4, -s * .1), (4, s * .06)):
            for k in range(row):
                cr.rectangle(-s * .33 + k * s * .22 - .7, y - .7, 1.4, 1.4)
        cr.fill()
        cr.move_to(-s * .2, s * .18)
        cr.line_to(s * .2, s * .18)
        cr.stroke()
    elif name == 'battery':
        rrect(cr, -s * .5, -s * .26, s * .88, s * .52, s * .1)
        cr.stroke()
        cr.rectangle(s * .4, -s * .1, s * .1, s * .2)
        cr.fill()
        cr.move_to(-s * .02, -s * .17)
        cr.line_to(-s * .16, s * .02)
        cr.line_to(s * .02, s * .02)
        cr.line_to(-s * .1, s * .2)
        cr.stroke()
    elif name == 'apps':
        for gx in (-1, 1):
            for gy in (-1, 1):
                rrect(cr, gx * s * .26 - s * .19, gy * s * .26 - s * .19, s * .38, s * .38, s * .1)
                cr.stroke()
    elif name == 'rocket':
        cr.move_to(0, -s * .52)
        cr.curve_to(s * .3, -s * .3, s * .26, s * .1, s * .16, s * .26)
        cr.line_to(-s * .16, s * .26)
        cr.curve_to(-s * .26, s * .1, -s * .3, -s * .3, 0, -s * .52)
        cr.stroke()
        cr.arc(0, -s * .12, s * .09, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .07, s * .38)
        cr.line_to(-s * .07, s * .5)
        cr.move_to(s * .07, s * .38)
        cr.line_to(s * .07, s * .5)
        cr.stroke()
    elif name == 'globe':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.save()
        cr.scale(.45, 1)
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.restore()
        cr.stroke()
        cr.move_to(-s * .46, 0)
        cr.line_to(s * .46, 0)
        cr.stroke()
    elif name == 'more':
        for k in (-1, 0, 1):
            cr.arc(k * s * .3, 0, s * .08, 0, math.tau)
            cr.fill()
    elif name == 'home':
        cr.move_to(-s * .5, -s * .02)
        cr.line_to(0, -s * .46)
        cr.line_to(s * .5, -s * .02)
        cr.stroke()
        cr.move_to(-s * .36, -s * .12)
        cr.line_to(-s * .36, s * .42)
        cr.line_to(s * .36, s * .42)
        cr.line_to(s * .36, -s * .12)
        cr.stroke()
        rrect(cr, -s * .1, s * .14, s * .2, s * .28, s * .04)
        cr.stroke()
    elif name == 'moon':
        cr.arc(0, 0, s * .42, math.pi * .3, math.pi * 1.7)
        cr.arc_negative(s * .2, -s * .08, s * .32, math.pi * 1.45, math.pi * .62)
        cr.close_path()
        cr.stroke()
    elif name == 'plane':
        cr.move_to(0, -s * .5)
        cr.line_to(s * .08, -s * .1)
        cr.line_to(s * .5, s * .12)
        cr.line_to(s * .08, s * .04)
        cr.line_to(s * .06, s * .32)
        cr.line_to(s * .2, s * .46)
        cr.line_to(0, s * .4)
        cr.line_to(-s * .2, s * .46)
        cr.line_to(-s * .06, s * .32)
        cr.line_to(-s * .08, s * .04)
        cr.line_to(-s * .5, s * .12)
        cr.line_to(-s * .08, -s * .1)
        cr.close_path()
        cr.stroke()
    elif name == 'leaf':
        cr.move_to(-s * .4, s * .4)
        cr.curve_to(-s * .5, -s * .3, s * .1, -s * .5, s * .45, -s * .45)
        cr.curve_to(s * .5, s * .1, s * .1, s * .5, -s * .4, s * .4)
        cr.stroke()
        cr.move_to(-s * .4, s * .4)
        cr.line_to(s * .15, -s * .15)
        cr.stroke()
    elif name == 'lock':
        rrect(cr, -s * .38, -s * .06, s * .76, s * .52, s * .12)
        cr.stroke()
        cr.arc(0, -s * .06, s * .24, math.pi, 0)
        cr.stroke()
        cr.arc(0, s * .19, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'shortcut':
        rrect(cr, -s * .46, -s * .46, s * .34, s * .34, s * .09)
        rrect(cr, s * .12, -s * .46, s * .34, s * .34, s * .09)
        rrect(cr, -s * .46, s * .12, s * .34, s * .34, s * .09)
        rrect(cr, s * .12, s * .12, s * .34, s * .34, s * .09)
        cr.stroke()
        rrect(cr, -s * .14, -s * .14, s * .28, s * .28, s * .04)
        cr.stroke()
    elif name == 'layers':
        cr.move_to(0, -s * .46)
        cr.line_to(s * .48, -s * .2)
        cr.line_to(0, s * .06)
        cr.line_to(-s * .48, -s * .2)
        cr.close_path()
        cr.stroke()
        for dy in (s * .18, s * .36):
            cr.move_to(-s * .46, dy - s * .14)
            cr.line_to(0, dy + s * .1)
            cr.line_to(s * .46, dy - s * .14)
            cr.stroke()
    elif name == 'sparkle':
        cr.move_to(0, -s * .48)
        cr.curve_to(s * .06, -s * .1, s * .1, -s * .06, s * .48, 0)
        cr.curve_to(s * .1, s * .06, s * .06, s * .1, 0, s * .48)
        cr.curve_to(-s * .06, s * .1, -s * .1, s * .06, -s * .48, 0)
        cr.curve_to(-s * .1, -s * .06, -s * .06, -s * .1, 0, -s * .48)
        cr.close_path()
        cr.stroke()
    else:
        rrect(cr, -s * .48, -s * .38, s * .96, s * .64, s * .14)
        cr.stroke()
        cr.move_to(-s * .12, s * .26)
        cr.line_to(-s * .26, s * .46)
        cr.line_to(s * .08, s * .26)
        cr.stroke()
    cr.restore()


class App:
    def __init__(self, app):
        self.app = app
        self.ui = Ui(self.apply)
        self.ui.icon = draw_icon
        self.t = 0.0
        self.open_sp = Spring(0, omega=17, zeta=.72)
        self.closing = False
        # sidebar = categories; each category's pages are tabs. self.flat lists every page (search, keys, DS_PAGE).
        self.cats = ds_pages.CATEGORIES            # [(cat_key, title, icon, [(page_key, tab_label, builder)])]
        global CAT_H
        CAT_H = max(28.0, min(46.0, (PH - SIDE_TOP - 44) / max(1, len(self.cats))))
        self.flat, self.cat_of = [], []
        for ci, (_ck, _ct, cicon, subs) in enumerate(self.cats):
            for key, tab, b in subs:
                self.flat.append((key, tab, cicon, b))
                self.cat_of.append(ci)
        self.last_sub = {}
        self._tab_cache = {}
        want, self.part = self.find(os.environ.get('DS_PAGE') or '')
        self.cur = next((i for i, f in enumerate(self.flat) if f[0] == want), 0)
        self.prev_cur = None
        self.pages = {}
        self._start_scroll = float(os.environ.get('DS_SCROLL', '0') or 0)
        self.page_t = Spring(1, omega=18, zeta=.9)
        self.hl = Spring(self.cat_of[self.cur], omega=22, zeta=.75)
        self.tab_sp = Spring(self._sub_index(self.cur), omega=24, zeta=.8)
        self.drag_row = None
        self.side_scroll = Spring(0, omega=18, zeta=.95)
        self.side_target = 0.0
        self.side_ys = []
        self.hover_side = None
        self.pointer = None
        self.toast_msg = None
        self.toast_sp = Spring(0, omega=22, zeta=.7)
        self.toast_until = 0.0
        self.toast_undo = None
        self.zones_side = []
        self.frame_tick = None
        self._fl = None
        self._busy = True
        self.thumb_queue = set()
        self.searching = False
        self.query = ''
        self.search_page = None
        self.index = None
        self.win = self.catcher = None
        self._build()

    @staticmethod
    def find(key):
        """(the page of this name, what is to be chosen on it): pages of former times still have their names."""
        page, part, *_ = ds_pages.ALIASES.get(key, (key, ''))
        return page, part

    def go(self, key):
        """Open a page by its name."""
        page, part = self.find(key)
        i = next((n for n, x in enumerate(self.flat) if x[0] == page), None)
        if i is None:
            return
        if part:
            self.part = part
            if page in self.pages:
                self.pages[page].open(part)
        self.select(i)
        self.request_draw()

    # -------------------------------------------------------------- windows
    def _build_catcher(self):
        catcher = Gtk.Window(application=self.app)
        catcher.set_decorated(False)
        catcher.add_css_class('ds-catcher')
        LS.init_for_window(catcher)
        LS.set_layer(catcher, LS.Layer.TOP)
        LS.set_namespace(catcher, 'desk-settings-catcher')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(catcher, e, True)
        LS.set_exclusive_zone(catcher, -1)
        LS.set_keyboard_mode(catcher, LS.KeyboardMode.NONE)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick()
        click.connect('pressed', lambda g, n, x, y: self.close())
        blank.add_controller(click)
        catcher.set_child(blank)
        self.catcher = catcher

    def _build(self):
        win = Gtk.Window(application=self.app, title='桌面设置')
        win.set_decorated(False)
        win.add_css_class('ds-win')
        if WINDOW:
            self.open_sp.snap(1)                         # niri has its own animation for a window that opens
            self.scheme = Gio.Settings.new('org.gnome.desktop.interface')
            self.scheme.connect('changed::color-scheme', lambda *_a: self.start_frames())
            gfx.flat(self._light())
            win.connect('map', self._name)
            win.connect('close-request', lambda _w: self.app.quit() or True)
        else:
            self._build_catcher()
            LS.init_for_window(win)
            LS.set_layer(win, LS.Layer.OVERLAY)
            LS.set_namespace(win, 'desk-settings')
            LS.set_exclusive_zone(win, -1)
            LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        w, h = int(PW + 2 * PAD_WIN), int(PH + 2 * PAD_WIN)
        win.set_default_size(w, h)
        da = Gtk.DrawingArea()
        da.set_content_width(MIN_W if WINDOW else w)
        da.set_content_height(MIN_H if WINDOW else h)
        da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        da.add_controller(motion)
        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect('pressed', self._on_press)
        da.add_controller(click)
        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect('pressed', lambda g, n, x, y: self.close())
        if not WINDOW:
            da.add_controller(rc)
        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect('drag-begin', self._drag_begin)
        drag.connect('drag-update', self._drag_update)
        drag.connect('drag-end', self._drag_end)
        da.add_controller(drag)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._on_scroll)
        da.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._on_key)
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        win.add_controller(keys)
        overlay = Gtk.Overlay()
        overlay.set_child(da)
        entry = Gtk.Entry()
        entry.add_css_class('ds-entry')
        entry.set_halign(Gtk.Align.START)
        entry.set_valign(Gtk.Align.START)
        entry.set_visible(False)
        entry.connect('activate', self._entry_commit)
        entry.connect('changed', self._entry_changed)
        overlay.add_overlay(entry)
        self.entry, self.entry_row = entry, None
        self.capture_row = None
        self.ui.edit_cb = self.open_entry
        self.ui.capture_cb = self.start_capture
        win.set_child(overlay)
        css = Gtk.CssProvider()
        css.load_from_string('window.ds-win { background: transparent; } window.ds-catcher { background: rgba(0,0,0,0.01); } entry.ds-entry { background: rgba(255,255,255,0.12); color: #fff; border: none; border-radius: 12px; padding: 0 12px; font-size: 14px; min-height: 0; box-shadow: none; outline: none; }')
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win, self.da = win, da
        if self._start_scroll:
            pg0 = self.page(self.cur)
            pg0.target = self._start_scroll
            pg0.scroll.snap(self._start_scroll)
        THEME.refresh(force=True)
        if not WINDOW:
            gfx.glass_prepare()
            self.catcher.present()
        self.win.present()
        self.start_frames()

    def _light(self):
        return self.scheme.get_string('color-scheme') != 'prefer-dark'

    @staticmethod
    def _name(win):
        """The name by which docks and window rules know this window: that of its .desktop file."""
        try:
            gi.require_version('GdkWayland', '4.0')
            from gi.repository import GdkWayland  # noqa: F401
            win.get_surface().set_application_id('archipel-settings')
        except (ValueError, ImportError, AttributeError):
            pass

    def reopen(self):
        """Start again on this page, as the other kind of window: see main()."""
        self.again = self.flat[self.cur][0]
        self.app.quit()
        return False

    again = None

    def close(self):
        if WINDOW:
            self.app.quit()
        elif not self.closing:
            self.closing = True
            self.start_frames()

    def start_frames(self):
        if self.frame_tick is None:
            self._fl = None
            self.frame_tick = self.da.add_tick_callback(self._frame)

    def request_draw(self):
        GLib.idle_add(self.start_frames)

    # ---------------------------------------------------------------- data
    def page(self, i):
        if i == -1:
            return self.search_page
        key, title, icon, builder = self.flat[i]
        if key not in self.pages:
            self.pages[key] = builder(self)
        return self.pages[key]

    def apply(self, title, set_, value, old_get, set_back):
        old = old_get()

        def work():
            ok = set_(value)
            if ok is None:          # the setter reports its own result (e.g. "已连接到 …")
                return
            GLib.idle_add(self.toast, '%s 已更改' % title if ok else '%s 修改失败' % title,
                          (lambda: self._undo(set_, old, set_back)) if ok else None)
        threading.Thread(target=work, daemon=True).start()

    def _undo(self, set_, old, set_back):
        set_back(old)
        threading.Thread(target=lambda: set_(old), daemon=True).start()
        self.toast('已撤销')
        self.start_frames()

    def toast(self, msg, undo=None):
        self.toast_msg, self.toast_undo = msg, undo
        self.toast_until = time.monotonic() + (4.0 if undo else 2.2)
        self.toast_sp.t = 1.0
        self.start_frames()
        return False

    def load_thumb(self, path, store):
        def work():
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 420, 260, True)
                surf = gfx._surface_from_pixbuf(pb)
            except Exception:
                surf = None
            store[path] = surf
            GLib.idle_add(self.start_frames)
        threading.Thread(target=work, daemon=True).start()

    # --------------------------------------------------------------- frames
    def _frame(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        gap = .0155 if getattr(self, '_busy', True) else .033              # settled: only the glass flows
        if self._fl and now - self._fl < gap:
            return GLib.SOURCE_CONTINUE
        dt_ = min(.05, now - self._fl) if self._fl else 1 / 60
        self._fl = now
        THEME.refresh()
        self.ui.txt, self.ui.accent = THEME.text, THEME.accent
        self.t += dt_
        self.open_sp.t = 0.0 if self.closing else 1.0
        self.open_sp.z, self.open_sp.o = (.9, 26.0) if self.closing else (.72, 17.0)
        self.hl.t = float(self.cat_of[self.cur])
        self.tab_sp.t = float(self._sub_index(self.cur))
        busy = False
        self.side_scroll.t = self.side_target
        sps = [self.open_sp, self.page_t, self.hl, self.toast_sp, self.side_scroll, self.tab_sp]
        pg = self.page(self.shown())
        pg.target = max(0.0, min(pg.target, max(0.0, pg.height() - (VIEW_BOT - self.vtop(self.shown())))))
        pg.scroll.t = pg.target
        sps.append(pg.scroll)
        for r in pg.rows():
            sps.extend(r.sp.values())
        if self.prev_cur is not None:
            sps.append(self.page(self.prev_cur).scroll)
        for sp in sps:
            sp.step(dt_)
            busy = busy or not sp.settled
        if time.monotonic() > self.toast_until and self.toast_sp.t == 1.0:
            self.toast_sp.t = 0.0
        if self.prev_cur is not None and self.page_t.settled and self.page_t.x >= .999:
            self.prev_cur = None
        self.da.queue_draw()
        if self.closing and self.open_sp.x < .01 and self.open_sp.settled:
            self.app.quit()
            return GLib.SOURCE_REMOVE
        self._busy = busy or self.closing
        busy = busy or gfx.flowing()
        if not busy and self.pointer is None and time.monotonic() > self.toast_until:
            self.frame_tick = None
            return GLib.SOURCE_REMOVE
        if not busy and not self._motion_recent():
            self.frame_tick = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    _last_motion = 0.0

    def _motion_recent(self):
        return time.monotonic() - self._last_motion < .25 or time.monotonic() < self.toast_until

    # ----------------------------------------------------------------- draw
    def draw(self, area, cr, W, H):
        if WINDOW:
            ground = gfx.flat(self._light())
            cr.set_source_rgb(*ground)
            cr.paint()
            if fit(W, H):
                self._tab_cache.clear()
                if self.entry_row not in (None, 'search'):
                    self.close_entry()
            if gfx.changing():
                self.start_frames()
        cr = gfx.skin(cr, None if WINDOW else area)
        try:
            self._draw(cr)
        except Exception:
            import traceback
            try:
                (HERE / 'error.txt').write_text(traceback.format_exc())
            except OSError:
                pass

    def _draw(self, cr):
        o = clamp(self.open_sp.x, 0, 1.15)
        a = clamp(self.open_sp.x * 1.6)
        if a < .01:
            return
        cr.translate(PAD_WIN + PW / 2, PAD_WIN + PH / 2)
        sc = .93 + .07 * min(1.1, o)
        cr.scale(sc, sc)
        cr.translate(-PW / 2, -PH / 2)
        gfx.fade_begin(cr, a)
        if not WINDOW:
            gfx.shadow(cr, 0, 0, PW, PH, 34, 1.6, 12)
            rrect(cr, 0, 0, PW, PH, 34)
            gfx.glass_origin(((gfx._glass.get('lw') or 1755.0) - (PW + 2 * PAD_WIN)) / 2, ((gfx._glass.get('lh') or 1097.0) - (PH + 2 * PAD_WIN)) / 2)
            gfx.panel_fill(cr, BLACK, .07)
        cr.save()
        rrect(cr, 0, 0, PW, PH, 0 if WINDOW else 34)
        cr.clip()
        ui = self.ui
        txt, acc = ui.txt, ui.accent
        ui.zones = []
        self.zones_side = []
        p = self.pointer
        ui.pointer = p
        # ---- sidebar
        cr.set_source_rgba(*txt, .035)
        cr.rectangle(0, 0, SIDE_W, PH)
        cr.fill()
        dl(cr, gfx.text_layout('桌面设置', 17, True), 26, 24, (*txt, 1))
        # search pill (click or just start typing)
        shot = p is not None and 12 <= p[0] - PAD_WIN <= SIDE_W - 12 and SEARCH_Y <= p[1] - PAD_WIN <= SEARCH_Y + SEARCH_H
        rrect(cr, 12, SEARCH_Y, SIDE_W - 24, SEARCH_H, 12)
        cr.set_source_rgba(*txt, .13 if (shot or self.searching) else .07)
        cr.fill()
        draw_icon(cr, 'search', 32, SEARCH_Y + SEARCH_H / 2, 15, (*txt, .55))
        if not self.entry.get_visible():
            dl(cr, gfx.make_layout(self.query or '搜索设置', 13, False, width=SIDE_W - 80, lines=1), 48, SEARCH_Y + 8,
               (*txt, .9 if self.query else .4))
        self.zones_side.append(('search', 12, SEARCH_Y, SIDE_W - 24, SEARCH_H))
        # ---- categories (short list, never scrolls)
        y0 = SIDE_TOP - 4
        f = clamp(self.hl.x, 0, len(self.cats) - 1)
        rrect(cr, 12, y0 + f * CAT_H, SIDE_W - 24, CAT_H - 6, 13)
        cr.set_source_rgba(*acc, .12 if self.searching else .26)
        cr.fill()
        for ci, (_ck, ctitle, icon, subs) in enumerate(self.cats):
            iy = y0 + ci * CAT_H
            hot = p is not None and 12 <= p[0] - PAD_WIN <= SIDE_W - 12 and iy <= p[1] - PAD_WIN <= iy + CAT_H - 6
            self.zones_side.append((('cat', ci), 12, iy, SIDE_W - 24, CAT_H - 6))
            sel = (1 - clamp(abs(ci - self.hl.x))) * (.5 if self.searching else 1)
            if hot and sel < .4:
                rrect(cr, 12, iy, SIDE_W - 24, CAT_H - 6, 13)
                cr.set_source_rgba(*txt, .05)
                cr.fill()
            col = (*(acc if sel > .4 else txt), .6 + .4 * sel + (.12 if hot else 0))
            draw_icon(cr, icon, 38, iy + (CAT_H - 6) / 2, 18, col)
            dl(cr, gfx.text_layout(ctitle, 14.5, sel > .4), 62, iy + (CAT_H - 6) / 2 - 10, col)
            if len(subs) > 1:
                n = gfx.text_layout(str(len(subs)), 11.5, False)
                dl(cr, n, SIDE_W - 30 - gfx.text_size(n)[0], iy + (CAT_H - 6) / 2 - 8, (*txt, .3))
        hint = gfx.make_layout('直接打字就能搜索任何设置', 11.5, False, width=SIDE_W - 52, lines=2)
        dl(cr, hint, 26, PH - 40, (*txt, .3))
        # ---- close button
        cbx, cby = PW - 44, 22.0
        chot = p is not None and abs(p[0] - PAD_WIN - cbx) < 16 and abs(p[1] - PAD_WIN - cby) < 16
        cr.arc(cbx, cby, 13, 0, math.tau)
        cr.set_source_rgba(*txt, .16 if chot else .07)
        cr.fill()
        cr.set_source_rgba(*txt, .85 if chot else .55)
        cr.set_line_width(1.6)
        cr.set_line_cap(1)
        for a_, b_ in ((-4.5, -4.5), (-4.5, 4.5)):
            cr.move_to(cbx + a_, cby + b_)
            cr.line_to(cbx - a_, cby - b_)
        cr.stroke()
        self.zones_side.append(('close', cbx - 16, cby - 16, 32, 32))
        # ---- header: category title and its tabs
        self._draw_header(cr)
        # ---- content
        pt = clamp(self.page_t.x)
        self._draw_page(cr, self.shown(), 1.0 if self.prev_cur is None else pt, (1 - pt) * 16 if self.prev_cur is not None else 0.0, True)
        if self.prev_cur is not None and pt < .98:
            self._draw_page(cr, self.prev_cur, 1 - pt, -pt * 12, False)
        # ---- toast
        ts = clamp(self.toast_sp.x)
        if ts > .01 and self.toast_msg:
            lay = gfx.text_layout(self.toast_msg, 13.5, True)
            lw, lh = gfx.text_size(lay)
            undo = self.toast_undo is not None
            ul = gfx.text_layout('撤销', 13.5, True)
            uw = gfx.text_size(ul)[0] + 24 if undo else 0
            w = lw + 40 + uw
            x0 = CX0 + (CW - w) / 2
            y0 = PH - 70 + (1 - ts) * 30
            cr.push_group()
            ds_map.plain(cr, True)                         # always dark, also in a light window
            gfx.shadow(cr, x0, y0, w, 44, 22, 1.2, 6)
            rrect(cr, x0, y0, w, 44, 22)
            cr.set_source_rgb(.09, .1, .13)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, .1)
            cr.set_line_width(1)
            cr.stroke()
            ds_map.write(cr, lay, x0 + 20, y0 + 22 - lh / 2, (1, 1, 1, .95))
            if undo:
                hot = p is not None and x0 + w - uw - 6 <= p[0] - PAD_WIN <= x0 + w and y0 <= p[1] - PAD_WIN <= y0 + 44
                self.zones_side.append(('undo', x0 + w - uw - 6, y0, uw + 6, 44))
                ds_map.write(cr, ul, x0 + w - uw + 8, y0 + 22 - lh / 2, (*[min(1.0, v + .22) for v in acc], 1))
            ds_map.plain(cr, False)
            cr.pop_group_to_source()
            cr.paint_with_alpha(ts)
        cr.restore()
        gfx.fade_end(cr, a)

    def _draw_page(self, cr, i, alpha, dy, live):
        pg = self.page(i)
        ui = self.ui
        txt = ui.txt
        cr.push_group()
        VIEW_TOP = self.vtop(i)
        if i == -1:
            dl(cr, gfx.text_layout(pg.title, 26, True), CX0, 30 + dy, (*txt, 1))
        cr.save()
        cr.rectangle(CX0 - 14, VIEW_TOP, CW + 28, VIEW_BOT - VIEW_TOP)
        cr.clip()
        off = pg.scroll.x
        # pointer in content coordinates
        saved = ui.pointer
        if saved is not None:
            ui.pointer = (saved[0] - PAD_WIN, saved[1] - PAD_WIN)
        keep = ui.zones
        if not live:
            ui.zones = []
        ui.view_top, ui.view_bottom = VIEW_TOP - 40, VIEW_BOT + 40
        end = ui.draw_page(cr, pg, CX0, VIEW_TOP - off + dy, CW, PH)
        if not live:
            ui.zones = keep
        ui.pointer = saved
        self.max_scroll = {i: max(0.0, pg.height() - (VIEW_BOT - VIEW_TOP))}
        cr.restore()
        # scrollbar
        total = pg.height()
        view = VIEW_BOT - VIEW_TOP
        if total > view + 2 and live:
            frac = view / total
            th = max(30.0, view * frac)
            ty = VIEW_TOP + (view - th) * (off / max(1.0, total - view))
            rrect(cr, PW - 12, ty, 4, th, 2)
            cr.set_source_rgba(*txt, .18)
            cr.fill()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)

    # ----------------------------------------------------------------- input
    def _on_motion(self, ctl, x, y):
        self.pointer = (x, y)
        self._last_motion = time.monotonic()
        self.start_frames()

    def _on_leave(self, ctl):
        self.pointer = None
        self.start_frames()

    def _on_press(self, g, n, x, y):
        px, py = x - PAD_WIN, y - PAD_WIN
        was_cap = self.capture_row
        if self.entry.get_visible() and self.entry_row not in (None, 'search'):
            self.close_entry(commit=True)
        # outside the panel (inside the shadow margin): ignore
        for z in reversed(self.zones_side):
            key, zx, zy, zw, zh = z
            if zx <= px <= zx + zw and zy <= py <= zy + zh:
                if was_cap is not None:
                    self.start_capture(None)
                if key == 'close':
                    self.close()
                elif key == 'search':
                    self.open_search()
                elif key == 'undo':
                    if self.toast_undo:
                        self.toast_undo()
                        self.toast_msg, self.toast_undo = '已撤销', None
                elif isinstance(key, tuple) and key[0] == 'cat':
                    ci = key[1]
                    self.select(self.last_sub.get(ci, self.cat_of.index(ci)))
                elif isinstance(key, tuple) and key[0] == 'tab':
                    self.select(key[1])
                else:
                    self.select(key)
                self.start_frames()
                return
        for row, kind, zx, zy, zw, zh in reversed(self.ui.zones):
            if zx <= px <= zx + zw and zy <= py <= zy + zh and self.vtop(self.shown()) <= py <= VIEW_BOT:
                if kind == 'slide':
                    if was_cap is not None:
                        self.start_capture(None)
                    break           # sliders are driven by the drag gesture
                if was_cap is not None and not (row is was_cap and kind == 'record'):
                    self.start_capture(None)
                self.ui.last_zone = (zx, zy, zw, zh)
                row.click(self.ui, kind, px - zx, py - zy)
                break
        else:
            if was_cap is not None:
                self.start_capture(None)
            if WINDOW and py < SEARCH_Y - 4:            # the bare strip at the top moves the window, like a title bar
                self.win.get_surface().begin_move(g.get_device(), 1, x, y, g.get_current_event_time())
        self.start_frames()

    def start_capture(self, row):
        if self.capture_row is not None:
            self.capture_row.recording = False
        self.capture_row = row
        if row is not None:
            self.close_entry(commit=True)
            row.recording = True
        self.start_frames()

    def open_entry(self, row, rect):
        self.start_capture(None)
        if self.entry.get_visible() and self.entry_row not in (None, 'search', row):
            self.close_entry(commit=True)
        zx, zy, zw, zh = rect
        self.entry_row = row
        self.entry.set_text(row.value)
        self.entry.set_visibility(not getattr(row, 'secret', False))
        self.entry.set_placeholder_text(row.ph)
        self.entry.set_margin_start(int(PAD_WIN + zx))
        self.entry.set_margin_top(int(PAD_WIN + zy))
        self.entry.set_size_request(int(zw), int(zh))
        self.entry.set_visible(True)
        self.entry.grab_focus()

    def close_entry(self, commit=False):
        row = self.entry_row
        if commit and self.entry.get_visible() and row not in (None, 'search'):
            self._commit_row(row, self.entry.get_text().strip())
        if self.entry.get_visible():
            self.entry.set_visible(False)
        self.entry_row = None
        if self.searching and not self.query:
            self.end_search()

    def _commit_row(self, row, text):
        if row is None:
            return
        if getattr(row, 'is_hex', False) and text:
            import theme_engine as TE
            hx = TE.normalize_hex(text)
            if not hx:
                self.toast('颜色格式不对，请输入类似 #3584e4 的 6 位色号')
                return
            text = hx
        if text != row.value:
            old = row.value
            row.value = text
            if getattr(row, 'instant', False):
                row.set_(text)
            else:
                self.apply(row.title, row.set_, text, lambda: old, lambda v, r=row: setattr(r, 'value', v))

    # --------------------------------------------------------------- search
    def shown(self):
        return -1 if (self.searching and self.search_page is not None) else self.cur

    def open_search(self, text=None):
        self.close_entry()
        self.searching = True
        self.entry_row = 'search'
        self.entry.set_text(self.query if text is None else text)
        self.entry.set_placeholder_text('搜索设置')
        self.entry.set_visibility(True)
        self.entry.set_margin_start(int(PAD_WIN + 40))
        self.entry.set_margin_top(int(PAD_WIN + SEARCH_Y))
        self.entry.set_size_request(int(SIDE_W - 52), int(SEARCH_H))
        self.entry.set_visible(True)
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self._run_search()
        self.start_frames()

    def end_search(self):
        self.searching = False
        self.query = ''
        self.search_page = None
        if self.entry.get_visible():
            self.entry.set_visible(False)
        self.entry_row = None
        self.start_frames()

    def _build_index(self):
        from ds_ui import Group as G, Section as S
        idx = []
        for i, (key, title, icon, _b) in enumerate(self.flat):
            ct = self.cats[self.cat_of[i]][1]
            title = ct if len(self.cats[self.cat_of[i]][3]) == 1 else '%s › %s' % (ct, title)
            for chapter, items, show in self.page(i).chapters():
                sec, home = '', title + (' › ' + chapter if chapter else '')
                if chapter:
                    idx.append((chapter, home, (chapter + ' ' + title).lower(), i, None, show))
                for it in items:
                    if isinstance(it, S):
                        sec = it.title
                    for r in it.rows if isinstance(it, G) else ():
                        t = getattr(r, 'title', None)
                        if not t or not isinstance(t, str):
                            continue
                        sub = getattr(r, 'sub', None) or ''
                        where = home + (' › ' + sec if sec and sec not in home else '')
                        idx.append((t, where, (t + ' ' + sub + ' ' + sec + ' ' + home).lower(), i, r, show))
            tab = self.flat[i][1]
            idx.append((tab, ('打开页面 · ' + title) if tab != title else '打开页面', (tab + ' ' + title).lower(), i, None, None))
        self.index = idx

    def _run_search(self):
        from ds_ui import Group as G, Info as I, Page as Pg, Result as R, Section as S
        q = self.query.strip().lower()
        if not q:
            self.search_page = None
            return
        if self.index is None or time.monotonic() - self.indexed > 20:
            self._build_index()
            self.indexed = time.monotonic()
        terms = q.split()
        hits = [h for h in self.index if all(t in h[2] for t in terms)]
        hits.sort(key=lambda h: (not h[0].lower().startswith(terms[0]), h[4] is not None, len(h[0])))   # a page whose name matches comes first
        rows = [R(t, where, (lambda i=i, r=r, s=s: self.jump(i, r, s))) for t, where, _txt, i, r, s in hits[:40]]
        self.search_page = Pg('搜索', S('找到 %d 项' % len(hits) if hits else '没有找到「%s」' % self.query.strip()),
                              G(*rows) if rows else G(I('换个说法试试，比如「圆角」「音量」「壁纸」。', 50), card=False))

    def _entry_changed(self, entry):
        if self.entry_row != 'search':
            return
        self.query = entry.get_text()
        self._run_search()
        self.start_frames()

    def jump(self, i, row, show=None):
        self.end_search()
        if show:
            show()
        self.select(i)
        pg = self.page(i)
        if row is not None:
            from ds_ui import Group as G
            y = 0.0
            found = None
            for it in pg.items:
                if isinstance(it, G):
                    ry = y
                    for r in it.rows:
                        if r is row:
                            found = ry
                        ry += r.h
                    y += it.h + 14
                else:
                    y += it.h
            if found is not None:
                pg.target = max(0.0, found - 60)
                self.ui.flash = (row, time.monotonic() + 1.8)
                GLib.timeout_add(1900, lambda: self.start_frames() or False)
        self.start_frames()

    def _entry_commit(self, entry):
        if self.entry_row == 'search':      # Enter in search: open the first hit
            pg = self.search_page
            first = next((r for it in (pg.items if pg else []) for r in getattr(it, 'rows', []) if hasattr(r, 'go')), None)
            if first is not None:
                first.go()
            return
        row = self.entry_row
        text = entry.get_text().strip()
        self.close_entry(commit=False)
        self._commit_row(row, text)
        self.start_frames()

    def select(self, i):
        self.start_frames()
        self.start_capture(None)
        if self.searching:
            self.end_search()
        else:
            self.close_entry(commit=True)
        self.last_sub[self.cat_of[i]] = i
        if i in range(len(self.flat)) and self.flat[i][0] in self.pages:
            self.pages[self.flat[i][0]].sync()
        if i == self.cur:
            return
        if self.cat_of[i] != self.cat_of[self.cur]:
            self.tab_sp.snap(self._sub_index(i))
        self.prev_cur = self.cur
        self.cur = i
        self.page_t.x, self.page_t.v, self.page_t.t = 0.0, 0.0, 1.0

    # ------------------------------------------------------------ categories & tabs
    def _sub_index(self, i):
        ci = self.cat_of[i]
        return i - self.cat_of.index(ci)

    def _tabs(self, ci):
        """[(flat_index, layout, x, y, w)] in content coordinates, wrapping to more rows when needed."""
        if ci in self._tab_cache:
            return self._tab_cache[ci]
        first = self.cat_of.index(ci)
        subs = self.cats[ci][3]
        out, x, y = [], CX0, TAB_Y
        for j, (_k, label, _b) in enumerate(subs):
            lay = gfx.text_layout(label, 13.5, True)
            w = gfx.text_size(lay)[0] + 30
            if x + w > CX0 + CW and x > CX0:
                x, y = CX0, y + TAB_H + 8
            out.append((first + j, lay, x, y, w))
            x += w + 6
        self._tab_cache[ci] = out
        return out

    def vtop(self, i):
        """Top of the scrolling content for page i (lower when the category has a tab bar)."""
        if i == -1:
            return VIEW_TOP0
        ci = self.cat_of[i]
        if len(self.cats[ci][3]) < 2:
            return VIEW_TOP0
        tabs = self._tabs(ci)
        return tabs[-1][3] + TAB_H + 16

    def _draw_header(self, cr):
        if self.searching and self.search_page is not None:
            return
        txt, acc, p = self.ui.txt, self.ui.accent, self.pointer
        ci = self.cat_of[self.cur]
        dl(cr, gfx.text_layout(self.cats[ci][1], 26, True), CX0, 30, (*txt, 1))
        if len(self.cats[ci][3]) < 2:
            return
        tabs = self._tabs(ci)
        f = clamp(self.tab_sp.x, 0, len(tabs) - 1)
        j0 = int(f)
        j1 = min(j0 + 1, len(tabs) - 1)
        t = f - j0
        a, b = tabs[j0], tabs[j1]
        if a[3] != b[3]:                       # moving between rows: jump instead of sliding diagonally
            hx, hy, hw = (a if t < .5 else b)[2], (a if t < .5 else b)[3], (a if t < .5 else b)[4]
        else:
            hx, hy, hw = lerp(a[2], b[2], t), a[3], lerp(a[4], b[4], t)
        for fi, lay, x, y, w in tabs:
            hot = p is not None and x <= p[0] - PAD_WIN <= x + w and y <= p[1] - PAD_WIN <= y + TAB_H
            rrect(cr, x, y, w, TAB_H, TAB_H / 2)
            cr.set_source_rgba(*txt, .12 if hot else .06)
            cr.fill()
            self.zones_side.append((('tab', fi), x, y, w, TAB_H))
        rrect(cr, hx, hy, hw, TAB_H, TAB_H / 2)
        cr.set_source_rgba(*acc, .92)
        cr.fill()
        cur_j = self._sub_index(self.cur)
        for j, (fi, lay, x, y, w) in enumerate(tabs):
            lw, lh = gfx.text_size(lay)
            dl(cr, lay, x + (w - lw) / 2, y + (TAB_H - lh) / 2, (1, 1, 1, 1) if j == cur_j else (*txt, .7))

    # ------------------------------------------------------------ slider dragging
    def _drag_begin(self, g, x, y):
        px, py = x - PAD_WIN, y - PAD_WIN
        if not (self.vtop(self.shown()) <= py <= VIEW_BOT):
            return
        for row, kind, zx, zy, zw, zh in reversed(self.ui.zones):
            if kind == 'slide' and zx <= px <= zx + zw and zy <= py <= zy + zh:
                self.drag_row, self.drag_x0, self.drag_y0 = row, px, py
                row.drag_y = py
                row.slide_to(px)
                self.start_frames()
                return

    def _drag_update(self, g, dx, dy):
        if self.drag_row is not None:
            self.drag_row.drag_y = self.drag_y0 + dy
            self.drag_row.slide_to(self.drag_x0 + dx)
            self.start_frames()

    def _drag_end(self, g, dx, dy):
        if self.drag_row is not None:
            self.drag_row.drag_y = self.drag_y0 + dy
            self.drag_row.slide_to(self.drag_x0 + dx)
            self.drag_row.slide_commit(self.ui)
            self.drag_row = None
            self.start_frames()

    def _side_limit(self):
        return max(0.0, getattr(self, 'side_total', 0.0) - (PH - SIDE_TOP - 6))

    def _side_reveal(self, i):
        if not self.side_ys or i < 0 or i >= len(self.side_ys):
            return
        top = self.side_ys[i] - SIDE_TOP
        if top - 30 < self.side_target:
            self.side_target = max(0.0, top - 30)
        elif top + ITEM_H + 30 > self.side_target + (PH - SIDE_TOP):
            self.side_target = min(self._side_limit(), top + ITEM_H + 30 - (PH - SIDE_TOP))

    def _on_scroll(self, ctl, dx, dy):
        if self.pointer is not None and self.pointer[0] - PAD_WIN < SIDE_W:
            return True
        if self.entry_row != 'search':
            self.close_entry(commit=True)
        pg = self.page(self.shown())
        limit = max(0.0, pg.height() - (VIEW_BOT - self.vtop(self.shown())))
        pg.target = max(0.0, min(limit, pg.target + dy * 70))
        self.start_frames()
        return True

    @staticmethod
    def _niri_combo(keyval, state):
        name = Gdk.keyval_name(keyval) or ''
        if not name or name in ('Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R',
                                'Super_L', 'Super_R', 'Meta_L', 'Meta_R', 'ISO_Level3_Shift', 'Caps_Lock', 'Num_Lock'):
            return None
        # Normalize shifted ASCII letters / common symbols back to XKB key names niri expects
        if len(name) == 1 and name.islower():
            name = name.upper()
        parts = []
        if state & Gdk.ModifierType.SUPER_MASK:
            parts.append('Mod')
        if state & Gdk.ModifierType.CONTROL_MASK:
            parts.append('Ctrl')
        if state & Gdk.ModifierType.ALT_MASK:
            parts.append('Alt')
        if state & Gdk.ModifierType.SHIFT_MASK:
            parts.append('Shift')
        parts.append(name)
        return '+'.join(parts)

    def _on_key(self, ctl, keyval, keycode, state):
        name = Gdk.keyval_name(keyval)
        if self.capture_row is not None:
            if name == 'Escape':
                self.start_capture(None)
                return True
            combo = self._niri_combo(keyval, state)
            if combo:
                row = self.capture_row
                self.start_capture(None)
                row.value = combo
                row.set_(combo)
                self.toast('已录制按键：%s' % combo)
                self.start_frames()
            return True
        if self.entry.get_visible():
            if name == 'Escape':
                if self.entry_row == 'search':
                    self.end_search()
                else:
                    self.close_entry(commit=False)
                return True
            return False            # typing goes to the entry
        if name == 'Escape':
            if self.searching:
                self.end_search()
            elif not WINDOW:                            # an ordinary window does not vanish at that key
                self.close()
        elif WINDOW and name in ('w', 'q') and state & Gdk.ModifierType.CONTROL_MASK:
            self.close()
        elif (name == 'slash' or (name == 'f' and state & Gdk.ModifierType.CONTROL_MASK)):
            self.open_search()
        elif not (state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)) and Gdk.keyval_to_unicode(keyval) > 32:
            self.open_search(self.query + chr(Gdk.keyval_to_unicode(keyval)))    # just start typing to search
        elif name in ('Down', 'Tab'):
            self.select(min(len(self.flat) - 1, self.cur + 1))
        elif name == 'Up':
            self.select(max(0, self.cur - 1))
        else:
            return False
        self.start_frames()
        return True


def main():
    app = Gtk.Application(application_id='dev.pr.DeskSettings2', flags=Gio.ApplicationFlags.FLAGS_NONE)
    holder = {}

    def on_activate(a):
        if holder.get('app') is None:
            a.hold()
            holder['app'] = App(a)
        else:
            holder['app'].closing = False
            holder['app'].start_frames()
            if WINDOW:
                holder['app'].win.present()

    app.connect('activate', on_activate)
    app.run([])
    again = holder['app'].again if 'app' in holder else None
    if again:
        os.execvpe(sys.executable, [sys.executable, str(HERE / 'ds_app.py')], dict(os.environ, DS_PAGE=again))


if __name__ == '__main__':
    main()
