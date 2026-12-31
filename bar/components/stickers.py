"""The bar as a row of stickers (bar.face = "stickers"): no capsules and no ground, every thing is a drawing with a thick edge.

Each class stands in for the component of the same place in the layout, like those of words.py, and keeps what that does on a
click, on the wheel and as a tooltip. What happens is acted out: the ghost brings the next song, the last of the friends
rings the bell, and whatever is chosen makes the whole row hop. How things are drawn and how they move is in ../stickers.py.
"""
import json
import math
import random
import subprocess
import threading
import time
from pathlib import Path

from gi.repository import GLib, Gio, Gtk

import grok_faces as G
import spectrum
import stickers as K
from components.agenda import Agenda
from components.base import CanvasComponent, Component, command_file, ensure_island, spawn, spawn_once
from components.battery import Battery
from components.bell import Bell
from components.clock import Clock
from components.grok import tell
from components.media import Media
from components.record import Record
from components.ruler import Ruler
from components.status import Status
from components.tray import Tray
from components.words import Wordy
from draw import point, rect, rgba, rounded
from live import vol
from motion import Spring
from settings import HERE, STATE, read_json
from stickers import (CREAM, DIM, GREY, HIGH, MID, MINT, NAVY, ORANGE, PINK, RED, SKY, VIOLET, WHITE, YELLOW, Body, Word, clamp, ease,
                      letter, mix, sign)

CALM = 60                                                  # pictures a second for what goes on by itself, on fast screens too
APPS = 7                                                   # icons in the middle


class Sticky(Wordy):
    """What they have in common. Goes before the class it stands in for."""
    pace = CALM
    middle = False                                         # its places count from its middle, not from its left edge

    def __init__(self, name, bar):
        self.bar = bar
        self.bodies, self.gone, self.tasks, self.timers = [], [], [], set()
        self.wide, self.pointer, self.fresh = Spring(0, 17, .86), None, True
        self.steps = [0, 0]                                # pictures at the pace of the screen, and at the calm one (archipel status)
        self.calm, self.slot, self.movers = False, 0, []   # movers: other things with a step(dt) that says whether they move
        self._calm_id, self._calm_last, self._calm_paused = 0, None, False
        super().__init__(name, bar)
        self.wide.snap(self.wide.t)
        self.fresh = False

    # --- its stickers
    def add(self, body):
        self.bodies.append(body)
        return body

    def drop(self, body, how=None):
        """It leaves: shrinks away, or is thrown off the bar."""
        if body in self.bodies:
            self.bodies.remove(body)
            self.gone.append(body)
            body.wait = 0
            if how == 'rise':
                body.rise()
            elif how == 'toss':
                body.toss(random.uniform(-60, 60), -random.uniform(150, 240))
            elif how:
                body.toss(*how)
            else:
                body.shrink()

    def after(self, seconds, call, kind=''):
        """Later in the same movement."""
        self.tasks.append((time.monotonic() + seconds, kind, call))
        self.move_on()

    def later(self, ms, call):
        """Much later: nothing is drawn until then."""
        def run():
            self.timers.discard(key[0])
            call()
            return False
        key = [GLib.timeout_add(ms, run)]
        self.timers.add(key[0])

    def shiver(self, x):
        for b in self.bodies:
            d = abs(self.x + self.origin() + b.x.x - x)
            if d > 4:
                self.after(.04 + d / 1500, lambda b=b, d=d: b.kick(120 * math.exp(-d / 900) + 30))

    def glow(self, x, *more):
        self.bar.stage.glow(self.x + self.origin() + x, *more)

    def lamps(self):
        """While the lights are always on: (x, colour, half its width, how bright)."""
        return ()

    def place(self):
        """Give everything its place, and wide.t the whole width."""

    def origin(self):
        return self.wide.x / 2 if self.middle else 0.0

    def width(self):
        return self.wide.x if self.wide.x > 1 else 0

    # --- motion
    def lively(self):
        """Is it moving by itself, with the music?"""
        return False

    def live(self, now, dt):
        """What it does by itself, before each picture."""

    def queue_paint(self):
        if getattr(self, 'isolated', False):
            self.bar.queue_patch(self)
        else:
            self.bar.queue_draw()

    def _stop_calm(self):
        if self._calm_id:
            GLib.source_remove(self._calm_id)
            self._calm_id = 0
        self._calm_paused = False

    def _start_calm(self, delay_ms=None):
        self._stop_calm()
        ms = delay_ms if delay_ms is not None else max(16, int(round(1000 / self.pace)))
        self._calm_last = time.monotonic()
        self._calm_id = GLib.timeout_add(ms, self._calm_tick)

    def resume_calm(self):
        if self._calm_paused and self._calm_id:
            self._start_calm()

    def move_on(self):
        self._stop_calm()
        self.calm = False                                  # something new: at once, and as smooth as the screen can
        super().move_on()

    def near_at(self, x):
        """The pointer is at x on the bar, or None: what is close to it looks up."""
        if x is not None and not self.x - 60 < x < self.x + self.w + 60:
            x = None
        if x != self.pointer:
            self.pointer = x
            self.move_on()

    def _calm_tick(self):
        if self.tick_id:
            self._calm_id = 0
            return False
        if self.bar.is_obscured():
            if not self._calm_paused:
                self._calm_paused = True
                self._calm_id = GLib.timeout_add(350, self._calm_tick)
                return False
            return True
        if self._calm_paused:
            self._calm_paused = False
            self._calm_last = None
            self._calm_id = GLib.timeout_add(max(16, int(round(1000 / self.pace))), self._calm_tick)
            return False
        now = time.monotonic()
        dt = min(.05, now - self._calm_last) if self._calm_last is not None else 1 / self.pace
        self._calm_last = self.seen = now
        busy = bool(self.tasks or self.gone)
        lively = self.lively()
        for m in self.movers:
            busy = m.step(dt) or busy
        self.live(now, dt)
        for b in self.bodies:
            if b.turned is not None and now - b.turned > .22:
                b.turned = None
            if b.step(dt):
                busy, lively = busy or not b.calm, True
        self.wide.step(dt)
        busy = busy or not self.wide.settled
        self.kept = None
        if busy:
            self._calm_id = 0
            self.move_on()
            return False
        self.steps[1] += 1
        self.queue_paint()
        if lively:
            return True
        self._calm_id = 0
        return False

    def step(self, _widget, clock):
        t = clock.get_frame_time() / 1e6
        slot = int(t * (CALM if self.gone else self.pace) + .02)
        if self.calm and slot == self.slot and not self.tasks:
            return True
        self.slot = slot
        dt = min(.05, t - self.last) if self.last is not None else 1 / 60
        self.last, self.seen, now = t, time.monotonic(), time.monotonic()
        busy = bool(self.tasks)
        if self.tasks:
            due = [v for v in self.tasks if v[0] <= now]
            self.tasks = [v for v in self.tasks if v[0] > now]
            for _t, _k, call in due:
                call()
        lively = self.lively()
        for m in self.movers:
            busy = m.step(dt) or busy
        self.live(now, dt)
        at = None if self.pointer is None else self.pointer - self.x - self.origin()
        k = 1 - math.exp(-dt * 16)
        for b in self.bodies:
            want = 0.0 if at is None else math.exp(-(b.x.x - at) ** 2 / 450)
            want = want if want > .01 else 0.0
            if b.near != want:
                self.calm = False
                b.near += (want - b.near) * k
                if abs(b.near - want) < .004:
                    b.near = want
                busy = True
            if b.turned is not None and now - b.turned > .22:
                b.turned = None
            if b.step(dt):
                busy, lively = busy or not b.calm, True
        for b in self.gone:
            b.step(dt)
        self.gone = [b for b in self.gone if not b.lost]
        self.wide.step(dt)
        busy = busy or bool(self.gone) or not self.wide.settled
        self.kept, self.calm = None, not busy
        self.steps[self.calm] += 1
        if busy:
            self.bar.queue_draw()
            return True
        self.tick_id = 0
        self.queue_paint()
        if lively:
            self._start_calm()
        return False

    # --- drawing: from its own origin, so that a place of its own is no reason to draw it anew
    def draw(self, snap, x, y, h):
        if self.kept is None:
            own = Gtk.Snapshot()
            self.show(own, getattr(self.bar, 'scale', 1.0), time.monotonic())
            self.kept = (own.to_node(),)
        if self.kept[0] is not None:
            snap.save()
            snap.translate(point(x + (0 if self.middle else self.origin()), y))
            snap.append_node(self.kept[0])
            snap.restore()

    def show(self, snap, scale, now):
        if self.middle:
            k = round(self.origin() * scale) / scale if self.wide.settled else self.origin()
            snap.translate(point(k, 0))
        rows = [b for b in (*self.gone, *self.bodies)]
        for layer in (0, 1):
            self.extra(snap, layer)
            for b in rows:
                b.put(snap, layer, scale, now)

    def extra(self, snap, layer):
        pass

    def point_at(self, spot):
        self.over = spot

    def part(self, x):
        at = x * max(1.0, self.w) - self.origin()
        return min(self.spots, key=lambda s: max(s[1] - at, at - s[2], 0))[0] if self.spots else None

    def where(self, part=''):
        hit = next((s for s in self.spots if s[0] == part), None)
        at = self.x + self.origin()
        return (at + hit[1], at + hit[2]) if hit else (self.x, self.x + self.w)

    def stop(self):
        self._stop_calm()
        super().stop()
        for t in self.timers:
            GLib.source_remove(t)
        self.timers = set()


# ------------------------------------------------------------------ the components
class Sun(Sticky, Clock):
    """The sun (at night the moon), whose rays go on by one step each second, and the time."""
    says = ('weather',)

    def prepare(self):
        self.night = self.dark()
        self.rays = self.add(Body(K.rays(self.night), 18, fine=True))
        self.rays.calm = True
        self.face = self.add(Body(K.sun(False, self.night), 18))
        self.hour, self.minute = Word(self, 25.5, CREAM, -.6), Word(self, 25.5, CREAM, -.6)
        self.timer_word, self.ind, self.ind_key = Word(self, 16, YELLOW, -.4), None, None
        self.colon = [self.add(Body(K.ball(2.5, PINK), 0, off=o)) for o in (-4.6, 5.2)]
        self.later(self.to_second(), self.second)
        self.later(3000, self.blink)

    @staticmethod
    def dark():
        return not 6 <= time.localtime().tm_hour < 19

    @staticmethod
    def to_second():
        return int(1005 - time.time() % 1 * 1000)

    def second(self):
        self.later(self.to_second(), self.second)
        if self.bar.painted > time.monotonic() - 3:
            self.rays.r.k, self.rays.r.c = 900, 44
            self.rays.r.t += 30
            self.renew()
            self.move_on()

    def blink(self, shut=True):
        self.face.pic = K.sun(shut, self.night)
        self.later(130 if shut else random.randint(3000, 6000), lambda: self.blink(not shut))
        self.move_on()

    def renew(self):
        t = time.localtime()
        a, b = time.strftime('%H', t), time.strftime('%M', t)
        ind = self.timer_state()
        ind_key = (ind[0], ind[2], ind[4]) if ind else None
        if (a, b, ind_key) == (self.hour.text, self.minute.text, self.ind_key):
            return False
        first = self.hour.text == ''
        time_changed = (a, b) != (self.hour.text, self.minute.text)
        self.ind, self.ind_key = ind, ind_key
        if time_changed:
            self.hour.set(a, first=first)
            self.minute.set(b, first=first)
        if ind:
            col = ind[4] or SKY
            self.timer_word.set(ind[2], color=col, first=self.fresh)
        elif self.timer_word.text:
            self.timer_word.set('', first=self.fresh)
        if self.dark() != self.night:
            self.night = self.dark()
            self.rays.pic, self.face.pic = K.rays(self.night), K.sun(False, self.night)
        self.place()
        if not first and time_changed:
            self.glow((self.hour.x + self.wide.t) / 2, YELLOW, 120, .8, .7)
            self.rays.r.v += 300
            self.face.kick(90)
        return True

    def place(self):
        x = self.hour.place(40)
        for b in self.colon:
            b.x.snap(x + 5.5)
        end = self.minute.place(x + 11)
        base_w = 51 + 4 * (max(K.advance(d, 25.5) for d in '0123456789') - .6)      # the neighbours stay where they are
        self.spots = [('time', 0, end)]
        if self.timer_word.text:
            tend = self.timer_word.place(base_w + 10)
            self.spots.append((self.ind[1] if self.ind else 'timer', base_w + 6, tend))
            self.wide.t = tend
        else:
            self.wide.t = base_w

    def click(self, button, x, y):
        if button == 1:
            part = self.part(x)
            if part in ('timer', 'pomodoro', 'stopwatch'):
                return command_file(self.path / 'cmd.json', dict(cmd=part))
        super().click(button, x, y)

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def lamps(self):
        return ((56, YELLOW, 110, .55),)

    def tooltip(self):
        w = self.news.weather()
        return (w + '\n' if w else '') + '点一下打开时钟、计时器和日历'


class Leaf(Sticky, Agenda):
    """A leaf of the calendar, and what is on now or comes next today."""
    says = ('events',)

    def prepare(self):
        self.day = time.localtime().tm_mday
        self.leaf = self.add(Body(K.page(self.day), 14, tilt=-7))
        self.when, self.what = Word(self, 16, YELLOW), Word(self, 16.5, WHITE)

    def renew(self):
        now = time.time()
        e = next((e for e in self.news.events if not e['done'] and e['until'] > now), None)
        when = '%d:%02d' % (e['minute'] // 60, e['minute'] % 60) if e else ''
        what = K.shorten(e['title'], 16.5, 130) if e else ''
        day = time.localtime().tm_mday
        if day != self.day:                                # the old leaf is torn off
            self.day = day
            old, self.leaf = self.leaf, self.add(Body(K.page(day), 14, tilt=-7, pop=True))
            self.drop(old, (-90, -200))
        elif (when, what) == (self.when.text, self.what.text) and not self.fresh:
            return False
        if not self.fresh:
            self.leaf.kick(120)
            self.leaf.r.v += 160
        self.when.set(when, first=self.fresh)
        self.what.set(what, first=self.fresh, wait=.12)
        self.place()
        return True

    def place(self):
        x = 28.0
        if self.when.text:
            x = self.when.place(34) + 6
            x = self.what.place(x)
        self.wide.t = x
        self.spots = [('event', 0, x)]

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def scroll(self, steps, axis, starts):
        pass

    def lamps(self):
        return ((60, SKY, 100, .35),) if self.what.text else ()

    def tooltip(self):
        return '点一下看时间轴、加日程 · 右键设置'


class Song(Sticky, Media):
    """A record that turns, the song in the colour of its cover with letters that hop to the music, and the spectrum."""
    canvas = None
    says = ('song',)
    pace = 30                                              # matches cava's 30 fps and Grok's pace to halve bar CPU
    BARS = (PINK, ORANGE, YELLOW, MINT, SKY, VIOLET, PINK, ORANGE)

    def prepare(self):
        self.disc, self.color, self.known, self.playing = None, PINK, None, False
        self.name_, self.artist = Word(self, 20, PINK, .8, jitter=True, soft=False), Word(self, 13, GREY)
        self.level, self.wanted, self.heard_at, self.spin = [0.0] * 16, [0.0] * 16, 0.0, 0.0
        self.end = 0.0

    def renew(self):
        s = self.news.song
        title = ' '.join(s.get('title', '').split())
        now = (title, s.get('artist', ''), s.get('art', ''))
        self.playing = bool(s.get('playing'))
        for b in self.name_.bodies:
            b.pale = 1.0 if self.playing else .62
        if now == self.known:
            return
        before, self.known = self.known, now
        if before and before[:2] == now[:2]:               # its picture came a moment later
            return self.look(*now)
        if not title:
            self.tasks = [v for v in self.tasks if v[1] != 'song']
            self.name_.set('')
            self.artist.set('')
            if self.disc:
                self.drop(self.disc)
                self.disc = None
            self.place()
        elif not before or not before[0]:
            self.look(*now)
            self.write(first=self.fresh)
        else:
            self.change()

    def look(self, title, artist, art):
        """The record and the colour of this song."""
        image = K.cover(art)
        self.color = K.colour_of(image, title + artist)
        picture = K.disc(image, self.color, art if image is not None else '')
        if self.disc is None:
            self.disc = self.add(Body(picture, 16, base=.9, pop=not self.fresh, fine=True))
        self.disc.pic = picture
        self.name_.recolour(self.color)

    def write(self, first=False):
        title, artist, _art = self.known
        self.name_.set('')
        self.artist.set('')
        title = K.shorten(title, 20, 190, .8)
        room = 235 - sum(K.advance(c, 20) + .8 for c in K.split(title))
        self.name_.set(title, self.color, first=first, wait=0, pace=.04)
        artist = K.shorten(artist, 13, room)
        self.artist.set(artist if len(artist) > 3 or not artist.endswith('…') else '', first=first, wait=.1)
        for b in self.name_.bodies:
            b.pale = 1.0 if self.playing else .62
        self.place()

    def change(self):
        """The ghost flies over, throws the old title down and brings the new one."""
        self.tasks = [v for v in self.tasks if v[1] != 'song']
        stage = self.bar.stage
        ghost = stage.friends() if self.bar.settings.bar['ghost'] and self.bar.painted > time.monotonic() - 2 else None
        left, right = self.x + 18, self.x + self.name_.x + self.name_.width() + 26
        start, sweep = (.62, .5) if ghost is not None and ghost.fetch(left, right) else (.02, .25)
        for b in list(self.name_.bodies):
            self.after(start + sweep * clamp((right - self.x - b.x.x) / max(1, right - left)), lambda b=b: self.drop(b, (-random.uniform(120, 180), -random.uniform(170, 240))), 'song')
        for b in list(self.artist.bodies):
            self.after(max(0, start - .02), lambda b=b: self.drop(b), 'song')

        def arrive():
            self.look(*self.known)
            self.name_.bodies, self.name_.parts, self.artist.bodies, self.artist.parts = [], [], [], []
            self.write()
            self.disc.kick(200)
            self.spin = 26
            self.glow(self.wide.t / 2, self.color, 170, 1, .8)
        self.after(start + sweep * .8, arrive, 'song')

    def place(self):
        if not self.name_.text:
            self.wide.t, self.spots = 0.0, []
            return
        x = self.name_.place(39)
        if self.artist.text:
            x = self.artist.place(x + 7)
        self.end = x + 15
        self.wide.t = self.end + 8 * 7.4
        self.spots = [('song', 0, self.wide.t)]

    def lively(self):
        return bool(self.name_.text) and (self.playing or self.spin > .02 or max(self.level) > .01)

    def live(self, now, dt):
        if self.playing and now - self.heard_at > 1.5:     # nothing listens to the sound: it dances by itself
            self.wanted = [clamp(max(0, 1 - ((now * 1.9 + i * .035) % 1) * 1.6) ** 2 * .95 + abs(math.sin(now * 3.3 + i * 1.9) * math.sin(now * 1.31 + i)) ** 1.5 * .6)
                           for i in range(16)]
        elif not self.playing:
            self.wanted = [0.0] * 16
        up, down = 1 - math.exp(-dt * 34), 1 - math.exp(-dt * 11)
        self.level = [v + (w - v) * (up if w > v else down) for v, w in zip(self.level, self.wanted)]
        self.spin += ((1.7 if self.playing else 0.0) - self.spin) * (1 - math.exp(-dt * 2.2))
        if self.spin < .02 and not self.playing:
            self.spin = 0.0
        if self.disc:
            self.disc.r.snap((self.disc.r.x + self.spin * 57 * dt) % 360)
        for i, b in enumerate(self.name_.bodies):
            v = self.level[(i * 3 + 1) % 16]
            b.hop, b.swell = (-v * 4.6, v * .10) if v > .01 else (0.0, 0.0)

    def tick(self, now):
        Wordy.tick(self, now)
        wanted = self.playing and self.opts.get('audio_spectrum') is not False and self.bar.painted > now - 2
        spectrum.want(self, 16 if wanted else 0, self.on_spectrum)

    def on_spectrum(self, bands):
        self.heard_at, self.wanted = time.monotonic(), [v ** .8 for v in bands]
        if not self.tick_id:
            self.move_on()

    def extra(self, snap, layer):
        if not self.name_.text or self.wide.x < self.end:
            return
        for i, color in enumerate(self.BARS):
            h, x, o = 4.5 + self.level[i * 2] * 22, self.end + i * 7.4, 0 if layer else 2.4
            area = (x - o, MID - h / 2 - o, 4.4 + 2 * o, h + 2 * o + (0 if layer else 1.6))
            snap.push_rounded_clip(rounded(*(round(v, 1) for v in area), 2.2 + o))
            snap.append_color(rgba(color if layer else NAVY), rect(*area))
            snap.pop()

    def lamps(self):
        return ((self.wide.x / 2, self.color, 180, .55 + .4 * self.level[1] if self.playing else .3),) if self.name_.text else ()

    def click(self, button, x, y):
        if button == 1:
            self.command('toggle')
        elif button in (2, 3):
            self.news.media_action('Next' if button == 2 else 'PlayPause')

    def tooltip(self):
        s = self.news.song
        return '%s%s\n点击打开播放面板 · 中键下一首 · 右键播放/暂停' % (s.get('title', ''), '\n' + s['artist'] if s.get('artist') else '')

    def stop(self):
        spectrum.want(self, 0, None)
        Sticky.stop(self)


class Programs(Sticky, Ruler):
    """The open programs of this monitor; the one you are in is large and says its name."""
    says = ('windows',)
    middle = True

    def prepare(self):
        self.icons, self.current, self.said, self.next_note = {}, None, '', 0.0      # app id -> its sticker
        self.name_, self.rows = Word(self, 22, WHITE, .3), []

    def configure(self):
        self.send_nothing = True                           # the ruler's canvas does not run

    def send(self, **values):
        self.input.update(values)

    def heard(self, what):
        """Windows change their titles all the time, some with every turn of a little wheel: that is nothing to draw."""
        if what in self.says and self.renew():
            self.move_on()

    def renew(self):
        rows, here = self.news.programs(self.bar.output)
        if len(rows) > APPS:                               # the nearest ones
            i = next((n for n, r in enumerate(rows) if r[0] == here), 0)
            a = max(0, min(i - APPS // 2, len(rows) - APPS))
            rows = rows[a:a + APPS]
        ids = [r[0] for r in rows]
        if (ids, here) == ([r[0] for r in self.rows], self.current) and not self.fresh:
            self.rows = rows
            return False
        chosen, self.rows, self.current = here != self.current, rows, here
        for app in [a for a in self.icons if a not in ids]:
            self.drop(self.icons.pop(app))
        new = [a for a in ids if a not in self.icons]
        for app in new:
            self.icons[app] = self.add(Body(self.news.icon(app), 0, base=.65, pop=not self.fresh, wait=0 if self.fresh else .06))
        self.call_it(self.fresh)
        self.place()
        for app in new:
            self.icons[app].x.snap(self.icons[app].x.t)
        if chosen and not self.fresh:
            b = self.icons.get(here)
            if b is not None:
                b.kick(190)
                b.r.v += 260
            at = b.x.t if b is not None else 0.0
            self.glow(0, self.tint(here), 150, .9, .5)
            self.bar.stage.wave(self.x + self.origin() + at)
        return True

    @staticmethod
    def tint(app):
        return K.VIVID[sum((app or '').encode()) % len(K.VIVID)]

    def call_it(self, first=False):
        """The word in the middle: what was just announced, or the program."""
        text, color = (self.said, YELLOW) if self.said else (self.news.title(self.current), WHITE) if self.current else ('桌面', GREY)
        if text != self.name_.text:
            self.name_.set(K.shorten(text, 22, 260, .3), color, first=first, wait=.10, pace=.028, all_new=True)

    def place(self):
        gap, small, big = 9.0, 19.5, 28.5
        lead = big + 7 if self.current in self.icons else 0
        sizes = [(big + 7 + self.name_.width() if r[0] == self.current else small) for r in self.rows]
        alone = 0 if lead else self.name_.width() + (gap if sizes else 0)
        total = sum(sizes) + gap * max(0, len(sizes) - 1) + alone
        x, self.spots = -total / 2, []
        if not lead:                                       # nothing open here: the word, then what is open elsewhere
            self.spots.append(('name', x, x + self.name_.width()))
            x = self.name_.place(x) + gap
        for row, w in zip(self.rows, sizes):
            app, body = row[0], self.icons[row[0]]
            size = big if app == self.current else small
            body.base = size / 30
            body.s.t = body.base
            body.x.t = x + size / 2
            self.spots.append(('app:' + app, x - 4, x + size + 4))
            if app == self.current:
                self.name_.place(x + size + 7)
                self.spots.append(('name', x + size + 5, x + w))
            x += w + gap
        self.wide.t = total + 8

    def tick(self, now):
        if now >= self.next_note:                          # four times a second: microphone, lock keys, power mode ...
            self.next_note = now + .24
            said = self.news.announce(now) if self.opts.get('events') is True else ''
            if said != self.said:
                self.said = said
                self.call_it()
                self.place()
                self.move_on()

    def near(self, on):
        pass

    def leave(self):
        self.over, self.hovered = None, False

    def move(self, x, y):
        self.hovered = True
        self.point_at(self.part(x))

    def click(self, button, x, y):
        part = self.part(x)
        if button == 3:
            spawn(['python3', HERE.parent / 'settings-app/ds_app.py'])
        elif button == 1 and part and part.startswith('app:'):
            row = next((r for r in self.rows if r[0] == part[4:]), None)
            if row:
                ids = row[1]                               # the one you were in last; once more: the next of them
                at = ids.index(row[2]) if row[2] in ids else -1
                here = row[0] == self.current
                target = ids[(at + 1) % len(ids)] if here or at < 0 else row[2]
                self.icons[row[0]].kick(150)
                self.move_on()
                self.news.act(FocusWindow=dict(id=target))
        elif button == 1:
            self.news.act(ToggleOverview={})

    def scroll(self, steps, axis, starts):
        if starts and steps:
            down = steps > 0
            self.news.act(**({('FocusColumnRight' if down else 'FocusColumnLeft'): {}} if axis == 'horizontal' else {('FocusWorkspaceDown' if down else 'FocusWorkspaceUp'): {}}))

    def lamps(self):
        return ((0, self.tint(self.current), 140, .55),)

    def tooltip(self):
        if self.over and self.over.startswith('app:'):
            row = next((r for r in self.rows if r[0] == self.over[4:]), None)
            return self.news.title(row[0]) + (' · %d 个窗口，再点换下一个' % len(row[1]) if len(row[1]) > 1 else '') if row else ''
        return '点名字看全部窗口 · 滚轮切工作区 · 横向滚轮切窗口 · 右键设置'


class Letters(Sticky, Tray):
    """The input method, a small arrow for the tray, and the programs pinned beside it."""
    says = ('ime',)

    def prepare(self):
        self.word = self.add(Body(self.glyph(), 14))
        self.arrow = self.add(Body(sign('tray', 18, GREY), 41, off=.5))
        self.ime, self.pins, self.read = self.news.ime, {}, None

    def glyph(self):
        return letter('中', 19.5, WHITE) if self.news.ime == '中' else sign_text('En', 20, WHITE)

    def renew(self):
        if self.news.ime != self.ime:
            self.ime = self.news.ime
            self.word.turn(time.monotonic())
            self.after(.11, lambda: setattr(self.word, 'pic', self.glyph()))
            self.glow(14, SKY, 60, .8, .3)
        self.place()

    def tick(self, now):
        due = now >= self.next_check
        super().tick(now)
        if due:
            data = read_json(self.path / 'items.json')
            have = {i['key']: i.get('png') for i in data.get('items') or [] if isinstance(i, dict) and i.get('key')}
            pins = [(k, have[k]) for k in data.get('pins') or [] if have.get(k)][:6]
            if pins != self.read:
                self.read = pins
                for k in [k for k in self.pins if k not in dict(pins)]:
                    self.drop(self.pins.pop(k))
                for k, png in pins:
                    if k not in self.pins:
                        self.pins[k] = self.add(Body(K.program(png, 'pin ' + k), 60, base=.65, pop=True))
                self.place()
                self.move_on()

    def place(self):
        self.spots, x = [('ime', 0, 28), ('chev', 30, 52)], 54.0
        for k, b in self.pins.items():
            b.x.t = x + 10
            self.spots.append(('pin:' + k, x, x + 20))
            x += 26
        self.wide.t = x - 2

    def cell(self, x):
        return self.part(x)

    def click(self, button, x, y):
        body = {'ime': self.word, 'chev': self.arrow}.get(self.part(x))
        if body is not None and button == 1:
            body.kick(120)
            self.move_on()
        super().click(button, x, y)

    def tooltip(self):
        return '展开托盘' if self.over == 'chev' else '点一下切换中英文' if self.over == 'ime' else '左键打开 · 右键菜单'


def sign_text(text, z, color):
    """A short word in one piece."""
    parts = K.split(text)
    wide = sum(K.advance(c, z) for c in parts)

    def paint(cr):
        cr.translate(-wide / 2, 0)
        for c in parts:
            w = K.advance(c, z)
            cr.save()
            cr.translate(w / 2, 0)
            letter(c, z, color).paint(cr)
            cr.restore()
            cr.translate(w, 0)
    return K.pic(('text', text, z, color), wide, z * 1.3, paint, 2.6 if z > 16 else 2.1)


class Rung(Sticky, Bell):
    """The bell. When something new comes the last of the friends hops over and rings it."""
    says = ('notices',)

    def prepare(self):
        self.count, self.quiet = -1, None
        self.clapper, self.bell = self.add(Body(sign('clap', 25, ORANGE), 13)), self.add(Body(sign('bell', 25, YELLOW), 13))
        self.badge = self.add(Body(K.ball(7.4, RED), 26, off=-8.5, base=1.0))
        self.number_ = self.add(Body(sign_text('0', 10.5, WHITE), 26, off=-8.5))
        for b in (self.badge, self.number_):
            b.s.snap(0)

    def renew(self):
        n, quiet = self.news.unread, self.news.dnd
        if quiet != self.quiet:
            self.quiet = quiet
            self.bell.pic = sign('bell', 25, DIM if quiet else YELLOW) if not quiet else sign('slash', 25, WHITE, (('bell', DIM),))
            self.clapper.pic = sign('clap', 25, DIM if quiet else ORANGE)
        if n == self.count:
            return
        more, self.count = n > self.count >= 0, n
        if more:
            f = self.bar.stage.friends() if self.bar.painted > time.monotonic() - 2 else None
            self.after(.70 if f is not None and f.ring(self.x + 38) else 0, self.ring)
        else:
            self.write()

    def write(self):
        if self.count > 0:
            self.number_.pic = sign_text(str(self.count) if self.count < 10 else '9+', 10.5 if self.count < 10 else 9.5, WHITE)
        for b in (self.badge, self.number_):
            b.s.t = 1.0 if self.count > 0 else 0.0
        self.place()
        self.move_on()

    def ring(self):
        self.write()
        self.bell.r.v += 900
        self.clapper.r.v -= 700
        self.bell.kick(90)
        self.badge.kick(150)
        self.badge.q.v += 6
        self.number_.q.v += 6
        self.glow(13, YELLOW, 130, 1, 1.2)

    def place(self):
        self.wide.t = 34.0 if self.count > 0 else 26.0
        self.spots = [('bell', 1, 25)]

    def click(self, button, x, y):
        self.bell.r.v += 700
        self.clapper.r.v -= 500
        self.move_on()
        super().click(button, x, y)

    def lamps(self):
        return ((13, YELLOW, 60, .5),)


class Signs(Sticky, Status):
    """Bluetooth, Wi-Fi, the volume and the brightness."""
    canvas = None
    says = ('volume', 'net')

    def prepare(self):
        self.blue = self.add(Body(sign('blue', 21, DIM), 11))
        self.wifi = self.add(Body(sign(('arc0', 'arc1', 'arc2'), 25, MINT), 43))
        self.waves = [self.add(Body(sign('wave2', 24, VIOLET), 80)), self.add(Body(sign('wave1', 24, VIOLET), 80)), self.add(Body(sign('cross', 24, RED), 80))]
        self.speaker = self.add(Body(sign('speaker', 24, VIOLET), 80))
        self.waves[2].s.snap(0)
        self.level = Word(self, 16.5, VIOLET)
        self.bulb = self.add(Body(sign('bulb', 23, ORANGE), 0))
        self.net, self.known, self.light, self.muted = None, None, None, None
        self.lamp = next((d for d in sorted(Path('/sys/class/backlight').glob('*'), key=lambda d: d.name != 'intel_backlight') if (d / 'max_brightness').exists()), None)
        self.top = self.raw('max_brightness') or 1
        self.look_at_light()

    def raw(self, name):
        try:
            return int((self.lamp / name).read_text())
        except (OSError, ValueError, TypeError):
            return None

    def look_at_light(self):
        v = self.raw('brightness')
        now = None if v is None else v / self.top
        if now != self.light:
            changed, self.light = self.light is not None, now
            self.bulb.base = .8 + .35 * (now or 0) ** .6 if now is not None else 1.0
            if now is None:
                self.bulb.s.snap(0)
            elif changed:
                self.bulb.q.v += 1.6
                self.glow(self.bulb.x.x, ORANGE, 40 + 90 * now, .7, .3)
            return True
        return False

    def _sync_net(self):
        bars, bt_on = self.news.net()
        bt_conn = bool(bt_on and self.news.bt_names)
        net = (bars, bt_on, bt_conn)
        if net == self.net:
            return False
        first, self.net = self.net is None, net
        self.blue.pic = sign('blue', 21, SKY if bt_conn else WHITE if bt_on else DIM)
        if bars is None:
            self.wifi.pic = sign('slash', 25, WHITE, tuple((n, DIM) for n in ('arc0', 'arc1', 'arc2')))
        else:
            on = tuple(n for i, n in enumerate(('arc0', 'arc1', 'arc2')) if i < max(1, bars))
            self.wifi.pic = sign(on, 25, MINT if bars else DIM, tuple((n, '#2c6a72') for n in ('arc0', 'arc1', 'arc2') if n not in on))
        if not first:
            self.wifi.kick(90)
        return True

    def renew(self):
        if self._sync_net():
            self.move_on()
        v, muted = round(self.news.volume * 100), self.news.muted
        if (v, muted) == self.known:
            return
        before, self.known = self.known, (v, muted)
        color = DIM if muted else VIOLET
        text = str(v)
        if muted != self.muted:
            self.muted = muted
            self.speaker.pic = sign('speaker', 24, color)
            for b, name in zip(self.waves, ('wave2', 'wave1')):
                b.pic = sign(name, 24, color)
        for b, on in zip(self.waves, (v > 55 and not muted, v > 5 and not muted, muted)):
            b.s.t = b.base if on else 0.0
        if len(text) == len(self.level.text) and self.level.text:      # the digits change where they are
            self.level.text, self.level.parts, self.level.color = text, list(text), color
            for ch, b in zip(text, self.level.bodies):
                b.pic = letter(ch, 16.5, color)
        else:
            self.level.set(text, color, first=self.fresh or before is None, wait=0, pace=0)
        base = mix(.86, 1.22, v / 100)
        for b in (self.speaker, *self.waves):
            b.base = base
            if b.s.t:
                b.s.t = base
        self.level.swell(round(mix(.9, 1.25, v / 100) / .05) * .05)
        self.place()
        if before is not None and self.news.heard and not self.fresh and self.bar.painted > time.monotonic() - 2:
            self.speaker.q.v += 3.2
            self.glow(92, VIOLET, 40 + v * 1.1, .8, .3)

    def place(self):
        x = self.level.place(97)
        self.bulb.x.t = x + 21
        if self.fresh:
            self.bulb.x.snap(x + 21)
        self.spots = [('bluetooth', 0, 23), ('wifi', 30, 56), ('volume', 67, x + 2)]
        if self.light is not None:
            self.spots.append(('brightness', x + 9, x + 33))
        self.wide.t = x + 33 if self.light is not None else x + 2

    def tick(self, now):
        due = now >= self.next_check
        super().tick(now)
        if self.look_at_light():
            self.move_on()
        if due and self._sync_net():
            self.move_on()

    def number(self, v=None):
        return CanvasComponent.number(v)

    def click(self, button, x, y):
        part = self.part(x) or 'wifi'
        body = dict(bluetooth=self.blue, wifi=self.wifi, volume=self.speaker, brightness=self.bulb)[part]
        body.kick(120)
        self.move_on()
        if button == 1:
            self.last_cell = part
            self.command('open', cell=part)
        elif button == 2 and part == 'volume':
            self.news.mute()
            self.heard('volume')
        elif button == 3 and part == 'bluetooth':
            on = bool(self.news.bt_on)
            spawn(['sh', '-c', 'rfkill unblock bluetooth; bluetoothctl power "$1"', 'sh', 'off' if on else 'on'])
        elif button in (2, 3):
            super(Status, self).click(button, x, y)

    def scroll(self, steps, axis, starts):
        if self.over == 'brightness' and self.light is not None:
            value = clamp(self.light - .03 * steps, .01, 1.0)
            self.light = value
            set_light(self.lamp.name, max(1, round(self.top * value)))
            self.bulb.base = .8 + .35 * value ** .6
            self.move_on()
        elif self.over == 'volume':
            self.news.set_volume(self.news.volume - .02 * steps)
            self.heard('volume')

    def lamps(self):
        return ((43, MINT, 60, .5), (92, VIOLET, 60, .5))

    def tooltip(self):
        if self.over == 'brightness' and self.light is not None:
            return '亮度 %d%%\n滚轮/拖动调节 · 点击打开面板' % round(self.light * 100)
        if self.over == 'volume':
            v = '音量：已静音' if self.news.muted else ('音量 %d%%' % round(self.news.volume * 100))
            return v + '\n滚轮/拖动调节 · 点击打开面板 · 中键静音'
        if self.over == 'bluetooth':
            names = self.news.bt_names
            if self.news.bt_on and names:
                head = '蓝牙：已连接 ' + '、'.join(names)
            elif self.news.bt_on:
                head = '蓝牙：已开启'
            else:
                head = '蓝牙：未开启'
            return head + '\n点击打开面板 · 右键开关'
        if not self.news.wifi_on:
            head = 'Wi‑Fi：已关闭'
        elif self.news.wifi_ssid:
            s = self.news.wifi_strength
            head = 'Wi‑Fi：%s%s' % (self.news.wifi_ssid, ' · %d%%' % s if isinstance(s, (int, float)) else '')
        else:
            head = 'Wi‑Fi：未连接'
        return head + '\n点击打开面板'


def set_light(name, raw):
    import light as LIGHT
    LIGHT.set_light(name, raw)


class Plain(Sticky):
    """For those that have no canvas and no news."""

    def heard(self, what):
        pass


class Charge(Plain, Battery):
    def prepare(self):
        self.body, self.word, self.shown = None, Word(self, 14, WHITE), None
        self.plugged = True                                # until it has been looked at

    def tick(self, now):
        Battery.tick(self, now)
        there = self.level is not None and not (self.plugged and self.opts.get('hide_when_plugged') is not False)
        state = (self.level, self.state == 'Charging') if there else None
        if state == self.shown:
            return
        self.shown = state
        if not there:
            if self.body:
                self.drop(self.body)
                self.body = None
            self.word.set('')
            self.wide.t, self.spots = 0.0, []
        else:
            color = RED if self.level <= 15 and not self.plugged else YELLOW if self.level <= 40 else MINT
            picture = K.cell(round(self.level / 5) * 5, color, state[1])
            if self.body is None:
                self.body = self.add(Body(picture, 15, pop=True))
            self.body.pic = picture
            self.word.set(str(self.level), color if color == RED else WHITE)
            self.wide.t = self.word.place(33) + 2
            self.spots = [('battery', 0, self.wide.t)]
        self.move_on()

    def click(self, button, x, y):
        other = next((c for c in self.bar.all() if c.name == 'status'), None)
        if button == 1 and other is not None:
            other.command('open', cell='brightness')

    def tooltip(self):
        return '电量 %d%%%s' % (self.level or 0, ' · 正在充电' if self.state == 'Charging' else ' · 插着电' if self.plugged else '')


class Tape(Plain, Record):
    """A recording: a dot that beats, and the time."""

    def prepare(self):
        self.dot, self.word = None, Word(self, 16, WHITE)

    def tick(self, now):
        Record.tick(self, now)

    def pulse(self):
        if self.since is None:
            self.timer = 0
            self.drop(self.dot)
            self.dot = None
            self.word.set('')
            self.wide.t, self.spots = 0.0, []
            self.move_on()
            return False
        if self.dot is None:
            self.dot = self.add(Body(K.ball(6.2, RED), 9, pop=True))
        s = int(time.time() - self.since)
        text = '%d:%02d' % divmod(s, 60) if s < 3600 else '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60)
        if text != self.word.text:
            self.word.set(text, wait=0, pace=0)
            self.wide.t = self.word.place(22)
            self.spots = [('record', 0, self.wide.t)]
            self.dot.kick(60)
            self.move_on()
        return True

    def stop(self):
        Record.stop(self)
        Sticky.stop(self)


class Friends(Plain, Component):
    """Grok Bot's faces. They blink, look at the pointer, sway to the music, and run errands."""
    plugin, plugin_id, widget = '../bar/grok', 'local/grok-bot', 'grok-bot'
    EACH, pace = 26.0, 30

    def prepare(self):
        self.friends, self.away = [], {}                   # [[id, sticker, shape, colour, mood, badge]]; sticker -> (path, since, how long)
        self.known, self.next_look, self.next_check, self.gaze = None, 0.0, 0.0, 0.0
        self.more = Word(self, 12, GREY)
        self.label = Word(self, 14, RED)
        self.news.ears.add(self.music)
        self.later(1500, self.blink)

    def music(self, what):
        if what == 'song':
            self.move_on()

    def tick(self, now):
        if now >= self.next_check:
            self.next_check = now + 1
            try:
                alive = float((G.RUN / 'island-alive').read_text())
            except (OSError, ValueError):
                alive = 0
            if time.time() - alive > 5:
                ensure_island(self.bar.host, HERE / 'grok/grok_island.py', 8)
        if now < self.next_look:
            return
        self.next_look = now + .5
        self.look(G.snapshot())

    def look(self, snap):
        self.snap = snap
        if snap is None or (snap.get('installed') is False and self.opts.get('hide_missing') is not False):
            rows, over, label = [], 0, ''
        else:
            others, over = G.members(snap, G.pins(), 6)
            others.sort(key=lambda a: (not a.get('waiting'), a['id']))
            lead = next((a for a in snap['agents'] if G.is_lead(a)), None)
            on, counts = snap.get('running'), snap['counts']
            rows = [('lead', 'blob', (lead or {}).get('avatarColor') or 'black', snap['mood'] if on else 'asleep', (lead or {}).get('unread') or 0)]
            rows += [(a['id'], a.get('avatarShape'), a.get('avatarColor'), a.get('state', 'idle') if on else 'asleep', a.get('unread') or 0) for a in others]
            waiting = counts.get('waiting', 0) if on else 0
            name = snap['agents'][0].get('name') or '' if waiting and self.opts.get('show_name') is not False else ''
            label = K.shorten(name, 14, 90) + (' +%d' % (waiting - 1) if name and waiting > 1 else '')
        state = (rows, over, label)
        if state == self.known:
            return
        self.known = state
        had, self.friends = {f['id']: f for f in self.friends}, []
        for n, (key, shape, color, mood, unread) in enumerate(rows):
            color = G.PALETTE.get(color) or (color if isinstance(color, str) and len(color) == 7 and color[0] == '#' else '#F0F0F2')
            shape = shape if shape in G.SHAPES else 'blob'
            f = had.pop(key, None)
            if f is None:
                f = dict(id=key, body=self.add(Body(self.face(shape, color, False, 0), 13 + n * self.EACH, pop=not self.fresh, wait=n * .06)), badge=None, shut=False)
            if mood == 'waiting' and f.get('mood') != 'waiting':
                f['body'].kick(200)
            f.update(shape=shape, color=color, mood=mood)
            text = '!' if mood == 'waiting' else '' if not unread else '9+' if unread > 9 else str(unread)
            if text != f.get('text', ''):
                if f['badge']:
                    for b in f['badge']:
                        self.drop(b)
                    f['badge'] = None
                if text:
                    f['badge'] = [self.add(Body(self.count_dot(text == '!'), 0, off=8, pop=True)), self.add(Body(self.count_text(text), 0, off=8, pop=True))]
            f['text'] = text
            self.friends.append(f)
        for f in had.values():
            for b in (f['body'], *(f['badge'] or ())):
                self.drop(b)
            self.away.pop(f['body'], None)
        self.more.set('+%d' % over if over else '')
        self.label.set(label)
        self.dress()
        self.place()
        self.move_on()

    def face(self, shape, color, shut, look):
        return K.friend(shape, color, shut, look, G.SHAPES)

    def count_dot(self, urgent):
        return K.ball(5.8, RED if urgent else SKY)

    def count_text(self, words):
        return sign_text(words, 9.5, WHITE)

    def dress(self):
        """Eyes open or shut, looking left or right."""
        for f in self.friends:
            f['body'].pic = self.face(f['shape'], f['color'], f['shut'] or f['mood'] == 'asleep', self.gaze)
            f['body'].pale = .6 if f['mood'] == 'asleep' else 1.0

    def place(self):
        x = 0.0
        for f in self.friends:
            f['home'] = x + 13
            if f['body'] not in self.away:
                f['body'].x.t = x + 13
            for b in f['badge'] or ():
                if not b.x.x:
                    b.x.snap(x + 22)
                b.x.t = x + 22
            x += self.EACH
        for w in (self.more, self.label):
            if w.text:
                x = w.place(x + 5)
        self.wide.t, self.spots = x, [('friends', 0, x)] if x else []

    def blink(self):
        if self.friends and self.bar.painted > time.monotonic() - 3:
            f = random.choice(self.friends)

            def shut(on):
                f['shut'] = on
                self.dress()
                self.move_on()
            shut(True)
            self.later(130, lambda: shut(False))
        self.later(random.randint(1200, 3200), self.blink)

    def near_at(self, x):
        super().near_at(x)
        gaze = 0.0 if x is None or not self.friends else round(clamp((x - self.x - self.w / 2) / 200, -1, 1) * 1.2 * 2) / 2
        if gaze != self.gaze:
            self.gaze = gaze
            self.dress()
            self.move_on()

    # --- errands. A path says for each moment where on the bar, how high and how much turned
    def send_off(self, f, path, length):
        self.away[f['body']] = (path, time.monotonic(), length)
        self.move_on()

    def fetch(self, left, right):
        """The first one flies to the title, sweeps it away from right to left and comes back. False: it is not at home."""
        if not self.friends or self.friends[0]['body'] in self.away or self.friends[0]['mood'] == 'asleep':
            return False
        home = self.x + self.friends[0]['home']

        def path(t):
            if t < .62:
                k = ease(t / .62)
                return mix(home, right, k), -7 * math.sin(k * math.pi) - 3, -14
            if t < 1.12:
                k = (t - .62) / .5
                return mix(right, left, k), -3 - 3 * math.sin(k * 20), -10
            if t < 1.3:
                return left, -4, 0
            k = ease(clamp((t - 1.3) / .7))
            return mix(left, home, k), -7 * math.sin(k * math.pi) - 2 * (1 - k), 12
        self.send_off(self.friends[0], path, 2.0)
        return True

    def ring(self, x):
        """The last one hops to the bell. False: it is not at home."""
        f = self.friends[-1] if self.friends else None
        if f is None or f['body'] in self.away or f['mood'] == 'asleep':
            return False
        home = self.x + f['home']

        def hops(k, a, b, high):
            i = min(2, int(k * 3))
            r = k * 3 - i
            return mix(a, b, (i + r) / 3), -high * 4 * r * (1 - r), 0

        def path(t):
            if t < .62:
                return hops(t / .62, home, x, 11)
            if t < .85:
                return x, 0, -18 * math.sin((t - .62) / .23 * math.pi)
            return hops(clamp((t - .85) / .62), x, home, 10)
        self.send_off(f, path, 1.5)
        return True

    def lively(self):
        return bool(self.friends) and (bool(self.away) or self.dancing() or any(f['mood'] in ('working', 'waiting') for f in self.friends))

    def dancing(self):
        return bool(self.news.song.get('playing')) and self.known is not None and any(f['mood'] != 'asleep' for f in self.friends)

    def live(self, now, dt):
        dance = self.dancing()
        for i, f in enumerate(self.friends):
            b = f['body']
            if b in self.away:
                path, since, length = self.away[b]
                t = now - since
                x, y, turn = path(min(t, length))
                b.x.snap(x - self.x)
                b.y.x, b.y.v, b.r.t, b.hop, b.sway = y, 0.0, turn, 0.0, 0.0
                self.kept = None
                self.bar.queue_draw()
                if t >= length:
                    del self.away[b]
                    b.r.t = 0.0
                    b.x.t = f['home']
                    b.q.v += 5
            elif f['mood'] in ('working', 'waiting'):
                quick = 9 if f['mood'] == 'waiting' else 7
                b.sway, b.hop = math.sin(now * quick) * 6, -abs(math.sin(now * quick)) * (4 if quick == 9 else 2)
            elif dance and f['mood'] != 'asleep':
                b.sway, b.hop = math.sin(now * 6 + i * 1.1) * 7, -abs(math.sin(now * 6 + i * 1.1)) * 2.6
            elif b.sway or b.hop:
                k = math.exp(-dt * 10)
                b.sway, b.hop = (b.sway * k, b.hop * k) if abs(b.sway) + abs(b.hop) > .1 else (0.0, 0.0)
                self.bar.queue_draw()
                self.kept = None

    def show(self, snap, scale, now):
        rows = [b for b in (*self.gone, *self.bodies) if b not in self.away]
        for layer in (0, 1):
            for b in rows:
                b.put(snap, layer, scale, now)

    def show_travellers(self, snap, scale):
        if self.away:
            snap.save()
            snap.translate(point(self.x, 0))
            for layer in (0, 1):
                for b in self.away:
                    b.put(snap, layer, scale, time.monotonic())
            snap.restore()

    def lamps(self):
        return ((self.w / 2, MINT, 80, .45),) if self.friends else ()

    def click(self, button, x, y):
        i = min(len(self.friends) - 1, int(x * self.w / self.EACH)) if self.friends else -1
        if i >= 0 and self.friends[i]['body'] not in self.away:
            self.friends[i]['body'].kick(170)
            self.move_on()
        tell({1: 'toggle', 2: 'read_all', 3: 'focus'}.get(button, 'state'))

    def tooltip(self):
        s = getattr(self, 'snap', None)
        if s is None:
            return 'Grok Bot · 正在读取状态'
        return G.summary(s) + '\n左键：展开 BOT 小队 · 右键：打开 Grok Bot · 中键：全部标为已读' + ('\n' + s['error'] if s.get('error') else '')

    def stop(self):
        self.news.ears.discard(self.music)
        super().stop()


FACES = dict(clock=Sun, agenda=Leaf, media=Song, ruler=Programs, tray=Letters, bell=Rung, status=Signs, battery=Charge, record=Tape, grok=Friends)
