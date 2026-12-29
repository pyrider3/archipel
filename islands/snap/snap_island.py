#!/usr/bin/env python3
"""Screenshots: freeze the screen, pick a window or drag a region, draw on it, then copy, save or record it.

Told by bin/archipel-screenshot over RUN/snap.sock: {"mode": "region" | "screen"}. Keys: Enter or Ctrl+C copy, and so
does Space once a region is chosen, Ctrl+S save, Ctrl+Z undo, Ctrl+Shift+Z redo, 1-8 the tools, 9 the words (Ctrl+A all), 0 the translation (Ctrl+Shift+C copies it as
text), Esc back. reader.py reads and translates. The picture is taken before anything is shown (kit/capture.py).
"""
import datetime as dt
import gc
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
import cairo  # noqa: E402
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

import capture  # noqa: E402
import gfx  # noqa: E402
import reader  # noqa: E402
from gfx import Spring, clamp, lerp  # noqa: E402

TOOLS = [('pen', '画笔'), ('arrow', '箭头'), ('rect', '方框'), ('oval', '圆圈'), ('marker', '荧光笔'), ('text', '文字'), ('number', '编号'), ('blur', '马赛克')]
ACTS = [('words', '识别文字'), ('trans', '翻译'), ('undo', '撤销'), ('record', '录这一块'), ('save', '保存'), ('copy', '复制')]
COLORS = [(1.0, .27, .29), (1.0, .66, .16), (.20, .78, .42), (.21, .52, .94), (1, 1, 1), (.09, .09, .11)]
SIZES = (3.0, 5.0, 8.0)
BAR_H, CELL = 46.0, 38.0
FOLDER = Path.home() / 'Pictures/Screenshots'


def box(x, y, w, h):
    r = Graphene.Rect()
    r.init(x, y, w, h)
    return r


def niri(what):
    try:
        return json.loads(subprocess.run(['niri', 'msg', '--json', what], capture_output=True, timeout=2).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class Mark:
    """One thing drawn on the picture. Points are in logical px of the screen."""

    def __init__(self, tool, color, size, x, y):
        self.tool, self.color, self.size, self.points, self.text = tool, color, size, [(x, y), (x, y)], ''
        self.here, self.leaving = Spring(0, 24, .62), False

    def draw(self, cr, shot, scale, n, k=None):
        """k: how far it is there; None: finished, for the file."""
        k = max(0.0, self.here.x) if k is None else k
        (x0, y0), (x1, y1) = self.points[0], self.points[-1]
        t, s = self.tool, self.size
        cr.save()
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgba(*self.color, clamp(k))
        cr.set_line_width(s)
        cr.new_path()
        if t in ('pen', 'marker'):
            if t == 'marker':
                cr.set_line_width(s * 4)
                cr.set_line_cap(cairo.LINE_CAP_BUTT)
                cr.set_source_rgba(*self.color, .38 * clamp(k))
            p = self.points
            cr.move_to(*p[0])
            for a, b in zip(p[1:], p[2:]):                  # through the middles: a round line without corners
                cr.curve_to(*self.third(cr.get_current_point(), a), *self.third(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), a),
                            (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            cr.line_to(*p[-1])
            cr.stroke()
        elif t == 'arrow':
            d = math.hypot(x1 - x0, y1 - y0)
            if d > 2:
                a, head = math.atan2(y1 - y0, x1 - x0), min(d * .6, 9 + s * 2.6)
                bx, by = x1 - head * .75 * math.cos(a), y1 - head * .75 * math.sin(a)
                cr.move_to(x0, y0)
                cr.line_to(bx, by)
                cr.stroke()
                cr.move_to(x1, y1)
                for q in (.46, -.46):
                    cr.line_to(x1 - head * math.cos(a + q), y1 - head * math.sin(a + q))
                    if q > 0:
                        cr.line_to(bx, by)
                cr.close_path()
                cr.fill_preserve()
                cr.set_line_width(1.5)
                cr.stroke()
        elif t in ('rect', 'oval', 'blur'):
            x, y, w, h = min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)
            if w < 1 or h < 1:
                cr.restore()
                return
            if t == 'oval':
                cr.save()
                cr.translate(x + w / 2, y + h / 2)
                cr.scale(w / 2, h / 2)
                cr.new_sub_path()
                cr.arc(0, 0, 1, 0, math.tau)
                cr.restore()
                cr.stroke()
            elif t == 'rect':
                gfx.rrect(cr, x, y, w, h, 5)
                cr.stroke()
            else:                                           # coarse squares, from the picture itself
                cell = max(7.0, s * 2.4)
                small = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, math.ceil(w / cell)), max(1, math.ceil(h / cell)))
                c = cairo.Context(small)
                c.scale(1 / (cell * scale), 1 / (cell * scale))
                c.set_source_surface(shot, -x * scale, -y * scale)
                c.get_source().set_filter(cairo.FILTER_GOOD)
                c.paint()
                cr.rectangle(x, y, w, h)
                cr.clip()
                cr.translate(x, y)
                cr.scale(cell, cell)
                cr.set_source_surface(small, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_NEAREST)
                cr.get_source().set_extend(cairo.EXTEND_PAD)
                cr.paint_with_alpha(clamp(k))
        elif t == 'number':
            r = (9 + s * 1.5) * k
            cr.arc(x0, y0, max(.1, r), 0, math.tau)
            cr.fill()
            lay = gfx.text_layout(str(n), 9 + s * 1.6, True)
            tw, th = gfx.text_size(lay)
            ink = (.09, .09, .11) if sum(self.color) > 2.4 else (1, 1, 1)
            gfx.draw_layout_raw(cr, lay, x0 - tw / 2, y0 - th / 2, (*ink, clamp(k)))
        elif t == 'text' and self.text:
            lay = gfx.make_layout(self.text, 11 + s * 2.6, True)
            edge = (0, 0, 0) if sum(self.color) > 1.2 else (1, 1, 1)
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                gfx.draw_layout_raw(cr, lay, x0 + ox, y0 + oy, (*edge, .30 * clamp(k)))
            gfx.draw_layout_raw(cr, lay, x0, y0, (*self.color, clamp(k)))
        cr.restore()

    @staticmethod
    def third(p, q):
        return p[0] + (q[0] - p[0]) * 2 / 3, p[1] + (q[1] - p[1]) * 2 / 3


class View(Gtk.Widget):
    __gtype_name__ = 'ArchipelSnap'

    def __init__(self, snap):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.snap = snap

    def do_snapshot(self, s):
        try:
            self.snap.paint(s, self.get_width(), self.get_height())
        except Exception:
            kit.report('snap')


class Snap:
    def __init__(self, app):
        self.app, self.win, self.open, self.used = app, None, False, 0.0
        self._drop_win = 0
        self.tool, self.color, self.size = 'pen', COLORS[0], SIZES[1]
        self.reader = reader.Reader(self)
        self.lit = dict(words=Spring(0, 22, 1.0), trans=Spring(0, 22, 1.0))      # these two stay on once pressed
        self.listener = kit.Listener('snap', self.heard)
        capture.tidy()

    # ------------------------------------------------------------------- start
    def heard(self, m):
        if not self.open:
            if self._drop_win:
                GLib.source_remove(self._drop_win)
                self._drop_win = 0
            self.open, self.used = True, time.monotonic()
            threading.Thread(target=self.take, args=(m.get('mode') or 'region',), daemon=True).start()

    def take(self, mode):
        """In the background: the picture, and where the windows are."""
        out = niri('focused-output') or {}
        name = out.get('name')
        turned = (out.get('logical') or {}).get('transform') not in (None, 'Normal')
        path = kit.RUN / 'snap.png'
        try:
            with capture.with_islands():
                shot = capture.output(name) if name and not turned else None
                if shot is None:
                    subprocess.run(['grim', '-l', '1', *(['-o', name] if name else []), str(path)], check=True, timeout=5)
            if shot is None:
                shot = cairo.ImageSurface.create_from_png(str(path))
        except (OSError, subprocess.SubprocessError, cairo.Error):
            self.open = False
            return
        finally:
            path.unlink(missing_ok=True)
        lw = float((out.get('logical') or {}).get('width') or shot.get_width())
        lh = float((out.get('logical') or {}).get('height') or shot.get_height())
        active = {w['id'] for w in niri('workspaces') or [] if w.get('is_active')}
        rows = []
        for w in niri('windows') or []:
            lay = w.get('layout') or {}
            pos, off, size = lay.get('tile_pos_in_workspace_view'), lay.get('window_offset_in_tile') or (0, 0), lay.get('window_size')
            if w.get('workspace_id') in active and pos and size:
                x, y = max(0, pos[0] + off[0]), max(0, pos[1] + off[1])
                x2, y2 = min(lw, pos[0] + off[0] + size[0]), min(lh, pos[1] + off[1] + size[1])
                if x2 - x > 40 and y2 - y > 40:
                    rows.append(((not w.get('is_floating'), -(w.get('focus_timestamp') or {}).get('secs', 0)), (x, y, x2 - x, y2 - y)))
        GLib.idle_add(self.show, shot, name, lw, lh, [r for _k, r in sorted(rows, key=lambda r: r[0])], mode)

    def show(self, shot, name, lw, lh, windows, mode):
        self.build()
        self.shot, self.name, self.w, self.h, self.windows = shot, name, lw, lh, windows
        self.scale = shot.get_width() / lw
        self.view.set_size_request(gfx.pix.whole(lw), gfx.pix.whole(lh))
        shot.flush()
        data = GLib.Bytes.new(bytes(shot.get_data()))
        self.texture = Gdk.MemoryTexture.new(shot.get_width(), shot.get_height(), Gdk.MemoryFormat.B8G8R8X8, data, shot.get_stride())
        self.marks, self.gone, self.drawing, self.stage = [], [], None, 'pick'
        self.reader.reset()
        self.at, self.grab, self.pressed_at = None, None, None
        self.dim, self.bar, self.leave = Spring(0, 13, 1.0), Spring(0, 18, .72), Spring(0, 14, 1.0)
        self.box = [Spring(v, 24, .88) for v in (0, 0, lw, lh)]
        self.sure = Spring(0, 20, .9)                          # 1: the region is settled, its handles show
        self.bar_x, self.bar_y = Spring(lw / 2, 20, .85), Spring(lh, 20, .85)
        self.hot = {k: Spring(0, 24, 1.0) for k in [t for t, _ in TOOLS + ACTS] + ['c%d' % n for n in range(len(COLORS))] + ['s0', 's1', 's2']}
        self.glow = Spring(0, 20, .8)                          # the light below the chosen tool
        self.flash, self.say = Spring(0, 9, 1.0), ''
        self.dim.t = 1.0
        self.entry.set_visible(False)
        for m in self.win.get_display().get_monitors():
            if m.get_connector() == name:
                from gi.repository import Gtk4LayerShell as LS
                LS.set_monitor(self.win, m)
        self.win.present()
        self.view.grab_focus()
        self.view.set_cursor_from_name('crosshair')
        if mode == 'screen':
            self.settle()
        self.frames.wake()
        return False

    def build(self):
        if self.win is not None:
            return
        self.win = kit.layer(self.app, 'snap', 'tl', 'OVERLAY', 'EXCLUSIVE')
        self.view = View(self)
        self.frames = kit.Frames(self.view, self.step)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point(x, y))
        motion.connect('motion', lambda _c, x, y: self.point(x, y))
        self.view.add_controller(motion)
        drag = Gtk.GestureDrag(button=1)
        drag.connect('drag-begin', lambda _g, x, y: self.down(x, y))
        drag.connect('drag-update', lambda g, dx, dy: self.move(g, dx, dy))
        drag.connect('drag-end', lambda g, dx, dy: self.up(g, dx, dy))
        self.view.add_controller(drag)
        right = Gtk.GestureClick(button=3)
        right.connect('pressed', lambda *_: self.back())
        self.view.add_controller(right)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        self.entry = Gtk.Entry(visible=False, halign=Gtk.Align.START, valign=Gtk.Align.START, placeholder_text='写点什么，回车确定')
        self.entry.add_css_class('snap-entry')
        self.entry.connect('activate', lambda _e: self.write())
        kit.css('entry.snap-entry { background: rgba(30,30,34,.88); color: #fff; caret-color: #fff; border-radius: 12px; border: 1px solid rgba(255,255,255,.25);'
                ' padding: 4px 12px; min-width: 240px; font-weight: 700; }')
        over = Gtk.Overlay(child=self.view)
        over.add_overlay(self.entry)
        self.win.set_child(over)

    # ------------------------------------------------------------------ region
    def rect(self):
        return tuple(s.x for s in self.box)

    def goal(self, x, y, w, h, now=False):
        for s, v in zip(self.box, (x, y, w, h)):
            s.snap(v) if now else setattr(s, 't', float(v))

    def settle(self):
        self.stage = 'draw'
        self.sure.t = self.bar.t = 1.0
        self.place_bar(True)

    def place_bar(self, first=False):
        x, y, w, h = (s.t for s in self.box)
        bw = self.bar_width()
        bx = clamp(x + w / 2, bw / 2 + 12, self.w - bw / 2 - 12)
        by = y + h + 14 if y + h + 14 + BAR_H < self.h - 8 else y - 14 - BAR_H if y - 14 - BAR_H > 8 else y + h - BAR_H - 14
        self.bar_x.t, self.bar_y.t = bx, by
        if first:
            self.bar_x.snap(bx)
            self.bar_y.snap(by)

    def bar_width(self):
        return 16 + CELL * (len(TOOLS) + len(ACTS)) + 24 * len(COLORS) + 26 * 3 + 36

    def cells(self):
        """[(key, x, width)] of the tool bar, from its left edge."""
        out, x = [], 8.0
        for group, w in (([t for t, _ in TOOLS], CELL), (['c%d' % n for n in range(len(COLORS))], 24), (['s0', 's1', 's2'], 26), ([a for a, _ in ACTS], CELL)):
            for k in group:
                out.append((k, x, w))
                x += w
            x += 12
        return out

    def handle(self, x, y):
        """Which edge or corner of the region is below the pointer: (dx, dy) of -1, 0, 1, or None."""
        rx, ry, rw, rh = self.rect()
        near = lambda a, b: abs(a - b) < 9
        if not (rx - 9 < x < rx + rw + 9 and ry - 9 < y < ry + rh + 9):
            return None
        d = (-1 if near(x, rx) else 1 if near(x, rx + rw) else 0, -1 if near(y, ry) else 1 if near(y, ry + rh) else 0)
        return d if d != (0, 0) else None

    # ------------------------------------------------------------------- input
    def on_bar(self, x, y):
        bx, by = self.bar_x.x - self.bar_width() / 2, self.bar_y.x
        if self.stage != 'draw' or not (bx <= x <= bx + self.bar_width() and by <= y <= by + BAR_H):
            return None
        return next((k for k, cx, w in self.cells() if cx <= x - bx < cx + w), 'bar')

    def point(self, x, y):
        self.at = (x, y)
        if self.stage == 'pick' and self.pressed_at is None:
            under = next((r for r in self.windows if r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]), (0, 0, self.w, self.h))
            self.goal(*under)                                   # the light glides from window to window
        elif self.stage == 'draw' and self.grab is None and self.drawing is None:
            k, h = self.on_bar(x, y), self.handle(x, y)
            corner = {(-1, -1): 'nw', (1, 1): 'se', (1, -1): 'ne', (-1, 1): 'sw', (-1, 0): 'w', (1, 0): 'e', (0, -1): 'n', (0, 1): 's'}
            self.view.set_cursor_from_name('pointer' if k else corner[h] + '-resize' if h else 'text' if self.reader.mode == 'words' else 'crosshair')
        self.frames.wake()

    def down(self, x, y):
        self.pressed_at = (x, y)
        if self.entry.get_visible():
            self.write()
        if self.stage == 'draw':
            k = self.on_bar(x, y)
            if k:
                self.press(k)
                self.pressed_at = None
                return
            h = self.handle(x, y)
            if h:
                self.grab = (h, tuple(s.t for s in self.box))
                self.reader.reset()                              # it is another picture then
                return
            if self.reader.mode == 'words':
                if self.reader.words and not self.reader.busy:
                    self.reader.grab(x, y)
                return
            if self.tool == 'text':
                return
            m = Mark(self.tool, self.color, self.size, x, y)
            m.here.t = 1.0
            if self.tool != 'number':
                m.here.snap(1)
            self.drawing = m
            self.marks.append(m)
            self.gone.clear()
        self.frames.wake()

    def move(self, _g, dx, dy):
        if self.pressed_at is None:
            return
        x, y = self.pressed_at[0] + dx, self.pressed_at[1] + dy
        self.at = (x, y)
        if self.stage == 'pick':
            if math.hypot(dx, dy) > 5:
                x0, y0 = self.pressed_at
                x, y = clamp(x, 0, self.w), clamp(y, 0, self.h)
                self.goal(min(x, x0), min(y, y0), max(1, abs(x - x0)), max(1, abs(y - y0)), True)
                self.sure.t = 1.0
        elif self.reader.anchor:
            self.reader.drag(x, y)
        elif self.grab:
            (hx, hy), (rx, ry, rw, rh) = self.grab
            x1, y1, x2, y2 = rx, ry, rx + rw, ry + rh
            x1, x2 = (clamp(x1 + dx, 0, x2 - 20) if hx < 0 else x1), (clamp(x2 + dx, x1 + 20, self.w) if hx > 0 else x2)
            y1, y2 = (clamp(y1 + dy, 0, y2 - 20) if hy < 0 else y1), (clamp(y2 + dy, y1 + 20, self.h) if hy > 0 else y2)
            self.goal(x1, y1, x2 - x1, y2 - y1, True)
            self.place_bar()
        elif self.drawing:
            m = self.drawing
            if m.tool in ('pen', 'marker'):
                if math.hypot(x - m.points[-1][0], y - m.points[-1][1]) > 1.5:
                    m.points.append((x, y))
            else:
                m.points[-1] = (x, y)
                if m.tool == 'number':
                    m.points[0] = (x, y)
        self.frames.wake()

    def up(self, _g, dx, dy):
        if self.stage == 'pick' and self.pressed_at is not None:
            if math.hypot(dx, dy) <= 5:                          # a click: the window below it
                self.point(*self.pressed_at) if self.pressed_at else None
                x, y = self.pressed_at
                self.goal(*next((r for r in self.windows if r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]), (0, 0, self.w, self.h)))
            if self.box[2].t >= 8 and self.box[3].t >= 8:
                self.settle()
        elif self.reader.mode == 'words':
            if self.reader.anchor and self.pressed_at:
                self.reader.drop(self.pressed_at[0] + dx, self.pressed_at[1] + dy)
        elif self.stage == 'draw' and self.tool == 'text' and self.pressed_at and not self.grab and math.hypot(dx, dy) < 6:
            x, y = self.pressed_at
            self.typing = (x, y)
            self.entry.set_text('')
            self.entry.set_margin_start(int(min(x, self.w - 290)))
            self.entry.set_margin_top(int(min(y, self.h - 60)))
            self.entry.set_visible(True)
            self.entry.grab_focus()
        elif self.drawing and self.drawing.tool not in ('number',):
            p = self.drawing.points
            if len(p) == 2 and math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) < 3 and self.drawing.tool not in ('pen', 'marker'):
                self.marks.remove(self.drawing)                  # only a click: nothing to see
        self.drawing = self.grab = self.pressed_at = None
        self.frames.wake()

    def write(self):
        text = self.entry.get_text().strip()
        self.entry.set_visible(False)
        self.view.grab_focus()
        if text:
            m = Mark('text', self.color, self.size, *self.typing)
            m.text, m.here.t = text, 1.0
            self.marks.append(m)
            self.gone.clear()
        self.frames.wake()

    def press(self, k):
        if k in [t for t, _ in TOOLS]:
            self.tool = k
            if self.reader.mode == 'words':
                self.reader.off()
        elif k in ('words', 'trans'):
            self.reader.press(k)
        elif k[0] == 'c' and k[1:].isdigit():
            self.color = COLORS[int(k[1:])]
        elif k[0] == 's' and k[1:].isdigit():
            self.size = SIZES[int(k[1:])]
        elif k == 'undo':
            self.undo()
        elif k in ('save', 'copy', 'record'):
            self.finish(k)
        if k in self.hot:
            self.hot[k].v = -14                                 # it dips
        self.frames.wake()

    def undo(self):
        m = next((m for m in reversed(self.marks) if not m.leaving), None)
        if m:
            m.leaving, m.here.t, m.here.z = True, 0.0, 1.0
            self.gone.append(m)
        self.frames.wake()

    def redo(self):
        if self.gone:
            m = self.gone.pop()
            m.leaving, m.here.t, m.here.z = False, 1.0, .62
            if m not in self.marks:
                self.marks.append(m)
        self.frames.wake()

    def back(self):
        """Esc: from drawing back to picking if nothing has been drawn yet, else away."""
        if self.entry.get_visible():
            self.entry.set_visible(False)
            self.view.grab_focus()
        elif self.reader.mode and self.stage == 'draw':
            self.reader.off()
        elif self.stage == 'draw' and not any(not m.leaving for m in self.marks):
            self.reader.reset()
            self.stage, self.sure.t, self.bar.t = 'pick', 0.0, 0.0
            if self.at:
                self.point(*self.at)
        elif self.stage != 'away':
            self.away()
        self.frames.wake()

    def key(self, _c, key, _code, mods):
        if self.entry.get_visible():
            if key == Gdk.KEY_Escape:
                self.back()
                return True
            return False
        ctrl, shift = mods & Gdk.ModifierType.CONTROL_MASK, mods & Gdk.ModifierType.SHIFT_MASK
        k = Gdk.keyval_to_lower(key)
        if key == Gdk.KEY_Escape:
            self.back()
        elif ctrl and shift and k == Gdk.KEY_c and self.reader.mode == 'trans':
            if self.reader.done and self.reader.over.t:
                self.finish('text')
        elif ctrl and k == Gdk.KEY_a and self.reader.mode == 'words':
            self.reader.chosen = None
            self.frames.wake()
        elif key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) or ctrl and k == Gdk.KEY_c:
            if self.stage == 'pick':
                self.settle()
            self.finish('copy')
        elif key in (Gdk.KEY_space, Gdk.KEY_KP_Space) and self.stage == 'draw':
            if self.grab is None and self.drawing is None:     # not in the middle of a stroke
                self.finish('copy')
        elif ctrl and k == Gdk.KEY_s and self.stage == 'draw':
            self.finish('save')
        elif ctrl and k == Gdk.KEY_z:
            self.redo() if shift else self.undo()
        elif self.stage == 'draw' and Gdk.KEY_1 <= key <= Gdk.KEY_8:
            self.press(TOOLS[key - Gdk.KEY_1][0])
        elif self.stage == 'draw' and key in (Gdk.KEY_9, Gdk.KEY_0) and not ctrl:
            self.press('words' if key == Gdk.KEY_9 else 'trans')
        else:
            return False
        return True

    # ------------------------------------------------------------------ finish
    def picture(self):
        x, y, w, h = (s.t for s in self.box)
        k = self.scale
        px, py = round(x * k), round(y * k)
        pw, ph = max(1, min(self.shot.get_width() - px, round(w * k))), max(1, min(self.shot.get_height() - py, round(h * k)))
        out = cairo.ImageSurface(cairo.FORMAT_RGB24, pw, ph)
        cr = cairo.Context(out)
        cr.set_source_surface(self.shot, -px, -py)
        cr.paint()
        cr.translate(-px, -py)
        cr.scale(k, k)
        if self.reader.mode == 'trans' and self.reader.over.t:
            self.reader.draw_over(cr, 1.0)
        n = 0
        for m in self.marks:
            if not m.leaving:
                n += m.tool == 'number'
                m.draw(cr, self.shot, k, n, 1.0)
        return out

    def finish(self, how):
        if self.stage == 'away':
            return
        if self.reader.busy:
            self.reader.tell('还没好，请稍等' if how != 'record' else '正在识别，请稍等')
            return
        if how == 'text' or how == 'copy' and self.reader.mode == 'words' and self.reader.words:
            text = self.reader.translation() if how == 'text' else self.reader.text()
            threading.Thread(target=self.put, args=(text.encode(), 'text/plain;charset=utf-8'), daemon=True).start()
            self.say = '已复制译文' if how == 'text' else '已复制文字'
            self.flash.x, self.flash.t = .4, 0.0
            self.away(.34)
            return
        x, y, w, h = (s.t for s in self.box)
        if how == 'record':
            subprocess.Popen([str(kit.ROOT / 'bin/archipel'), 'record', 'start', self.name or '', *(str(round(v)) for v in (x, y, w, h))],
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.away()
            return
        pic = self.picture()

        def work():
            path = (FOLDER if how == 'save' else kit.RUN) / ('截图 %s.png' % dt.datetime.now().strftime('%Y-%m-%d %H-%M-%S') if how == 'save' else 'copy.png')
            path.parent.mkdir(parents=True, exist_ok=True)
            pic.write_to_png(str(path))
            if how == 'save':
                self.notify('截图已保存', path)
            else:
                self.put(path.read_bytes(), 'image/png')
                path.unlink(missing_ok=True)
        threading.Thread(target=work, daemon=True).start()
        self.say = '已保存' if how == 'save' else '已复制'
        self.flash.x, self.flash.t = 1.0, 0.0
        self.away(.34)

    @staticmethod
    def put(what, kind):
        subprocess.run(['wl-copy', '--type', kind], input=what, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @staticmethod
    def notify(title, path):
        try:
            r = subprocess.run(['notify-send', '-a', '截图', '-i', str(path), '-A', 'open=打开', '-A', 'dir=所在文件夹', title, path.name],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return
        if r.stdout.strip() == 'open':
            subprocess.Popen(['xdg-open', str(path)], start_new_session=True)
        elif r.stdout.strip() == 'dir':
            subprocess.Popen(['xdg-open', str(path.parent)], start_new_session=True)

    def away(self, wait=0.0):
        self.stage = 'away'
        self.reader.cancel()
        self.reader.say.t = 0.0
        self.bar.t, self.sure.t = 0.0, 0.0
        self.entry.set_visible(False)
        GLib.timeout_add(int(wait * 1000) + 1, lambda: (setattr(self.dim, 't', 0.0), setattr(self.leave, 't', 1.0), self.frames.wake()) and False)
        self.frames.wake()

    # ------------------------------------------------------------------ frames
    def step(self, dt):
        over = self.on_bar(*self.at) if self.at else None
        chosen = {self.tool, 'c%d' % COLORS.index(self.color), 's%d' % SIZES.index(self.size)}
        for k, s in self.hot.items():
            s.t = 1.0 if k == over else .0
        place = next(((x + w / 2) for k, x, w in self.cells() if k == self.tool), 0)
        if self.glow.x == 0:
            self.glow.snap(place)
        self.glow.t = place
        springs = [self.dim, self.bar, self.leave, self.sure, self.bar_x, self.bar_y, self.glow, self.flash, *self.box, *self.hot.values(), *self.lit.values(), *self.reader.springs()]
        for k, s in self.lit.items():
            s.t = 1.0 if self.reader.mode == k and not self.reader.need_key else 0.0
        self.chosen = chosen
        for s in springs + [m.here for m in self.marks]:
            s.step(dt)
        self.marks = [m for m in self.marks if not (m.leaving and m.here.x < .02)]
        self.view.queue_draw()
        if self.stage == 'away' and self.leave.t and self.dim.x < .02 and self.leave.x > .97:
            self.win.set_visible(False)
            self.texture = self.shot = None
            self.reader.reset()
            self.open, self.used = False, time.monotonic()
            if self._drop_win:
                GLib.source_remove(self._drop_win)
            self._drop_win = GLib.timeout_add_seconds(3, self._release_window)
            return False
        return not all(s.settled for s in springs + [m.here for m in self.marks]) or self.drawing is not None or self.reader.busy

    def _release_window(self):
        """Destroy the fullscreen GL swapchain window while idle to free ~75 MB VRAM/RAM."""
        self._drop_win = 0
        if not self.open and self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = self.view = self.frames = self.entry = None
            gc.collect()
        try:
            import ctypes
            ctypes.CDLL(None).malloc_trim(0)
        except (OSError, AttributeError):
            pass
        return False

    def paint(self, s, w, h):
        if getattr(self, 'texture', None) is None:
            return
        going = self.leave.x
        if going < .5:
            k = self.win.get_surface().get_scale()            # dot for dot, so that nothing changes when it appears
            s.append_texture(self.texture, box(0, 0, self.shot.get_width() / k, self.shot.get_height() / k))
        x, y, rw, rh = self.rect()
        shade = Gdk.RGBA()
        shade.red, shade.green, shade.blue, shade.alpha = .02, .02, .04, .46 * clamp(self.dim.x)
        for r in ((0, 0, w, y), (0, y + rh, w, h - y - rh), (0, y, x, rh), (x + rw, y, w - x - rw, rh)):
            if r[2] > 0 and r[3] > 0:
                s.append_color(shade, box(*r))
        # what is drawn, only as large as the region
        r = self.reader
        if self.marks or any(q.x > .003 for q in (r.pick, r.over, r.wait)):
            s.push_clip(box(x, y, rw, rh))
            cr = s.append_cairo(box(max(0, x), max(0, y), min(rw, w), min(rh, h)))
            r.draw_over(cr, clamp(r.over.x))
            n = 0
            for m in self.marks:
                n += m.tool == 'number' and not m.leaving
                m.draw(cr, self.shot, self.scale, n)
            r.draw_words(cr)
            r.draw_wait(cr)
            s.pop()
        a = clamp(self.dim.x)
        if a > .01:
            self.frame_and_size(s, x, y, rw, rh, a, w, h)
        if self.bar.x > .01:
            self.toolbar(s)
        if self.reader.say.x > .02:                               # below the tool bar, or above it if there is no room
            low = self.bar_y.x + BAR_H + 10
            ny = low if low + 40 < h and not y - 4 < low + 28 < y + rh + 28 else self.bar_y.x - 76
            self.reader.draw_note(s.append_cairo(box(0, ny - 4, w, 44)), clamp(self.bar_x.x, 190, max(190, w - 190)), ny)
        if self.flash.x > .01 or self.say and self.stage == 'away' and self.dim.x > .02:
            white = Gdk.RGBA()
            white.red = white.green = white.blue = 1.0
            white.alpha = .45 * self.flash.x
            s.append_color(white, box(x, y, rw, rh))
            cr = s.append_cairo(box(x + rw / 2 - 70, y + rh / 2 - 26, 140, 52))
            k = clamp(self.dim.x)
            gfx.rrect(cr, x + rw / 2 - 56, y + rh / 2 - 20, 112, 40, 20)
            cr.set_source_rgba(.10, .10, .12, .90 * k)
            cr.fill()
            lay = gfx.text_layout('✓ ' + self.say, 15, True)
            tw, th = gfx.text_size(lay)
            gfx.draw_layout_raw(cr, lay, x + rw / 2 - tw / 2, y + rh / 2 - th / 2, (1, 1, 1, k))

    def frame_and_size(self, s, x, y, rw, rh, a, w, h):
        acc = gfx.THEME.accent
        line = Gdk.RGBA()
        line.red, line.green, line.blue, line.alpha = *acc, a
        r = Gsk.RoundedRect()
        r.init_from_rect(box(x - 1.5, y - 1.5, rw + 3, rh + 3), 3)
        s.append_border(r, [2.0] * 4, [line] * 4)
        k = clamp(self.sure.x)
        if k > .02 and self.stage != 'pick':
            for hx in (x, x + rw / 2, x + rw):
                for hy in (y, y + rh / 2, y + rh):
                    if (hx, hy) != (x + rw / 2, y + rh / 2):
                        cr = s.append_cairo(box(hx - 8, hy - 8, 16, 16))
                        cr.arc(hx, hy, 5 * k, 0, math.tau)
                        cr.set_source_rgba(1, 1, 1, a)
                        cr.fill_preserve()
                        cr.set_source_rgba(*acc, a)
                        cr.set_line_width(1.8)
                        cr.stroke()
        lay = gfx.text_layout('%d × %d' % (round(rw * self.scale), round(rh * self.scale)), 12, True)
        tw, th = gfx.text_size(lay)
        ty = y - 32 if y > 40 else y + 8
        cr = s.append_cairo(box(x, ty, tw + 24, 26))
        gfx.rrect(cr, x, ty, tw + 20, 24, 12)
        cr.set_source_rgba(.08, .08, .10, .82 * a)
        cr.fill()
        gfx.draw_layout_raw(cr, lay, x + 10, ty + 12 - th / 2, (1, 1, 1, a))

    # --- the tool bar
    def toolbar(self, s):
        k = self.bar.x
        bw = self.bar_width()
        x, y = self.bar_x.x - bw / 2, self.bar_y.x + (1 - k) * 18
        cr = s.append_cairo(box(x - 30, y - 50, bw + 60, BAR_H + 90))
        a = clamp(k)
        cr.push_group()
        cr.translate(x + bw / 2, y + BAR_H / 2)
        cr.scale(lerp(.9, 1, k), lerp(.9, 1, k))
        cr.translate(-bw / 2, -BAR_H / 2)
        for n in range(6):
            gfx.rrect(cr, -n * 2, -n * 2 + 4, bw + n * 4, BAR_H + n * 4, 23 + n * 2)
            cr.set_source_rgba(0, 0, 0, .045)
            cr.fill()
        gfx.rrect(cr, 0, 0, bw, BAR_H, 23)
        cr.set_source_rgba(.105, .105, .125, .96)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, .10)
        cr.set_line_width(1)
        cr.stroke()
        gfx.rrect(cr, self.glow.x - 16, BAR_H / 2 - 16, 32, 32, 11)
        cr.set_source_rgba(*gfx.THEME.accent, 1)
        cr.fill()
        names = dict(TOOLS + ACTS)
        for key, cx, w in self.cells():
            hot, mx, my = self.hot[key].x, cx + w / 2, BAR_H / 2
            on = self.lit[key].x if key in self.lit else 0
            if on > .01:
                gfx.rrect(cr, mx - 16, my - 16, 32, 32, 11)
                cr.set_source_rgba(*gfx.THEME.accent, clamp(on))
                cr.fill()
            cr.save()
            cr.translate(mx, my)
            size = 1 + .13 * hot
            cr.scale(size, size)
            if key[0] == 'c' and key[1:].isdigit():
                c = COLORS[int(key[1:])]
                cr.arc(0, 0, 6.6, 0, math.tau)
                cr.set_source_rgb(*c)
                cr.fill_preserve()
                cr.set_source_rgba(1, 1, 1, .28)
                cr.set_line_width(1)
                cr.stroke()
                if key in self.chosen:
                    cr.arc(0, 0, 9.4, 0, math.tau)
                    cr.set_source_rgba(1, 1, 1, .95)
                    cr.set_line_width(1.7)
                    cr.stroke()
            elif key[0] == 's' and key[1:].isdigit():
                cr.arc(0, 0, (2.4, 4.0, 6.0)[int(key[1:])], 0, math.tau)
                cr.set_source_rgba(1, 1, 1, 1 if key in self.chosen else .42)
                cr.fill()
            else:
                cr.set_source_rgba(1, 1, 1, .95)
                cr.set_line_width(1.8)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                getattr(self, 'i_' + key)(cr)
            cr.restore()
            if hot > .02 and key in names:
                lay = gfx.text_layout(names[key], 12, True)
                tw, th = gfx.text_size(lay)
                gfx.rrect(cr, mx - tw / 2 - 10, -32 + (1 - hot) * 6, tw + 20, 24, 12)
                cr.set_source_rgba(.08, .08, .10, .92 * clamp(hot))
                cr.fill()
                gfx.draw_layout_raw(cr, lay, mx - tw / 2, -20 - th / 2 + (1 - hot) * 6, (1, 1, 1, clamp(hot)))
        cr.pop_group_to_source()
        cr.paint_with_alpha(a)

    @staticmethod
    def path(cr, *points, close=False):
        cr.new_path()
        for p in points:
            cr.line_to(*p)
        if close:
            cr.close_path()
        cr.stroke()

    def i_pen(self, cr):
        self.path(cr, (-7, 7), (-6, 3), (4, -7), (7, -4), (-3, 6), close=True)

    def i_arrow(self, cr):
        self.path(cr, (-6, 6), (6, -6))
        self.path(cr, (-1.5, -6), (6, -6), (6, 1.5))

    def i_rect(self, cr):
        gfx.rrect(cr, -7, -5.5, 14, 11, 2.5)
        cr.stroke()

    def i_oval(self, cr):
        cr.new_path()
        cr.arc(0, 0, 6.8, 0, math.tau)
        cr.stroke()

    def i_marker(self, cr):
        self.path(cr, (-4, 3), (2, -7), (7, -4), (1, 6), close=True)
        cr.set_line_width(3)
        self.path(cr, (-7, 7.5), (0, 7.5))

    def i_text(self, cr):
        self.path(cr, (-6, -4), (-6, -6.5), (6, -6.5), (6, -4))
        self.path(cr, (0, -6.5), (0, 7))

    def i_number(self, cr):
        self.i_oval(cr)
        self.path(cr, (-1.6, -1.8), (.6, -3.4), (.6, 3.4))

    def i_blur(self, cr):
        for n in range(9):
            cr.rectangle(-7 + (n % 3) * 5, -7 + (n // 3) * 5, 4, 4)
            cr.set_source_rgba(1, 1, 1, .95 if n % 2 == 0 else .40)
            cr.fill()

    def i_words(self, cr):
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            self.path(cr, (a * 7.2, b * 3.6), (a * 7.2, b * 7.2), (a * 3.6, b * 7.2))
        self.path(cr, (-3.4, -2.2), (3.4, -2.2))
        self.path(cr, (-3.4, 2.2), (1.6, 2.2))

    def i_trans(self, cr):
        for text, size, x, y in (('文', 11.5, -8.6, -10.5), ('A', 11, 1.2, -3.6)):
            gfx.draw_layout_raw(cr, gfx.text_layout(text, size, True), x, y, (1, 1, 1, .95))

    def i_undo(self, cr):
        self.path(cr, (-3, -7), (-7, -3.2), (-3, .6))
        cr.new_path()
        cr.move_to(-7, -3.2)
        cr.line_to(2, -3.2)
        cr.arc(2, 1.4, 4.6, -math.pi / 2, math.pi / 2)
        cr.line_to(-3, 6)
        cr.stroke()

    def i_record(self, cr):
        self.i_oval(cr)
        cr.new_path()
        cr.arc(0, 0, 3.4, 0, math.tau)
        cr.set_source_rgb(1, .30, .32)
        cr.fill()

    def i_save(self, cr):
        self.path(cr, (0, -7), (0, 2.5))
        self.path(cr, (-4, -1), (0, 3), (4, -1))
        self.path(cr, (-7, 3.5), (-7, 7), (7, 7), (7, 3.5))

    def i_copy(self, cr):
        gfx.rrect(cr, -3, -3, 10, 10, 2.5)
        cr.stroke()
        self.path(cr, (-6, 3), (-7, 3), (-7, -7), (3, -7), (3, -6))


if __name__ == '__main__':
    kit.run_app('snap', Snap)
