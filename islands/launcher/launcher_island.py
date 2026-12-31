#!/usr/bin/env python3
"""The launcher: one field that finds programs, windows, files, settings, actions, sums and what was copied before.

It waits for {"toggle": true}, {"open": "text"} or {"close": true} on RUN/launcher.sock (bin/archipel launch).
What can be found is in sources.py. While it waits it also keeps the clipboard's history and the index of files fresh.
"""
import ctypes
import gc
import math
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'kit')]
import kit  # noqa: E402

kit.start()
import cairo  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import clips  # noqa: E402
import emoji  # noqa: E402
import files  # noqa: E402
import gfx  # noqa: E402
import store  # noqa: E402
from gfx import INK, THEME, Spring, clamp, lerp, mix, rrect  # noqa: E402
from sources import ACTIONS, MODES, Sources, copy, niri  # noqa: E402

W, PAD, TOP, R = 640.0, 44, 40.0, 26.0          # the pane, the room around it for its shadow, its corners
FIELD, ROW, HEAD, LIST = 58.0, 46.0, 26.0, 420.0
WIN_W, WIN_H = int(W + 2 * PAD), int(TOP + FIELD + LIST + 60 + PAD)
SMALL = (W * .80, 44.0)                         # what it grows from
TITLES = dict(app='应用', do='操作', setting='设置', window='窗口', file='文件', web='网页', url='网址', site='书签', sum='计算')
LETTERS = {'；': ';', '。': '.', '：': ':', '、': '/', '？': '?', '￥': '$', '》': '>', '！': '!'}   # typed with a Chinese keyboard
NAMES = dict(MODES)


class Row:
    def __init__(self, hit):
        self.hit = hit
        self.x = self.w = self.h = 0.0
        self.y = Spring(0, 30, 1.0)
        self.here, self.press, self.sure = Spring(.45, 34, 1.0), Spring(0, 30, .5), Spring(0, 20, 1.0)
        self.asked, self.last = 0.0, {}

    def springs(self):
        return self.y, self.here, self.press, self.sure


def rect(x, y, w, h):
    out = Graphene.Rect()
    out.init(x, y, w, h)                                      # keep the struct: init returns a pointer into it
    return out


def cut_out(cr, x, y, w, h, r):
    """Nothing of the shadow below the pane itself: glass that the compositor draws lies under this picture."""
    cr.set_operator(cairo.OPERATOR_CLEAR)
    rrect(cr, x, y, w, h, r)
    cr.fill()


def point(x, y):
    out = Graphene.Point()
    out.init(x, y)
    return out


def round_rect(x, y, w, h, r):
    out = Gsk.RoundedRect()
    out.init_from_rect(rect(x, y, w, h), max(0.0, min(r, w / 2, h / 2)))
    return out


class View(Gtk.Widget):
    __gtype_name__ = 'ArchipelLauncher'

    def __init__(self, launcher):
        super().__init__()
        self.launcher = launcher

    def do_measure(self, way, _for):
        n = gfx.pix.whole(WIN_W if way == Gtk.Orientation.HORIZONTAL else WIN_H)
        return n, n, -1, -1

    def do_snapshot(self, s):
        try:
            self.launcher.paint(s)
        except Exception:
            kit.report('launcher')


class Launcher:
    def __init__(self, app):
        self.app, self.win, self.is_open = app, None, False
        store.ready()
        self.sources = Sources()
        self.rows, self.heads, self.look, self.total = [], [], 'list', 0.0
        self.sel, self.moved, self.turn, self.hurry = 0, False, 0, 0.0
        self.text, self.pre, self.asking = '', '', False
        self.sw, self.sh = Spring(SMALL[0], 19, .74), Spring(SMALL[1], 21, .84)
        self.here, self.words = Spring(0, 22, 1.0), Spring(0, 20, 1.0)
        self.scroll, self.mark_y, self.mark_h = Spring(0, 24, 1.0), Spring(0, 34, .86), Spring(ROW, 34, .9)
        self.mark_x, self.mark_w, self.mark = Spring(0, 34, .86), Spring(W, 34, .9), Spring(0, 24, 1.0)
        self.hints, self.hint = [], Spring(0, 22, 1.0)
        self.pointer = self.touched = self.region = None
        self.full = False                                     # with an empty field: the usual programs and the signs, or only the field
        self.closed_at, self.dark, self.labels, self.icons = 0.0, None, {}, {}
        self.goal = False                                     # where the ink asked for last is heading: is it dark?
        self.plates, self.k, self.at, self.spent, self.more = {}, 1.0, TOP, 0.0, False
        self.watcher, self.born = None, time.monotonic()
        self.listener = kit.Listener('launcher', self.heard)
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect('changed', lambda *_: self.reload_soon())
        self.reload_id = 0
        self.build()
        GLib.timeout_add(1200, self.warm)
        GLib.timeout_add(1000, self._prewarm)
        GLib.timeout_add_seconds(30, self.keep)
        self.keep()

    # ------------------------------------------------------------------ in the background
    def warm(self):
        """Have ready what takes a moment: the table of emoji, and the programs' icons one by one."""
        threading.Thread(target=emoji.query, args=('',), daemon=True).start()
        waiting = [a.icon for a in self.sources.apps] + ['folder', 'text-x-generic', *files.KINDS]
        waiting += list({i for _t, i, *_ in ACTIONS} | {'preferences-system-symbolic', 'web-browser-symbolic', 'edit-paste-symbolic',
                                                       'accessories-calculator-symbolic', 'utilities-terminal-symbolic'})

        def one():
            if waiting and not self.is_open:
                what = waiting.pop()
                if isinstance(what, str) and what.endswith('-symbolic'):
                    gfx.icon_surface(what, 17)
                else:
                    self.icon(what)
            return bool(waiting)
        GLib.timeout_add(25, one)
        return False

    def _prewarm(self):
        """Put the window on the screen once, empty and out of the pointer's way: the first time takes a quarter of a second."""
        if self.is_open or self.win.get_mapped():
            return False
        self.win.present()

        def hush():
            surface = self.win.get_surface()
            if surface is not None and not self.is_open:
                surface.set_input_region(cairo.Region())
            return False
        for ms in (0, 30, 120):
            GLib.timeout_add(ms, hush)
        GLib.timeout_add(700, lambda: (self.win.set_visible(False) if not self.is_open else None) or False)
        return False

    def reload_soon(self):
        def go():
            self.reload_id = 0
            self.icons.clear()
            self.plates.clear()
            self.sources.load()
            return False
        if not self.reload_id:
            self.reload_id = GLib.timeout_add(900, go)

    def stop(self):
        self._stopped = True
        if getattr(self, '_trim_id', 0):
            GLib.source_remove(self._trim_id)
            self._trim_id = 0
        if self.watcher and self.watcher.poll() is None:
            try:
                self.watcher.terminate()
            except OSError:
                pass
        self.watcher = None
        self.plates.clear()

    def keep(self):
        if getattr(self, '_stopped', False):
            return False
        on = kit.option('launcher.enabled', True)             # off: it only stays for as long as it is used
        if not on and not self.is_open and time.monotonic() - max(self.born, self.closed_at) > 60:
            self.app.quit()
            return False
        want = on and kit.option('launcher.clipboard', True)
        if self.watcher and (self.watcher.poll() is not None or not want):
            if self.watcher.poll() is None:
                self.watcher.terminate()
            self.watcher = None
        if want and not self.watcher:
            def tie():                                      # it ends when we do
                ctypes.CDLL(None).prctl(1, signal.SIGTERM)
            try:
                self.watcher = subprocess.Popen(['wl-paste', '--type', 'text', '--watch', 'python3', str(HERE / 'clips.py'), 'add'], preexec_fn=tie,
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        if files.age() > 900 and not getattr(self, 'indexing', None):
            self.index()
        return True

    def index(self):
        def work():
            try:
                subprocess.run(['nice', '-n', '15', 'ionice', '-c', '3', 'python3', str(HERE / 'files.py'), 'index'], timeout=300,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                pass
            self.indexing = False
        self.indexing = True
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ windows
    def build(self):
        kit.css('text.launcher-field { background: none; color: #fff; caret-color: #fff; font-family: "Noto Sans CJK SC"; font-size: 19px; font-weight: 500; transition: color 320ms ease-in-out, caret-color 320ms ease-in-out; }'
                'text.launcher-field.dark { color: #17171c; caret-color: #17171c; }'
                'text.launcher-field > placeholder { color: alpha(currentColor, .5); }'
                'text.launcher-field > selection { background: %s; color: #fff; }' % ('#%02x%02x%02x' % tuple(round(c * 255) for c in THEME.accent)))
        self.catcher = kit.layer(self.app, 'launcher-island-catcher', 'tblr', 'OVERLAY', clicks=True)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda *_: self.close())
        blank.add_controller(click)
        self.catcher.set_child(blank)
        self.win = kit.layer(self.app, 'launcher-island', 'tl', 'OVERLAY')
        self.da = View(self)
        self.lens = gfx.Lens(self.win, self.da.queue_draw)
        self.frames = kit.Frames(self.da, self.step, lambda: 0 if self.moving or gfx.changing() or gfx.fresh() else .030)
        self.moving = True
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point(x, y))
        motion.connect('motion', lambda _c, x, y: self.point(x, y))
        motion.connect('leave', lambda _c: self.point(None, None))
        self.da.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect('released', lambda g, _n, x, y: self.click(g.get_current_button(), x, y))
        self.da.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect('scroll', self.wheel)
        self.da.add_controller(wheel)
        self.entry = Gtk.Text(halign=Gtk.Align.START, valign=Gtk.Align.START, placeholder_text='搜索')
        self.entry.add_css_class('launcher-field')
        self.entry.set_size_request(int(W - 52 - 116), 34)
        self.entry.set_margin_start(int(PAD + 54))
        self.entry.set_margin_top(int(TOP + (FIELD - 34) / 2))
        self.entry.connect('changed', lambda _e: self.typed())
        self.entry.connect('preedit-changed', lambda _e, p: self.typed(p))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        over = Gtk.Overlay(child=self.da)
        over.add_overlay(self.entry)
        self.win.set_child(over)

    def heard(self, m):
        if m.get('close') or m.get('toggle') and self.is_open and not m.get('text'):
            self.close()
        elif m.get('toggle') or 'open' in m:
            self.open(str(m.get('text') or m.get('open') or ''))

    def open(self, text=''):
        out = niri('FocusedOutput') or {}
        lay = out.get('logical') or {}
        sw, sh = float(lay.get('width') or 1755), float(lay.get('height') or 1097)
        if not self.is_open:
            for m in self.win.get_display().get_monitors():
                if m.get_connector() == out.get('name'):
                    LS.set_monitor(self.win, m)
                    LS.set_monitor(self.catcher, m)
            y = sh * .20 if kit.option('launcher.position', 'upper') == 'upper' else (sh - FIELD - LIST) / 2
            self.left, self.top = int(sw / 2 - WIN_W / 2), int(max(0, y - TOP))
            LS.set_margin(self.win, LS.Edge.LEFT, self.left)
            LS.set_margin(self.win, LS.Edge.TOP, self.top)
            THEME.refresh(force=True)
            gfx.glass_room(FIELD if kit.option('launcher.start', 'plain') != 'full' and not text else 300)
            gfx.glass_prepare()
            if self.here.x < .05:
                self.sw.snap(SMALL[0])
                self.sh.snap(SMALL[1])
                self.words.snap(0)
            self.is_open, self.pointer, self.touched, self.pre = True, None, None, ''
            self.sources.begin()
            self.full = kit.option('launcher.start', 'plain') == 'full'
            self.catcher.present()
            LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)
        self.here.t = self.words.t = 1.0
        self.here.o = 22
        self.text = None                                      # so that typed() takes it for new
        self.entry.set_text(text)
        self.entry.set_position(-1)
        self.typed('')
        self.win.present()
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self.frames.wake()

    def close(self):
        if not self.is_open:
            return
        self.is_open, self.closed_at = False, time.monotonic()
        self.turn += 1
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
        self.catcher.set_visible(False)
        self.here.t = self.words.t = 0.0
        self.here.o = 30
        self.frames.wake()

    # ------------------------------------------------------------------ searching
    def typed(self, pre=None):
        """The text has changed, or what is being spelled with the input method: that is searched for as well."""
        if pre is not None:
            self.pre = pre
        if not self.is_open:
            return
        own, at = self.entry.get_text(), self.entry.get_position()
        text = own[:at] + self.pre + own[at:]
        text = LETTERS.get(text[:1], text[:1]) + text[1:]
        if text == self.text:
            return
        self.text, self.moved, self.hurry = text, False, 0.0
        self.turn += 1
        turn = self.turn
        try:
            hits, ask = self.sources.search(text, self.full)
        except Exception:
            kit.report('launcher')
            hits, ask = [], None
        self.asking = bool(ask)
        if hits or not ask or not self.rows:                  # else the old ones stay until the new ones are there
            self.arrange(hits)
        if ask:
            def work():
                try:
                    more = self.sources.later(ask)
                except Exception:
                    kit.report('launcher')
                    more = []
                GLib.idle_add(got, more)

            def got(more):
                if turn == self.turn and self.is_open:
                    self.asking = False
                    sums = [h for h in more if h.kind == 'sum']
                    rest = [h for h in more if h.kind != 'sum']
                    last = [h for h in hits if h.kind == 'web']
                    self.arrange(sums + [h for h in hits if h.kind != 'web'] + rest + last)
                    if self.hurry and time.monotonic() - self.hurry < 1.5 and self.rows:
                        self.do(self.rows[self.sel])
                return False
            threading.Thread(target=work, daemon=True).start()

    def mode(self):
        return self.text[:1] if (self.text or '')[:1] in NAMES else ''

    def arrange(self, hits):
        """Give every hit its place. What was there already moves to its new place, the rest is simply there."""
        was = self.rows[self.sel].hit.key if self.moved and self.sel < len(self.rows) else None
        old = {r.hit.key: r for r in self.rows}
        rows, heads, y = [], [], 6.0
        self.look = 'icons' if not self.text and hits else 'grid' if self.mode() == ':' else 'list'
        across, cw, ch = (8, (W - 24) / 8, 88.0) if self.look == 'icons' else (10, (W - 24) / 10, 58.0)
        section, seen = None, set()
        for n, h in enumerate(hits):
            if h.key in seen:
                continue
            seen.add(h.key)
            r = old.get(h.key)
            fresh = r is None
            if fresh:
                r = Row(h)
            r.hit = h
            if self.look == 'list':
                site_title = '书签与历史' if kit.option('launcher.show_browser_history', False) else '书签'
                kind = '最佳匹配' if not rows and h.kind != 'sum' else (site_title if h.kind == 'site' else TITLES.get(h.kind, ''))
                if not self.mode() and kind != section and len(hits) > 1:
                    heads.append((kind, y))
                    y += HEAD
                    section = kind
                r.x, r.w, r.h = 10.0, W - 20, ROW
                goal = y
                y += ROW + 2
            else:
                r.x, r.w, r.h = 12 + len(rows) % across * cw, cw, ch
                goal = y + len(rows) // across * ch
            r.y.t = goal
            if fresh or abs(r.y.x - goal) > 3 * ROW:
                r.y.snap(goal)
            r.here.t = 1.0
            rows.append(r)
        if self.look != 'list' and rows:
            y += math.ceil(len(rows) / across) * ch
        self.rows, self.heads, self.across = rows, heads, across
        self.total = y + 4 if rows else 0.0
        self.sel = next((n for n, r in enumerate(rows) if r.hit.key == was), 0)
        if was is None:
            self.scroll.t = 0.0
            if abs(self.scroll.x) > 300:
                self.scroll.snap(0)
        self.hint.t = 1.0 if not self.text and self.full else 0.0
        self.target()
        self.frames.wake()

    def note(self):
        """What is said when there is nothing to show."""
        if self.rows or not self.text or self.asking:
            return ''
        m, rest = self.mode(), self.text[1:].strip()
        hist = kit.option('launcher.show_browser_history', False)
        if m and not rest:
            return {'?': '输入关键词搜网页，也可用 gh / bili / zh / bd / arch + 空格站内搜',
                    '!': '还没有读取到浏览器书签或访问记录' if hist else '还没有读取到浏览器书签',
                    '$': '输入一条命令，回车运行，Ctrl+回车在终端里运行',
                    '=': '例如 1200*0.85，10 km to mi，100 usd to cny',
                    ';': '还没有复制过文字'}.get(m, '什么也没有')
        return {'=': '算不出来', ';': '没有复制过这样的文字', '.': '没有找到这样的文件', '@': '没有这样的窗口', '!': '没有匹配的书签或历史记录' if hist else '没有匹配的书签', ':': '没有找到，换个词试试'}.get(m, '没有找到')

    def body(self):
        """(height of the list as it is shown, height of the whole pane)."""
        shown = min(self.total, LIST)
        extra = 44.0 if self.note() else 0.0
        if not self.text and self.full:
            extra += self.hints_h()
        return shown, FIELD + (shown + extra + 6 if shown + extra else 0)

    def target(self):
        """Where the mark of the chosen one belongs, and that it can be seen."""
        if self.sel < len(self.rows):
            r = self.rows[self.sel]
            fresh = self.mark.t == 0 or self.mark.x < .05
            for s, v in ((self.mark_y, r.y.t), (self.mark_h, r.h), (self.mark_x, r.x), (self.mark_w, r.w)):
                s.t = v
                if fresh or self.look != getattr(self, 'was_look', None):
                    s.snap(v)
            self.was_look = self.look
            self.mark.t = 1.0
            shown = min(self.total, LIST)
            top = r.y.t - (HEAD + 6 if any(abs(y + HEAD - r.y.t) < 1 for _t, y in self.heads) or self.sel == 0 else 4)
            if top < self.scroll.t:
                self.scroll.t = max(0.0, top)
            elif r.y.t + r.h + 6 > self.scroll.t + shown:
                self.scroll.t = min(max(0.0, self.total - shown), r.y.t + r.h + 6 - shown)
        else:
            self.mark.t = 0.0

    # ------------------------------------------------------------------ input
    def key(self, _c, key, _code, mods):
        if not self.is_open:
            return False
        ctrl, shift = bool(mods & Gdk.ModifierType.CONTROL_MASK), bool(mods & Gdk.ModifierType.SHIFT_MASK)
        enter = key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
        row = self.rows[self.sel] if self.sel < len(self.rows) else None
        if self.pre:                                          # the input method has the word, except to start what it found
            if enter and row and self.pre.isascii() and row.hit.kind in ('app', 'window', 'do', 'setting', 'url', 'site') and self.mode() in ('', '>', '@', '/', '!'):
                self.do(row, ctrl)
                return True
            return False
        grid = self.look != 'list'
        if key == Gdk.KEY_Escape:
            if self.entry.get_text():
                self.entry.set_text('')
            else:
                self.close()
        elif enter:
            if row:
                self.do(row, ctrl)
            elif self.asking:
                self.hurry = time.monotonic()                 # as soon as it is there
        elif key == Gdk.KEY_Down and not self.text and not self.full:
            self.full, self.text = True, None                 # so that typed() looks again
            self.typed()
        elif key == Gdk.KEY_Up and not self.text and self.full and self.sel < self.across and kit.option('launcher.start', 'plain') != 'full':
            self.full, self.text = False, None
            self.typed()
        elif key == Gdk.KEY_Down or key == Gdk.KEY_n and ctrl:
            self.choose(self.across if grid else 1)
        elif key == Gdk.KEY_Up or key == Gdk.KEY_p and ctrl:
            self.choose(-self.across if grid else -1)
        elif key == Gdk.KEY_Tab:
            self.choose(1, True)
        elif key == Gdk.KEY_ISO_Left_Tab:
            self.choose(-1, True)
        elif key == Gdk.KEY_Right and grid and not shift:
            self.choose(1)
        elif key == Gdk.KEY_Left and grid and not shift:
            self.choose(-1)
        elif key in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            self.choose(7 if key == Gdk.KEY_Page_Down else -7)
        elif ctrl and Gdk.KEY_1 <= key <= Gdk.KEY_9 and key - Gdk.KEY_1 < len(self.rows):
            self.do(self.rows[key - Gdk.KEY_1])
        elif key == Gdk.KEY_Delete and row and row.hit.kind == 'clip' and self.entry.get_position() == len(self.entry.get_text()):
            clips.forget(row.hit.data)
            at = self.sel
            self.arrange([r.hit for r in self.rows if r is not row])
            self.sel = min(at, max(0, len(self.rows) - 1))
            self.target()
        elif ctrl and shift and key in (Gdk.KEY_C, Gdk.KEY_c) and row:
            val = row.hit.key[5:] if row.hit.kind == 'file' else row.hit.data if row.hit.kind in ('url', 'site', 'web') and isinstance(row.hit.data, str) else row.hit.title
            copy(val)
            row.press.v = 16
        else:
            return False
        self.frames.wake()
        return True

    def choose(self, by, around=False):
        n = len(self.rows)
        if not n:
            return
        at = self.sel + by
        self.sel = at % n if around or n > 1 and abs(by) == 1 else max(0, min(n - 1, at))
        self.moved = True
        self.target()
        self.frames.wake()

    def point(self, x, y):
        """Only a pointer that really moves chooses: the list also moves below one that lies still."""
        self.pointer = None if x is None else (x, y)
        if x is None:
            self.touched = None
        elif self.touched is None:
            self.touched = (x, y)
        elif math.hypot(x - self.touched[0], y - self.touched[1]) > 3:
            r = self.hit(x, y)
            if r is not None and self.rows[self.sel] is not r:
                self.sel, self.moved = self.rows.index(r), True
                keep = self.scroll.t
                self.target()
                self.scroll.t = keep
        hand = x is not None and (self.hit(x, y) or self.hint_at(x, y))
        self.da.set_cursor_from_name('pointer' if hand else None)
        self.frames.wake()

    def hit(self, x, y):
        shown = min(self.total, LIST)
        y -= TOP + FIELD
        if not 0 <= y <= shown:
            return None
        x, y = x - PAD, y + self.scroll.x
        return next((r for r in self.rows if r.x <= x < r.x + r.w and r.y.x <= y < r.y.x + r.h + 2), None)

    def hint_at(self, x, y):
        if self.text or not self.full:
            return None
        x, y = x - PAD, y - TOP - FIELD - min(self.total, LIST)
        return next((h for h in self.hints if h[2] <= x <= h[2] + h[4] and h[3] <= y <= h[3] + 26), None)

    def click(self, button, x, y):
        r, h = self.hit(x, y), self.hint_at(x, y)
        if r is not None:
            self.sel, self.moved = self.rows.index(r), True
            self.target()
            self.do(r, button == 3)
        elif h is not None:
            self.entry.set_text(h[0])
            self.entry.set_position(-1)
        else:
            self.entry.grab_focus_without_selecting()

    def wheel(self, _c, _dx, dy):
        most = max(0.0, self.total - min(self.total, LIST))
        unit = _c.get_unit() == Gdk.ScrollUnit.SURFACE
        self.scroll.t = max(0.0, min(most, self.scroll.t + dy * (1.6 if unit else 96)))
        self.frames.wake()
        return True

    def do(self, r, other=False):
        h = r.hit
        r.press.v = 16
        if other and h.alt is None:
            other = False
        if h.sure and not other and time.monotonic() - r.asked > 4:
            for o in self.rows:
                o.asked = 0.0
            r.asked = time.monotonic()
            self.frames.wake()
            return
        run = h.alt if other else h.run
        if h.use:
            threading.Thread(target=store.used, args=(h.use,), daemon=True).start()

        def go():
            try:
                run()
            except Exception:
                kit.report('launcher')
            return False
        self.close()
        if h.kind == 'do':
            GLib.timeout_add(330, go)                         # a screenshot must not show the launcher
        else:
            go()

    # ------------------------------------------------------------------ frames
    def step(self, dt):
        _shown, high = self.body()
        self.sw.t, self.sh.t = (W, high) if self.is_open else (SMALL[0], min(self.sh.x, SMALL[1] + 20))
        now = time.monotonic()
        for r in self.rows:
            r.sure.t = 1.0 if r.asked and now - r.asked < 4 else 0.0
        most = max(0.0, self.total - min(self.total, LIST))
        self.scroll.t = max(0.0, min(most, self.scroll.t))
        springs = [self.sw, self.sh, self.here, self.words, self.scroll, self.mark_y, self.mark_h, self.mark_x, self.mark_w, self.mark, self.hint]
        springs += [s for r in self.rows for s in r.springs()]
        for s in springs:
            if not s.settled:
                s.step(dt)
        self.moving = self.more or not all(s.settled for s in springs)
        self.entry.set_opacity(clamp(self.words.x) if self.is_open else clamp(self.here.x * 1.4 - .4))
        self.da.queue_draw()
        surface = self.win.get_surface()
        if surface is not None:
            key = (PAD, int(TOP), int(W), int(high)) if self.is_open else (0, 0, 1, 1)
            if key != self.region:
                self.region = key
                surface.set_input_region(cairo.Region([cairo.RectangleInt(*key)]))
        if not self.is_open and self.here.x < .015:
            self.win.set_visible(False)
            gfx.glass_gone()
            self.lens.off()
            self.here.snap(0)
            self.region = None
            self.entry.set_text('')
            self.rows, self.heads, self.text = [], [], ''
            self.scroll.snap(0)
            self.mark.snap(0)
            if not getattr(self, '_trim_id', 0):
                self._trim_id = GLib.timeout_add_seconds(60, self._trim_idle)
            return False
        return self.moving or any(r.asked and now - r.asked < 4.2 for r in self.rows) or self.is_open and gfx.flowing()

    def _trim_idle(self):
        self._trim_id = 0
        if not self.is_open:
            self.plates.clear()
            gc.collect()
        return False

    # ------------------------------------------------------------------ drawing
    # Every row, icon and word is drawn once and kept as a texture; what moves, fades, grows and scrolls is then only put
    # together anew by the graphics card. Drawing the whole pane with cairo took 17 ms for every picture.
    def plate(self, key, w, h, draw):
        """The texture for `key`, drawn by draw(cr) when it is not there yet."""
        key = (key, self.k)
        got = self.plates.get(key)
        if got is None:
            if len(self.plates) > 700:
                for old in list(self.plates)[:300]:
                    del self.plates[old]
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, math.ceil(w * self.k)), max(1, math.ceil(h * self.k)))
            cr = cairo.Context(surf)
            cr.scale(self.k, self.k)
            draw(cr)
            got = self.plates[key] = (gfx.surface_texture(surf), surf.get_width() / self.k, surf.get_height() / self.k)
        else:
            self.plates[key] = self.plates.pop(key)           # used last: thrown away last
        return got

    def put(self, s, plate, x, y, a=1.0):
        """A plate at x, y, on whole pixels, or its edges would be soft."""
        if a < .01:
            return
        t, w, h = plate
        if a < .995:
            s.push_opacity(a)
        s.append_texture(t, rect(round(x * self.k) / self.k, round(y * self.k) / self.k, w, h))
        if a < .995:
            s.pop()

    @staticmethod
    def fill(s, x, y, w, h, r, colour):
        """A round box."""
        box, c = rect(x, y, w, h), Gdk.RGBA()
        c.red, c.green, c.blue, c.alpha = colour
        s.push_rounded_clip(round_rect(x, y, w, h, r))
        s.append_color(c, box)
        s.pop()

    @staticmethod
    def light():
        return gfx.is_light()

    def _st(self):
        return (gfx.style(), bool(gfx.paper()))

    def shadow(self, s, x, y, w, h, r):
        """The soft shadow, drawn once for a small box: its corners stay, its sides are stretched. (The one of GTK's OpenGL
        renderer has seams beside the corners.)"""
        m, c = 40.0, round(min(r + 14, h / 2 - 1))
        whole = 2 * (m + c) + 8
        t, tw, th = self.plate(('shadow', round(r), c, self._st()), whole, whole, lambda cr: gfx.shadow(cr, m, m, whole - 2 * m, whole - 2 * m, r, 1.3, 9) or cut_out(cr, m, m, whole - 2 * m, whole - 2 * m, r))
        cut = (0, m + c, m + c + 8, whole)
        across, down = (x - m, x + c, x + w - c, x + w + m), (y - m, y + c, y + h - c, y + h + m)
        for i in range(3):
            for j in range(3):
                bw, bh = across[i + 1] - across[i], down[j + 1] - down[j]
                if i == j == 1 or bw < .1 or bh < .1:
                    continue
                kx, ky = bw / (cut[i + 1] - cut[i]), bh / (cut[j + 1] - cut[j])
                s.push_clip(rect(across[i], down[j], bw, bh))
                s.append_texture(t, rect(across[i] - cut[i] * kx, down[j] - cut[j] * ky, tw * kx, th * ky))
                s.pop()

    def words_plate(self, text, size, bold, ink, a=1.0):
        lay = gfx.text_layout(text, size, bold)
        w, h = gfx.text_size(lay)
        return self.plate(('words', text, size, bold, ink, a, self._st()), w + 2, h, lambda cr: gfx.draw_layout_raw(cr, lay, 1, 0, (*ink, a)))

    def paint(self, s):
        a = clamp(self.here.x)
        if a < .01 or self.win.get_surface() is None:
            return
        self.k, self.spent, self.more = self.win.get_surface().get_scale(), 0.0, False
        w, h = self.sw.x, max(SMALL[1], self.sh.x)
        x, y = (WIN_W - w) / 2, TOP + (1 - a) * -10
        gfx.glass_origin(self.left, self.top)
        if a < .995:
            s.push_opacity(a)
        r = min(R, h / 2)
        shape = round_rect(x, y, w, h, r)
        self.shadow(s, x, y, w, h, r)
        lens = self.lens.set(x, y, w, h, r, a)                # niri draws the glass, right behind this picture
        body = (None, 0, 0, True) if lens else gfx.pane(x, y, w, h, r)
        if body is None:
            lt = self.light()
            bg = THEME.bg if sum(THEME.bg) > .03 else (.016, .016, .022)
            self.fill(s, x, y, w, h, r, (*bg, 1))
            c = Gdk.RGBA()
            c.red = c.green = c.blue = 0 if lt else 1
            c.alpha = .10 if lt else .07
            s.append_border(shape, [1] * 4, [c] * 4)
        elif body[3] and not lens:
            s.append_texture(body[0], rect(x - 2, y - 2, body[1], body[2]))
        s.push_rounded_clip(shape)
        if body is not None and not body[3]:
            s.append_texture(body[0], rect(x, y, body[1], body[2]))
        s.save()
        s.translate(point(PAD, y))
        self.content(s, h, y)
        s.restore()
        s.pop()
        if a < .995:
            s.pop()

    def ink(self, x, y, w, h):
        """How dark text has to be at this place of the pane: 0 white .. 1 dark."""
        level, self.goal = gfx.ink_at(PAD + x, self.at + y, w, h)
        return level

    def both(self, s, level, plate, x, y, a=1.0):
        """What plate(ink) makes, in white, in dark ink, or while that changes in both, one fading into the other."""
        for ink, part in (((1, 1, 1), 1 - level), (INK, level)):
            if part > .01:
                got = plate(ink)
                if got:
                    self.put(s, got, x, y, a * part)

    def content(self, s, high, at):
        self.at = at
        level = self.ink(50, 14, 400, 30)
        ink, dark = mix((1, 1, 1), INK, level), self.goal
        if dark != self.dark:
            self.dark = dark
            GLib.idle_add(lambda dark=self.dark: (self.entry.add_css_class if dark else self.entry.remove_css_class)('dark') or False)
        self.both(s, level, lambda ink: self.plate(('find', ink), 18, 18, lambda cr: self.symbol(cr, 'edit-find-symbolic', 9, 9, 18, ink, .75)), 22, FIELD / 2 - 9)
        m = self.mode()
        if m:
            words = self.words_plate(NAMES[m], 12.5, True, (1, 1, 1))
            self.fill(s, W - 18 - words[1] - 20, FIELD / 2 - 13, words[1] + 20, 26, 13, (*THEME.accent, 1))
            self.put(s, words, W - 18 - words[1] - 10, FIELD / 2 - words[2] / 2)
        if high < FIELD + 4:
            return
        self.fill(s, 18, FIELD - 1, W - 36, 1, 0, (*ink, .10 * clamp((high - FIELD) / 20)))
        shown = min(self.total, LIST)
        note = self.note()
        if note:
            self.both(s, self.ink(54, FIELD + 13, 300, 18), lambda ink: self.words_plate(note, 13, False, ink, .7), 54, FIELD + 13)
        if not self.text and self.full:
            self.draw_hints(s, FIELD + shown)
        if not self.rows:
            return
        s.push_clip(rect(0, FIELD, W, max(1, min(shown, high - FIELD))))
        self.draw_mark(s, FIELD - self.scroll.x)
        top, end = self.scroll.x - 60, self.scroll.x + shown + 60
        for text, y in self.heads:
            if top < y < end:
                y += FIELD - self.scroll.x + 7
                self.both(s, self.ink(22, y, 60, 14), lambda ink, text=text: self.words_plate(text, 11.5, True, ink, .6), 21, y)
        for n, r in enumerate(self.rows):
            if top < r.y.x < end:
                near = clamp(1 - abs(self.mark_y.x - r.y.x) / max(1, r.h)) * clamp(1 - abs(self.mark_x.x - r.x) / max(1, r.w)) if n == self.sel else 0.0
                {'list': self.draw_row, 'icons': self.draw_app, 'grid': self.draw_sign}[self.look](s, r, near, FIELD - self.scroll.x + r.y.x)
        s.pop()
        if self.total > shown + 1:                            # how far down the list one is
            size = max(28.0, shown * shown / self.total)
            self.fill(s, W - 6.5, FIELD + 4 + (shown - 8 - size) * clamp(self.scroll.x / max(1, self.total - shown)), 3, size, 1.5, (*ink, .28))

    def tone(self, sure=0.0):
        """(fill, ink) of the mark behind the chosen one."""
        fill, ink = gfx.two((.27, .27, .30, .96), (1, 1, 1, .92)), INK if self.light() else (1, 1, 1)
        if sure > .01:
            fill, ink = (*mix(fill[:3], (.86, .20, .24), clamp(sure)), 1), mix(ink, (1, 1, 1), clamp(sure))
        return fill, ink

    def draw_mark(self, s, top):
        a = clamp(self.mark.x)
        if a < .01:
            return
        sel = self.rows[self.sel] if self.sel < len(self.rows) else None
        fill, _ink = self.tone(sel.sure.x if sel else 0)
        dip, h = (sel.press.x if sel else 0) * 3, self.mark_h.x
        r = 18 if self.look != 'list' else h / 2 if gfx.style() == 'liquid' else 14
        self.fill(s, self.mark_x.x + dip, top + self.mark_y.x + dip / 2, self.mark_w.x - 2 * dip, h - dip, r, (*fill[:3], fill[3] * a))

    # -- the parts of a row
    def icon(self, what):
        """A surface for a GIcon, the name of an icon or a file."""
        key = what if isinstance(what, str) else what.to_string() if what is not None else ''
        if key not in self.icons:
            names = [what, *(['x-office-document'] if what == 'application-pdf' else [])] if isinstance(what, str) else gfx._names_from_gicon(what)
            surf = None
            for n in names:
                surf = gfx.icon_surface(n, 48) if n else None
                if surf is not None:
                    break
            self.icons[key] = surf
        return self.icons[key]

    def symbol(self, cr, name, cx, cy, size, ink, a=1.0):
        surf = gfx.icon_surface(name, int(size))
        if surf is None:
            return
        k = size / max(1, surf.get_width())
        cr.save()
        cr.translate(cx - size / 2, cy - size / 2)
        cr.scale(k, k)
        cairo.Context.set_source_rgba(cr, *ink, a)
        cairo.Context.mask_surface(cr, surf, 0, 0)
        cr.restore()

    def picture(self, cr, h, cx, cy, size, ink):
        what = self.sources.icon_of(h.icon) if h.kind == 'window' else h.icon
        if isinstance(what, str) and what.endswith('-symbolic'):
            rrect(cr, cx - size / 2, cy - size / 2, size, size, size * .3)
            cairo.Context.set_source_rgba(cr, *ink, .11)
            cairo.Context.fill(cr)
            self.symbol(cr, what, cx, cy, round(size * .56), ink)
            return
        surf = self.icon(what)
        if surf is not None:
            cr.save()
            if gfx.square(surf):                              # a picture without a shape of its own
                rrect(cr, cx - size / 2, cy - size / 2, size, size, size * .22)
                cairo.Context.clip(cr)
            gfx.draw_surface_fit(cr, surf, cx, cy, size)
            cr.restore()
            return
        cr.new_path()
        cr.arc(cx, cy, size / 2, 0, math.tau)
        cairo.Context.set_source_rgba(cr, *gfx.avatar_colour(h.title), 1)
        cairo.Context.fill(cr)
        lay = gfx.text_layout(gfx.initial(h.title), size * .45, True)
        tw, th = gfx.text_size(lay)
        gfx.draw_layout_raw(cr, lay, cx - tw / 2, cy - th / 2, (1, 1, 1, 1))

    def label(self, text, marks, size, width):
        """The name in one line, what was typed in it bold."""
        clear = gfx.style() == 'liquid' and not gfx.paper()
        key = (text, marks, size, int(width), clear)
        lay = self.labels.get(key)
        if lay is None:
            if len(self.labels) > 500:
                self.labels.clear()
            on, parts, hit = False, [], set(marks)
            for n, ch in enumerate(text):
                if (n in hit) != on:
                    parts.append('</span>' if on else '<span weight="%d">' % (900 if clear else 800))
                    on = not on
                parts.append(GLib.markup_escape_text(ch))
            lay = gfx.make_layout(''.join(parts) + ('</span>' if on else ''), size, False, width, 1, markup=True)
            if clear:
                fd = lay.get_font_description().copy()
                fd.set_weight(Pango.Weight.SEMIBOLD)
                lay.set_font_description(fd)
            self.labels[key] = lay
        return lay

    def draw_row(self, s, r, near, y):
        """A row lies there twice: as it is, and with its keys as the chosen one; the mark fades from one to the other."""
        a, k = clamp(r.here.x), clamp(near * 1.6)
        sure = r.sure.x > .5
        if k < .99:
            self.both(s, self.ink(r.x + 50, y + 8, 300, 30), lambda ink: self.row_plate(r, ink, False, False), r.x, y, a * (1 - k))
        if k > .01:                                           # on the mark, whose own colour changes with the glass
            self.both(s, 0.0 if sure else gfx.shade(), lambda ink: self.row_plate(r, ink, True, sure), r.x, y, a * k)

    def row_plate(self, r, ink, own, sure):
        h = r.hit
        key = ('row', h.key, h.title, h.sub, h.marks, ink, own, sure, self._st())
        if self.spent > .006 and (key, self.k) not in self.plates:    # enough new ones for this picture: until the next one
            self.more = True                                          # the row looks as it did before
            return r.last.get((own, ink))
        t = time.perf_counter()
        r.last[own, ink] = self.plate(key, r.w, r.h, lambda cr: self.row(cr, r, ink, own, sure))
        self.spent += time.perf_counter() - t
        return r.last[own, ink]

    def row(self, cr, r, ink, own, sure):
        h = r.hit
        self.picture(cr, h, 29, r.h / 2, 30, ink)
        right = self.keys(cr, h, r.w - 14.0, r.h / 2, ink, sure) if own else r.w - 14.0
        x, big = 56.0, h.kind == 'sum'
        room = right - x - 12
        title = '再按一次回车，' + h.title if sure else h.title
        sub = '' if sure else h.sub
        one = self.label(title, h.marks if title == h.title else (), 17 if big else 14.5, room)
        tw, th = gfx.text_size(one)
        if h.kind in ('file', 'clip', 'window', 'sum', 'web', 'command') and sub:      # what belongs to it stands below
            two = self.label(sub, (), 11.5, room)
            both = th + gfx.text_size(two)[1] - 1
            gfx.draw_layout_raw(cr, one, x, (r.h - both) / 2, (*ink, 1))
            gfx.draw_layout_raw(cr, two, x, (r.h + both) / 2 - gfx.text_size(two)[1], (*ink, .64))
        else:
            gfx.draw_layout_raw(cr, one, x, (r.h - th) / 2, (*ink, 1))
            if sub and room - tw > 60:
                two = self.label(sub, (), 12, room - tw - 12)
                gfx.draw_layout_raw(cr, two, x + tw + 12, (r.h - gfx.text_size(two)[1]) / 2 + 1, (*ink, .56))

    def keys(self, cr, h, right, cy, ink, sure):
        """What Enter and Ctrl+Enter do, at the right end of the chosen row; returns where that begins."""
        for text, key in ((h.verb, '↵'),) if sure else ((h.verb, '↵'), (h.alt_verb, 'Ctrl ↵')):
            if not text:
                continue
            k = gfx.text_layout(key, 10.5, True)
            kw, kh = gfx.text_size(k)
            rrect(cr, right - kw - 12, cy - 10, kw + 12, 20, 7)
            cairo.Context.set_source_rgba(cr, *ink, .13)
            cairo.Context.fill(cr)
            gfx.draw_layout_raw(cr, k, right - kw - 6, cy - kh / 2, (*ink, .8))
            lay = gfx.text_layout(text, 11.5)
            tw, th = gfx.text_size(lay)
            right -= kw + 18 + tw
            gfx.draw_layout_raw(cr, lay, right, cy - th / 2, (*ink, .7))
            right -= 14
        return right

    def draw_app(self, s, r, near, y):
        """A program with its name below, for the empty field."""
        k = clamp(near * 1.6)
        lt = self.light()
        pic = self.plate(('app', r.hit.key, self._st(), lt), 48, 48, lambda cr: self.picture(cr, r.hit, 24, 24, 46, INK if lt else (1, 1, 1)))
        size = 1 + .07 * near
        s.save()
        s.translate(point(r.x + r.w / 2, y + 34 - 1.5 * near))
        s.scale(size * 42 / 46, size * 42 / 46)
        s.append_texture(pic[0], rect(-24, -24, pic[1], pic[2]))
        s.restore()
        lay = self.label(r.hit.title, (), 11.5, r.w - 10)
        tw = min(r.w - 10, gfx.text_size(lay)[0])

        def name(ink):
            return self.plate(('name', r.hit.title, ink, self._st()), r.w, 18, lambda cr: gfx.draw_layout_raw(cr, lay, (r.w - tw) / 2, 0, (*ink, .92)))
        self.both(s, lerp(self.ink(r.x + 4, y + 62, r.w - 8, 16), gfx.shade(), k), name, r.x, y + 63)

    def draw_sign(self, s, r, near, y):
        lt = self.light()
        def draw(cr):
            lay = gfx.text_layout(r.hit.sign, 29)
            tw, th = gfx.text_size(lay)
            gfx.draw_layout_raw(cr, lay, (r.w - tw) / 2, (r.h - th) / 2, (*(INK if lt else (1, 1, 1)), 1))
        t, w, h = self.plate(('sign', r.hit.sign, lt), r.w, r.h, draw)
        size = .92 + .10 * near
        s.save()
        s.translate(point(r.x + r.w / 2, y + r.h / 2))
        s.scale(size, size)
        s.append_texture(t, rect(-r.w / 2, -r.h / 2, w, h))
        s.restore()

    # -- the signs that narrow the search, below an empty field
    def hints_h(self):
        if not self.hints:
            x, y = 16.0, 8.0
            for sign, name in MODES:
                w = gfx.text_size(gfx.text_layout(sign, 12, True))[0] + 6 + gfx.text_size(gfx.text_layout(name, 11.5))[0] + 18
                if x + w > W - 14:
                    x, y = 16.0, y + 30
                self.hints.append((sign, name, x, y, w))
                x += w + 5
        return self.hints[-1][3] + 34

    def draw_hints(self, s, top):
        self.hints_h()
        a = clamp(self.hint.x)
        hot = self.hint_at(*self.pointer) if self.pointer else None
        for h in self.hints:
            sign, name, x, y, w = h
            level = self.ink(x, top + y, w, 26)
            self.fill(s, x, top + y, w, 26, 13, (*mix((1, 1, 1), INK, level), (.20 if h is hot else .09) * a))

            def draw(cr, ink):
                one, two = gfx.text_layout(sign, 12, True), gfx.text_layout(name, 11.5)
                ow, oh = gfx.text_size(one)
                gfx.draw_layout_raw(cr, one, 9, 13 - oh / 2, (*ink, 1))
                gfx.draw_layout_raw(cr, two, 15 + ow, 13 - gfx.text_size(two)[1] / 2, (*ink, .74))
            self.both(s, level, lambda ink: self.plate(('hint', sign, ink, self._st()), w, 26, lambda cr: draw(cr, ink)), x, top + y, a)


if __name__ == '__main__':
    gfx.by_cpu()
    kit.run_app('launcher', Launcher)
