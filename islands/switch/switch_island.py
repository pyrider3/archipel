#!/usr/bin/env python3
"""Mod+Tab: the windows in the order in which you used them. Hold Mod, press Tab until the right one is chosen, let go.

switch.style: "panel" (grows out of the middle of the bar: names, and the chosen window beside them), "strip" (a bar of glass with
all of them in a row), "flip" (the chosen one in front, the others standing beside it), "niri" (niri's own, this does nothing).
switch.scope: "all" or "workspace". The keys are in ~/.config/niri/archipel-switch.kdl, which this writes and takes away.
"""
import ctypes as c
import gc
import math
import mmap
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'islands/kit'), str(ROOT / 'bar')]
import kit  # noqa: E402

kit.start()
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import settings as S  # noqa: E402
import desk  # noqa: E402
import fused as F  # noqa: E402
import pane as P  # noqa: E402
from deck import LIVE, SHARE, Pictures, ease, mix, put  # noqa: E402
from draw import point, rect, rgba, rounded  # noqa: E402
from live import niri  # noqa: E402
from news import News  # noqa: E402
from stickers import Sp, clamp  # noqa: E402

STYLES = ('panel', 'strip', 'flip', 'niri')
RULES = Path.home() / '.config/niri'
WAIT = 110                                    # ms: who lets go sooner only wants the window before this one, and sees nothing
HELD = Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.META_MASK
BLUE_EDGE = 3.0
LINE, NAMES = 78.0, 312.0                      # the list in the panel
GROW = .22                                    # how much larger the chosen one is in the strip
BIG = 1.5                                     # the size in which the icons are drawn, before they are scaled
EDGE = 4.0                                    # clear all round a tilted picture, so that its edge is smooth


def style_of(which='mod'):
    base = kit.option('switch.style', 'panel')
    base = base if base in STYLES else 'panel'
    if which == 'alt':
        s = kit.option('switch.alt_style', '')
        return s if s in STYLES else base
    return base


def scope_of(which='mod'):
    if which == 'alt':
        s = kit.option('switch.alt_scope', 'workspace')
        return s if s in ('all', 'workspace') else 'workspace'
    s = kit.option('switch.scope', 'all')
    return s if s in ('all', 'workspace') else 'all'


def keys(mod_on, alt_on=None):
    """Compositor's own Mod+Tab / Alt+Tab keys are replaced while the file is there."""
    if alt_on is None:
        alt_on = mod_on
    on = bool(mod_on or alt_on)
    if desk.hyprland():
        file = desk.HYPR_CONF / 'archipel-switch.lua'
        try:
            if not desk.ruled():
                return
            if not on:
                if file.exists():
                    file.unlink(missing_ok=True)
                    niri('Action', {'LoadConfigFile': {'path': None}})
                return
            rows = ['-- Mod+Tab / Alt+Tab of archipel (islands/switch). Managed automatically; choose "niri" in settings to disable.']
            mods = ([('SUPER', 'mod')] if mod_on else []) + ([('ALT', 'alt')] if alt_on else [])
            for mod, tag in mods:
                for key, same in (('Tab', ''), ('grave', ' same')):
                    for shift, way in (('', 'next'), ('SHIFT + ', 'prev')):
                        rows.append('hl.bind("%s + %s%s", hl.dsp.exec_cmd("%s %s %s%s"))' % (mod, shift, key, ROOT / 'bin/archipel-windows', way, tag, same))
            text = '\n'.join(rows) + '\n'
            if not file.exists() or file.read_text() != text:
                tmp = file.with_suffix('.tmp')
                tmp.write_text(text)
                tmp.replace(file)
                niri('Action', {'LoadConfigFile': {'path': None}})
        except OSError:
            kit.report('switch')
        return
    file = RULES / 'archipel-switch.kdl'
    try:
        if desk.umbriel() or file.name not in (RULES / 'archipel.kdl').read_text():
            return
        if not on:
            file.unlink(missing_ok=True)
            return
        rows = ['// Mod+Tab / Alt+Tab of archipel (islands/switch). Written and removed by it: choose another one in the settings.', 'binds {']
        mods = ([('Mod', 'mod')] if mod_on else []) + ([('Alt', 'alt')] if alt_on else [])
        for mod, tag in mods:
            for key, same in (('Tab', ''), ('grave', ' "same"')):
                for shift, way in (('', 'next'), ('Shift+', 'prev')):
                    rows.append('    %s+%s%s { spawn "%s" "%s" "%s"%s; }' % (mod, shift, key, ROOT / 'bin/archipel-windows', way, tag, same))
        text = '\n'.join([*rows, '}', ''])
        if not file.exists() or file.read_text() != text:
            tmp = file.with_suffix('.tmp')
            tmp.write_text(text)
            tmp.replace(file)
    except OSError:
        kit.report('switch')


def spot(x, y, z):
    p = Graphene.Point3D()
    p.init(x, y, z)
    return p


UPRIGHT = Graphene.Vec3()                     # as in draw.py: init returns a pointer into the struct, which has to be kept
UPRIGHT.init(0, 1, 0)


class Sharp(Pictures):
    """The pictures without the shadows round the windows, transparent where these are, and as large as they will be shown."""

    def want(self, windows, fit):
        """windows: {id: its size in pixels}; fit: what the pictures have to fit into, in pixels."""
        self.stop()
        self.ids, self.fit = list(windows)[:24], fit       # the ones used last first: that is the order in which they come
        if not self.ids or not LIVE.exists():
            return
        os.makedirs(SHARE, mode=0o700, exist_ok=True)
        self.n += 1
        self.path = '%s/%d-%d' % (SHARE, os.getpid(), self.n)
        self.slot = (fit[0] * fit[1] * 4 + 16 + 4095) & ~4095
        try:
            env = dict(os.environ, LIVEWIN_CARD='1', LIVEWIN_FIT='%dx%d' % fit)
            if desk.hyprland():
                env['LIVEWIN_HEX'] = '1'
            self.proc = subprocess.Popen([str(LIVE), self.path, '1', '6', *('%d:%dx%d' % (i, *windows[i]) for i in self.ids)], stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        except OSError:
            self.proc = None

    def look(self, only_missing=False):
        """Take what is new, one in a frame. True if there was something."""
        if self.proc is None:
            return False
        if self.mem is None:
            try:
                if os.path.getsize(self.path) != self.slot * len(self.ids):
                    return False
                with open(self.path, 'rb') as f:
                    self.mem = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ)
            except OSError:
                return False
        order = sorted(range(len(self.ids)), key=lambda i: (self.ids[i] in self.seen, self.marks.get(self.ids[i], 0), i))
        for i in order:
            at, window = i * self.slot, self.ids[i]
            if only_missing and window in self.seen:
                continue
            head = memoryview(self.mem)[at:at + 16].cast('I')
            seq, w, h = head[0], head[1], head[2]
            if not seq or seq & 1 or self.marks.get(window) == seq or not 0 < w * h * 4 <= self.slot - 16:
                continue
            data = GLib.Bytes.new(self.mem[at + 16:at + 16 + w * h * 4])      # (a memoryview would be read number by number)
            if head[0] == seq:
                self.marks[window] = seq
                self.seen[window] = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, data, w * 4)
                return True
        return False


class Card:
    def __init__(self, v, space):
        self.id = v['id']
        self.app = v.get('app_id') or 'window'
        self.name = News.title(self.app)
        self.title = ' '.join((v.get('title') or '').split())
        for tail in (' - Google Chrome', ' - Chromium', ' — Mozilla Firefox', ' - Visual Studio Code', ' - ' + self.name, ' — ' + self.name):
            if self.title.endswith(tail) and len(self.title) > len(tail):
                self.title = self.title[:-len(tail)]
        size = (v.get('layout') or {}).get('window_size') or (1200, 800)
        self.ratio = max(.1, size[0] / max(1, size[1]))
        self.minimized = bool(v.get('is_minimized'))
        base_note = self.title if self.title and self.title.lower() != self.name.lower() else '工作区 %s' % space if space else ''
        self.note = ('已最小化 · ' + base_note) if (self.minimized and base_note) else ('已最小化' if self.minimized else base_note)
        self.flat = None                                   # see baked()
        self.on, self.box = Sp(0, 330, 32), None           # on: how much it is the chosen one; box: where it can be clicked


class Field(Gtk.Widget):
    __gtype_name__ = 'DeskSwitch'

    def __init__(self, owner):
        super().__init__(hexpand=True, vexpand=True)
        self.owner = owner

    def do_snapshot(self, snap):
        try:
            self.owner.draw(snap)
        except Exception:
            kit.report('switch')


class Switch:
    def __init__(self, app):
        self.app, self.settings = app, S.Settings()
        self.win = self.field = self.lens = None
        self.cards, self.at, self.stay, self.up, self.leaving = [], 0, False, False, False
        self.k, self.pos, self.lent = Sp(0, 300, 32), Sp(0, 260, 29), 0
        self.timer = self.watch = self.forget = 0
        self.shown = self.took = self.odd = self.more_bake = False
        self.known, self.shades, self.flats, self.fresh, self.glass_told = set(), {}, {}, 0.0, None
        self.start, self.moved, self.sum = None, False, 0.0
        self.styles = (style_of('mod'), style_of('alt'))
        self.key, self.style = 'mod', self.styles[0] if self.styles[0] != 'niri' else self.styles[1]
        self.pics = Sharp()                                # they are kept for a while: the next time they are there at once
        self.size, self.scale = (1755, 1097), 1.75
        self.build()
        keys(self.styles[0] != 'niri', self.styles[1] != 'niri')
        self.ear = kit.Listener('switch', self.heard)
        GLib.timeout_add(700, self.look)
        GLib.timeout_add(1500, self.warm)

    # ------------------------------------------------------------------ the window
    def build(self):
        w = self.win = kit.layer(self.app, 'archipel-switch', 'tblr', 'OVERLAY')
        self.field = Field(self)
        w.set_child(self.field)
        self.frames = kit.Frames(self.field, self.step)
        k = Gtk.EventControllerKey()
        k.connect('key-pressed', self.pressed)
        k.connect('key-released', lambda *_: GLib.idle_add(self.held))
        k.connect('modifiers', lambda _c, state: GLib.idle_add(self.held) and False)
        w.add_controller(k)
        w.connect('notify::is-active', lambda *_: GLib.timeout_add(25, self.held))
        m = Gtk.EventControllerMotion()
        m.connect('enter', lambda _c, x, y: self.point(x, y))
        m.connect('motion', lambda _c, x, y: self.point(x, y))
        self.field.add_controller(m)
        g = Gtk.GestureClick(button=1)
        g.connect('released', lambda _g, _n, x, y: self.click(x, y))
        self.field.add_controller(g)
        s = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        s.connect('scroll', self.scrolled)
        self.field.add_controller(s)

    def stop(self):
        self._stopped = True
        try:
            self.pics.stop()
        except Exception:
            pass

    def look(self):
        """Has another one been chosen in the settings?"""
        if getattr(self, '_stopped', False):
            return False
        want = (style_of('mod'), style_of('alt'))
        if want != self.styles and not self.up:
            self.styles = want
            keys(want[0] != 'niri', want[1] != 'niri')
        if want == ('niri', 'niri') and not self.up:
            self.app.quit()
            return False
        return True

    def warm(self):
        """The icons of what is open are drawn now and then beforehand, one at a time, so that the first time is as quick."""
        if getattr(self, '_stopped', False):
            return False
        if not self.up:
            if not self.win.get_realized():                # what the graphics card has to be told once
                self.win.realize()
                self.baked(Card(dict(id=-1), None), 80, 50, 2, 15)
            for v in niri('Windows', .3) or []:
                app = v.get('app_id') or 'window'
                if app not in self.known:
                    self.known.add(app)
                    icon = F.on_glass(News.icon(app), app, '#ffffff')
                    icon.at(round(self.scale * BIG, 3))
                    F.text(News.title(app), 18, 900, self.settings.switch_colors['text'])
                    GLib.timeout_add(150, self.warm)
                    return False
        GLib.timeout_add(8000, self.warm)
        return False

    # ------------------------------------------------------------------ what it is told
    def heard(self, m):
        way = -1 if m.get('go') == 'prev' else 1
        which = 'alt' if m.get('key') == 'alt' else 'mod'
        if m.get('go') == 'end':
            return self.finish(bool(m.get('take')))
        if self.up and not self.leaving:
            if m.get('stay') is True and which != self.key:
                self.gone()
            else:
                return self.choose(self.at + way)
        self.open(way, m.get('same') is True, m.get('stay') is True, which)

    def open(self, way, same, stay, which='mod'):
        windows = niri('Windows', .6) or []
        spaces = {w['id']: w for w in niri('Workspaces', .6) or []}
        def used(v):
            t = v.get('focus_timestamp') or {}
            return v.get('is_focused') is True, not bool(v.get('is_minimized')), t.get('secs', 0), t.get('nanos', 0)
        windows.sort(key=used, reverse=True)
        here = bool(windows) and windows[0].get('is_focused') is True
        front = next((i for i, w in spaces.items() if w.get('is_focused')), None)
        if scope_of(which) == 'workspace':
            windows = [v for v in windows if v.get('workspace_id') == front]
        if same and here:
            windows = [v for v in windows if v.get('app_id') == windows[0].get('app_id')]
        if not windows:
            return
        if self.settings.changed():
            self.settings.load()
        chosen = style_of(which)
        if chosen == 'niri':
            return
        self.key, self.style = which, chosen
        self.cards = [Card(v, spaces.get(v.get('workspace_id'), {}).get('idx')) for v in windows]
        alive_ids = {card.id for card in self.cards}
        self.pics.forget(alive_ids)
        for wid in [k for k in self.flats if k not in alive_ids]:
            del self.flats[wid]
        for card in self.cards:
            card.flat = self.flats.get(card.id)
        n = len(self.cards)
        self.at = (1 if here else 0) if way > 0 else n - 1
        self.at %= n
        self.pos.snap(self.at)
        for i, card in enumerate(self.cards):
            card.on.snap(float(i == self.at))
        out = next((w.get('output') for w in spaces.values() if w.get('is_focused')), None)
        screen = next((m for m in self.win.get_display().get_monitors() if m.get_connector() == out), None) or self.win.get_display().get_monitors()[0]
        self.size = screen.get_geometry().width, screen.get_geometry().height
        self.stay, self.up, self.leaving, self.start, self.moved = stay, True, False, None, False
        self.shown = False
        self.k.snap(0)
        if self.forget:
            GLib.source_remove(self.forget)
            self.forget = 0
        self.scale = screen.get_scale()
        dense = {m.get_connector(): m.get_scale() for m in self.win.get_display().get_monitors()}
        sizes = {}
        for v in windows:
            if v.get('is_minimized'):
                continue
            k = dense.get(spaces.get(v.get('workspace_id'), {}).get('output'), self.scale)
            sizes[v['id']] = tuple(round(x * k) for x in (v.get('layout') or {}).get('window_size') or (0, 0))
        first = self.cards[self.at].id
        self.pics.want({i: sizes[i] for i in sorted(sizes, key=lambda i: i != first)}, self.room())
        LS.set_monitor(self.win, screen)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)
        self.win.set_visible(False)
        self.win.present()
        self.reach(True)
        self.began = time.monotonic()
        self.more_bake = False
        self.frames.wake()
        self.timer = self.timer or GLib.timeout_add(1 if stay else WAIT, self.show)
        self.watch = self.watch or GLib.timeout_add(40, self.guard)

    def room(self):
        """How large the pictures are at most, in pixels."""
        sw, sh = self.size
        if self.style == 'flip':
            h = 470 * min(sh / 1097, sw / 1755)
            w = 1.75 * h
        elif self.style == 'strip':
            h = self.row(sw)[0] * (1 + GROW)
            w = 2.0 * h
        else:
            _n, _w, h, w, h2 = self.panel(sw, sh)
            h = h2
        return round(w * self.scale), round(h * self.scale)

    def snap(self, v):
        """The nearest whole pixel."""
        return round(v * self.scale) / self.scale

    def show(self):
        self.timer = 0
        if self.up and not self.leaving:
            self.shown, self.k.t = True, 1.0
            self.frames.wake()
        return False

    def reach(self, on):
        import cairo
        surface = self.win.get_surface()
        if surface is not None:
            surface.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, *(self.size if on else (0, 0)))))

    def choose(self, i):
        n = len(self.cards)
        if not n:
            return
        step, self.at = i - self.at, i % n
        if self.style == 'flip' and n > 2:                 # round and round
            self.pos.t += step
        else:
            self.pos.t = float(self.at)
        for j, card in enumerate(self.cards):
            card.on.t = float(j == self.at)
        if not self.shown:
            self.pos.snap(self.pos.t)
            for card in self.cards:
                card.on.snap(card.on.t)
        self.frames.wake()

    # ------------------------------------------------------------------ keys and pointer
    def held(self):
        """Mod has been let go of: that is the choice."""
        if self.up and not self.leaving and not self.stay and self.win.is_active():
            keyboard = self.win.get_display().get_default_seat().get_keyboard()
            if keyboard is not None and not keyboard.get_modifier_state() & HELD:
                self.finish(True)
        return False

    def guard(self):
        """The same once more now and then: an event may get lost. Without the keyboard it must not stay for ever."""
        if not self.up or self.leaving:
            self.watch = 0
            return False
        self.held()
        if self.up and not self.leaving and not self.win.is_active() and time.monotonic() - self.began > 1.5:
            self.finish(False)
        return True

    def pressed(self, _c, key, _code, _state):
        way = {Gdk.KEY_Tab: 1, Gdk.KEY_ISO_Left_Tab: -1, Gdk.KEY_Right: 1, Gdk.KEY_Down: 1, Gdk.KEY_Left: -1, Gdk.KEY_Up: -1}.get(key)
        if key == Gdk.KEY_Escape:
            self.finish(False)
        elif key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self.finish(True)
        elif way:
            self.choose(self.at + way)
        return True

    def over(self, x, y):
        """The card below the pointer, the front ones first."""
        for i in sorted(range(len(self.cards)), key=lambda i: -self.cards[i].on.t):
            b = self.cards[i].box
            if b and b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]:
                return i
        return None

    def point(self, x, y):
        if self.start is None:
            self.start = (x, y)
        if not self.moved and math.hypot(x - self.start[0], y - self.start[1]) < 6:
            return                                         # it only happens to lie there
        self.moved = True
        i = self.over(x, y)
        if self.up and not self.leaving and self.style != 'flip' and i is not None and i != self.at:
            self.choose(i)

    def click(self, x, y):
        i = self.over(x, y)
        if i is not None:
            self.choose(self.at + (i - self.at))
        self.finish(i is not None)

    def scrolled(self, controller, dx, dy):
        self.sum += dx if abs(dx) > abs(dy) else dy
        if abs(self.sum) >= (40 if controller.get_unit() == Gdk.ScrollUnit.SURFACE else 1):
            way, self.sum = (1 if self.sum > 0 else -1), 0.0
            self.choose(self.at + way)
        return True

    # ------------------------------------------------------------------ the end
    def finish(self, take):
        if not self.up or self.leaving:
            return
        self.leaving, self.took = True, take
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
        self.reach(False)
        self.pics.stop()                                   # its last pictures are enough for the way out
        if take:
            niri(dict(Action=dict(FocusWindow=dict(id=self.cards[self.at].id))), .4)
        if not self.shown:
            return self.gone()
        self.k.t, self.k.k, self.k.c = 0.0, 520, 44
        self.frames.wake()

    def gone(self):
        if self.lens and self.lent:
            P.glass().lens_unset(self.lens)
        self.lent, self.glass_told, self.more_bake = 0, None, False
        self.up = self.leaving = False
        self.k.k, self.k.c = 300, 32
        self.win.set_visible(False)
        self.forget = self.forget or GLib.timeout_add_seconds(45, self.empty)

    def empty(self):
        self.forget = 0
        self.pics.seen.clear()
        self.flats.clear()
        self.cards = []
        gc.collect()
        try:
            import ctypes
            ctypes.CDLL(None).malloc_trim(0)
        except (OSError, AttributeError):
            pass
        return False

    # ------------------------------------------------------------------ frames
    def step(self, dt):
        if not self.up:
            return False
        busy = self.k.step(dt, .002)
        busy = self.pos.step(dt, .002) or busy
        for card in self.cards:
            busy = card.on.step(dt, .003) or busy
        still = self.shown and abs(self.pos.t - self.pos.x) < .03 and self.k.x > .98
        fresh = not self.leaving and self.pics.look(only_missing=not still)
        if self.leaving and self.k.x < .012:
            self.gone()
            return False
        if self.shown and (busy or fresh or self.more_bake):
            self.field.queue_draw()
        return True

    # ------------------------------------------------------------------ drawing
    @property
    def light(self):
        return self.settings.switch_glass in ('light', 'white') or (self.settings.switch_glass == 'material' and getattr(self.settings, 'island_mode', 'dark') != 'dark')

    def glass(self, x, y, w, h, r, alpha, kind=None, smoke=None):
        """A body of the glass the switcher is made of. False: it has to be painted."""
        kind = kind or self.settings.switch_glass
        surface = self.win.get_surface()
        if surface is None or not P.melts() or kind not in P.MELTING or kind in ('black', 'white'):
            if self.lent and self.lens:
                P.glass().lens_unset(self.lens)
                self.lent, self.glass_told = 0, None
            return False
        lib = P.glass()
        self.lens = self.lens or lib.lens_new()
        light, dark, edge, tune = P.clay(kind)
        a = 1.0 if alpha >= .995 else round(clamp(alpha), 3)
        what = (round(x, 1), round(y, 1), round(w, 1), round(h, 1), round(r, 1), a, light, dark if smoke is None else smoke, 1, edge, 0, 0, 0)
        if self.lent and what == self.glass_told:
            return True
        if not lib.lens_set(self.lens, hash(surface), (c.c_double * 13)(*what),
                            0.0, 1, int(not self.lent)):
            return False
        if not self.lent:
            lib.lens_tune(self.lens, (c.c_double * 8)(*tune))
        self.lent, self.glass_told = 1, what
        return True

    def body(self, snap, x, y, w, h, r, alpha):
        """The ground of the strip and of the panel."""
        shape = rounded(x, y, w, h, r)
        snap.append_outset_shadow(shape, rgba('#000000', round(.42 * alpha, 3)), 0, 16, 0, 44)
        if not self.glass(x, y, w, h, r, alpha):
            solid = self.settings.switch_glass in ('black', 'white', 'material')
            snap.push_rounded_clip(shape)
            snap.append_color(rgba(self.settings.switch_colors['surface'] if solid else '#f7f8fc' if self.light else '#15161c', round((1 if solid else .93) * alpha, 3)), rect(x, y, w, h))
            snap.pop()
        snap.append_border(shape, [1] * 4, [rgba('#000000' if self.light and self.settings.switch_glass == 'white' else '#ffffff', round((.12 if self.light and self.settings.switch_glass == 'white' else .7 if self.light else .13) * alpha, 3))] * 4)

    def picture(self, snap, card, x, y, w, h, r, light=1.0):
        """The window, or its icon as long as there is no picture of it. Cut at the sides where the place is narrower."""
        shape, area = rounded(x, y, w, h, r), rect(x, y, w, h)
        seen = self.pics.seen.get(card.id)
        snap.push_rounded_clip(shape)
        if seen is None:
            snap.append_color(rgba('#e9ebf2' if self.light else '#23252e'), area)
            self.mark(snap, card, x + w / 2, y + h / 2, clamp(h / 90, .8, 3))
        else:
            tw, th = seen.get_width() / self.scale, seen.get_height() / self.scale
            k = max(w / tw, h / th)
            px, py, near = x + (w - tw * k) / 2, y + (h - th * k) / 2, clamp(1 - abs(k - 1) / .03)
            if near:                                       # the closer to its own size, the closer to whole pixels: there is no jump
                k = mix(k, 1, clamp(near * 2 - 1))
                px, py = mix(px, self.snap(x + (w - tw) / 2), near), mix(py, self.snap(y + (h - th) / 2), near)
            area_ = rect(px, py, tw * k, th * k)
            if k > .5:                                     # (a scaled texture is sampled twice, which blurs it: seen as a jump when it comes to rest)
                snap.append_texture(seen, area_)
            else:
                snap.append_scaled_texture(seen, Gsk.ScalingFilter.TRILINEAR, area_)
        if light < .995:
            snap.append_color(rgba('#000000', round(1 - light, 3)), area)
        snap.pop()

    def icon(self, card):
        return F.on_glass(News.icon(card.app), card.app, '#ffffff')

    def mark(self, snap, card, x, y, size):
        """Its icon, middle and size. Always the same picture, only scaled: a new one for every size would take the time of a frame."""
        snap.save()
        snap.translate(point(x, y))
        snap.scale(size / BIG, size / BIG)
        put(snap, self.icon(card), 0, 0, self.scale, BIG)
        snap.restore()

    def ring(self, snap, x, y, w, h, r, k):
        if k > .01:
            e = BLUE_EDGE
            snap.append_border(rounded(x - e, y - e, w + 2 * e, h + 2 * e, r + e), [e] * 4, [rgba(self.settings.switch_colors['accent'], round(clamp(k), 3))] * 4)

    def words(self, snap, text, z, weight, color, x, y, left=False):
        if text:
            put(snap, F.text(text, z, weight, color), x + (F.advance(text, z, weight) / 2 if left else 0), y, self.scale)

    def draw(self, snap):
        surface = self.win.get_surface()
        self.scale = surface.get_scale() if surface else 1.0
        if not self.up or not self.cards or not self.shown:
            return
        k = clamp(self.k.x)
        getattr(self, 'draw_' + self.style if self.style != 'niri' else 'draw_panel')(snap, k, *self.size)

    # --- a bar of glass, all of them in a row
    def row(self, sw):
        """How high they are, how wide in proportion, and how much room there is."""
        ratios = [clamp(v.ratio, .55, 2.0) for v in self.cards]
        most = sw - 120 - 60.0
        return clamp((most - 18.0 * (len(ratios) - 1)) / (sum(ratios) + GROW * max(ratios)), 104, 176), ratios, most

    def draw_strip(self, snap, k, sw, sh):
        ink = self.settings.switch_colors['text']
        gap, pad, grow = 18.0, 30.0, GROW
        high, ratios, most = self.row(sw)
        wide = [r * high * (1 + grow * v.on.x) for r, v in zip(ratios, self.cards)]
        total = sum(wide) + gap * (len(wide) - 1)
        tall = high * (1 + grow)
        w, h = min(total, most) + 2 * pad, tall + 128
        x0, y0 = (sw - w) / 2, (sh - h) / 2 + (1 - ease(k)) * 26
        size = mix(.94, 1, ease(k))
        snap.append_color(rgba('#060810', round(.26 * k, 3)), rect(0, 0, sw, sh))
        w1, h1 = w * size, h * size
        self.body(snap, (sw - w1) / 2, y0 + (h - h1) / 2, w1, h1, 38, k)
        snap.save()
        snap.translate(point(sw / 2, y0 + h / 2))
        snap.scale(size, size)
        snap.translate(point(-sw / 2, -y0 - h / 2))
        snap.push_opacity(k)
        lefts, x = [], 0.0
        for v in wide:
            lefts.append(x)
            x += v + gap
        off = 0.0
        if total > most:                                   # more than fit: the chosen one stays in sight
            mid = sum((left + v / 2) * card.on.x for left, v, card in zip(lefts, wide, self.cards)) / max(.01, sum(card.on.x for card in self.cards))
            off = clamp(mid - most / 2, 0, total - most)
            snap.push_rounded_clip(rounded(x0 + 6, y0, w - 12, h, 32))
        for i in sorted(range(len(self.cards)), key=lambda i: self.cards[i].on.x):
            card, on = self.cards[i], clamp(self.cards[i].on.x)
            cw, ch = wide[i], high * (1 + grow * card.on.x)
            cx, cy = x0 + pad + lefts[i] - off, y0 + pad + (tall - ch) / 2
            card.box = (cx - gap / 2, y0, cw + gap, h)
            if cx + cw < x0 or cx > x0 + w:
                continue
            if on > .02:
                snap.append_outset_shadow(rounded(cx, cy, cw, ch, 16), rgba('#000000', round(.5 * on, 3)), 0, 12, 0, 26)
            self.picture(snap, card, cx, cy, cw, ch, mix(13, 17, on), mix(.74, 1, on))
            self.ring(snap, cx, cy, cw, ch, mix(13, 17, on), on)
            self.mark(snap, card, cx + cw / 2, cy + ch - 2, mix(1.05, 1.42, on))
        for card in self.cards:                            # the names change places
            if card.on.x > .02:
                snap.push_opacity(clamp(card.on.x))
                y = y0 + pad + tall + 48
                self.words(snap, F.shorten(card.name, 22, 900, w - 80), 22, 900, ink, sw / 2, y)
                if card.note and card.note != card.name:
                    self.words(snap, F.shorten(card.note, 13, 600, min(520, w - 80)), 13, 600, self.soft, sw / 2, y + 26)
                snap.pop()
        if total > most:
            snap.pop()
        snap.pop()
        snap.restore()

    @property
    def soft(self):
        return '#5f636e' if self.light else '#a4a8b4'

    # --- standing one behind the other
    def place(self, card, u):
        """Width, height, clear edge and height with what the floor gives back; all in whole pixels."""
        h = 470 * u
        return tuple(self.snap(v) for v in (clamp(card.ratio, .5, 1.75) * h, h, EDGE * u, h * .3))

    def baked(self, card, w, h, m, floor, shade=False):
        """The window with its corners and what the floor gives back of it, as one picture: GSK cannot cut what it tilts.
        shade: the same shape in black, for the darkness further back."""
        u = h / 470
        r = 21 * u
        sc = self.scale * .25 if shade else self.scale
        snap = Gtk.Snapshot()
        snap.scale(sc, sc)
        snap.translate(point(m, m))

        def face():
            if shade:
                snap.push_rounded_clip(rounded(0, 0, w, h, r))
                snap.append_color(rgba('#000000'), rect(0, 0, w, h))
                snap.pop()
            else:
                self.picture(snap, card, 0, 0, w, h, r)
        snap.push_mask(Gsk.MaskMode.ALPHA)
        snap.append_linear_gradient(rect(0, h, w, h * .28), point(0, h), point(0, h * 1.26), P.stops(((0, '#000000', .24), (1, '#000000', 0))))
        snap.pop()
        snap.save()
        snap.translate(point(0, 2 * h + 7 * u))
        snap.scale(1, -1)
        face()
        snap.restore()
        snap.pop()
        face()
        if not shade:
            snap.append_border(rounded(0, 0, w, h, r), [1] * 4, [rgba('#ffffff', .16)] * 4)
        size = rect(0, 0, max(1, round((w + 2 * m) * sc)), max(1, round((h + floor + 2 * m) * sc)))
        return self.win.get_renderer().render_texture(snap.to_node(), size)

    def bake(self, rows, u):
        """At most one of them in a frame, the nearest first. While they move, only what is not there yet."""
        now = time.monotonic()
        still = abs(self.pos.t - self.pos.x) < .02 and self.k.x > .98 and now - self.fresh > .18
        self.more_bake = False
        for _a, _d, seen, card in sorted(rows, key=lambda r: r[0]):
            if seen <= .01:
                continue
            place = self.place(card, u)
            key = (place, self.scale)
            if card.flat is None or card.flat[0] != key:
                if key not in self.shades:
                    if len(self.shades) > 24:
                        self.shades.clear()
                    self.shades[key] = self.baked(card, *place, True)
                card.flat = self.flats[card.id] = key, self.pics.seen.get(card.id), self.baked(card, *place)
                self.more_bake = True
                return
            if (still or card.flat[1] is None) and card.flat[1] is not self.pics.seen.get(card.id):
                card.flat = self.flats[card.id] = key, self.pics.seen.get(card.id), self.baked(card, *place)
                self.fresh = now
                self.more_bake = True
                return

    def draw_flip(self, snap, k, sw, sh):
        u, n = min(sh / 1097, sw / 1755), len(self.cards)
        e = ease(k)
        if self.settings.switch_glass in ('light', 'dark') and self.glass(0, 0, sw, sh, 0, k, 'dark', .5):
            snap.append_color(rgba('#05060c', round(.16 * k, 3)), rect(0, 0, sw, sh))
        else:
            if self.lent and self.lens:
                P.glass().lens_unset(self.lens)
                self.lent, self.glass_told = 0, None
            snap.append_color(rgba('#05060c', round(.80 * k, 3)), rect(0, 0, sw, sh))
        low = .5 - math.ceil(n / 2)
        self.odd = not self.odd                            # all of it anew every time: GSK misjudges what a tilted thing has uncovered
        snap.append_color(rgba('#05060c', .004 if self.odd else .008), rect(0, 0, sw, sh))
        rows = []
        for i, card in enumerate(self.cards):
            d = i - self.pos.x
            seen = 1.0
            if n > 2:
                d = (d - low) % n + low
                seen = clamp(min(d - low, low + n - d) * 2.4)
            seen *= clamp(4.6 - abs(d))
            card.box = None
            rows.append((abs(d), d, seen, card))
        mid = sh * .462
        most = [(clamp(1 - a), clamp(card.ratio, .5, 1.75) * 470 * u) for a, _d, _s, card in rows]
        front = sum(k * w for k, w in most) / max(.01, sum(k for k, _w in most))      # how wide the one in front is
        self.bake(rows, u)
        snap.push_opacity(k)
        for a, d, seen, card in sorted(rows, key=lambda r: -r[0]):
            if seen <= .01 or card.flat is None:
                continue
            near, side = min(a, 1.0), (1 if d > 0 else -1)
            turn = ease(near)
            w, h, m, floor = self.place(card, u)
            x = side * (turn * (front / 2 + w * .30) + max(0.0, a - 1) * 165 * u)
            z = -(turn * 330 + max(0.0, a - 1) * 120) * u - (1 - e) * 260 * u
            if self.leaving and getattr(self, 'took', False) and a < .5:
                z += (1 - e) * 420 * u                     # the chosen one comes towards you as it goes
            snap.save()
            # the middle such that at rest it lies on whole pixels; the same all the way there
            snap.translate(point(self.snap(sw / 2 - w / 2) + w / 2, self.snap(mid - h / 2) + h / 2))
            if a >= .001 or abs(z) >= .02:
                snap.perspective(1900 * u)
                snap.translate_3d(spot(x * mix(.8, 1, e), 0, z))
                snap.rotate_3d(-side * 50 * turn, UPRIGHT)
            if seen < .995:
                snap.push_opacity(seen)
            light = 1 - .20 * turn - .11 * max(0.0, a - 1)
            area = rect(-w / 2 - m, -h / 2 - m, w + 2 * m, h + floor + 2 * m)
            snap.append_texture(card.flat[2], area)        # never a scaled one: see picture()
            if light < .995 and card.flat[0] in self.shades:
                snap.push_opacity(1 - light)
                snap.append_scaled_texture(self.shades[card.flat[0]], Gsk.ScalingFilter.TRILINEAR, area)
                snap.pop()
            self.ring(snap, -w / 2, -h / 2, w, h, 21 * u, 1 - near * 1.6)
            if seen < .995:
                snap.pop()
            snap.restore()
            slim = 1 - .45 * turn                          # about where it is seen
            card.box = (sw / 2 + x * .86 - w * slim / 2, mid - h / 2, w * slim, h)
        for a, d, seen, card in rows:
            on = clamp(1 - a * 1.7)
            if on > .02:
                snap.push_opacity(on)
                name, y = F.shorten(card.name, 30, 900, 700), mid + 330 * u
                x = sw / 2 - (F.advance(name, 30, 900) + 60) / 2 + d * 90 * u
                self.mark(snap, card, x + 22, y, 1.46)
                self.words(snap, name, 30, 900, '#ffffff', x + 60, y, True)
                if card.note:
                    self.words(snap, F.shorten(card.note, 14, 600, 640), 14, 600, '#c3c7d2', sw / 2 + d * 90 * u, y + 37)
                snap.pop()
        snap.pop()

    # --- out of the middle of the bar
    def panel(self, sw, sh):
        """How many rows, how large it is, and the room for the picture."""
        n = len(self.cards)
        rows, w = min(n, max(3, int((sh * .72) // LINE))), min(980.0, sw - 80)
        h = max(5 if n > 3 else 4, rows) * LINE + 40
        return rows, w, h, w - 40 - NAMES - 28, h - 52

    def draw_panel(self, snap, k, sw, sh):
        ink, accent = self.settings.switch_colors['text'], self.settings.switch_colors['accent']
        n, line, pad, names = len(self.cards), LINE, 20.0, NAMES
        rows, w, h, pw, ph = self.panel(sw, sh)
        e, x, y = self.k.x, 0.0, 4.0
        # it swells: first wide, then down
        ww, hh = mix(130, w, ease(clamp(e * 1.25))), mix(31, h, ease(clamp(e)))
        r = mix(15.5, 36, ease(clamp(e * 1.6)))
        x = (sw - ww) / 2
        snap.append_color(rgba('#060810', round(.20 * k, 3)), rect(0, 0, sw, sh))
        self.body(snap, x, y, ww, hh, r, clamp(e * 7))
        inner = ease((e - .30) / .6)
        if inner <= .01:
            return
        snap.push_rounded_clip(rounded(x, y, ww, hh, r))
        snap.push_opacity(inner)
        left, top = (sw - w) / 2, y + pad - (1 - inner) * 24
        room = h - 2 * pad
        off = clamp(self.pos.x - (rows - 1) / 2, 0, n - rows) * line + 0.0
        top += max(0.0, (room - rows * line) / 2)
        snap.push_rounded_clip(rounded(left + pad - 4, top - 3, names + 8, rows * line + 6, 26))
        py = top + self.pos.x * line - off
        snap.push_rounded_clip(rounded(left + pad, py + 3, names, line - 6, 24))
        snap.append_color(rgba(accent), rect(left + pad, py + 3, names, line - 6))
        snap.pop()
        for i, card in enumerate(self.cards):
            cy = top + i * line - off
            card.box = (left + pad, cy, names, line)
            if cy + line < top - 2 or cy > top + rows * line + 2:
                card.box = None
                continue
            on = clamp(1 - abs(i - self.pos.x) * 1.4)
            self.mark(snap, card, left + pad + 38, cy + line / 2, mix(1.28, 1.42, on))
            tx, limit = left + pad + 72, names - 90
            name = F.shorten(card.name, 18, 900, limit)
            for color, soft, seen in ((ink, self.soft, 1 - on), ('#ffffff', '#dfeafb', on)):
                if seen > .02:
                    if seen < .995:
                        snap.push_opacity(seen)
                    self.words(snap, name, 18, 900, color, tx, cy + line / 2 - (11 if card.note else 0), True)
                    self.words(snap, F.shorten(card.note, 12.5, 600, limit), 12.5, 600, soft, tx, cy + line / 2 + 14, True)
                    if seen < .995:
                        snap.pop()
        snap.pop()
        px = left + pad + names + 22
        for i in sorted(range(n), key=lambda i: self.cards[i].on.x):
            card, on = self.cards[i], clamp(self.cards[i].on.x)
            if on < .02:
                continue
            cw = min(pw, ph * card.ratio)
            ch = cw / card.ratio
            size = mix(.95, 1, on)
            cw, ch = cw * size, ch * size
            cx, cy = px + (pw - cw) / 2, y + h / 2 - ch / 2 + clamp(i - self.pos.x, -1, 1) * 34 - (1 - inner) * 24
            if on < .995:
                snap.push_opacity(on)
            self.picture(snap, card, cx, cy, cw, ch, 18)
            snap.append_border(rounded(cx, cy, cw, ch, 18), [1] * 4, [rgba('#000000' if self.light else '#ffffff', .12)] * 4)
            if on < .995:
                snap.pop()
        snap.pop()
        snap.pop()


if __name__ == '__main__':
    if style_of('mod') == 'niri' and style_of('alt') == 'niri':
        keys(False, False)
    else:
        kit.run_app('switch', Switch)
