#!/usr/bin/env python3
"""The frame: no bar and no panels. A thin line of light runs round the screen, and what you need swells out of it.

  top       the time; with the pointer on it: date, weather, battery and the doors to the islands
  left      volume (wheel, drag, click: mute); also when a key changes it, and the brightness
  bottom    the music
  corner    your programs, on a fan that the wheel turns; the word opens the launcher
  right     notifications
  dots      the day: once round the screen is 24 hours, from the top left clockwise; the white dot is now

One window per screen, below fullscreen programs; above those only the volume and the notifications swell up. At rest it draws nothing. Settings: frame.enabled.
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
sys.path.append(str(kit.ROOT / 'bar'))
from gi.repository import Gdk, GdkPixbuf, GLib, Gdk, Graphene, Gsk, Gtk, Pango  # noqa: E402, F811
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import facts  # noqa: E402
import pix  # noqa: E402
import spectrum  # noqa: E402
from liquid import Liquid, held  # noqa: E402
from live import framed, note, on_change  # noqa: E402
from spring import Spring, clamp  # noqa: E402

EDGE, ROOM = 8, 18                      # width of the line's dark side; what is kept free above the windows, beside niri's gap
FONT, DIGITS = 'Noto Sans CJK SC', 'Inter Tight, Inter Display, Noto Sans CJK SC'
PINK, GREY = '#ff5fae', '#ffffff'
BANDS = 40
DOORS = [('agenda', '日程', 'M4 6h16v14H4zM4 10h16M8 3v5M16 3v5'), ('bell', '通知', 'M6 17V11a6 6 0 0 1 12 0v6l1.500 1.500h-15zM10 21h4'),
         ('status', '状态', 'M4 8h9M17 8h3M15 5.500v5M4 16h3M11 16h9M9 13.500v5'), ('tray', '托盘', 'M5 5h5v5H5zM14 5h5v5h-5zM5 14h5v5H5zM14 14h5v5h-5z'),
         ('grok', '伙伴', 'M4 12a8 7 0 1 1 4 6l-4 1.500 1-3.500M9 11v1M15 11v1'), ('say', '一句话', 'M5 6h14M5 12h14M5 18h8'), ('power', '电源', 'M12 3v9M7 6.500a8 8 0 1 0 10 0')]
SPEAKER, WAVES, CROSS = 'M4 9.500h3.500L12 5.500v13L7.500 14.500H4z', 'M15 9.500a4 4 0 0 1 0 5M17.500 7a8 8 0 0 1 0 10', 'M15.500 9.500l5 5M20.500 9.500l-5 5'
SUN = 'M12 8a4 4 0 1 0 .1 0M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M5.300 18.700l1.400-1.400M17.300 6.700l1.400-1.400'
PLAY, PAUSE = 'M8 5.500v13l11-6.500z', 'M7 5.500h3.500v13H7zM13.500 5.500H17v13h-3.500z'
BACK, NEXT = 'M18 6v12L9 12zM6 6h2v12H6z', 'M6 6v12l9-6zM16 6h2v12h-2z'
_paths, _colors = {}, {}


def color(text, alpha=1.0):
    key = (text, round(alpha, 3))
    c = _colors.get(key)
    if c is None:
        c = Gdk.RGBA()
        c.parse(text)
        c.alpha *= clamp(alpha)
        if len(_colors) > 400:
            _colors.clear()
        _colors[key] = c
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def lerp(a, b, k):
    return a + (b - a) * k


class Notice:
    def __init__(self, d):
        self.id, self.app, self.title, self.body = int(d.get('id', 0)), str(d.get('app') or ''), str(d.get('title') or ''), str(d.get('body') or '')
        self.icon, self.desktop, self.urgent = str(d.get('icon') or ''), str(d.get('desktop') or ''), bool(d.get('urgent'))
        self.actions = [(str(k), str(v)) for k, v in d.get('actions') or []]
        self.left = d.get('seconds')              # None: until it is dismissed
        self.picture = None

    def buttons(self):
        return [(k, v) for k, v in self.actions if k != 'default' and v][:3]


class Frame(Gtk.Widget):
    """The frame of one screen."""
    __gtype_name__ = 'ArchipelFrame'

    def __init__(self, shell, monitor):
        super().__init__()
        self.shell, self.facts, self.monitor = shell, shell.facts, monitor
        self.liquid, self.layouts, self.pictures = None, {}, {}
        self.fit()
        self.at = None                            # the pointer
        self.wake_at, self.holds, self.dwell = {}, {}, {}
        s = lambda o=17, z=.74: Spring(0, o, z)
        self.on = Spring(0, 11, .9)               # the whole frame: 0 beyond the edges
        self.open = dict(clock=s(16, .8), side=s(), music=s(16, .8), fan=s(15, .76), notice=s(16, .74))
        self.dots = {}                            # id of an event -> Spring
        self.level, self.quiet, self.lamp = Spring(0, 24, .9), Spring(0, 20, 1), Spring(0, 18, 1)
        self.turn, self.chosen = Spring(1, 17, .8), 1
        self.near, self.nx, self.ny = Spring(0, 15, .8), Spring(0, 24, 1), Spring(0, 24, 1)
        self.tall, self.bump = Spring(96, 18, .85), Spring(0, 20, .4)
        self.hot = {}                             # name of a button -> Spring
        self.bars = [0.0] * BANDS
        self.fresh = [0.0] * BANDS
        self.drag, self.kind, self.key, self.away = None, 'volume', None, 0
        self.bare = False                         # above a fullscreen program: only the bulge, no line
        self.frames = kit.Frames(self, self.step)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point((x, y)))
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda g, _n, x, y: self.press(g.get_current_button(), x, y))
        click.connect('released', lambda *_: self.release())
        click.connect('unpaired-release', lambda *_: self.release())
        click.connect('cancel', lambda *_: self.release())
        self.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect('scroll', self.scroll)
        self.add_controller(wheel)
        self.rolled = 0.0
        self.window = self.make_window()
        self.room = kit.layer(shell.app, 'archipel-frame-room', 'tlr', 'TOP', zone=0)      # keeps the strip above the windows free
        self.room.set_default_size(-1, 1)
        LS.set_monitor(self.room, monitor)
        self.room.connect('map', lambda *_: GLib.idle_add(lambda: kit.region(self.room) or False))

    def make_window(self):
        w = kit.layer(self.shell.app, 'archipel-frame', 'tl', 'TOP')
        LS.set_monitor(w, self.monitor)
        w.set_child(self)
        w.connect('map', lambda *_: GLib.idle_add(self.mapped))
        return w

    def fit(self):
        g = self.monitor.get_geometry()
        k = round(self.monitor.get_scale() * 120) / 120
        # the exact size, which may be a fraction (1755.43), and a window of whole pixels that is no smaller: else all gets blurred
        self.W, self.H = round(g.width * k) / k, round(g.height * k) / k
        self.size = pix.whole(g.width, k), pix.whole(g.height, k)

    def do_measure(self, orientation, _for):
        n = self.size[orientation == Gtk.Orientation.VERTICAL]
        return n, n, -1, -1

    def mapped(self):
        self.key = None
        self.regions()
        self.frames.id and self.remove_tick_callback(self.frames.id)
        self.frames.id = 0
        self.wake()
        return False

    def show(self, on):
        self.on.t = 1.0 if on else 0.0
        if on:
            self.window.set_visible(True)
            self.room.set_visible(True)
        self.wake()

    def wake(self):
        if self.away:
            GLib.source_remove(self.away)
            self.away = 0
        self.frames.wake()

    # ------------------------------------------------------------------ where things are
    @property
    def side_y(self):
        return self.H * .40

    @property
    def music_x(self):
        return self.W * .42

    @property
    def notice_y(self):
        return self.H * .20

    def round(self, minute, d=EDGE / 2):
        """The place on the edge for a minute of the day."""
        w, h = self.W, self.H
        s = minute / 1440 * 2 * (w + h)
        if s < w:
            return s, d
        if s < w + h:
            return w - d, s - w
        if s < 2 * w + h:
            return 2 * w + h - s, h - d
        return d, 2 * (w + h) - s

    def zone(self):
        """What the pointer is on: the name of a bulge, 'dot:ID', 'edge' or None."""
        if self.at is None:
            return None
        x, y = self.at
        w, h, o = self.W, self.H, self.open
        if o['clock'].t and abs(x - w / 2) < 290 and y < 136 or abs(x - w / 2) < 68 and y < 27:
            return 'clock'
        if o['notice'].t and x > w - 376 and abs(y - self.notice_y) < self.tall.x / 2 + 6:
            return 'notice'
        if o['fan'].t and math.hypot(w - x, h - y) < 350:
            return 'fan'
        if o['music'].t and abs(x - self.music_x) < 316 and y > h - 122:
            return 'music'
        if o['side'].t and x < 92 and abs(y - self.side_y) < 172:
            return 'side'
        for e in self.facts.events:
            ex, ey = self.round(e['minute'])
            if math.hypot(x - ex, y - ey) < 20:
                return 'dot:' + e['id']
        if x > w - 100 and y > h - 10 or y > h - 100 and x > w - 10:
            return 'fan'
        if x < 10 and abs(y - self.side_y) < 165:
            return 'side'
        if y > h - 10 and abs(x - self.music_x) < 300:
            return 'music'
        return 'edge'

    def regions(self):
        """Where we take the pointer: the dark side of the line, and what is open. All else belongs to the windows."""
        o, w, h = self.open, self.W, self.H
        key = (w, h, self.bare, self.on.t, tuple(s.t for s in o.values()), self.tall.t)
        if key == self.key or not self.window.get_mapped():
            return
        self.key = key
        e, W2, H2 = EDGE, math.ceil(w), math.ceil(h)
        rows = [(0, 0, W2, e), (0, H2 - e, W2, e), (0, 0, e, H2), (W2 - e, 0, e, H2), (w / 2 - 66, 0, 132, 26)] if self.on.t and not self.bare else []
        if o['clock'].t:
            rows.append((w / 2 - 286, 0, 572, 132))
        if o['side'].t:
            rows.append((0, self.side_y - 168, 90, 336))
        if o['music'].t:
            rows.append((self.music_x - 312, h - 120, 624, 122))
        if o['notice'].t:
            rows.append((w - 372, self.notice_y - self.tall.t / 2, 374, self.tall.t))
        if o['fan'].t:
            rows += [(w - math.sqrt(max(0, 344 ** 2 - (344 - n * 43) ** 2)), h - 344 + n * 43, 346, 44) for n in range(8)]
        kit.region(self.window, *rows)

    # ------------------------------------------------------------------ what opens and closes
    def hold(self, name, seconds):
        self.holds[name] = max(self.holds.get(name, 0), time.monotonic() + seconds)
        self.wake()

    def decide(self, now):
        zone = self.zone() if self.on.t else None
        for name, s in self.open.items():
            here = zone == name or self.drag == name
            if here and not s.t:                          # not every pointer that passes by means it
                self.dwell.setdefault(name, now)
                here = now - self.dwell[name] > (.16 if name == 'clock' else .09)
            else:
                self.dwell.pop(name, None)
            if here and name != 'notice':
                self.holds[name] = max(self.holds.get(name, 0), now + .38)
            want = self.holds.get(name, 0) > now
            if name == 'notice':
                want = bool(self.shell.notices) and self.shell.home is self
            want = want and bool(self.on.t)
            if want and not s.t:
                if name in ('side', 'notice') and not self.bare and self.covered():
                    self.bare = True
                    LS.set_layer(self.window, LS.Layer.OVERLAY)
                self.opened(name)
            elif not want and s.t:
                self.closed(name)
            s.t = 1.0 if want else 0.0
        if self.bare and not any(s.t or s.x > .01 for s in self.open.values()):
            self.bare = False
            LS.set_layer(self.window, LS.Layer.TOP)
        for e in self.facts.events:
            d = self.dots.setdefault(e['id'], Spring(0, 20, .68))
            here = zone == 'dot:' + e['id'] and not self.open['fan'].t
            if here:
                self.holds[e['id']] = now + .25
            d.t = 1.0 if self.holds.get(e['id'], 0) > now else 0.0
        for i in [i for i in self.dots if not any(e['id'] == i for e in self.facts.events)]:
            del self.dots[i]
        # the line leans towards the pointer
        if zone is not None and self.at is not None:
            x, y = self.at
            w, h = self.W, self.H
            k = min((x, 'l'), (w - x, 'r'), (y, 't'), (h - y, 'b'))
            tx, ty = {'l': (0, y), 'r': (w, y), 't': (x, 0), 'b': (x, h)}[k[1]]
            if self.near.x < .05:
                self.nx.snap(tx)
                self.ny.snap(ty)
            self.nx.t, self.ny.t = tx, ty
        self.near.t = 1.0 if zone == 'edge' or zone and not zone.startswith('dot') and not self.open.get(zone, self.near).t else 0.0

    def covered(self):
        """Does a fullscreen program lie above us?"""
        space = next((s for s in facts.niri('Workspaces') or () if s.get('output') == self.monitor.get_connector() and s.get('is_active')), {})
        for w in facts.niri('Windows') or ():
            size = (w.get('layout') or {}).get('window_size') or (0, 0)
            if w.get('id') == space.get('active_window_id'):
                return size[0] >= self.W - 1.5 and size[1] >= self.H - 1.5
        return False

    def opened(self, name):
        if name == 'side' and self.kind == 'volume':
            self.level.snap(self.facts.volume)
        if name == 'music':
            self.facts.watch(True)
            self.shell.listen(self, True)
        if name == 'fan':
            apps = self.facts.programs()
            self.chosen = min(self.chosen, max(0, len(apps) - 1))
            self.turn.snap(self.chosen)

    def closed(self, name):
        if name == 'music':
            self.shell.listen(self, False)

    # ------------------------------------------------------------------ frames
    def springs(self):
        yield from (self.on, self.level, self.quiet, self.lamp, self.turn, self.near, self.nx, self.ny, self.tall, self.bump)
        yield from self.open.values()
        yield from self.dots.values()
        yield from self.hot.values()

    def step(self, dt):
        now = time.monotonic()
        self.decide(now)
        side = self.kind == 'brightness'
        self.level.t = (self.facts.light or 0) if side else self.facts.volume
        self.quiet.t, self.lamp.t = float(self.facts.muted and not side), float(side)
        self.turn.t = float(self.chosen)
        n = self.shell.notices[0] if self.shell.notices else None
        if n is not None and self.shell.home is self:
            self.tall.t = self.notice_height(n)
            if n.left is not None and self.zone() != 'notice':
                n.left -= dt
                if n.left <= 0:
                    self.shell.done(n, 'timeout')
        under = self.button()
        for name in {*self.hot, under} - {None}:
            self.hot.setdefault(name, Spring(0, 22, .8)).t = 1.0 if name == under else 0.0
        for s in self.springs():
            s.step(dt)
        for k in [k for k, s in self.hot.items() if s.settled and not s.t]:
            del self.hot[k]
        lively = False
        if self.open['music'].x > .01:
            for i, v in enumerate(self.fresh):
                v = math.sqrt(max(0, v)) if self.facts.music.get('playing') else 0
                self.bars[i] += (v - self.bars[i]) * (1 - math.exp(-dt / (.05 if v > self.bars[i] else .16)))
            lively = bool(self.facts.music.get('playing')) or max(self.bars) > .01
        self.regions()
        zone = round(ROOM * clamp(self.on.x))
        if LS.get_exclusive_zone(self.room) != zone:
            LS.set_exclusive_zone(self.room, zone)
            self.room.queue_draw()
        self.queue_draw()
        busy = lively or self.dwell or not all(s.settled for s in self.springs())
        if not busy:                                      # nothing moves while it is looked at: look again when something may end
            waits = [t - now for t in self.holds.values() if t > now]
            if n is not None and self.shell.home is self and n.left is not None:
                waits.append(min(n.left, .5))
            if waits:
                self.away = GLib.timeout_add(int(max(.03, min(waits)) * 1000) + 5, self.read_on, time.monotonic())
        if busy:
            return True
        if not self.on.t:
            self.window.set_visible(False)
            self.room.set_visible(False)
            self.shell.hidden()
        elif self.liquid:
            self.liquid.trim()
        return False

    def read_on(self, since):
        self.away = 0
        n = self.shell.notices[0] if self.shell.notices else None
        if n is not None and self.shell.home is self and n.left is not None and self.zone() != 'notice':
            n.left -= time.monotonic() - since
            if n.left <= 0:
                self.shell.done(n, 'timeout')
        self.wake()
        return False

    # ------------------------------------------------------------------ the pointer
    def point(self, at):
        self.at = at
        if self.drag == 'side' and at:
            self.set_level(at[1])
        self.wake()

    def set_level(self, y):
        v = clamp((self.side_y + 92 - y) / 196)
        if self.kind == 'volume':
            self.facts.set_volume(v)

    def button(self):
        """The name of the button below the pointer."""
        if self.at is None:
            return None
        x, y = self.at
        zone = self.zone()
        if zone == 'clock' and self.open['clock'].t:
            if y > 58 and x > self.W / 2 - 46:
                i = int((x - self.W / 2 + 46) // 45)
                return 'door:%d' % i if 0 <= i < len(DOORS) else None
            return 'time' if x < self.W / 2 - 50 else None
        if zone == 'music' and self.open['music'].t:
            left = self.music_x - 290
            if y < self.H - 62 and x > left + 420:
                return ('Previous', 'PlayPause', 'Next')[int(clamp((x - left - 424) / 156, 0, .99) * 3)]
            return 'seek' if y > self.H - 56 and x > left + 96 else 'record'
        if zone == 'fan' and self.open['fan'].t:
            for i, _a in enumerate(self.facts.programs()):
                ax, ay, seen = self.fan_place(i)
                if seen > .4 and math.hypot(x - ax, y - ay) < 34:
                    return 'app:%d' % i
            return 'all' if math.hypot(self.W - x, self.H - y) < 200 else None
        if zone == 'notice':
            n = self.shell.notices[0] if self.shell.notices else None
            for i, (bx, by, bw, bh) in enumerate(self.notice_buttons(n) if n else ()):
                if bx <= x < bx + bw and by <= y < by + bh:
                    return 'act:%d' % i
            return 'notice'
        if zone == 'side' and self.open['side'].t:
            return 'mute' if y > self.side_y + 104 else 'level'
        return zone if zone and zone.startswith('dot:') else None

    def press(self, but, x, y):
        self.at = (x, y)
        b, f = self.button(), self.facts
        zone = self.zone()
        if b is None:
            if zone == 'edge' and x > self.W - 12 and y < self.H * .5:
                facts.tell_notices(0, 'ToggleCenter')
            elif zone == 'side':
                self.hold('side', .8)
            return self.wake()
        self.hot.setdefault(b, Spring(0, 22, .8)).x = 1.7
        if b == 'time':
            facts.ask_bar('act clock')
            self.shut('clock')
        elif b.startswith('door:'):
            name = DOORS[int(b[5:])][0]
            if name == 'say':
                facts.threading.Thread(target=kit.tell, args=('say', dict(toggle=True), kit.ROOT / 'islands/say/say_island.py'), daemon=True).start()
            else:
                facts.ask_bar('menu power' if name == 'power' else 'act ' + name)
            self.shut('clock')
        elif b.startswith('dot:'):
            facts.ask_bar('act agenda')
        elif b in ('Previous', 'PlayPause', 'Next'):
            f.play(b)
        elif b == 'seek' and f.music.get('length'):
            f.play(clamp((x - self.music_x + 194) / 484) * f.music['length'])
        elif b == 'record':
            facts.ask_bar('act media')
            self.shut('music')
        elif b == 'all':
            kit.tell('launcher', dict(toggle=True), kit.ROOT / 'islands/launcher/launcher_island.py', .2)
            self.shut('fan')
        elif b.startswith('app:'):
            i = int(b[4:])
            self.chosen = i
            GLib.timeout_add(90, lambda: (f.start(f.programs()[i]), self.shut('fan')) and False)
        elif b == 'mute':
            f.mute()
        elif b == 'level':
            self.drag = 'side'
            self.set_level(y)
        elif b.startswith('act:') or b == 'notice':
            n = self.shell.notices[0]
            if but != 1:
                self.shell.done(n, 'closed')
            elif b == 'notice':
                self.shell.done(n, 'action:default' if any(k == 'default' for k, _v in n.actions) else 'closed')
            else:
                self.shell.done(n, 'action:' + n.buttons()[int(b[4:])][0])
        self.wake()

    def shut(self, name):
        self.at = None
        self.holds[name] = 0
        self.dwell.pop(name, None)
        self.wake()

    def release(self):
        self.drag = None
        self.wake()

    def scroll(self, controller, dx, dy):
        smooth = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        self.rolled += (dy if abs(dy) >= abs(dx) else dx) / (22.0 if smooth else 1.0)
        steps = int(self.rolled)
        self.rolled -= steps
        zone = self.zone()
        if not steps:
            return True
        if zone == 'fan':
            most = len(self.facts.programs()) - 1
            self.chosen = max(0, min(most, self.chosen + steps))
            self.hold('fan', .6)
        elif zone == 'music':
            self.facts.play('Next' if steps > 0 else 'Previous') if not smooth else None
        elif zone == 'side':
            self.kind = 'volume'
            if not 0 < self.facts.volume - steps * .04 < 1:
                self.bump.v = -120 if steps > 0 else 120
            self.facts.set_volume(self.facts.volume - steps * (.02 if smooth else .04))
            self.hold('side', .9)
        elif zone == 'edge':
            facts.niri(dict(Action={'FocusColumnRight' if steps > 0 else 'FocusColumnLeft': {}}))
        self.wake()
        return True

    # ------------------------------------------------------------------ drawing
    def bulges(self):
        """The boxes that melt with the edge: (middle x, middle y, width, height, radius, softness)."""
        o, w, h, out = self.open, self.W, self.H, []
        away = 1 - clamp(self.on.x)

        def put(k, x, y, bw, bh, r, soft, dx, dy, deep):
            if k > .004:
                m = (1 - k) * (deep + soft * .5)
                out.append((x + dx * m, y + dy * m, bw, bh, r, soft))
        c = o['clock'].x
        cw, ch = lerp(118, 560, c), lerp(26, 126, c)
        put(0 if self.bare else 1 - away, w / 2, ch - 90, cw, 180, lerp(14, 44, clamp(c)), lerp(26, 60, clamp(c)), 0, -1, 40 + ch)
        put(o['side'].x, 82 - 90, self.side_y + self.bump.x, 180, 316, 48, 70, -1, 0, 84)
        put(o['music'].x, self.music_x, h - 112 + 100, 612, 200, 52, 78, 0, 1, 114)
        put(o['notice'].x, w - 366 + 210, self.notice_y, 420, self.tall.x, 44, 66, 1, 0, 368)
        k = o['fan'].x
        if k > .004:
            out.append((w + (1 - k) * 270, h + (1 - k) * 270, 680, 680, 340, 84))
        for e in self.facts.events:
            d = self.dots.get(e['id'])
            if d is not None and d.x > .01:
                x, y = self.round(e['minute'], 0)
                out.append((x, y, 48 * d.x + 12, 48 * d.x + 12, 24 * d.x + 6, 34))
        if self.near.x > .01 and not self.bare:
            r = 24.0
            m = (1 - self.near.x) * 40 + 10
            x, y = self.nx.x, self.ny.x
            dx = -1 if x < 1 else 1 if x > w - 1 else 0
            dy = 0 if dx else -1 if y < 1 else 1
            out.append((x + dx * m, y + dy * m, 2 * r, 2 * r, r, 40))
        return out

    def do_snapshot(self, s):
        try:
            self.paint(s)
        except Exception:
            kit.report('frame')
            self.shell.failed()

    def paint(self, s):
        on = clamp(self.on.x)
        if on < .004:
            return
        if self.liquid is None:
            self.liquid = Liquid(self.window.get_surface(), (self.W, self.H))
        self.liquid.resized((self.W, self.H))
        lit = max([o.x for o in self.open.values()] + [0])
        t = self.liquid.picture(-40 if self.bare else lerp(-30, EDGE, self.on.x), .55 + .45 * clamp(lit), self.bulges())
        k = self.liquid.scale
        s.append_texture(t, rect(0, 0, t.get_width() / k, t.get_height() / k))
        s.push_opacity(on)
        if not self.bare:
            self.ring(s)
        for name, call in (('clock', self.draw_clock), ('side', self.draw_side), ('music', self.draw_music), ('notice', self.draw_notice), ('fan', self.draw_fan)):
            a = self.open[name].x
            if not self.bare if name == 'clock' else a > .02:
                call(s, a)
        self.draw_labels(s)
        s.pop()

    # --- small helpers
    def text(self, text, size, weight=500, width=0, font=FONT, lines=1):
        key = (text, size, weight, width, font, lines)
        hit = self.layouts.get(key)
        if hit is None:
            lay = self.create_pango_layout(text)
            f = Pango.FontDescription(font)
            f.set_absolute_size(size * Pango.SCALE)
            f.set_weight(Pango.Weight(weight))
            lay.set_font_description(f)
            if width:
                lay.set_width(int(width * Pango.SCALE))
                lay.set_wrap(Pango.WrapMode.WORD_CHAR)
                lay.set_height(-lines)
                lay.set_ellipsize(Pango.EllipsizeMode.END)
            if len(self.layouts) > 160:
                self.layouts.clear()
            hit = self.layouts[key] = (lay, *lay.get_pixel_size())
        return hit

    def put(self, s, hit, x, y, c, scale=1.0):
        s.save()
        s.translate(Graphene.Point().init(x, y))
        if scale != 1:
            s.scale(scale, scale)
        s.append_layout(hit[0], c)
        s.restore()

    @staticmethod
    def pill(s, x, y, w, h, r, c):
        if w <= 0 or h <= 0:
            return
        box = Gsk.RoundedRect()
        box.init_from_rect(rect(x, y, w, h), min(r, w / 2, h / 2))
        s.push_rounded_clip(box)
        s.append_color(c, rect(x, y, w, h))
        s.pop()

    def spot(self, s, x, y, r, c):
        self.pill(s, x - r, y - r, 2 * r, 2 * r, r, c)

    def icon(self, s, path, x, y, size, c, line=1.9, fill=False):
        """A drawing from a field of 24 x 24, its middle at x, y."""
        p = _paths.get(path)
        if p is None:
            p = _paths[path] = Gsk.Path.parse(path)
        k = size / 24
        s.save()
        s.translate(Graphene.Point().init(x - size / 2, y - size / 2))
        s.scale(k, k)
        if fill:
            s.append_fill(p, Gsk.FillRule.WINDING, c)
        stroke = Gsk.Stroke.new(line if not fill else 1.6)
        stroke.set_line_cap(Gsk.LineCap.ROUND)
        stroke.set_line_join(Gsk.LineJoin.ROUND)
        s.append_stroke(p, stroke, c)
        s.restore()

    def image(self, s, picture, x, y, size, r):
        box = Gsk.RoundedRect()
        box.init_from_rect(rect(x, y, size, size), r)
        s.push_rounded_clip(box)
        if isinstance(picture, Gdk.Texture):
            w, h = picture.get_width(), picture.get_height()
            k = size / max(1, min(w, h))
            s.append_scaled_texture(picture, Gsk.ScalingFilter.TRILINEAR, rect(x + (size - w * k) / 2, y + (size - h * k) / 2, w * k, h * k))
        else:
            s.save()
            s.translate(Graphene.Point().init(x, y))
            picture.snapshot(s, size, size)
            s.restore()
        s.pop()

    def picture(self, *names):
        """A texture or an icon for the first name that means something: a file, the name of an icon, a Gio.Icon."""
        for name in names:
            if not name:
                continue
            key = name if isinstance(name, str) else name.to_string()
            if key in self.pictures:
                return self.pictures[key]
            theme, k, got = Gtk.IconTheme.get_for_display(self.get_display()), math.ceil(self.monitor.get_scale()), None
            if isinstance(name, str):
                path = name[7:] if name.startswith('file://') else name
                if path.startswith('/'):
                    try:
                        got = Gdk.Texture.new_for_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 160, 160, True))
                    except GLib.Error:
                        continue
                elif theme.has_icon(name):
                    got = theme.lookup_icon(name, None, 48, k, Gtk.TextDirection.NONE, 0)
            else:
                got = theme.lookup_by_gicon(name, 48, k, Gtk.TextDirection.NONE, 0)
            if got is not None:
                if not (isinstance(name, str) and '/notice-' in name):          # those files are written over
                    if len(self.pictures) > 24:
                        self.pictures.clear()
                    self.pictures[key] = got
                return got
        return None

    def fade(self, s, k, dx, dy):
        """What is in a bulge comes with it. Ends with two pops."""
        s.push_opacity(clamp(k * 1.7 - .6))
        s.save()
        s.translate(Graphene.Point().init(dx * (1 - k), dy * (1 - k)))

    @staticmethod
    def faded(s):
        s.restore()
        s.pop()

    # --- the parts
    def ring(self, s):
        for h in range(24):
            x, y = self.round(h * 60)
            self.spot(s, x, y, 1.7 if h % 6 == 0 else 1.0, color(GREY, .55 if h % 6 == 0 else .32))
        t = time.localtime()
        for e in self.facts.events:
            x, y = self.round(e['minute'])
            d = self.dots.get(e['id'])
            self.spot(s, x, y, 3.2 + 1.6 * (d.x if d else 0), color(e['color'], .35 if e['done'] or e['until'] < time.time() else 1))
        x, y = self.round(t.tm_hour * 60 + t.tm_min)
        if not (y < EDGE and abs(x - self.W / 2) < 62):             # the time itself is there
            self.spot(s, x, y, 7, color(GREY, .22))
            self.spot(s, x, y, 3.4, color(GREY))

    def draw_labels(self, s):
        for e in self.facts.events:
            d = self.dots.get(e['id'])
            if d is None or d.x < .02:
                continue
            x, y = self.round(e['minute'], 0)
            hit = self.text('%02d:%02d  %s' % (e['minute'] // 60, e['minute'] % 60, e['title'][:26]), 14, 700)
            w, h, k = hit[1] + 28, 32, d.x
            if x < 1 or x > self.W - 1:
                bx, by = (30 if x < 1 else self.W - 30 - w), clamp(y - h / 2, 14, self.H - h - 14)
                dx, dy = (-30 if x < 1 else 30), 0
            else:
                bx, by = clamp(x - w / 2, 14, self.W - w - 14), (30 if y < 1 else self.H - 30 - h)
                dx, dy = 0, (-30 if y < 1 else 30)
            self.fade(s, k, dx, dy)
            self.pill(s, bx, by, w, h, h / 2, color(e['color']))
            self.put(s, hit, bx + 14, by + (h - hit[2]) / 2, color('#14111f'))
            self.faded(s)

    def draw_clock(self, s, a):
        k, w = clamp(a), self.W
        hit = self.text(time.strftime('%H:%M'), 60, 800, font=DIGITS)
        size = lerp(17 / 60, 1, a)
        x = lerp(w / 2 - hit[1] * size / 2, w / 2 - 250, a)
        self.put(s, hit, x, lerp(12.5 - hit[2] * size / 2, 20, a), color(GREY), size)
        if a < .02:
            return
        self.fade(s, a, 0, -40)
        t, f = time.localtime(), self.facts
        words = ['%d月%d日 周%s' % (t.tm_mon, t.tm_mday, '一二三四五六日'[t.tm_wday]), f.weather()]
        battery = f.battery()
        if battery:
            words.append('%s %d%%' % ('充电中' if battery[1] else '电量', battery[0]))
        self.put(s, self.text('    '.join(v for v in words if v), 15, 600), w / 2 - 43, 24, color(GREY, .92))
        for i, (_n, title, path) in enumerate(DOORS):
            hot = self.hot.get('door:%d' % i)
            hot = clamp(hot.x, 0, 1.4) if hot else 0.0
            cx = w / 2 - 46 + 22.5 + i * 45
            self.pill(s, cx - 20.5, 55, 41, 56, 14, color(GREY, .07 + .12 * hot))
            self.icon(s, path, cx, 75 - 1.5 * hot, 21, color(GREY, .85 + .15 * hot))
            lay = self.text(title, 11, 600)
            self.put(s, lay, cx - lay[1] / 2, 90, color(GREY, .6 + .4 * hot))
        self.faded(s)

    def draw_side(self, s, a):
        self.fade(s, a, -84, 0)
        x, y = 42, self.side_y + self.bump.x
        top, tall = y - 126, 218
        v, lamp = clamp(self.level.x), clamp(self.lamp.x)
        tone = PINK if lamp < .5 else '#ffc24d'
        dim = lerp(1, .4, clamp(self.quiet.x))
        self.pill(s, x - 12, top, 24, tall, 12, color(GREY, .13))
        fill = 24 + (tall - 24) * v
        self.pill(s, x - 12, top + tall - fill, 24, fill, 12, color(tone, dim))
        hot = self.hot.get('level')
        self.spot(s, x, top + tall - fill + 12, 9 + 2 * (clamp(hot.x, 0, 1.4) if hot else 0), color(GREY))
        n = self.text('%d' % round(self.level.x * 100), 21, 800, font=DIGITS)
        self.put(s, n, x - n[1] / 2, top + tall + 5, color(GREY, dim))
        cy = top + tall + 45
        if lamp > .5:
            self.icon(s, SUN, x, cy, 19, color(GREY, .9), 2)
        else:
            self.icon(s, SPEAKER, x, cy, 19, color(GREY, .9), 2, True)
            self.icon(s, CROSS if self.facts.muted else WAVES, x, cy, 19, color(GREY, .9), 2)
        self.faded(s)

    def draw_music(self, s, a):
        m, f = self.facts.music, self.facts
        self.fade(s, a, 0, 110)
        x, y = self.music_x - 290, self.H - 102
        art = m and self.picture(f.cover())
        if art:
            self.image(s, art, x, y, 84, 20)
        else:
            self.pill(s, x, y, 84, 84, 20, color(PINK, .22))
            self.icon(s, 'M9 18a2.600 2.600 0 1 1-.1 0M9 17.500V6l9-2v11M16 16a2.600 2.600 0 1 1-.1 0', x + 42, y + 41, 38, color(PINK), 1.8)
        tx = x + 100
        if not m:
            self.put(s, self.text('没有在放的音乐', 21, 700), tx, y + 16, color(GREY))
            self.put(s, self.text('点这里打开音乐岛', 13), tx, y + 50, color(GREY, .6))
            return self.faded(s)
        title = self.text(m['title'], 21, 800, 308)
        self.put(s, title, tx, y - 5, color(GREY))
        self.put(s, self.text(m['artist'] or ' ', 13, 500, 308), tx, y + 25, color(GREY, .62))
        for i, (name, path) in enumerate((('Previous', BACK), ('PlayPause', PAUSE if m['playing'] else PLAY), ('Next', NEXT))):
            hot = self.hot.get(name)
            hot = clamp(hot.x, 0, 1.6) if hot else 0.0
            cx = x + 450 + i * 52
            if hot > .01:
                self.spot(s, cx, y + 17, 21, color(GREY, .14 * hot))
            self.icon(s, path, cx, y + 17, (30 if i == 1 else 25) * (1 + .1 * hot), color(GREY), fill=True)
        at, wide = f.position() / m['length'] if m['length'] else 0, 484 / BANDS
        for i, v in enumerate(self.bars):
            h = 4 + 30 * clamp(v)
            self.pill(s, tx - 4 + i * wide, y + 66 - h / 2, 5.5, h, 2.75, color(GREY, 1 if (i + .5) / BANDS <= at else .26))
        self.faded(s)

    def notice_height(self, n):
        body = self.text(n.body, 14, 500, 262, lines=2)[2] if n.body else 0
        return max(92, 24 + 25 + (body + 4 if body else 0) + (42 if n.buttons() else 0) + 22)

    def notice_buttons(self, n):
        out, x = [], self.W - 268
        y = self.notice_y + self.tall.t / 2 - 50
        for _k, title in n.buttons():
            w = min(120, self.text(title, 13, 700, 0)[1] + 26)
            out.append((x, y, w, 30))
            x += w + 8
        return out

    def draw_notice(self, s, a):
        n = self.shell.notices[0] if self.shell.notices else self.shell.last
        if n is None:
            return
        self.fade(s, a, 366, 0)
        x, y = self.W - 344, self.notice_y - self.tall.x / 2 + 20
        if n.picture is None:
            app = facts.Gio.DesktopAppInfo
            infos = []
            for d in (n.desktop, n.app, n.app.lower()):
                try:
                    infos.append(app.new(d.removesuffix('.desktop') + '.desktop').get_icon() if d else None)
                except TypeError:
                    pass
            n.picture = self.picture(n.icon, *infos, n.app.lower()) or False
        if n.picture:
            self.image(s, n.picture, x, y + 1, 54, 14)
        else:
            self.pill(s, x, y + 1, 54, 54, 16, color(PINK, .22))
            self.icon(s, DOORS[1][2], x + 27, y + 28, 27, color(PINK), 1.9)
        tx = x + 72
        self.put(s, self.text(n.title or n.app, 17, 800, 236 if len(self.shell.notices) > 1 else 262), tx, y - 3, color('#ff8a8a' if n.urgent else GREY))
        if n.body:
            self.put(s, self.text(n.body, 14, 500, 262, lines=2), tx, y + 25, color(GREY, .74))
        elif n.title and n.app:
            self.put(s, self.text(n.app, 13, 500, 262), tx, y + 26, color(GREY, .55))
        for i, ((bx, by, bw, bh), (_k, title)) in enumerate(zip(self.notice_buttons(n), n.buttons())):
            hot = self.hot.get('act:%d' % i)
            self.pill(s, bx, by, bw, bh, 15, color(GREY, .13 + .14 * (clamp(hot.x) if hot else 0)))
            lay = self.text(title, 13, 700, bw - 20)
            self.put(s, lay, bx + (bw - lay[1]) / 2, by + (bh - lay[2]) / 2, color(GREY))
        if len(self.shell.notices) > 1:
            more = self.text('+%d' % (len(self.shell.notices) - 1), 12, 800, font=DIGITS)
            self.pill(s, self.W - 22 - more[1] - 12, y - 1, more[1] + 14, 20, 10, color(PINK))
            self.put(s, more, self.W - 22 - more[1] - 5, y + 9 - more[2] / 2, color('#1a0a14'))
        self.faded(s)

    def fan_place(self, i):
        """(x, y, how much of it is to be seen) of a program on the fan; the chosen one is in the middle."""
        most = len(self.facts.programs()) - 1
        middle = 45 if most > 3 else 45 + (self.turn.x - most / 2) * 18      # a few stay where they are
        a = middle + (i - self.turn.x) * 18
        seen = clamp((a - 2) / 9) * clamp((88 - a) / 9)
        r = math.radians(a)
        return self.W - 280 * math.cos(r), self.H - 280 * math.sin(r), seen

    def draw_fan(self, s, a):
        apps = self.facts.programs()
        self.fade(s, a, 220, 220)
        for i, info in enumerate(apps):
            x, y, seen = self.fan_place(i)
            if seen < .02:
                continue
            k = clamp(1 - abs(self.turn.x - i))
            hot = self.hot.get('app:%d' % i)
            r = (28 + 9 * k + 2.5 * (clamp(hot.x, 0, 1.7) if hot else 0)) * lerp(.7, 1, seen)
            self.spot(s, x, y, r, color(GREY, (.08 + .10 * k) * seen))
            p = self.picture(info.get_icon()) if info.get_icon() else None
            if p:
                size = r * 1.24
                s.push_opacity(seen)
                s.save()
                s.translate(Graphene.Point().init(x - size / 2, y - size / 2))
                p.snapshot(s, size, size) if not isinstance(p, Gdk.Texture) else s.append_texture(p, rect(0, 0, size, size))
                s.restore()
                s.pop()
        if apps:
            hot = self.button_app()
            name = self.text(facts.name_of(apps[hot if hot is not None else min(self.chosen, len(apps) - 1)]), 22, 800, 200)
            lay = name[0]
            lay.set_alignment(Pango.Alignment.RIGHT)
            self.put(s, name, self.W - 24 - 200, self.H - 82, color(GREY))
        glow = self.hot.get('all')
        more = self.text('搜全部', 13, 600)
        self.put(s, more, self.W - 24 - more[1], self.H - 44, color(GREY, .6 + .4 * (clamp(glow.x) if glow else 0)))
        self.icon(s, 'M10.500 4a6.500 6.500 0 1 0 .1 0M15.500 15.500L20 20', self.W - 36 - more[1], self.H - 44 + more[2] / 2, 14, color(GREY, .7), 2.4)
        self.faded(s)

    def button_app(self):
        b = self.button()
        return int(b[4:]) if b and b.startswith('app:') else None

    def stop(self):
        for w in (self.window, self.room):
            w.destroy()


class Shell:
    def __init__(self, app):
        self.app, self.frames, self.notices, self.last, self.home = app, {}, [], None, None
        self.trouble, self.leaving = 0, False
        self.facts = facts.Facts(self.changed)
        self.display = Gdk.Display.get_default()
        self.monitors = self.display.get_monitors()
        self.monitors.connect('items-changed', lambda *_: GLib.timeout_add(200, self.sync))
        self.sync()
        self.listener = kit.Listener('frame', self.heard)
        on_change(Path.home() / '.config/archipel/settings.json', self.wanted, 5000)
        GLib.timeout_add_seconds(10, self.guard)
        self.minute()

    def sync(self):
        here = {m.get_connector() or 'default': m for m in self.monitors}
        for name in [n for n in self.frames if n not in here]:
            self.frames.pop(name).stop()
        for name, m in here.items():
            if name not in self.frames:
                self.frames[name] = f = Frame(self, m)
                f.show(not (kit.RUN / 'hidden').exists() and not self.leaving)
                m.connect('notify', lambda _m, _p, f=f: GLib.idle_add(self.refit, f))
        if self.home not in self.frames.values():
            self.home = next(iter(self.frames.values()), None)
        return False

    def refit(self, f):
        size = f.size
        f.fit()
        f.key = None
        if size != f.size:
            f.queue_resize()
        f.wake()
        return False

    def wanted(self):
        """Switched off in the settings: the line leaves, then we do."""
        if not framed() and not self.leaving:
            self.leaving = True
            for f in self.frames.values():
                f.show(False)
            GLib.timeout_add(900, self.app.quit)

    def hidden(self):
        if self.leaving:
            GLib.idle_add(self.app.quit)

    def failed(self):
        """A frame that cannot draw must not stand in the bar's way (services/helpers.py shows the bar then)."""
        self.trouble += 1
        if self.trouble > 20:
            sys.stderr.write('frame: cannot draw, see frame-error.txt\n')
            GLib.idle_add(self.app.quit)

    def guard(self):
        """Whatever goes wrong: we never take the computer's memory. The service starts us anew, or shows the bar."""
        mb = held()
        if mb > 700 + 400 * len(self.frames):
            note('ended itself, it held %d MB of graphics memory' % mb)
            sys.stderr.flush()
            __import__('os')._exit(3)
        return True

    def minute(self):
        for f in self.frames.values():
            f.queue_draw()
        if time.localtime().tm_min == 0:
            self.facts.look_at_events()
        GLib.timeout_add(int((60 - time.time() % 60) * 1000) + 40, lambda: self.minute() or False)

    def now(self):
        """The screen that is being worked on."""
        name = (facts.niri('FocusedOutput') or {}).get('name')
        return self.frames.get(name) or self.home

    # ------------------------------------------------------------------ news
    def changed(self, what):
        if what in ('volume', 'brightness'):
            f = next((f for f in self.frames.values() if f.zone() == 'side'), None) or (self.now() if len(self.frames) > 1 else self.home)
            if f is not None:
                if what == 'brightness' and not f.open['side'].t:
                    f.level.snap(self.facts.light)
                    f.lamp.snap(1)
                f.kind = what
                f.hold('side', kit.option('osd.seconds', 1.4))
        else:
            for f in self.frames.values():
                f.wake()

    def listen(self, frame, on):
        def got(bands):
            frame.fresh = bands
            frame.wake()
        spectrum.want(frame, BANDS if on else 0, got)
        if not on and not any(f.open['music'].t for f in self.frames.values() if f is not frame):
            self.facts.watch(False)

    def heard(self, d):
        if 'show' in d:
            for f in self.frames.values():
                f.show(bool(d['show']))
        if 'notice' in d:
            n = Notice(d['notice'])
            old = next((o for o in self.notices if o.id == n.id), None)
            if not self.notices:
                self.home = self.now() or self.home
            if old is not None:
                self.notices[self.notices.index(old)] = n
            else:
                self.notices.insert(0, n)
            del self.notices[12:]
            self.wake()
        if 'close' in d:
            self.drop(next((n for n in self.notices if n.id == d['close']), None))
        if d.get('clear'):
            self.last, self.notices = (self.notices or [self.last])[0], []
            self.wake()
        if d.get('open') and self.home:                       # for a key: {"open": "music"}
            f = self.now()
            if d['open'] in f.open:
                f.hold(d['open'], float(d.get('seconds', 3)))

    def drop(self, n):
        if n in self.notices:
            self.last = n
            self.notices.remove(n)
            self.wake()

    def done(self, n, what):
        self.drop(n)
        facts.tell_notices(n.id, what)

    def wake(self):
        for f in self.frames.values():
            f.wake()


if __name__ == '__main__':
    if framed():
        kit.run_app('frame', Shell)
