"""The bar as three pieces of glass (bar.face = "fused"): heavy dark words, plain signs, and one blue, on what is chosen.

Each class stands in for the component of the same place in the layout and keeps what that does on a click, on the wheel and
as a tooltip; most of that comes from stickers.py. The glass and the blue drop are in ../fused.py.
"""
import time

import fused as F
import grok_faces as G
import spectrum
import stickers as K
from components.agenda import Agenda
from components.battery import Battery
from components.bell import Bell
from components.clock import Clock
from components.media import Media
from components.record import Record
from components.stickers import APPS, Friends, Letters, Plain, Programs, Signs, Song, Sticky
from components.words import Wordy
from draw import point, rect, rgba, rounded
from settings import read_json
from stickers import MID, Body, Sp, clamp

ON = '#ffffff'                                             # words and signs on blue


class Solid(Sticky):
    """What they have in common: one layer without an edge, and white where the blue drop lies below."""

    def __init__(self, name, bar):
        self.name, self.bar = name, bar
        self.load_options()                                # prepare() asks for them already
        super().__init__(name, bar)

    def on(self, key, usual=True):
        """A switch of the settings (component.NAME.KEY)."""
        v = self.opts.get(key, usual)
        return usual if not isinstance(v, bool) else v

    @property
    def ink(self):
        return self.colors['text']

    @property
    def soft(self):
        return self.colors['soft']

    @property
    def blue(self):
        return self.colors['accent']

    def sign(self, names, x, size=20.0, dim=(), color=None, off=0.0):
        """A sign that turns white on the drop."""
        b = self.add(Body(F.sign(names, color or self.ink, size, dim), x, off=off))
        b.twin = F.sign(names, ON, size, dim)
        return b

    def recut(self, body, names, size=20.0, dim=(), color=None):
        body.pic, body.twin = F.sign(names, color or self.ink, size, dim), F.sign(names, ON, size, dim)

    def near_at(self, x):
        pass

    def shiver(self, x):
        pass

    def glow(self, *_):
        pass

    def drops(self):
        """[(drop, what to take off its places)] that may lie below it."""
        return [(self.bar.fuse.drop, self.x + self.origin())]

    def show(self, snap, scale, now):
        if self.middle:
            snap.translate(point(round(self.origin() * scale) / scale if self.wide.settled else self.origin(), 0))
        rows = (*self.gone, *self.bodies)
        self.extra(snap, 1)
        for b in rows:
            b.put(snap, 1, scale, now)
        low = -self.origin() - 9 if self.middle else -9
        for drop, dx in self.drops():
            if drop.there and drop.r.x - dx > low and drop.l.x - dx < low + self.wide.x + 18:
                snap.push_clip(rect(low, 0, self.wide.x + 18, 44))
                clip, area = drop.shape(dx)
                snap.push_rounded_clip(clip)
                snap.push_opacity(clamp(drop.a.x))
                snap.append_color(rgba(self.blue), area)
                for b in rows:
                    b.put(snap, 1, scale, now, True)
                snap.pop()
                snap.pop()
                snap.pop()

    # the drop comes up below the part of it that the pointer is on
    def rises(self, spot):
        """The parts for which it does."""
        return True

    def point_at(self, spot):
        self.over = spot
        fuse = self.bar.fuse
        if spot is None or not self.rises(spot):
            if fuse.on and fuse.on[0] is self:
                fuse.hover(None, None)
        elif not fuse.on or fuse.on != (self, spot):
            l, r = self.middle_of(spot)
            fuse.hover(self, spot, l, r)

    def middle_of(self, spot):
        return self.where(spot)

    def stop(self):
        if self.bar.fuse.on and self.bar.fuse.on[0] is self:
            self.bar.fuse.hover(None, None)
        super().stop()


# ------------------------------------------------------------------ the components
class Hours(Solid, Clock):
    says = ('weather',)

    def prepare(self):
        self.word, self.beside = F.word(self, 20.5, 900, self.ink), F.word(self, 13, 700, self.soft)
        self.form = ('%-I' if self.on('twelve', False) else '%H') + (':%M:%S' if self.on('seconds', False) else ':%M')

    def rises(self, spot):
        return False

    def aside(self):
        """The small words next to the time."""
        t = time.localtime()
        words = [dict(day='%d月%d日' % (t.tm_mon, t.tm_mday), week='周' + '一二三四五六日'[t.tm_wday],
                      both='%d月%d日 周%s' % (t.tm_mon, t.tm_mday, '一二三四五六日'[t.tm_wday])).get(self.opts.get('date'), '')]
        if self.on('weather', False):
            words.append(self.news.weather())
        return '  '.join(w for w in words if w)

    def renew(self):
        now, aside = time.strftime(self.form), self.aside()
        if (now, aside) == (self.word.text, self.beside.text):
            return False
        self.word.set(now, first=self.word.text == '', wait=0, pace=.05)
        self.beside.set(aside, first=self.fresh, wait=.05, pace=.02)
        self.place()
        return True

    def place(self):
        x = self.word.place(0)
        self.wide.t = self.beside.place(x + 8) if self.beside.text else x
        self.spots = [('time', 0, self.wide.t)]

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def tooltip(self):
        w = self.news.weather()
        return (w + '\n' if w else '') + '点一下打开时钟、计时器和日历'


class Next(Solid, Agenda):
    """What is on now or comes next, with its time in blue; without anything the day."""
    says = ('events',)

    def prepare(self):
        self.when, self.what = F.word(self, 14.5, 900, self.blue), F.word(self, 14.5, 700, self.ink)

    def rises(self, spot):
        return False

    def renew(self):
        now, t = time.time(), time.localtime()
        e = next((e for e in self.news.events if not e['done'] and e['until'] > now), None)
        when, how = '%d:%02d' % (e['minute'] // 60, e['minute'] % 60) if e else '', self.opts.get('when')
        if e and how == 'left':
            m = e['minute'] - t.tm_hour * 60 - t.tm_min
            when = self.span(m) + '后' if m > 0 else '还剩' + self.span(max(1, round((e['until'] - now) / 60)))
        elif how == 'none':
            when = ''
        what = F.shorten(e['title'], 14.5, 700, self.num('length', 150, 40, 420)) if e else '' if self.opts.get('idle') == 'none' else \
            '没有安排' if self.opts.get('idle') == 'words' else '%d月%d日 周%s' % (t.tm_mon, t.tm_mday, '一二三四五六日'[t.tm_wday])
        if (when, what) == (self.when.text, self.what.text) and not self.fresh:
            return False
        self.when.set(when, first=self.fresh, wait=0, pace=.02)
        self.what.set(what, color=self.ink if e else self.soft, first=self.fresh, wait=.06, pace=.02)
        self.place()
        return True

    def place(self):
        x = self.when.place(0) if self.when.text else 0
        self.wide.t = self.what.place(x + (7 if x else 0)) if self.what.text else x
        self.spots = [('event', 0, self.wide.t)] if self.wide.t else []

    @staticmethod
    def span(m):
        return '%d分' % m if m < 60 else '%d时' % (m // 60) if m % 60 == 0 else '%d时%d分' % divmod(m, 60)

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def scroll(self, steps, axis, starts):
        pass

    def tooltip(self):
        return '点一下看时间轴、加日程 · 右键设置'


class Tune(Solid, Song):
    """Its picture, the song, who sings it, and four small bars that follow the sound."""
    BANDS = (1, 4, 8, 12)

    def prepare(self):
        self.disc, self.known, self.playing, self.spin = None, None, False, 0.0
        self.name_, self.artist = F.word(self, 15, 700, self.ink), F.word(self, 13, 500, self.soft)
        self.level, self.wanted, self.heard_at, self.end = [0.0] * 16, [0.0] * 16, 0.0, 0.0

    def rises(self, spot):
        return False

    def renew(self):
        s = self.news.song
        title = ' '.join(s.get('title', '').split())
        if not s.get('playing') and self.opts.get('paused') == 'hide':
            title, s = '', {}
        now = (title, s.get('artist', ''), s.get('art', ''))
        self.playing = bool(s.get('playing'))
        if now == self.known:
            return
        before, self.known = self.known, now
        if before and before[:2] == now[:2]:
            return self.look(now[2]) if self.on('cover') else None
        if title and self.on('cover'):
            self.look(now[2])
        elif self.disc:
            self.drop(self.disc)
            self.disc = None
        first = self.fresh
        long = self.num('length', 190, 60, 460)
        name = F.shorten(title, 15, 700, long)
        self.name_.set(name, first=first, wait=.10, pace=.018, all_new=True)
        room = long + 60 - sum(F.advance(ch, 15, 700) for ch in K.split(name))
        artist = F.shorten(now[1], 13, 500, room)
        self.artist.set(artist if self.on('artist') and len(artist) > 3 or not artist.endswith('…') else '', first=first, wait=.16, pace=.018, all_new=True)
        self.place()

    def look(self, art):
        image = K.cover(art)
        picture = F.cover(image, art if image is not None else '')
        if self.disc is None:
            self.disc = self.add(Body(picture, 12, pop=not self.fresh))
        elif self.disc.pic is not picture:                 # the new one grows over the old one
            old = self.disc
            self.disc = self.add(Body(picture, 12, pop=True))
            self.disc.s.k, self.disc.s.c = 230, 22
            old.fade = Sp(1, 90, 19)
            self.after(.22, lambda: self.drop(old, 'rise') or setattr(old.y, 't', 0.0))

    def place(self):
        if not self.name_.text:
            self.wide.t, self.spots = 0.0, []
            return
        x = self.name_.place(33 if self.disc else 0)
        if self.artist.text:
            x = self.artist.place(x + 8)
        self.end = x + 13
        self.wide.t = self.end + 21 if self.opts.get('audio_spectrum') is not False else x
        self.spots = [('song', 0, self.wide.t)]

    def lively(self):
        return bool(self.name_.text) and (self.playing or max(self.level) > .01)

    def live(self, now, dt):
        Song.live(self, now, dt)
        if self.disc:
            self.disc.r.snap(0)
        self.spin = 0.0
        for b in self.name_.bodies:
            b.hop, b.swell = 0.0, 0.0

    def tick(self, now):
        Wordy.tick(self, now)
        wanted = self.playing and self.opts.get('audio_spectrum') is not False and self.bar.painted > now - 2
        spectrum.want(self, 16 if wanted else 0, self.on_spectrum)

    def extra(self, snap, layer):
        if not self.name_.text:
            return
        a = clamp((self.wide.x - self.end) / 21) if self.opts.get('audio_spectrum') is not False else 0.0
        for i, band in enumerate(self.BANDS if a > .3 else ()):
            h = 3.2 + self.level[band] * 14
            x = self.end + i * 6
            area = (round(x, 2), round(MID - h / 2, 2), 3, round(h, 2))
            snap.push_rounded_clip(rounded(*area, 1.5))
            snap.append_color(rgba(self.ink, round(a if self.playing else a * .5, 2)), rect(*area))
            snap.pop()


class Apps(Solid, Programs):
    """The open programs; the drop lies below the one you are in, with its name."""
    says = ('windows',)
    ICON, GAP = 22.0, 12.0

    def prepare(self):
        self.icons, self.current, self.said, self.next_note = {}, None, '', 0.0
        self.name_, self.rows = F.word(self, 15, 900, self.ink), []
        self.lies = F.Drop()
        self.movers.append(self.lies)

    def drops(self):
        return [(self.lies, 0.0)]

    def rises(self, spot):
        return False

    def icon(self, app):
        b = self.add(Body(self.flat(app), 0, base=.75, pop=not self.fresh, wait=0 if self.fresh else .05))
        b.twin = F.outlined(self.news.icon(app), app)
        return b

    def flat(self, app):
        """The icon of a program without the edge that stickers have."""
        return F.on_glass(self.news.icon(app), app, self.ink)

    def renew(self):
        rows, here = self.news.programs(self.bar.output)
        most = int(self.num('most', APPS, 1, 16))
        if len(rows) > most:
            i = next((n for n, r in enumerate(rows) if r[0] == here), 0)
            a = max(0, min(i - most // 2, len(rows) - most))
            rows = rows[a:a + most]
        ids = [r[0] for r in rows]
        if (ids, here) == ([r[0] for r in self.rows], self.current) and not self.fresh:
            self.rows = rows
            return False
        self.rows, self.current = rows, here
        for app in [a for a in self.icons if a not in ids]:
            self.drop(self.icons.pop(app))
        new = [a for a in ids if a not in self.icons]
        for app in new:
            self.icons[app] = self.icon(app)
        self.call_it(self.fresh)
        self.place()
        for app in new:
            self.icons[app].x.snap(self.icons[app].x.t)
        return True

    def call_it(self, first=False):
        words = self.said or (self.news.title(self.current) if self.current else '桌面')
        if not self.on('name') and self.current and not self.said:
            words = ''
        if words != self.name_.text:
            self.name_.set(F.shorten(words, 15, 900, self.num('length', 230, 40, 420)), first=first, wait=.05, pace=.016, all_new=True)

    def place(self):
        alone = self.current not in self.icons             # nothing open here: only the word lies on the drop
        sizes = [self.ICON + (7 + self.name_.width() + 20 if self.name_.text else 16) if r[0] == self.current else self.ICON for r in self.rows]
        own = self.name_.width() + 24 if alone else 0
        total = sum(sizes) + self.GAP * max(0, len(sizes) - 1) + (own + (self.GAP if sizes else 0) if alone else 0)
        x, self.spots = -total / 2, []
        if alone:
            self.name_.place(x + 12)
            self.lies.to(x, x + own, at_once=self.fresh)
            self.spots.append(('name', x, x + own))
            x += own + self.GAP
        for row, w in zip(self.rows, sizes):
            app, body = row[0], self.icons[row[0]]
            if app == self.current:
                body.x.t = x + 8 + self.ICON / 2
                self.name_.place(x + 8 + self.ICON + 7)
                self.lies.to(x, x + w, at_once=self.fresh)
                self.spots += [('app:' + app, x, x + 8 + self.ICON + 3), ('name', x + 8 + self.ICON + 3, x + w)]
            else:
                body.x.t = x + self.ICON / 2
                self.spots.append(('app:' + app, x - 6, x + self.ICON + 6))
            x += w + self.GAP
        self.wide.t = total


class Pile(Solid, Programs):
    """The workspaces as a stack of glass (../deck.py): it says what you are looking at, and opens below the pointer."""
    says = ('windows',)

    def prepare(self):
        self.rows, self.current, self.said, self.next_note, self.spots = [], None, '', 0.0, []
        self.deck = self.bar.deck
        self.movers.append(self)

    def lively(self):
        return False

    def renew(self):
        def seen():
            return self.deck.layout, self.deck.order, self.deck.current, [s.words.now for s in self.deck.sheets.values()]
        before = seen()
        return self.deck.read() and before != seen() or self.fresh

    def heard(self, what):
        if what in self.says and self.renew():
            self.deck.wake()

    def move_on(self):
        if not self.deck.out:                              # else its window does all that
            super().move_on()

    def step(self, *a):                                    # both the picture of a component, and a mover: see Sticky.step
        if len(a) == 1:
            return False if self.deck.out else self.deck.step(a[0])
        if self.deck.out:
            self.tick_id = 0
            return False
        return super().step(*a)

    def call_it(self, first=False):
        if self.deck.said != self.said:
            self.deck.said = self.said
            self.deck.write()
            self.deck.wake()

    def place(self):
        w = self.deck.w.x - 22
        self.spots = [('name', -w / 2, w / 2)]

    def width(self):
        return max(1.0, self.deck.w.x - 22)

    def origin(self):
        return self.width() / 2

    def rises(self, spot):
        return False

    def show(self, snap, scale, now):
        self.place()
        if not self.deck.out:
            snap.translate(point(round(self.origin() * scale) / scale if not self.deck.w.v else self.origin(), 0))
            self.deck.paint(snap, scale)

    def draw(self, snap, x, y, h):
        if self.deck.out:
            self.kept = None
        else:
            super().draw(snap, x, y, h)

    # --- the pointer
    def near(self, on):
        if on:
            if self.bar.settings.bar['opens'] != 'click':
                self.deck.soon()
        else:
            self.deck.never()
            self.deck.shut_off = False

    def leave(self):
        self.over, self.hovered = None, False
        self.deck.never()
        self.deck.shut_off = False

    def move(self, x, y):
        self.hovered = True

    def click(self, button, x, y):
        if button == 1:
            self.deck.shut_off = False
            self.deck.soon(0)
        else:
            super().click(button, x, y)

    def tooltip(self):
        return ''


class Ways(Solid, Letters):
    """The input method, an arrow for the tray, and what is pinned beside it."""
    says = ('ime',)

    def prepare(self):
        self.word = F.word(self, 15.5, 700, self.ink)
        self.first = 30.0 if self.on('ime') else 0.0       # where the arrow begins
        self.arrow = self.sign('down', self.first + 10, 17, color=self.soft) if self.on('arrow') else None
        self.ime, self.pins, self.read = None, {}, None

    def renew(self):
        if self.on('ime') and self.news.ime != self.ime:
            self.ime = self.news.ime
            self.word.set('中' if self.ime == '中' else 'En', first=self.fresh, wait=0, pace=.03, all_new=True)
        self.place()

    def place(self):
        w, x = self.word.width(), self.first
        self.word.place(10 - w / 2)
        self.spots = [('ime', 0, 22)] if x else []
        if self.arrow:
            self.spots.append(('chev', x, x + 20))
            x += 24
        for k, b in self.pins.items():
            b.x.t = x + 10
            self.spots.append(('pin:' + k, x, x + 20))
            x += 26
        self.wide.t = max(0.0, x - (6 if self.pins else 4 if self.arrow else 8))

    def tick(self, now):
        due = now >= self.next_check
        Wordy.tick(self, now)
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
                        self.pins[k] = self.add(Body(K.pic(('flat pin', k), 30, 30, K.program(png, 'pin ' + k).paint, 0), 60, base=.65, pop=True))
                self.place()
                self.move_on()

    def rises(self, spot):
        return spot in ('ime', 'chev')

    def middle_of(self, spot):
        l, r = self.where(spot)
        return l - (1 if spot == 'ime' else 0), r - (1 if spot == 'ime' else 0)

    def click(self, button, x, y):
        super(Letters, self).click(button, x, y)


class Notes(Solid, Bell):
    """The bell and how many are waiting."""
    says = ('notices',)

    def prepare(self):
        self.count, self.quiet = -1, None
        self.bell = self.sign('bell', 11)
        self.badge, self.number_ = None, None

    def renew(self):
        n, quiet = self.news.unread, self.news.dnd
        if quiet != self.quiet:
            self.quiet = quiet
            self.recut(self.bell, ('bell', 'slash') if quiet else 'bell', dim=('bell',) if quiet else ())
        if n == self.count:
            return self.place()
        more, self.count = n > self.count >= 0, n
        for b in (self.badge, self.number_):
            if b:
                self.drop(b)
        self.badge = self.number_ = None
        if n > 0 and self.opts.get('count') == 'dot':
            self.badge = self.add(Body(F.dot(8, 8, self.blue), 18, off=-7, pop=not self.fresh))
            self.badge.twin = F.dot(8, 8, ON)
        elif n > 0 and self.opts.get('count') != 'none':
            words = str(n) if n < 100 else '99+'
            wide = max(14.0, F.advance(words, 10, 900) + 8)
            at = 11 + 7 + wide / 2 - 4
            self.badge = self.add(Body(F.dot(wide, 14, self.blue), at, off=-7, pop=not self.fresh))
            self.badge.twin = F.dot(wide, 14, ON)
            self.number_ = self.add(Body(F.text(words, 10, 900, ON), at, off=-7, pop=not self.fresh))
            self.number_.twin = F.text(words, 10, 900, self.blue)
        if more:
            self.bell.r.v += 620
            for b in (self.badge, self.number_):
                if b:
                    b.q.v += 5
        self.place()

    def place(self):
        gone = self.on('hide', False) and self.count <= 0 and not self.quiet
        self.bell.s.t = 0.0 if gone else 1.0
        self.wide.t = 0.0 if gone else 36.0 if self.number_ else 25.0 if self.badge else 22.0
        self.spots = [] if gone else [('bell', 0, 22)]

    def click(self, button, x, y):
        self.bell.r.v += 420
        self.move_on()
        super().click(button, x, y)


class State(Solid, Signs):
    """Bluetooth, Wi-Fi, the volume and the brightness. What is being changed gets a bar beside it for a while."""
    canvas = 'capsule_canvas.py'
    says = ('volume', 'brightness')
    LONG = 96.0

    def prepare(self):
        self.blue_ = self.sign('blue', 11)
        self.wifi = self.sign(('arc0', 'arc1', 'arc2'), 44)
        self.speaker = self.sign('speaker', 77)
        self.waves = [self.sign(n, 77) for n in ('wave1', 'wave2', 'cross')]
        self.sun = self.sign('sun', 110)
        for b in self.waves:
            b.fade = Sp(0, 200, 28)
        self.net, self.known, self.light = None, None, None
        self.lamp, self.top = next(((d, None) for d in self.lamps_()), (None, None))
        self.top = self.raw('max_brightness') or 1
        self.shown = dict(volume=Sp(0, 210, 24), brightness=Sp(0, 210, 24))
        self.value = dict(volume=Sp(0, 420, 40), brightness=Sp(0, 420, 40))
        self.movers += [*self.shown.values(), *self.value.values()]
        self.until, self.ready = dict(volume=0.0, brightness=0.0), time.monotonic() + 3
        self.percent = F.word(self, 13, 700, self.ink) if self.on('number', False) else None
        self.shows = [k for k in ('bluetooth', 'wifi', 'volume', 'brightness') if self.on(k)]
        for k, bodies in dict(bluetooth=[self.blue_], wifi=[self.wifi], volume=[self.speaker, *self.waves], brightness=[self.sun]).items():
            for b in bodies if k not in self.shows else ():
                b.s.snap(0)
        self.starts = {}
        self.look_at_light()

    @staticmethod
    def lamps_():
        from pathlib import Path
        return [d for d in sorted(Path('/sys/class/backlight').glob('*'), key=lambda d: d.name != 'intel_backlight') if (d / 'max_brightness').exists()]

    def present(self, what):
        """Its bar comes out, and goes when nothing has happened for a while."""
        now = time.monotonic()
        if now < self.ready or what not in self.shows or not self.on('bars'):
            return
        self.until[what] = now + 1.5
        if not self.shown[what].t:
            self.shown[what].t = 1.0
            for other in self.shown:
                if other != what and self.shown[other].t:
                    self.shown[other].t = 0.0
            self.later(1550, lambda: self.put_away(what))
        self.move_on()

    def put_away(self, what):
        rest = self.until[what] - time.monotonic()
        if self.shown[what].t and (rest > 0 or self.over == what + ' bar'):
            self.later(int(max(.3, rest) * 1000) + 40, lambda: self.put_away(what))
        else:
            self.shown[what].t = 0.0
            self.move_on()

    def look_at_light(self):
        v = self.raw('brightness')
        now = None if v is None else v / self.top
        if now == self.light:
            return False
        first, self.light = self.light is None, now
        self.value['brightness'].t = now or 0.0
        if first:
            self.value['brightness'].snap(now or 0.0)
            if now is None:
                self.sun.s.snap(0)
        else:
            self.present('brightness')
        return True

    def renew(self):
        self.look_at_light()
        v, muted = self.news.volume, self.news.muted
        if (v, muted) == self.known:
            return
        before, self.known = self.known, (v, muted)
        self.value['volume'].t = 0.0 if muted else v
        for b, on in zip(self.waves, (v > .04 and not muted, v > .5 and not muted, muted)):
            b.fade.t = 1.0 if on else 0.0
        self.recut(self.speaker, 'speaker', dim=('speaker',) if muted else ())
        if self.percent and 'volume' in self.shows:
            self.percent.set('静音' if muted else str(round(v * 100)), first=self.fresh, wait=0, pace=0)
        if before is None or self.fresh or not self.news.heard:
            self.value['volume'].snap(self.value['volume'].t)
            for b in self.waves:
                b.fade.snap(b.fade.t)
        else:
            self.speaker.q.v += 1.4
            self.present('volume')

    def live(self, now, dt):
        """Everything stands where the bars leave room."""
        x, self.spots = 11.0, []                           # x: the middle of the next sign
        for what in self.shows:
            if what == 'brightness' and self.light is None:
                continue
            for body in dict(bluetooth=[self.blue_], wifi=[self.wifi], volume=[self.speaker, *self.waves], brightness=[self.sun])[what]:
                body.x.snap(x)
            self.spots.append((what, x - 11, x + 11))
            if what == 'volume' and self.percent:
                x = self.percent.place(x + 14) - 11
            if what in self.shown:
                self.starts[what], more = x + 15, clamp(self.shown[what].x, 0, 1.1) * self.LONG
                if more > 30:
                    self.spots.append((what + ' bar', x + 13, x + 11 + more - 6))
                x += more
            x += 33
        self.wide.snap(max(0.0, x - 22))

    def place(self):
        self.live(0, 0)

    def extra(self, snap, layer):
        for what, l in self.starts.items():
            k = clamp(self.shown[what].x, 0, 1.1)
            if k > .06:
                w = k * self.LONG - 14
                if w > 6:
                    alpha = clamp(k * 1.5 - .4)
                    for width, color in ((w, rgba(self.ink, round(.15 * alpha, 2))), (max(9.0, w * clamp(self.value[what].x)), rgba(self.blue, round(alpha, 2)))):
                        area = (round(l, 1), MID - 4.5, round(width, 1), 9)
                        snap.push_rounded_clip(rounded(*area, 4.5))
                        snap.append_color(color, rect(*area))
                        snap.pop()

    def tick(self, now):
        due = now >= self.next_check
        Wordy.tick(self, now)
        self.look_at_light()
        if due:
            net = self.news.net()
            if net != self.net:
                self.net = net
                bars, blue = net
                self.recut(self.blue_, 'blue', dim=() if blue else ('blue',))
                if bars is None:
                    self.recut(self.wifi, ('arc0', 'arc1', 'arc2', 'slash'), dim=('arc0', 'arc1', 'arc2'))
                else:
                    self.recut(self.wifi, ('arc0', 'arc1', 'arc2'), dim=tuple(n for i, n in enumerate(('arc0', 'arc1', 'arc2')) if i >= max(1, bars) or not bars))
                self.move_on()

    def rises(self, spot):
        return not spot.endswith(' bar')

    def click(self, button, x, y):
        part = self.part(x) or 'wifi'
        if part.endswith(' bar'):
            l, r = next((s[1], s[2]) for s in self.spots if s[0] == part)
            if button == 1:
                self.set_to(part[:-4], clamp((x * self.w - l) / max(1, r - l)))
            return
        if button == 1:
            self.last_cell = part
            self.command('open', cell=part)
        elif button == 2 and part == 'volume':
            self.news.mute()
            self.heard('volume')
        elif button in (2, 3):
            super(Signs, self).click(button, x, y)

    def set_to(self, what, value):
        if what == 'volume':
            self.news.set_volume(value)
            self.heard('volume')
        elif self.light is not None:
            from components.stickers import set_light, threading
            threading.Thread(target=set_light, args=(self.lamp.name, max(1, round(self.top * max(.05, value)))), daemon=True).start()

    def scroll(self, steps, axis, starts):
        part = (self.over or '').replace(' bar', '')
        if part == 'brightness' and self.light is not None:
            self.set_to('brightness', clamp(self.light - .04 * steps))
        elif part == 'volume':
            self.set_to('volume', clamp(self.news.volume - .02 * steps))

    def tooltip(self):
        self.over, was = (self.over or 'wifi').replace(' bar', ''), self.over
        try:
            return Signs.tooltip(self)
        finally:
            self.over = was


class Charge(Plain, Solid, Battery):
    def prepare(self):
        self.body, self.word, self.shown_ = None, F.word(self, 13, 700, self.ink), None
        self.plugged = True

    def rises(self, spot):
        return False

    def tick(self, now):
        Battery.tick(self, now)
        there = self.level is not None and not (self.plugged and self.opts.get('hide_when_plugged') is not False)
        state = (self.level, self.state == 'Charging') if there else None
        if state == self.shown_:
            return
        self.shown_ = state
        if not there:
            if self.body:
                self.drop(self.body)
                self.body = None
            self.word.set('')
            self.wide.t, self.spots = 0.0, []
        else:
            if self.body is None:
                self.body = self.sign(('battery', 'bolt') if state[1] else 'battery', 11, 23)
            self.recut(self.body, ('battery', 'bolt') if state[1] else 'battery', 23)
            self.word.set(str(self.level) if self.on('number') else '', self.colors['error'] if self.level <= 15 and not self.plugged else self.ink, wait=0, pace=.02)
            self.wide.t = self.word.place(28) if self.on('number') else 23.0
            self.spots = [('battery', 0, self.wide.t)]
        self.move_on()

    def extra(self, snap, layer):
        if self.body and self.shown_ and not self.shown_[1]:
            low = self.level <= 15 and not self.plugged
            area = (11 - 11.5 + 4.6, MID - 2.6, max(1.5, 10.6 * self.level / 100), 5.2)
            snap.push_rounded_clip(rounded(*(round(v, 1) for v in area), 1.4))
            snap.append_color(rgba(self.colors['error'] if low else self.ink), rect(*area))
            snap.pop()

    def click(self, button, x, y):
        other = next((c for c in self.bar.all() if c.name == 'status'), None)
        if button == 1 and other is not None:
            other.command('open', cell='brightness')

    def tooltip(self):
        return '电量 %d%%%s' % (self.level or 0, ' · 正在充电' if self.state == 'Charging' else ' · 插着电' if self.plugged else '')


class Tape(Plain, Solid, Record):
    def prepare(self):
        self.dot, self.word = None, F.word(self, 14, 700, self.ink)

    def rises(self, spot):
        return False

    def tick(self, now):
        Record.tick(self, now)

    def pulse(self):
        if self.since is None:
            self.timer = 0
            if self.dot:
                self.drop(self.dot)
            self.dot = None
            self.word.set('')
            self.wide.t, self.spots = 0.0, []
            self.move_on()
            return False
        if self.dot is None:
            self.dot = self.add(Body(F.dot(11, 11, '#ff4d50'), 7, pop=True))
        s = int(time.time() - self.since)
        words = '%d:%02d' % divmod(s, 60) if s < 3600 else '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60)
        if words != self.word.text:
            self.word.set(words, wait=0, pace=0)
            self.wide.t = self.word.place(19)
            self.spots = [('record', 0, self.wide.t)]
            self.dot.q.v += 2.4
            self.move_on()
        return True

    def stop(self):
        Record.stop(self)
        Solid.stop(self)


class Squad(Solid, Friends):
    """Grok Bot's faces, as they are on their island."""
    EACH = 25.0

    def prepare(self):
        Friends.prepare(self)
        self.more, self.label = F.word(self, 12, 700, self.soft), F.word(self, 13, 700, self.colors['error'])

    def heard(self, what):
        pass

    def rises(self, spot):
        return False

    def face(self, shape, color, shut, look):
        return F.face(shape, color, shut, look, G.SHAPES)

    def count_dot(self, urgent):
        return F.dot(13, 13, self.colors['error'] if urgent else self.blue)

    def count_text(self, words):
        return F.text(words, 9.5, 900, ON)

    def dancing(self):
        return False

    def show(self, snap, scale, now):
        for b in (*self.gone, *self.bodies):
            b.put(snap, 1, scale, now)


FACES = dict(clock=Hours, agenda=Next, media=Tune, ruler=lambda name, bar: (Pile if bar.deck is not None else Apps)(name, bar), tray=Ways, bell=Notes, status=State, battery=Charge, record=Tape, grok=Squad)
