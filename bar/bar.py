#!/usr/bin/env python3
"""The bar itself. It places the components, paints their backgrounds and hands them the pointer.

What a component shows and does is in components/, the options in config.toml (settings.py says how they combine).
`python3 bar.py --window` shows the bar in an ordinary window, for tests.
"""
import os
import sys
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if '--window' not in sys.argv and _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[1] / 'islands/kit/run.py')] + sys.argv, _env)
_had = os.environ.pop('LD_PRELOAD', '').replace(_LAYER, '').strip()       # the programs we start do not need it
if _had:
    os.environ['LD_PRELOAD'] = _had
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / 'islands/kit')]
# commands of the user's own components find ours, whatever this was started from
os.environ['PATH'] = '%s:%s:%s' % (Path(__file__).resolve().parents[1] / 'bin', Path.home() / '.local/bin', os.environ.get('PATH', '/usr/bin'))

import desk  # noqa: E402

desk.adopt()      # before GTK opens the display: it reads then what it is to leave alone

import fcntl  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import signal  # noqa: E402
import socket  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402

import cairo  # noqa: E402
import gi  # noqa: E402

os.environ.setdefault('GSK_RENDERER', 'gl')
for _n, _v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Graphene', '1.0'), ('Pango', '1.0'), ('GdkPixbuf', '2.0'), ('GLibUnix', '2.0')):
    gi.require_version(_n, _v)
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gdk, Gio, GLib, GLibUnix, Gtk, Pango  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import components  # noqa: E402
import material  # noqa: E402
import menus  # noqa: E402
import pix  # noqa: E402
import importlib  # noqa: E402
from components.base import spawn, write_json  # noqa: E402
from draw import point, rect, rgba, rounded, shade  # noqa: E402
from menus import tell_menu  # noqa: E402
from motion import Slot, Spring, mix  # noqa: E402
import pane  # noqa: E402
from pane import Pane  # noqa: E402
from stickers import Stage  # noqa: E402
from fused import Glass, dress  # noqa: E402
from deck import Deck  # noqa: E402
from settings import HERE, Settings  # noqa: E402

SERVICES = ('tray', 'notifications', 'weather', 'wallpaper', 'session', 'nightlight', 'reminders', 'helpers')
RUN = Path(os.environ.get('ARCHIPEL_RUN') or Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel')
SLOT = 1000 / 30
SECTIONS = ('start', 'center', 'end')
FONT = 'Noto Sans CJK SC'
WINDOWED = '--window' in sys.argv


def report(where):
    print('archipel: %s\n%s' % (where, traceback.format_exc()), file=sys.stderr, flush=True)


UNITS = 44                                             # the strip that the looks drawn by the bar itself are made for


class Bar(Gtk.Widget):
    """One monitor's bar."""
    __gtype_name__ = 'DeskBar'

    def __init__(self, host, output):
        super().__init__(hexpand=True, vexpand=True, has_tooltip=True)
        self.host, self.settings, self.output = host, host.settings, output
        self.parts = {}                       # section -> [component]
        self.under = None                     # component below the pointer
        self.at = (0.0, 0.0)
        self.texts = {}
        self.waiting = 0                      # timer of the next calm repaint
        self.scroll_sum, self.scroll_done = [0.0, 0.0], False
        self.slots = {}                       # component -> Slot
        self.style = {}                       # name of a number in [bar] -> Spring
        self.tint, self.tints = Spring(1, 9, 1.0), None        # colours change over from tints[0] to tints[1]
        self.screen = (1, 1.0)                # width and scale of its monitor
        self.reveal = Spring(0, 15, .86)      # the whole bar: 0 = above the edge of the screen
        self.flip = None                      # where the boxes were before a change of order: they travel from there
        self.painted, self.paints, self.patch_paints = 0.0, 0, 0    # when it was last seen, and how often
        self._base_node, self._base_meta, self._patch_only = None, None, False
        self.ticking, self.stepped, self.pace = 0, None, [0, 0.0, 0.0]
        self.face = host.settings.bar['face']
        self.pane = Pane(self)                # the glass below the words
        self.stage = Stage(self)              # what the stickers do together
        dress(host.settings)
        self.fuse = Glass(self)               # the pieces of glass that melt together
        self.deck = None                      # the workspaces as a stack of glass in its middle
        self.glass = host.settings.glass      # what they are made of
        self.k, self.off = host.settings.zoom, 0.0      # how large everything is drawn, and how far down
        self.region = None                    # the part of the window that takes the pointer
        self.edit, self.drag, self.scrub = False, None, None    # arranging; drag = [component, ...]; scrub = active slider component
        self.build()
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.pointer(*self.units(x, y)))
        motion.connect('motion', lambda _c, x, y: self.pointer(*self.units(x, y)))
        motion.connect('leave', lambda _c: self.pointer(None, None))
        self.add_controller(motion)
        self.motion = motion
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', self.pressed)
        click.connect('released', lambda *_: self.released())
        click.connect('unpaired-release', lambda *_: self.released())
        click.connect('cancel', lambda *_: self.released())
        self.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect('scroll-begin', lambda _c: self.scroll_reset())
        wheel.connect('scroll', self.scrolled)
        self.add_controller(wheel)
        self.connect('query-tooltip', self.tooltip)
        self.connect('map', lambda *_: self.rewake())

    # --- components
    def all(self):
        """The components of the layout, without the ones that are just leaving."""
        return [c for section in SECTIONS for c in self.parts.get(section, ()) if not self.slots[c].leaving]

    def build(self):
        """Make the components the layout asks for; the ones that stay keep their state and travel to their new place."""
        self.remember()
        old = {c.name: c for section in SECTIONS for c in self.parts.get(section, ())}
        before = {section: list(self.parts.get(section, ())) for section in SECTIONS}
        parts, now, new = {}, time.monotonic(), 0
        stacked = self.settings.bar['face'] == 'fused' and self.settings.bar['middle'] == 'deck'
        letters = dress(self.settings)
        faces = {(self.face, self.glass, self.deck is not None), (self.settings.bar['face'], self.settings.glass, stacked)}
        swap = () if len(faces) == 1 else components.STUCK if any(f[0] in ('stickers', 'fused') for f in faces) else components.DRAWN
        self.face, self.glass = self.settings.bar['face'], self.settings.glass
        if self.deck is not None and swap:
            self.deck.stop()
            self.deck = None
        redo = {c.name for c in old.values() if self.other_options(c)}
        if letters:
            redo |= set(components.STUCK)
        if self.deck is not None and 'ruler' in redo:
            self.deck.write()
            self.deck.wake()
        if stacked and self.deck is None:
            self.deck = Deck(self)
            self.queue_resize()
        for section, names in self.settings.layout(self.output).items():
            parts[section] = []
            for name in names:
                try:
                    c = None if name in swap or name in redo else old.pop(name, None)
                    if c is None:
                        c = components.create(name, self)
                        self.slots[c] = Slot(now + .15 + .045 * new)
                        new += 1
                except Exception:             # one broken component must not take the bar away
                    report('component %r' % (name,))
                    continue
                self.slots[c].leaving = False
                parts[section].append(c)
        for c in old.values():                # they shrink away where they are; animate() lets go of them afterwards
            if self.under is c:
                self.under = None
            self.slots[c].leaving = True
            section = next(k for k in SECTIONS if c in before[k])
            parts.setdefault(section, []).insert(min(before[section].index(c), len(parts.get(section, ()))), c)
        self.parts = parts
        self.wake()

    def other_options(self, c):
        """Is it one that the bar draws itself, and has something in the settings changed for it? Then it is made anew."""
        if self.face != 'fused' or not hasattr(c, 'rises'):
            return False
        return c.opts != self.settings.options(c.name, c.dir if c.plugin else None, c.plugin_id, c.widget)

    def remember(self):
        """Call before a change of order."""
        if self.flip is None:
            self.flip = {c: s.left for c, s in self.slots.items() if s.left is not None and s.here.x > .05}

    def forget(self, c):
        for names in self.parts.values():
            if c in names:
                names.remove(c)
        self.slots.pop(c, None)
        self.guard(c, c.stop)

    def guard(self, c, call, *args):
        try:
            return call(*args)
        except Exception:
            report('component %s' % c.name)
            return None

    def reload(self):
        self.build()
        for c in self.all():
            self.guard(c, c.changed)
        self.frame()

    def tick(self, now):
        for c in self.all():
            self.guard(c, c.tick, now)
        if self.pane.look():
            self.queue_draw()
        self.touch()
        if self.edit and now - self.edit > 90:         # forgotten
            self.arrange(False)

    def touch(self):
        """Words and stickers reach a little below their strip; a window that begins there keeps its upper edge for the mouse."""
        native = self.get_native()
        surface = native.get_surface() if native else None
        want = (self.get_width(), min(self.tall(), round(self.tall() / 2 + 17 * self.k) + 2) if self.settings.drawn else self.get_height())
        if surface is not None and want != self.region and want[0] > 1 and not WINDOWED:
            self.region = want
            surface.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, *want)))

    def stop(self):
        self._base_node = self._base_meta = None
        self._patch_only = False
        for c in list(self.slots):
            self.guard(c, c.stop)
        self.parts, self.slots = {}, {}
        if self.deck is not None:
            self.deck.stop()
            self.deck = None
        if self.ticking:
            self.remove_tick_callback(self.ticking)
            self.ticking = 0
        if self.waiting:
            GLib.source_remove(self.waiting)
            self.waiting = 0

    # --- drawing
    def queue_draw(self):
        self._base_node = None
        self._patch_only = False
        super().queue_draw()

    def queue_patch(self, c):
        """Repaint only an isolated animated component (e.g. Squad) over the cached static bar render node."""
        meta = self._base_meta
        if self._base_node is not None and meta is not None and meta[4] is c \
                and not self.ticking and not self.fuse.tick and not self.edit:
            self._patch_only = True
            Gtk.Widget.queue_draw(self)
        else:
            self.queue_draw()

    def is_obscured(self):
        """True when the bar is completely hidden or covered by a fullscreen window (zero visual difference to skip redraws)."""
        win = self.get_root()
        if win is None or not win.get_visible() or not self.reveal.t:
            return True
        if not WINDOWED and self.settings.bar['layer'] != 'overlay' and self.host.told is not None:
            return self.host.told.is_fullscreen(self.output, self.screen[0], self.screen_high())
        return False

    def resume_calm(self):
        for c in self.all():
            fn = getattr(c, 'resume_calm', None)
            if fn is not None:
                fn()

    def do_size_allocate(self, width, height, baseline):
        if self._base_meta is not None and (width, height) != (self._base_meta[0], self._base_meta[1]):
            self._base_node = self._base_meta = None
            self._patch_only = False
        Gtk.Widget.do_size_allocate(self, width, height, baseline)

    def frame(self, urgent=True):
        """Paint soon. What is not urgent waits for the next of 30 slots a second, so that several calm pictures (the
        faces, the clock's colon) share one repaint instead of causing one each."""
        if urgent:
            self.queue_draw()
        elif not self.waiting:
            self.waiting = GLib.timeout_add(max(1, int(SLOT - time.monotonic() * 1000 % SLOT)), self.slot)

    def slot(self):
        self.waiting = 0
        self.queue_draw()
        return False

    def text(self, text, size):
        """(layout, width, height), cached."""
        hit = self.texts.get((text, size))
        if hit is None:
            layout = self.create_pango_layout(text)
            font = Pango.FontDescription(FONT)
            font.set_absolute_size(size * Pango.SCALE)
            font.set_weight(Pango.Weight.MEDIUM)
            layout.set_font_description(font)
            hit = (layout,) + tuple(layout.get_pixel_size())
            if len(self.texts) > 200:
                self.texts.clear()
            self.texts[text, size] = hit
        return hit

    # --- motion
    def wake(self):
        """Something is about to move."""
        self.resume_calm()
        if not self.ticking:
            self.stepped = None
            self.ticking = self.add_tick_callback(self.animate)
        self.queue_draw()

    def rewake(self):
        """Shown again: a window that was gone has a new clock, so the old callback would wait for ever."""
        self._base_node = self._base_meta = None
        self._patch_only = False
        if self.ticking:
            self.remove_tick_callback(self.ticking)
            self.ticking = 0
        self.pane.fresh()
        self.stage.fresh()
        self.fuse.fresh()
        self.region = None
        self.wake()

    def number(self, key):
        """A number from [bar], which glides when it is changed."""
        want = float(self.settings.bar[key])
        s = self.style.get(key)
        if s is None:
            s = self.style[key] = Spring(want, 14, .9)
        if s.t != want:
            s.t = want
            self.wake()
        return s.x

    def color(self, name):
        now = {k: rgba(self.settings.colors[k]) for k in ('surface', 'bg')}
        if self.tints is None:
            self.tints = [now, now]
        if any(not now[k].equal(self.tints[1][k]) for k in now):
            self.tints = [{k: self.blend(k) for k in now}, now]
            self.tint.x, self.tint.v = 0.0, 0.0
            self.wake()
        return self.blend(name)

    def blend(self, name):
        a, b = self.tints[0][name], self.tints[1][name]
        if self.tint.x >= 1:
            return b
        c = Gdk.RGBA()
        for part in ('red', 'green', 'blue', 'alpha'):
            setattr(c, part, mix(getattr(a, part), getattr(b, part), self.tint.x))
        return c

    def animate(self, _widget, clock):
        t = clock.get_frame_time() / 1e6
        dt = min(.05, t - self.stepped) if self.stepped is not None else 1 / 60
        if self.stepped is None:
            self.pace = [0, 0.0, 0.0]                  # pictures, seconds, longest wait of this movement (archipel status)
        else:
            gap = t - self.stepped
            self.pace = [self.pace[0] + 1, self.pace[1] + gap, max(self.pace[2], gap)]
        self.stepped = t
        now, calm = time.monotonic(), not self.edit
        for c, s in list(self.slots.items()):
            there = not s.leaving and (self.guard(c, c.width) or 0) > 0
            s.here.t = 1.0 if there and now >= s.born else 0.0
            s.hover.t = 1.0 if c is self.under and not self.edit else 0.0
            s.lift.t = 1.0 if self.drag and self.drag[0] is c else 0.0
            for spring in s.springs():
                spring.step(dt)
                calm = calm and spring.settled
            calm = calm and not (there and now < s.born)
            if s.leaving and s.here.x < .01:
                self.forget(c)
        for spring in (*self.style.values(), self.tint, self.reveal):
            spring.step(dt)
            calm = calm and spring.settled
        self.host.follow(self)
        self.queue_draw()
        if calm:
            self.ticking = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def place(self, width):
        """Give every component its x. Returns [(component, slot, box x, box width)] of what is to be seen."""
        out, gap, pad = [], self.number('spacing'), self.number('padding')
        surface = self.get_native().get_surface() if self.get_native() else None
        scale = self.scale = (surface.get_scale() if surface else 1.0) * self.k        # pixels per unit of what is drawn
        snap = lambda v: round(v * scale) / scale                       # edges on whole pixels stay sharp

        def boxes(section):
            rows, total, last = [], 0.0, 0.0
            for c in self.parts.get(section, ()):
                s = self.slots[c]
                w = 0 if s.leaving else self.guard(c, c.width) or 0
                if w > 0:
                    s.width = w
                if (w > 0) != (s.here.t > 0) and not s.leaving:        # it has come or gone by itself
                    self.wake()
                k = max(0.0, min(1.0, s.here.x))                       # a box takes up room only as far as it is there
                if s.width > 0 and k > .001:
                    side = self.side(c)
                    rows.append((c, s, side, (s.width + 2 * side) * k, gap * k))
                    total += rows[-1][3] + rows[-1][4]
                    last = max(last, gap * k)
            return rows, max(0.0, total - last)

        def lay(rows, x):
            for c, s, side, room, space in rows:
                box = s.width + 2 * side
                want = x - (box - room) / 2                             # it grows and shrinks around its middle
                if self.flip is not None and c in self.flip:
                    s.off.x, s.off.t = self.flip[c] - want, 0.0
                    self.wake()
                if self.drag and self.drag[0] is c:                     # stays below the pointer
                    s.off.snap(self.drag[2] - self.drag[1] - want)
                s.left = snap(want + s.off.x) if s.off.settled else want + s.off.x
                c.x, c.w = snap(s.left + side) if s.off.settled else s.left + side, s.width
                out.append((c, s, s.left, box))
                x += room + space

        start, start_w = boxes('start')
        end, end_w = boxes('end')
        mid, mid_w = boxes('center')
        lay(start, pad)
        lay(end, width - pad - end_w)
        # the middle stays in the middle and only gives way when a neighbour needs the room
        lo, hi = pad + start_w + (gap if start else 0), width - pad - end_w - (gap if end else 0) - mid_w
        lay(mid, max(lo, min((width - mid_w) / 2, hi)))
        self.flip = None
        return out

    def tall(self):
        """The strip of the words and the stickers reaches down to the windows; the capsules leave niri's gap free."""
        return self.settings.tall

    def screen_high(self):
        monitor = next((m for m in self.host.monitors if (m.get_connector() or 'default') == self.output), None)
        return monitor.get_geometry().height if monitor else 1000

    def units(self, x, y):
        """A place in the window, as the components count: they always stand on a strip 44 high."""
        return x / self.k, (y - self.off) / self.k

    def has_capsule(self, c):
        return bool(self.settings.bar['capsule'] and c.opts.get('capsule', c.capsule))

    def side(self, c):
        return (self.settings.bar['capsule_padding'] if c.padding is None else c.padding) if self.has_capsule(c) else 0

    def do_snapshot(self, snap):
        self.painted = time.monotonic()
        self.paints += 1
        if self._patch_only and self._base_node is not None and self._base_meta is not None:
            self._patch_only = False
            w, h, k, off, pc, px, ph = self._base_meta
            if w == self.get_width() and h == self.tall() and pc in self.slots and not self.slots[pc].leaving \
                    and not self.edit and not self.ticking and not self.fuse.tick:
                self.patch_paints += 1
                snap.append_node(self._base_node)
                snap.save()
                if self.settings.drawn:
                    snap.translate(point(0, off))
                    snap.scale(k, k)
                self.guard(pc, pc.draw, snap, px, 0, ph)
                snap.restore()
                return
        self._patch_only = False
        self._base_node = self._base_meta = None
        self.resume_calm()
        for c in self.all():
            for s in c.streams():
                s.seen()
        self.paint(snap)

    def paint(self, snap):
        width, height = self.get_width(), self.tall()
        o, drawn = self.settings.bar, self.settings.drawn
        self.k = self.number('size') / 100 if drawn else 1.0
        dots = self.screen[1]
        self.off = round((height / 2 - UNITS / 2 * self.k) * dots) / dots if drawn else 0.0
        shown = max(0.0, min(1.05, self.reveal.x))
        if shown < .004:
            return
        steady = (self.face == 'fused' and self.reveal.settled and shown >= .999 and not self.edit
                  and not self.ticking and not self.fuse.tick and not self.fuse.drop.there
                  and self.fuse.guest is None and self.tint.settled
                  and all(sp.settled for sp in self.style.values()))
        target = Gtk.Snapshot() if steady else snap
        if shown < 1:
            target.push_opacity(max(0.0, min(1.0, shown * 1.4 - .4)))
        target.save()
        target.translate(point(0, -(1 - shown) * (height + 6)))
        dim = self.number('background_opacity')
        if dim > .002:
            c = self.color('bg').copy()
            c.alpha *= dim
            target.append_color(c, rect(0, -8, width, height + 8))
        lift = -(1 - shown) * (height + 6) / self.k
        if drawn:
            target.translate(point(0, self.off))
            target.scale(self.k, self.k)
            width, height = width / self.k, UNITS
        ch = o['thickness'] * o['capsule_thickness']
        cy, radius = (height - ch) / 2, self.number('radius')
        fill = self.color('surface').copy()
        light = fill.red + fill.green + fill.blue > 1.5
        fill.alpha *= self.number('capsule_opacity')
        if self.face == 'words' and o['base'] == 'glass':
            side, edge = max(4, self.settings.gap), 4
            self.pane.draw(target, side, edge, width - 2 * side, height - 2 * edge, height / 2 - edge, self.number('smoke'),
                           self.color('bg'), lift, min(1.0, shown), (self.k, self.off))
            bare = False
        else:
            self.pane.gone()
            bare = self.face == 'words' and dim < .6                    # the words lie on the wallpaper itself
        if bare:
            target.push_shadow([shade(5, .75), shade(1.5, .6)])
        rows = self.place(width)
        if self.face == 'fused':
            rows = self.fuse.make_way(rows)
        stuck = self.face == 'stickers'
        if stuck:
            self.stage.below(target)
        if self.face == 'fused':
            self.fuse.draw(target, rows, height, lift, min(1.0, shown), self.scale)
        else:
            self.fuse.gone()
        patch_comp = None
        if steady and not self.fuse.tick:
            for c, s, x, w in rows:
                if getattr(c, 'isolated', False) and s.here.x >= .995 and s.lift.x <= .001 and s.press.x <= .001 \
                        and self.fuse.away(c) <= .001 and not self.has_capsule(c) \
                        and getattr(c, 'wide', None) is not None and c.wide.settled:
                    patch_comp = c
                    break
        rows.sort(key=lambda r: r[1].lift.x)                            # what is being carried lies on top
        for c, s, x, w in rows:
            if c is patch_comp:
                continue
            here, lift = max(0.0, s.here.x), s.lift.x
            away = self.fuse.away(c) if self.face == 'fused' else 0.0
            if away > .985:
                continue
            size = (.55 + .45 * here) * (1 - .07 * s.press.x) * (1 + .10 * lift)
            target.save()
            if abs(size - 1) > .0005 or self.edit or lift > .001:
                target.translate(point(x + w / 2, height / 2))
                target.scale(size, size)
                if self.edit:                                           # they tremble a little: they can be taken now
                    seed = sum(c.name.encode()) % 7
                    target.rotate(1.1 * (1 - lift) * math.sin(time.monotonic() * 13 + seed))
                target.translate(point(-x - w / 2, -height / 2))
            faded = here < .995 or lift > .01 or away > .01
            if faded:
                target.push_opacity(max(0.0, min(1.0, here * 1.3 - .3)) * (1 - .12 * lift) * (1 - away))
            if self.has_capsule(c):
                target.push_rounded_clip(rounded(x, cy, w, ch, radius))
                target.append_color(fill, rect(x, cy, w, ch))
                if s.hover.x > .004:
                    target.append_color(rgba('#000000' if light else '#ffffff', .10 * s.hover.x), rect(x, cy, w, ch))
                target.pop()
            plain = stuck and not hasattr(c, 'bodies')                  # what somebody made themselves gets a shadow at least
            if plain:
                target.push_shadow([shade(5, .75), shade(1.5, .6)])
            self.guard(c, c.draw, target, c.x, 0, height)
            if plain:
                target.pop()
            if faded:
                target.pop()
            target.restore()
        if bare:
            target.pop()
        if stuck:
            self.stage.above(target, self.scale)
        target.restore()
        if shown < 1:
            target.pop()
        if steady:
            base_node = target.to_node()
            if base_node is not None:
                snap.append_node(base_node)
            if patch_comp is not None:
                self._base_node = base_node
                self._base_meta = (self.get_width(), self.tall(), self.k, self.off, patch_comp, patch_comp.x, height)
                snap.save()
                if drawn:
                    snap.translate(point(0, self.off))
                    snap.scale(self.k, self.k)
                self.guard(patch_comp, patch_comp.draw, snap, patch_comp.x, 0, height)
                snap.restore()

    def fit(self, monitor):
        screen = (monitor.get_geometry().width, round(monitor.get_scale() * 120) / 120)
        if screen != self.screen:
            self.screen = screen
            self.queue_resize()

    def do_measure(self, orientation, _for):
        # a size that is whole pixels on the screen too (pix.whole): else the compositor squeezes the picture a little
        n = self.tall() + (8 if self.deck is not None else 0) if orientation == Gtk.Orientation.VERTICAL else self.screen[0]      # the stack looks out below
        n = pix.whole(n, self.screen[1])
        return n, n, -1, -1

    # --- pointer
    def hit(self, x):
        """The component at this x: its content plus the capsule's padding, so there are no dead edges."""
        for c in self.all():
            if self.face == 'fused' and self.fuse.away(c) > .5:
                continue
            more = self.side(c) or (0 if self.face == 'capsules' else 10)
            if c.w > 0 and self.guard(c, c.width) and c.x - more <= x < c.x + c.w + more:
                return c
        return None

    def local(self, c):
        x, y = self.at
        return max(0.0, min(.9999, (x - c.x) / max(1, c.w))), max(0.0, min(1.0, y * self.k / max(1, self.get_height())))

    def pointer(self, x, y):
        if x is not None:
            self.at = (x, y)
        if self.scrub is not None:
            if x is not None:
                self.guard(self.scrub, self.scrub.scrub_move, *self.local(self.scrub))
            return
        if self.edit:
            if self.drag and x is not None:
                self.carry(x, y)
            return
        c = self.hit(x) if x is not None else None
        if c is not self.under:
            self.wake()
        if c is not self.under:
            for part, on in ((self.under, False), (c, True)):
                if part is not None:
                    self.guard(part, part.near, on)
        if self.under is not None and c is not self.under:
            self.guard(self.under, self.under.leave)
        self.under = c
        if self.face == 'stickers':
            for other in self.stage.members():
                other.near_at(x)
        if c is not None:
            self.guard(c, c.move, *self.local(c))

    def pressed(self, gesture, _n, x, y):
        x, y = self.units(x, y)
        if self.edit:
            c = self.hit(x)
            if c is None:
                self.host.arrange(False)
            else:
                self.edit = time.monotonic()
                self.drag = [c, x - self.slots[c].left, x, y]
                self.wake()
            return
        self.pointer(x, y)
        c = self.under
        if c is not None:
            btn = gesture.get_current_button()
            if btn == 1 and hasattr(c, 'scrub_start') and self.guard(c, c.scrub_start, *self.local(c)):
                self.scrub = c
                return
            self.slots[c].press.t = 1.0
            self.wake()
            self.tap(c, btn)

    def tap(self, c, button):
        """A click on a component: what the settings say for it (component.NAME.do_right = a command), or else what it does itself."""
        own = self.settings.table('component', c.name).get('do_' + {1: 'left', 2: 'middle', 3: 'right'}.get(button, ''))
        if not isinstance(own, str) or not own.strip():
            self.guard(c, c.click, button, *self.local(c))
        elif own.startswith('menu:'):
            self.host.menu(own[5:].strip() or 'power', c)
        elif own not in ('none', 'own'):           # own: chosen in the settings, but no command typed yet
            spawn(['sh', '-c', own])

    def wheel(self, what, steps, starts):
        """The wheel does this here instead (component.NAME.do_wheel)."""
        news = self.host.news()
        if what == 'volume':
            news.set_volume(max(0.0, min(1.0, news.volume - .02 * steps)))
        elif what == 'brightness':
            spawn([HERE.parent / 'bin/archipel-brightness', 'down' if steps > 0 else 'up', str(4 * min(5, abs(steps)))])
        elif what in ('windows', 'spaces') and starts:
            go = ('focus-column-right' if steps > 0 else 'focus-column-left') if what == 'windows' else 'focus-workspace-down' if steps > 0 else 'focus-workspace-up'
            spawn(['niri', 'msg', 'action', go])

    def pass_on(self, x, y, but):
        """The first button at this place, from the window behind an island. but: the component that is not meant."""
        self.pointer(*self.units(x, y))
        c = self.under
        if c is None or c.name == but:
            return False
        s = self.slots[c]
        s.press.x = max(s.press.x, .6)
        self.wake()
        self.tap(c, 1)
        GLib.timeout_add(300, lambda: (None if self.motion.contains_pointer() else self.pointer(None, None)) or False)   # it may be behind the new island
        return True

    def released(self):
        if self.scrub is not None:
            c, self.scrub = self.scrub, None
            self.guard(c, c.scrub_end)
            self.pointer(*self.at)
        for s in self.slots.values():
            if s.press.t:
                s.press.x = max(s.press.x, .6)                # a quick tap is seen too
                s.press.t = 0.0
        if self.drag:
            self.drop()
        self.wake()

    # --- arranging: components are carried about on the bar, the others make room
    def arrange(self, on):
        if self.drag and not on:
            self.drop()
        self.edit = time.monotonic() if on else False
        if on and self.under is not None:
            self.guard(self.under, self.under.leave)
            self.under = None
        self.wake()

    def carry(self, x, y):
        c = self.drag[0]
        self.drag[2:], self.edit = [x, y], time.monotonic()
        width, me = self.get_width() / self.k, self.slots[c]
        middle = x - self.drag[1] + me.width / 2 + self.side(c)
        section = 'start' if middle < width * .34 else 'end' if middle > width * .66 else 'center'
        others = [o for o in self.parts.get(section, ()) if o is not c]
        # its place among the others by where they are going to be, not where they are passing through
        index = sum(1 for o in others if self.slots[o].left - self.slots[o].off.x + self.slots[o].width / 2 + self.side(o) < middle)
        now = next((k, v.index(c)) for k, v in self.parts.items() if c in v)
        if (section, index) != now:
            self.remember()
            self.parts[now[0]].remove(c)
            self.parts.setdefault(section, []).insert(index, c)
        self.wake()

    def drop(self):
        c, taken, x, y = self.drag
        self.flip = {**(self.flip or {}), c: x - taken}
        self.drag = None
        if y > self.get_height() + 40:                        # pulled down, off the bar
            self.slots[c].leaving = True
            self.flip = None
        self.settings.save_layout({k: [o.name for o in self.parts.get(k, ()) if not self.slots[o].leaving] for k in SECTIONS})
        self.host.menu('arrange')                             # what was taken off can be put back from there
        self.wake()

    def scroll_reset(self):
        self.scroll_sum, self.scroll_done = [0.0, 0.0], False

    def scrolled(self, controller, dx, dy):
        """Whole steps for the component below the pointer; continuous deltas when the component supports smooth_scroll."""
        smooth = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        need = 30.0 if smooth else 1.0
        own = self.settings.table('component', self.under.name).get('do_wheel') if self.under is not None else self.settings.bar['wheel']
        if self.under is not None and not (isinstance(own, str) and own) and hasattr(self.under, 'smooth_scroll'):
            axis = 'horizontal' if abs(dx) > abs(dy) else 'vertical'
            delta = (dx if axis == 'horizontal' else dy) / need
            if delta and self.guard(self.under, self.under.smooth_scroll, delta, axis):
                self.scroll_reset()
                return True
        if not smooth:
            self.scroll_done = False
        self.scroll_sum[0] += dx
        self.scroll_sum[1] += dy
        i = 0 if abs(self.scroll_sum[0]) > abs(self.scroll_sum[1]) else 1
        steps = int(self.scroll_sum[i] / need)
        if steps:
            self.scroll_sum[i] -= steps * need
            self.scroll_sum[1 - i] = 0.0
            starts, self.scroll_done = not self.scroll_done, True
            if isinstance(own, str) and own:
                self.wheel(own, steps, starts)
            elif self.under is not None:
                self.guard(self.under, self.under.scroll, steps, 'vertical' if i else 'horizontal', starts)
            elif starts:
                argv = self.settings.bar['scroll_down' if steps > 0 else 'scroll_up']
                if isinstance(argv, str) and argv.strip():
                    spawn(['sh', '-lc', argv.strip()])
                elif isinstance(argv, list) and argv:
                    spawn(argv)
        return True

    def tooltip(self, _w, x, _y, keyboard, tip):
        c = None if keyboard or self.edit else self.hit(x / self.k)
        text = c and self.guard(c, c.tooltip)
        if not text:
            return False
        tip.set_text(text)
        area = Gdk.Rectangle()
        area.x, area.y, area.width, area.height = int(c.x * self.k), 0, int(c.w * self.k), self.get_height()
        tip.set_tip_area(area)
        return True


class Host:
    def __init__(self, app):
        self.app = app
        self.settings = Settings()
        self.told = None                      # news()
        self.bars = {}                        # connector -> (window, Bar)
        self.next_check = 0.0
        self.scales = None                    # what scale.json says
        self.awake = False                    # keep the screen on (services/session.py)
        self.standing_in = False                 # the bar is shown because the frame does not come up
        self.other_shell = False                 # is Noctalia running beside us?
        css = Gtk.CssProvider()
        css.load_from_string('window.archipel { background: none; box-shadow: none; } '
                             '@keyframes tip { from { opacity: 0; } to { opacity: 1; } } tooltip { animation: tip 170ms ease-out; }')
        self.display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(self.display, css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
        self.monitors = self.display.get_monitors()
        self.monitors.connect('items-changed', lambda *_: GLib.timeout_add(150, self.sync_monitors))
        self.sync_monitors()
        self.serve()
        self.serve_guests()
        self.captures()
        self.services, self.known = {}, False   # known: whether another shell runs has been found out
        if not WINDOWED:
            self.start_services()
        Gio.bus_watch_name(Gio.BusType.SESSION, 'dev.noctalia.Debug', Gio.BusNameWatcherFlags.NONE,
                           lambda *_: self.set_other_shell(True), lambda *_: self.set_other_shell(False))
        GLib.timeout_add(250, self.tick)

    def news(self):
        """What the components in components/words.py say; there from the first time they are asked for."""
        if self.told is None:
            from news import News
            self.told = News()
        return self.told

    # --- one window per monitor
    def sync_monitors(self):
        here = {m.get_connector() or 'default': m for m in self.monitors}
        if WINDOWED:
            here = dict(list(here.items())[:1])
        for name in [n for n in self.bars if n not in here or not self.settings.enabled(n)]:
            window, bar = self.bars.pop(name)
            bar.stop()
            window.destroy()
        for name, monitor in here.items():
            if name not in self.bars and self.settings.enabled(name):
                self.bars[name] = self.open(name, monitor)
            if name in self.bars:
                self.bars[name][1].fit(monitor)
        return False

    def open(self, name, monitor):
        window = Gtk.ApplicationWindow(application=self.app, decorated=False, title='archipel')
        window.add_css_class('archipel')
        bar = Bar(self, name)
        bar.fit(monitor)
        window.set_child(bar)
        height = bar.tall()
        if WINDOWED:
            window.set_default_size(1755, height)
        else:
            LS.init_for_window(window)
            LS.set_namespace(window, 'archipel-bar')
            LS.set_monitor(window, monitor)
            LS.set_anchor(window, LS.Edge.TOP, True)            # not left and right: it chooses its width itself
            LS.set_keyboard_mode(window, LS.KeyboardMode.NONE)
            self.shape(window)
        if WINDOWED or self.wanted():                    # stays hidden after a restart too
            bar.reveal.t = 1.0
            window.present()
            bar.wake()
        return window, bar

    def shape(self, window):
        o = self.settings.bar
        window.set_default_size(-1, self.settings.tall + (8 if getattr(window.get_child(), 'deck', None) is not None else 0))
        LS.set_layer(window, {'overlay': LS.Layer.OVERLAY, 'bottom': LS.Layer.BOTTOM}.get(o['layer'], LS.Layer.TOP))
        bar = window.get_child()
        if isinstance(bar, Bar) and not (bar.reveal.settled and bar.reveal.t):
            return                               # hidden or on its way: follow() keeps the zone
        zone, was = self.settings.zone if o['reserve_space'] else 0, LS.get_exclusive_zone(window)
        if was == zone:
            return
        LS.set_exclusive_zone(window, zone)
        if was > 0 and zone:                     # only larger or smaller: a new picture is on its way
            bar.queue_draw()
        elif window.get_mapped():                  # the zone only reaches niri with a new picture, and below a fullscreen
            window.set_visible(False)            # window none is painted: two strips would stay reserved. Map it anew.
            window.set_visible(True)

    def follow(self, bar):
        """The strip kept free for the bar goes and comes with it, picture by picture, so the windows below slide along
        instead of jumping when it is gone."""
        window = bar.get_root()
        if WINDOWED or window is None:
            return
        o = self.settings.bar
        zone = round(self.settings.zone * max(0.0, min(1.0, bar.reveal.x))) if o['reserve_space'] else 0
        if LS.get_exclusive_zone(window) != zone:
            LS.set_exclusive_zone(window, zone)

    def start_services(self):
        self.sync_services()

    def sync_services(self):
        """Hot-start any newly enabled background service (disabled ones get alone=False on tick)."""
        if WINDOWED:
            return
        for name in SERVICES:
            if name not in self.services and self.settings.service_enabled(name):
                try:
                    self.services[name] = importlib.import_module('services.' + name).Service(self)
                except Exception:
                    report('service ' + name)

    def set_other_shell(self, running):
        self.known = True
        if running != self.other_shell:
            self.other_shell = running
            for window, _bar in self.bars.values():
                if not WINDOWED:
                    self.shape(window)

    def wanted(self):
        """Is the bar to be seen? Not while it is switched off, and not while the frame stands in its place."""
        return not (RUN / 'hidden').exists() and (not self.settings.framed or self.standing_in)

    def stand_in(self, on):
        if on != self.standing_in:
            self.standing_in = on
            self.show(not (RUN / 'hidden').exists())

    def show(self, on):
        if on:
            (RUN / 'hidden').unlink(missing_ok=True)
        else:
            (RUN / 'hidden').touch()
        if self.settings.framed:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(.3)
                    s.connect(str(RUN / 'frame.sock'))
                    s.sendall((json.dumps(dict(show=on)) + '\n').encode())
            except OSError:
                pass                             # not there yet: it looks at the file when it starts
        on = self.wanted()
        for window, bar in self.bars.values():
            bar.reveal.t = 1.0 if on else 0.0
            if on:
                window.set_visible(True)
            else:
                GLib.timeout_add(380, lambda w=window, b=bar: (None if b.reveal.t else w.set_visible(False)) or False)
            bar.wake()

    def arrange(self, on):
        for _w, bar in self.bars.values():
            bar.arrange(on)

    def menu(self, name, component=None):
        """Open a menu on the island below a component, or below the middle of the bar."""
        spec = menus.build(name, self)
        if spec is None:
            return False
        found = component or next((c for _w, b in self.bars.values() for c in b.all() if c.name == name and c.w > 0), None)
        bar = found.bar if found else next(iter(self.bars.values()))[1]
        spec.update(name=name, output=bar.output, width=bar.get_width(), x=(found.x + found.w / 2) * bar.k if found else bar.get_width() / 2,
                    from_width=(found.w + 2 * bar.side(found)) * bar.k if found else 60)
        return tell_menu(dict(open=spec))

    def frame_all(self):
        for _w, bar in self.bars.values():
            bar.frame()

    def tell_scale(self):
        """The canvases draw at the screen's own scale (islands/kit/pix.py); with several screens, at the largest."""
        # Wayland counts scales in 120ths; what GTK says of a monitor is that, blurred by the rounded size
        scale = max([round(m.get_scale() * 120) / 120 for name, m in self.shown_on()] or [2.0])
        zoom = max([getattr(c, 'zoom', 1.0) for _w, b in self.bars.values() for c in b.all() if c.name == 'ruler'] or [1.0])
        value = dict(bar=scale, ruler=scale * zoom)
        if value != self.scales:
            self.scales = value
            write_json(RUN / 'scale.json', value)

    def shown_on(self):
        return [(n, m) for m in self.monitors for n in [m.get_connector() or 'default'] if n in self.bars]

    def tick(self):
        now = time.monotonic()
        if now >= self.next_check:
            self.next_check = now + 1
            self.tell_scale()
            if self.settings.changed():
                self.reload()
            for name, service in self.services.items():
                try:
                    service.tick(now, self.known and not self.other_shell and self.settings.service_enabled(name))
                except Exception:
                    report('service ' + name)
        for _w, bar in list(self.bars.values()):
            bar.tick(now)
        return True

    def reload(self):
        self.settings.load()
        if self.settings.error:
            print('archipel: ' + self.settings.error, flush=True)
        if self.told is not None:
            self.told.on = self.settings.bar['face'] != 'capsules'
        self.sync_monitors()
        self.sync_services()
        self.captures()
        for _window, bar in self.bars.values():
            if not WINDOWED and bool(bar.reveal.t) != self.wanted():     # the frame has taken over, or given back
                self.show(not (RUN / 'hidden').exists())
                break
        for window, bar in self.bars.values():
            if not WINDOWED:
                self.shape(window)
            bar.queue_resize()
            bar.reload()

    def captures(self):
        """Whether recordings and shared screens show the islands of the bar (niri/archipel-hide.kdl): only while the bar draws their
        glass. In every other look they take pictures of the screen, and must not find themselves in them."""
        if desk.foreign():                                 # there they always take them (umbriel/archipel.toml, hyprland/archipel.lua)
            return
        rules = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'niri'
        bar_style = 'liquid' if self.settings.glass in ('light', 'dark') else 'black' if self.settings.glass in ('black', 'white') else self.settings.glass
        islands_match = material.style_of('bar_islands') == bar_style
        file, seen = rules / 'archipel-hide.kdl', self.settings.bar['face'] == 'fused' and self.settings.glass in ('light', 'dark', 'black', 'white') and islands_match and pane.melts() and not self.settings.framed
        try:
            if seen != file.exists() or file.name not in (rules / 'archipel.kdl').read_text():
                return
            if seen:
                file.unlink()
            else:
                file.write_text((Path(__file__).resolve().parents[1] / 'niri/archipel-hide.kdl').read_text())
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1)
                s.connect(os.environ['NIRI_SOCKET'])
                s.sendall(b'{"Action":{"LoadConfigFile":{"path":null}}}\n')
                s.makefile().readline()
        except (OSError, KeyError):
            report('captures')

    # --- islands that grow out of the bar (face "fused"; gfx.join in the islands)
    def serve_guests(self):
        path = RUN / 'join.sock'
        path.unlink(missing_ok=True)
        self.guests = Gio.SocketService()
        self.guests.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.guests.connect('incoming', self.guest_comes)
        self.guests.start()

    def guest_comes(self, _service, conn, _source):
        """One line of JSON after the other, for as long as the island is there: when it dies, its place is free again."""
        stream, at = Gio.DataInputStream.new(conn.get_input_stream()), {}

        def got(s, result):
            try:
                line, _n = s.read_line_finish_utf8(result)
                if line is None:
                    raise ValueError
                answer = self.guest_says(json.loads(line), at)
                if answer is not None:
                    conn.get_output_stream().write_all((json.dumps(answer) + '\n').encode(), None)
            except (GLib.Error, ValueError, KeyError, TypeError):
                if at.get('bar'):
                    at['bar'].fuse.farewell(at['component'])
                    at['bar'].fuse.back(at['component'])
                try:
                    conn.close(None)
                except GLib.Error:
                    pass
                return
            stream.read_line_async(GLib.PRIORITY_HIGH, None, got)
        stream.read_line_async(GLib.PRIORITY_HIGH, None, got)
        return True

    def guest_says(self, d, at):
        """join NAME w: may it, and where? go: its first picture is there. leave: it shrinks back. done: it is gone."""
        if 'join' in d:
            for window, bar in self.bars.values():
                if bar.face != 'fused' or self.settings.glass not in ('light', 'dark', 'black', 'white') or not pane.melts() or not window.get_visible() or not bar.reveal.t or bar.edit:
                    continue
                bar_style = 'liquid' if self.settings.glass in ('light', 'dark') else 'black' if self.settings.glass in ('black', 'white') else self.settings.glass
                want_style = d.get('style')
                if want_style and want_style != bar_style:
                    continue
                c = next((c for c in bar.all() if c.name == d['join'] and c.w > 0), None)
                if c is None:
                    continue
                k, w = bar.k, float(d.get('w') or 0)
                g = bar.fuse.welcome(c, w / k) if w else None
                if w and g is None:
                    continue
                at.update(bar=bar, component=c)
                top = bar.off + (UNITS - 34) / 2 * k
                return dict(ok=True, x=g.x * k if g else 0.0, top=top, high=34 * k, l=(c.x - 6) * k, r=(c.x + c.w + 6) * k, k=k, light=self.settings.glass in ('light', 'white'), solid=self.settings.colors['surface'] if self.settings.glass in ('black', 'white') else None,
                            group={'start': 0, 'center': 1}.get(next((n for n, v in bar.parts.items() if c in v), ''), 2), width=bar.get_width(),
                            spots={s[0]: [(c.x + s[1]) * k, (c.x + s[2]) * k] for s in getattr(c, 'spots', ())})
            return dict(ok=False)
        bar, c = at.get('bar'), at.get('component')
        if bar is not None:
            if 'go' in d:
                bar.fuse.go(bool(d['go']))
            elif 'leave' in d:
                bar.fuse.farewell(c)
            elif 'done' in d:
                bar.fuse.back(c, bool(d['done']))
        return None

    # --- commands (bin/archipel) and questions (barpos.py asks where a capsule is)
    def serve(self):
        RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = RUN / 'ctl.sock'
        path.unlink(missing_ok=True)
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self.incoming)
        self.service.start()

    def incoming(self, _service, conn, _source):
        stream = Gio.DataInputStream.new(conn.get_input_stream())

        def got(s, result):
            try:
                line, _n = s.read_line_finish_utf8(result)
                answer = self.answer((line or '').split())
            except Exception as e:
                answer = dict(error=str(e))
            try:
                conn.get_output_stream().write_all((json.dumps(answer, ensure_ascii=False) + '\n').encode(), None)
                conn.close(None)
            except GLib.Error:
                pass
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    def answer(self, words):
        cmd, args = (words[0] if words else ''), words[1:]
        if cmd in ('find', 'where') and self.settings.framed and not self.standing_in:
            bar = next(iter(self.bars.values()))[1]          # the islands come out of the time at the top of the frame
            return dict(left=bar.screen[0] / 2 - 60, right=bar.screen[0] / 2 + 60, width=bar.screen[0], output=bar.output)
        if cmd == 'words':                    # words NAME PART: where a word or a sticker stands; nothing while the bar shows capsules
            for window, bar in self.bars.values():
                for c in bar.all() if bar.face != 'capsules' and window.get_visible() and args else ():
                    if c.name == args[0] and c.w > 0 and hasattr(c, 'where'):
                        a, b = c.where(args[1] if len(args) > 1 else '')
                        return dict(left=a * bar.k, right=b * bar.k, width=bar.get_width(), output=bar.output)
            return dict(left=None)
        if cmd == 'act':                      # act NAME: what a click on that component does (the frame's buttons)
            for _w, bar in self.bars.values():
                for c in bar.all():
                    if args and c.name == args[0]:
                        bar.guard(c, c.command, 'toggle') if c.name == 'tray' else bar.guard(c, c.click, 1, .5, .5)      # not one of its icons
                        return dict(ok=True)
            return dict(ok=False)
        if cmd == 'find':                     # find r g b min_run dy,dy
            rgb, run = [int(v) for v in args[:3]], int(args[3])
            checks = [int(v) for v in args[4].split(',')]
            for window, bar in self.bars.values():
                if window.get_visible():
                    scale = window.get_surface().get_scale()
                    for c in bar.all():
                        if not bar.guard(c, c.width):
                            continue
                        for s in c.streams():
                            at = s.find(rgb, run, checks, scale)
                            if at:
                                zoom = getattr(c, 'zoom', 1.0)
                                return dict(left=(c.x + at[0] * zoom) * bar.k, right=(c.x + at[1] * zoom) * bar.k, width=bar.get_width(), output=bar.output)
            return dict(left=None)
        if cmd == 'where':                    # where NAME: the place of a component
            for window, bar in self.bars.values():
                for c in bar.all():
                    if window.get_visible() and args and c.name == args[0] and c.w > 0:
                        return dict(left=c.x * bar.k, right=(c.x + c.w) * bar.k, width=bar.get_width(), output=bar.output)
            return dict(left=None)
        if cmd == 'press':                    # press X Y OUTPUT NAME: a click there closed the island of NAME (live.through)
            for window, bar in self.bars.values():
                if window.get_visible() and bar.reveal.t and args[2] in (bar.output, '-') and not bar.edit and 0 <= float(args[1]) < bar.get_height():
                    return dict(ok=bar.pass_on(float(args[0]), float(args[1]), args[3]))
            return dict(ok=False)
        if cmd in ('show', 'hide', 'toggle'):
            shown = not (RUN / 'hidden').exists()
            self.show(cmd == 'show' or cmd == 'toggle' and not shown)
            return dict(visible=cmd == 'show' or cmd == 'toggle' and not shown)
        if cmd == 'arrange':
            on = args[0] == 'on' if args else not any(b.edit for _w, b in self.bars.values())
            self.arrange(on)
            self.menu('arrange') if on else tell_menu(dict(close='arrange'))
            return dict(arranging=on, fixed=bool(self.settings.mine.get('layout')))
        if cmd == 'menu':
            return dict(ok=self.menu(args[0] if args else 'power'))
        if cmd == 'awake':
            how = args[0] if args else 'toggle'
            if how != 'state':
                self.awake = not self.awake if how == 'toggle' else how == 'on'
                self.next_check = 0.0
                self.frame_all()
            return dict(awake=self.awake)
        if cmd == 'reload':
            self.reload()
            return dict(ok=not self.settings.error, error=self.settings.error)
        if cmd == 'wallfade':
            wp = self.services.get('wallpaper')
            return wp.ctl(args) if wp and hasattr(wp, 'ctl') else dict(ok=False)
        if cmd == 'light':
            import light as LIGHT
            how = args[0] if args else 'up'
            pct = args[1] if len(args) > 1 else '5'
            if how in ('up', 'down', 'set'):
                res = LIGHT.LIGHT.step_percent(how, pct, allow_zero=True, duration=0.095, write_note_file=True)
                return dict(ok=res is not None, raw=res[0] if res else None, max=res[1] if res else None)
            return dict(ok=False)
        if cmd == 'quit':
            GLib.idle_add(self.quit)
            return dict(ok=True)
        if cmd == 'status':
            return dict(pid=os.getpid(), error=self.settings.error, other_shell=self.other_shell,
                        services={n: s.state() for n, s in self.services.items()}, bars={n: dict(
                visible=w.get_visible(), pace=b.pace, paints=b.paints, patch_paints=b.patch_paints, size=[b.get_width(), b.get_height()],
                components=[dict(name=c.name, x=round(c.x, 2), width=round(b.guard(c, c.width) or 0, 2),
                                 steps=getattr(c, 'steps', None), connected=all(s.sock is not None for s in c.streams()),
                                 frames=sum(s.frames for s in c.streams())) for c in b.all()]) for n, (w, b) in self.bars.items()})
        return dict(error='unknown command')

    def quit(self):
        for _w, bar in self.bars.values():
            bar.stop()
        self.app.quit()
        return False


def main():
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(RUN / 'lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('archipel is already running')
        return 0
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    holder = []

    def activate(a):
        if not holder:
            a.hold()
            holder.append(Host(a))
            for sig in (signal.SIGTERM, signal.SIGINT):
                GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, holder[0].quit)
    app.connect('activate', activate)
    app.run([])
    return 0


if __name__ == '__main__':
    sys.exit(main())
