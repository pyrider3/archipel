"""The bar as three pieces of glass (bar.face = "fused"): heavy dark words, plain signs, and one blue, on what is chosen.

Each class stands in for the component of the same place in the layout and keeps what that does on a click, on the wheel and
as a tooltip; most of that comes from stickers.py. The glass and the blue drop are in ../fused.py.
"""
import math
import re
import time

import fused as F
import grok_faces as G
import spectrum
import stickers as K
from components.agenda import Agenda
from components.base import Component, command_file, ensure_island, spawn_once, toggle_control
from components.battery import Battery
from components.bell import Bell
from components.clock import Clock
from components.grok import tell
from components.media import Media
from components.record import Record
from components.stickers import APPS, Friends, Letters, Plain, Programs, Signs, Song, Sticky
from components.words import Wordy
from draw import point, rect, rgba, rounded
from settings import HERE, read_json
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
        self.timer_word = F.word(self, 14.5, 900, self.ink)
        self.ring_body, self.ind, self.ind_key = None, None, None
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
        now, aside, ind = self.format_time(self.form), self.aside(), self.timer_state()
        ind_key = (ind[0], ind[2], round(ind[3] * 60), ind[4]) if ind else None
        if (now, aside, ind_key) == (self.word.text, self.beside.text, self.ind_key):
            return False
        self.ind, self.ind_key = ind, ind_key
        self.word.set(now, first=self.word.text == '', wait=0, pace=.05)
        self.beside.set(aside, first=self.fresh, wait=.05, pace=.02)
        if ind:
            kind, _cmd, text, frac, col = ind
            ring_col = col or self.blue
            pic = F.ring(frac, ring_col, self.ink, spin=kind == 'sw')
            if self.ring_body is None:
                self.ring_body = self.add(Body(pic, 0, pop=not self.fresh))
                self.ring_body.fresh = True
            else:
                self.ring_body.pic = pic
            if kind != 'sw':
                self.ring_body.r.snap(0)
            if kind != 'done':
                self.ring_body.pale = 1.0
            self.ring_body.twin = F.ring(frac, ON, ON, spin=kind == 'sw')
            had = bool(self.timer_word.text)
            self.timer_word.set(text, color=ring_col if kind == 'done' else self.ink,
                                first=self.fresh, wait=0, pace=0 if had else .02)
            if kind != 'done':
                for b in self.timer_word.bodies:
                    b.pale = 1.0
        else:
            if self.ring_body is not None:
                self.drop(self.ring_body)
                self.ring_body = None
            if self.timer_word.text:
                self.timer_word.set('', first=self.fresh, wait=0, pace=.015)
        self.place()
        return True

    def place(self):
        x = self.word.place(0)
        if self.beside.text:
            x = self.beside.place(x + 8)
        self.spots = [('time', 0, x)]
        if self.ind and self.ring_body is not None:
            rx = x + 18
            if getattr(self.ring_body, 'fresh', False):
                self.ring_body.x.snap(rx)
                self.ring_body.fresh = False
            self.ring_body.x.t = rx
            end = self.timer_word.place(rx + 12)
            self.spots.append((self.ind[1], x + 6, end))
            x = end
        self.wide.t = x

    def lively(self):
        return bool(self.ind and self.ind[0] in ('sw', 'done'))

    def live(self, now, dt):
        if self.ring_body is None or not self.ind:
            return
        kind = self.ind[0]
        if kind == 'sw':
            self.ring_body.r.snap((self.ring_body.r.x + dt * 180) % 360)
        elif self.ring_body.r.x:
            self.ring_body.r.snap(0)
        pale = (.55 + .45 * math.sin(now * 7)) if kind == 'done' else 1.0
        self.ring_body.pale = pale
        for b in self.timer_word.bodies:
            b.pale = pale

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

    def tooltip(self):
        lines = []
        if self.ind:
            label = {'pm': '番茄钟', 'tm': '计时器', 'sw': '秒表', 'done': '计时结束'}[self.ind[0]]
            lines.append('%s %s' % (label, self.ind[2]))
        w = self.news.weather()
        if w:
            lines.append(w)
        lines.append('点一下打开时钟、计时器和日历')
        return '\n'.join(lines)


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
        elif button == 3:
            self.deck.never()
            self.deck.close(stay=True)
            toggle_control(self.bar.output)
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
    """Bluetooth, Wi-Fi, the volume, the brightness, and macOS-style mic/camera/screen-share privacy dots."""
    canvas = None
    says = ('volume', 'brightness', 'privacy', 'net')
    LONG = 102.0
    PRIV_COLORS = (('cam', '#30d158'), ('mic', '#ff9f0a'), ('screen', '#bf5af2'))

    def prepare(self):
        self.blue_ = self.sign('blue', 11)
        self.wifi = self.sign(('arc0', 'arc1', 'arc2'), 44)
        self.speaker = self.sign('speaker', 77)
        self.waves = [self.sign(n, 77) for n in ('wave1', 'wave2', 'cross')]
        self.sun = self.sign('sun', 110)
        for b in self.waves:
            b.fade = Sp(0, 200, 28, .004)
        self.net, self.known, self.light = None, None, None
        self.light_hold, self.light_drive, self._light_sent_at, self._light_sent_raw = 0.0, False, 0.0, None
        self.scrubbing = None
        self.lamp, self.top = next(((d, None) for d in self.lamps_()), (None, None))
        self.top = self.raw('max_brightness') or 1
        self.shown = dict(volume=Sp(0, 240, 28, .001), brightness=Sp(0, 240, 28, .001))
        self.value = dict(volume=Sp(0, 220, 29, .0005), brightness=Sp(0, 220, 29, .0005))
        self.priv_s = Sp(0, 240, 28, .001)
        self.priv_dots = []
        self.priv_x = 0.0
        self.movers += [*self.shown.values(), *self.value.values(), self.priv_s]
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

    def present(self, what, force=False):
        """Its bar comes out, and goes when nothing has happened for a while."""
        now = time.monotonic()
        if (not force and now < self.ready) or what not in self.shows or not self.on('bars'):
            return
        self.until[what] = now + 1.8
        if not self.shown[what].t:
            self.shown[what].t = 1.0
            for other in self.shown:
                if other != what and self.shown[other].t:
                    self.shown[other].t = 0.0
            self.later(1850, lambda: self.put_away(what))
        self.move_on()

    def put_away(self, what):
        rest = self.until[what] - time.monotonic()
        if self.shown[what].t and (rest > 0 or self.over == what + ' bar' or self.scrubbing == what):
            self.later(int(max(.3, rest) * 1000) + 40, lambda: self.put_away(what))
        else:
            self.shown[what].t = 0.0
            self.move_on()

    def heard(self, what):
        if what == 'brightness':
            # External brightness change (e.g. Fn key via archipel-brightness): smoothly glide bar to exact target
            self.light_drive = False
            if self.news.light is not None:
                v = clamp(self.news.light, 0.0, 1.0)
                self.light = v
                self.light_hold = time.monotonic() + .30
                self._light_sent_raw = round(self.top * v)
                self.value['brightness'].t = v
                self.present('brightness', force=True)
                self.move_on()
                return
            self.light_hold = 0.0
        super().heard(what)

    def look_at_light(self):
        if self.light_drive or time.monotonic() < self.light_hold:
            return False
        v = self.raw('brightness')
        now = None if v is None else v / self.top
        if now == self.light:
            return False
        first, self.light, self._light_sent_raw = self.light is None, now, v
        self.value['brightness'].t = now or 0.0
        if first:
            self.value['brightness'].snap(now or 0.0)
            if now is None:
                self.sun.s.snap(0)
        else:
            self.present('brightness')
            self.move_on()
        return True

    def _drive_light(self, now):
        """Ramp physical backlight in lockstep with the value spring over persistent D-Bus (~60Hz)."""
        if not self.light_drive or self.lamp is None:
            return
        sp = self.value['brightness']
        settled = sp.x == sp.t and not sp.v
        if not settled and now - self._light_sent_at < .016:
            return
        frac = clamp(sp.t if settled else sp.x, .01, 1.0)
        raw = max(1, min(self.top, round(self.top * frac)))
        if raw != self._light_sent_raw:
            from components.stickers import set_light
            set_light(self.lamp.name, raw)
            self._light_sent_raw = raw
            self._light_sent_at = now
        if settled:
            self.light_drive = False
            self.light_hold = max(self.light_hold, now + .25)

    def _sync_net(self):
        bars, bt_on = self.news.net()
        net = (bars, bt_on)
        if net == self.net:
            return False
        self.net = net
        self.recut(self.blue_, 'blue', dim=() if bt_on else ('blue',))
        if bars is None:
            self.recut(self.wifi, ('arc0', 'arc1', 'arc2', 'slash'), dim=('arc0', 'arc1', 'arc2'))
        else:
            self.recut(self.wifi, ('arc0', 'arc1', 'arc2'), dim=tuple(n for i, n in enumerate(('arc0', 'arc1', 'arc2')) if i >= max(1, bars) or not bars))
        return True

    def renew(self):
        self.look_at_light()
        if self._sync_net():
            self.move_on()
        if self.on('privacy', True):
            pr = self.news.privacy or {}
            dots = [col for key, col in self.PRIV_COLORS if pr.get(key)]
            if dots != self.priv_dots:
                self.priv_dots = dots
                self.priv_s.t = 1.0 if dots else 0.0
                self.move_on()
        elif self.priv_dots:
            self.priv_dots = []
            self.priv_s.t = 0.0
            self.move_on()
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
            self.move_on()

    def live(self, now, dt):
        """Everything stands where the bars leave room."""
        x, self.spots = 11.0, []                           # x: the middle of the next sign
        pk = clamp(self.priv_s.x, 0, 1.05)
        if pk > .01:
            n_dots = max(1, len(self.priv_dots))
            pw = (12.0 + (n_dots - 1) * 11.0) * pk
            self.priv_x = x - 3.0
            if pk > .2:
                self.spots.append(('privacy', self.priv_x - 6.0, self.priv_x + pw + 6.0))
            x += pw + 10.0 * pk
        for what in self.shows:
            if what == 'brightness' and self.light is None:
                continue
            for body in dict(bluetooth=[self.blue_], wifi=[self.wifi], volume=[self.speaker, *self.waves], brightness=[self.sun])[what]:
                body.x.snap(x)
            self.spots.append((what, x - 11, x + 11))
            if what == 'volume' and self.percent:
                x = self.percent.place(x + 14) - 11
            if what in self.shown:
                self.starts[what], more = x + 18, clamp(self.shown[what].x, 0, 1.1) * self.LONG
                if more > 4:
                    self.spots.append((what + ' bar', x + 12, x + 11 + more))
                x += more
            x += 33
        self.wide.snap(max(0.0, x - 22))
        if now:
            self._drive_light(now)

    def place(self):
        self.live(0, 0)

    def extra(self, snap, layer):
        pk = clamp(self.priv_s.x, 0, 1.0)
        if pk > .04 and self.priv_dots:
            for i, col in enumerate(self.priv_dots):
                cx = self.priv_x + 4.0 + i * 11.0
                r_halo = 6.2 * pk
                snap.push_rounded_clip(rounded(cx - r_halo, MID - r_halo, r_halo * 2, r_halo * 2, r_halo))
                snap.append_color(rgba(col, .24 * pk), rect(cx - r_halo, MID - r_halo, r_halo * 2, r_halo * 2))
                snap.pop()
                r = 3.6 * pk
                snap.push_rounded_clip(rounded(cx - r, MID - r, r * 2, r * 2, r))
                snap.append_color(rgba(col, pk), rect(cx - r, MID - r, r * 2, r * 2))
                snap.pop()
        for what, l in self.starts.items():
            k = clamp(self.shown[what].x, 0, 1.1)
            if k > .06:
                w = k * self.LONG - 18
                if w > 6:
                    alpha = clamp(k * 1.5 - .4)
                    track = (l, MID - 4.5, w, 9.0)
                    snap.push_rounded_clip(rounded(*track, 4.5))
                    snap.append_color(rgba(self.ink, .15 * alpha), rect(*track))
                    v = clamp(self.value[what].x)
                    if v > .001:
                        fw = min(w, 9.0 * clamp(v / .02) + max(0.0, w - 9.0) * v)
                        fill = (l, MID - 4.5, fw, 9.0)
                        snap.push_rounded_clip(rounded(*fill, min(4.5, fw / 2)))
                        snap.append_color(rgba(self.blue, alpha), rect(*fill))
                        snap.pop()
                    snap.pop()

    def tick(self, now):
        due = now >= self.next_check
        Wordy.tick(self, now)
        self.look_at_light()
        if due and self._sync_net():
            self.move_on()

    def rises(self, spot):
        return not spot.endswith(' bar') and spot != 'privacy'

    def _bar_fraction(self, what, x):
        l = self.starts.get(what, 0.0)
        w = max(1.0, clamp(self.shown[what].x, 0, 1.1) * self.LONG - 18)
        return clamp((x * self.w - l) / w)

    def scrub_start(self, x, y):
        part = self.part(x) or ''
        if not part.endswith(' bar'):
            return False
        what = part[:-4]
        self.scrubbing = what
        self.set_to(what, self._bar_fraction(what, x))
        return True

    def scrub_move(self, x, y):
        if not self.scrubbing:
            return
        self.set_to(self.scrubbing, self._bar_fraction(self.scrubbing, x))

    def scrub_end(self):
        what, self.scrubbing = self.scrubbing, None
        if what:
            self.until[what] = time.monotonic() + 1.8

    def click(self, button, x, y):
        part = self.part(x) or 'wifi'
        if part == 'privacy':
            if button == 1:
                self.last_cell = 'volume'
                self.command('open', cell='volume')
            return
        if part.endswith(' bar'):
            what = part[:-4]
            if button == 1:
                self.set_to(what, self._bar_fraction(what, x))
            return
        if button == 1:
            self.last_cell = part
            self.command('open', cell=part)
        elif button == 2 and part == 'volume':
            self.news.mute()
            self.heard('volume')
        elif button == 3 and part == 'bluetooth':
            from components.base import spawn
            on = bool(self.news.bt_on)
            spawn(['sh', '-c', 'rfkill unblock bluetooth; bluetoothctl power "$1"', 'sh', 'off' if on else 'on'])
        elif button in (2, 3):
            super(Signs, self).click(button, x, y)

    def set_to(self, what, value):
        if what == 'volume':
            self.news.set_volume(clamp(value))
            self.present('volume', force=True)
            self.heard('volume')
        elif self.light is not None:
            v = clamp(value, .01, 1.0)
            self.light = v
            self.light_hold = time.monotonic() + .65
            self.light_drive = True
            self.value['brightness'].t = v
            self.present('brightness', force=True)
            self.move_on()

    def smooth_scroll(self, delta, axis):
        part = (self.over or '').replace(' bar', '')
        if part == 'brightness' and self.light is not None:
            self.set_to('brightness', clamp(self.light - .03 * delta, .01, 1.0))
            return True
        if part == 'volume':
            self.set_to('volume', clamp(self.news.volume - .02 * delta))
            return True
        return False

    def scroll(self, steps, axis, starts):
        self.smooth_scroll(steps, axis)

    def tooltip(self):
        if self.over == 'privacy':
            pr = self.news.privacy or {}
            lines = []
            if pr.get('cam'):
                lines.append('摄像头使用中：' + '、'.join(pr['cam']))
            if pr.get('mic'):
                lines.append('麦克风使用中：' + '、'.join(pr['mic']))
            if pr.get('screen'):
                lines.append('屏幕共享/录屏中：' + '、'.join(pr['screen']))
            return ('\n'.join(lines) + '\n点击打开音频面板') if lines else ''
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


class Squad(Solid, Plain, Component):
    """Grok Bot's faces with the motion they have always had (grok_faces.Faces.svg): they sway and bob, their eyes wander and
    blink, and the others come out from behind the first one. Drawn from few pictures, so that size, reach and speed are free."""
    plugin, plugin_id, widget = '../bar/grok', 'local/grok-bot', 'grok-bot'
    pace = 30
    isolated = True
    BOX = 26.0                                             # how large a face is at 100 %

    def prepare(self):
        self.rows, self.time, self.known, self.snap = [], time.time() % 36000, None, None
        self.next_look = self.next_check = self._last_stat_read = 0.0
        self._file_stamp = None
        self._body_pics, self._eye_pics, self._badge_pics = {}, {}, {}
        self.gaze, self.look_x = Sp(0, 120, 20), None      # where the pointer draws the eyes
        self.more, self.label = F.word(self, 12, 700, self.soft), F.word(self, 13, 700, self.colors['error'])
        self._cache_opts()

    def _cache_opts(self):
        self._big = self.percent('size', 60, 150)
        self._gap = self.num('gap', 20, 10, 40) * self._big
        self._speed = self.percent('speed', 20, 300)
        self._reach = self.percent('reach', 0, 250)
        self._moves = self.opts.get('animate') is not False

    # --- settings
    def percent(self, key, lo, hi):
        return self.num(key, 100, lo, hi) / 100

    @property
    def big(self):
        return self._big

    @property
    def gap(self):
        return self._gap

    def changed(self):
        super().changed()
        self._cache_opts()
        self._body_pics.clear()
        self._eye_pics.clear()
        self._badge_pics.clear()
        self.known, self._file_stamp, self.next_look = None, None, 0.0

    # --- who is there
    def tick(self, now):
        if now >= self.next_check:
            self.next_check = now + 1
            try:
                alive = float((G.RUN / 'island-alive').read_text())
            except (OSError, ValueError):
                alive = 0
            if time.time() - alive > 5:
                ensure_island(self.bar.host, HERE / 'grok/grok_island.py', 8)
        if now >= self.next_look:
            self.next_look = now + .5
            try:
                st1 = (G.RUN / 'snapshot.json').stat()
                s1 = (st1.st_mtime_ns, st1.st_size)
            except OSError:
                s1 = None
            try:
                st2 = (G.DATA / 'bar-pins.json').stat()
                s2 = (st2.st_mtime_ns, st2.st_size)
            except OSError:
                s2 = None
            stamp = (s1, s2)
            if stamp != self._file_stamp or now - self._last_stat_read >= 5.0:
                self._file_stamp, self._last_stat_read = stamp, now
                self.look(G.snapshot())

    def look(self, snap):
        self.snap = snap
        if snap is None or (snap.get('installed') is False and self.opts.get('hide_missing') is not False):
            rows, over, label, lead = [], 0, '', {}
        else:
            others, over = G.members(snap, G.pins(), int(self.num('most', 6, 0, G.LIMIT)))
            others.sort(key=lambda a: (not a.get('waiting'), a['id']))
            lead = next((a for a in snap['agents'] if G.is_lead(a)), None) or {}
            on = snap.get('running')
            seen = {a['id'] for a in others}               # its number counts what no face beside it shows
            count = (lead.get('unread') or 0) + sum(1 for a in snap['agents'] if not G.is_lead(a) and a['id'] not in seen and (a.get('waiting') or a.get('unread'))) if on else 0
            rows = [('lead', 'blob', lead.get('avatarColor') or 'black', snap['mood'] if on else 'asleep', count)]
            rows += [(a['id'], a.get('avatarShape'), a.get('avatarColor'), a.get('state', 'idle') if on else 'asleep', a.get('unread') or 0) for a in others]
            waiting = snap['counts'].get('waiting', 0) if on else 0
            name = snap['agents'][0].get('name') or '' if waiting and snap['agents'] and self.opts.get('show_name') is not False else ''
            label = F.shorten(name, 13, 700, 90) + (' +%d' % (waiting - 1) if name and waiting > 1 else '')
        state = (rows, over, label, bool(lead.get('waiting')), self.big, self.gap, self.opts.get('animate'))
        if state == self.known:
            return
        self.known = state
        had, now = {f['id']: f for f in self.rows}, time.monotonic()
        for f in had.values():
            f['there'], f['busy'] = False, True
        for n, (key, shape, color, mood, unread) in enumerate(rows):
            f = had.get(key)
            if f is None:
                seed = 0
                for c in key.encode():
                    seed = (seed * 31 + c) % 36000
                f = had[key] = dict(id=key, p=1.0 if self.fresh or key == 'lead' else 0.0, start=now + n * .065, ahead=0 if key == 'lead' else seed % 1080 / 30,
                                    mood=None, since=-9.0, ease=None)
            if mood != f['mood']:
                f['mood'], f['since'] = mood, now
            f.update(there=True, busy=True, n=n, shape=shape if shape in G.SHAPES else 'blob', text='!' if (lead.get('waiting') if key == 'lead' else mood == 'waiting') else '' if not unread else '9+' if unread > 9 else str(unread),
                     color=G.PALETTE.get(color) or (color if isinstance(color, str) and re.fullmatch('#[0-9A-Fa-f]{6}', color) else '#F0F0F2'))
        self.rows = sorted(had.values(), key=lambda f: f['n'])
        self.more.set('+%d' % over if over else '')
        self.label.set(label)
        self.place()
        self.move_on()

    def place(self):
        n = sum(f['there'] for f in self.rows)
        x = (self.BOX * self.big + (n - 1) * self.gap + (3 if n > 1 else 0)) if n else 0.0
        for w in (self.more, self.label):
            if w.text:
                x = w.place(x + 5)
        self.wide.t, self.spots = x, [('friends', 0, x)] if x else []

    # --- motion
    @property
    def moves(self):
        return self._moves

    def lively(self):
        return self._moves and any(f['mood'] != 'asleep' for f in self.rows) or any(f['ease'] is None or f['busy'] for f in self.rows)

    def near_at(self, x):
        want = 0.0
        if x is not None and self.rows and self.opts.get('follow') is True and abs(x - self.x - self.w / 2) < 420:
            want = clamp((x - self.x - self.w / 2) / 160, -1, 1)
        if want != self.gaze.t:
            self.gaze.t = want
            for f in self.rows:
                f['busy'] = True
            self.move_on()

    def live(self, now, dt):
        self.time += dt * self._speed
        self.gaze.step(dt, .002)
        k = 1 - math.exp(-dt * 9)
        for f in list(self.rows):
            mood = f['mood']
            want = (dict(asleep=.66, idle=1, working=.74, unread=.9, waiting=1.22).get(mood, 1), float(mood == 'asleep'), float(mood == 'working'),
                    float(mood == 'waiting'), .4 if mood == 'asleep' else 1.0)
            old = f['ease'] or want
            f['ease'] = tuple(w if abs(w - v) < .004 else v + (w - v) * k for v, w in zip(old, want))
            if now >= f['start'] or not f['there']:
                f['p'] = clamp(f['p'] + (dt if f['there'] else -dt) / .3, 0, 1)
            f['busy'] = f['ease'] != want or f['p'] != f['there'] or not self.gaze.t == self.gaze.x
            if not f['there'] and f['p'] <= 0:
                self.rows.remove(f)

    def pose(self, f, now):
        """(how it is turned, how high, how large, its eyes: x, y, how far open, their slant), in units of 40 to a face."""
        openness, asleep, working, waiting, _a = f['ease']
        gaze = gaze_y = angle = hop = 0.0
        breath, slant = 1.0, -28 + 20 * waiting - 6 * working
        if self._moves:
            far, s = self._reach, self.time + f['ahead']
            t, awake = s % 36, 1 - asleep
            for a, b in zip(G.POSES, G.POSES[1:]):
                if a[0] <= t < b[0]:
                    k = clamp((t - a[0] - .25) / .48, 0, 1)
                    k = k * k * (3 - 2 * k)
                    gaze, gaze_y, slant = (a[i] + (b[i] - a[i]) * k for i in (1, 2, 3))
                    break
            most = max(1.0, far)                           # the eyes stay on the face
            gaze, gaze_y, slant = clamp(gaze * far, -5.5, 5.5), clamp(gaze_y * far, -4, 4), -28 + (slant + 28) * min(far, 1.4)
            gaze = gaze * (1 - .35 * working) + math.sin(s * 4.2) * 1.5 * min(most, far) * working
            slant -= 8 * working
            angle = (math.sin(s * 1.37) * 6 + math.sin(s * .63) * 2 + math.sin(s * 7) * 4 * waiting) * far * awake
            hop = (math.sin(s * 2.3) * .9 - max(0, math.sin(s * 3)) * 1.1 * waiting) * far * awake
            breath = 1 + .025 * math.sin(s * 2.1) * far * awake
            openness *= 1 + .17 * math.sin(s * 1.8) * min(far, 1.5) * awake
            for at in G.BLINKS:
                d = abs(t - at)
                if d < .15:
                    openness *= 1 - awake * .88 * (1 - d / .15)
            if f['mood'] == 'unread' and now - f['since'] < .65:
                hop -= 2 * far * math.sin((now - f['since']) / .65 * math.pi)
            gaze, gaze_y = gaze * awake, gaze_y * awake
        slant += (-72 - slant) * asleep
        if self.gaze.x:
            gaze += (self.gaze.x * 5 - gaze) * abs(self.gaze.x)
        if f['shape'] != 'blob':
            gaze, gaze_y = gaze * .65, gaze_y * .65
            angle += -18 if f['shape'] == 'tablet' else -12
        return angle, hop, breath, gaze, gaze_y + .5 - 1.1 * working, max(2.2, 9.8 * openness), slant

    # --- drawing
    def _body_pic(self, shape, color):
        key = (shape, color)
        p = self._body_pics.get(key)
        if p is None:
            p = self._body_pics[key] = F.grok_body(shape, color, G.SHAPES)
        return p

    def _eye_pic(self, near):
        p = self._eye_pics.get(near)
        if p is None:
            p = self._eye_pics[near] = F.grok_eye(near)
        return p

    def show(self, snap, scale, now):
        big = self._big
        unit, x, at = self.BOX * big / 40, 0.0, []
        for f in self.rows:
            p = f['p'] ** 2 * (3 - 2 * f['p'])
            x += self._gap * p if f['id'] != 'lead' else 0
            at.append((f, x, p))
        q = round(scale * unit * 2, 3)
        for f, x, p in reversed(at):                       # the first one lies on top: the others come out from behind it
            if f['ease'] is None or p <= .01:
                continue
            angle, hop, breath, gaze, gaze_y, high, slant = self.pose(f, now)
            alpha = p * f['ease'][4]
            if alpha < .995:
                snap.push_opacity(alpha)
            snap.save()
            snap.translate(point(x + 20 * unit, MID + hop * unit))
            snap.rotate(angle)
            snap.scale(unit * breath, unit * breath)
            self.stamp(snap, self._body_pic(f['shape'], f['color']), q)
            near = max(2.5, round(high * 2) / 2)
            eye = self._eye_pic(near)
            ey_scale = high / near
            for side in (-1, 1):
                snap.save()
                snap.translate(point(4 * side + gaze, gaze_y - side))
                snap.rotate(slant)
                snap.scale(1, ey_scale)
                self.stamp(snap, eye, q)
                snap.restore()
            snap.restore()
            if alpha < .995:
                snap.pop()
            if f['text']:
                self.badge(snap, f['text'], x + 21.5 * big, MID + 7.5 * big, p, scale)
        for b in (*self.gone, *self.bodies):
            b.put(snap, 1, scale, now)

    @staticmethod
    def stamp(snap, p, q):
        snap.append_texture(p.at(q)[1], rect(-p.w / 2, -p.h / 2, p.w, p.h))

    def badge(self, snap, text, x, y, p, scale):
        k = max(.85, min(1.15, self._big))
        col = self.colors['error'] if text == '!' else self.blue
        pair = self._badge_pics.get((text, col))
        if pair is None:
            w = 17 if len(text) > 1 else 12.5
            pair = self._badge_pics[(text, col)] = (F.dot(w, 12.5, col), F.text(text, 9.5, 900, ON))
        snap.save()
        snap.translate(point(round(x * scale) / scale, round(y * scale) / scale))
        snap.scale(k * p, k * p)
        q = round(scale * k, 3)
        self.stamp(snap, pair[0], q)
        self.stamp(snap, pair[1], q)
        snap.restore()

    def rises(self, spot):
        return False

    def click(self, button, x, y):
        tell({1: 'toggle', 2: 'read_all', 3: 'focus'}.get(button, 'state'))

    tooltip = Friends.tooltip


FACES = dict(clock=Hours, agenda=Next, media=Tune, ruler=lambda name, bar: (Pile if bar.deck is not None else Apps)(name, bar), tray=Ways, bell=Notes, status=State, battery=Charge, record=Tape, grok=Squad)
