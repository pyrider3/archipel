"""The bar as a row of words: heavy type and thin signs on a plain dark strip, no capsules (bar.face = "words").

Each class here stands in for the component of the same place in the layout and keeps what that does on a click, on the
wheel and as a tooltip; only what is seen is new, and the bar draws it all itself. Pieces that change slide: the old goes
up and fades, the new comes from below.
"""
import re
import time

from gi.repository import Gsk, Gtk, Pango

from components.agenda import Agenda
from components.base import CanvasComponent, command_file, ensure_island, spawn, spawn_once
from components.battery import Battery
from components.bell import Bell
from components.clock import Clock
from components.media import Media
from components.ruler import Ruler
from components.status import Status
from components.tray import Tray
from draw import point, rect, rgba, rounded
from live import vol
from motion import Spring
from settings import HERE, read_json

FONT = 'Adwaita Sans, Source Han Sans CN, Noto Sans CJK SC'
WHITE, PALE, PINK, MINT, RED = '#ffffff', '#d4ecff', '#ff2f6e', '#8fffc8', '#ff5c61'
SIGNS = dict(bell='M6 17V11a6 6 0 0 1 12 0v6l1.500 1.500h-15zM10 21.500h4', speaker='M4 9.500h3.500L12 5.500v13L7.500 14.500H4z',
             wave1='M15.500 9a4.500 4.500 0 0 1 0 6', wave2='M18 6.500a8 8 0 0 1 0 11', cross='M15.500 9.500l5 5M20.500 9.500l-5 5',
             arc3='M3 9.500a13 13 0 0 1 18 0', arc2='M6.500 13.500a8 8 0 0 1 11 0', arc1='M10 17.500a3 3 0 0 1 4 0', slash='M4 4l16 16',
             cell='M3 8h15v9H3zM21 11v3', bolt='M11.500 9.300l-3 3.700h4l-3 3.500', chevron='M7 10l5 5l5-5', blue='M7.500 8l9 8l-4.500 4V4l4.500 4l-9 8')
_paths = {}


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def glyphs(bar, text, size, weight=900, limit=0):
    """(layout, width, its baseline), kept by the bar."""
    key = (text, size, weight, limit)
    hit = bar.texts.get(key)
    if hit is None:
        lay = bar.create_pango_layout(text)
        font = Pango.FontDescription(FONT)
        font.set_absolute_size(size * Pango.SCALE)
        font.set_weight(Pango.Weight(weight))
        lay.set_font_description(font)
        marks = Pango.AttrList()
        for m in re.finditer(r'[\x20-\u2bff]+', text):                # Latin stands closer at this weight
            a = Pango.attr_letter_spacing_new(int(-.022 * size * Pango.SCALE))
            a.start_index, a.end_index = len(text[:m.start()].encode()), len(text[:m.end()].encode())
            marks.insert(a)
        marks.insert(Pango.attr_font_features_new('tnum=1'))
        lay.set_attributes(marks)
        if limit:
            lay.set_width(int(limit * Pango.SCALE))
            lay.set_ellipsize(Pango.EllipsizeMode.END)
        if len(bar.texts) > 200:
            bar.texts.clear()
        hit = bar.texts[key] = (lay, lay.get_size()[0] / Pango.SCALE, lay.get_baseline() / Pango.SCALE)
    return hit


def put(snap, hit, x, y, color):
    """With its baseline at y."""
    snap.save()
    snap.translate(point(x, y - hit[2]))
    snap.append_layout(hit[0], color)
    snap.restore()


def sign(snap, name, x, y, color, size=24.0, line=2.3, fill=False):
    """A drawing from a field of 24 x 24 with its middle at x, y."""
    p = _paths.get(name)
    if p is None:
        p = _paths[name] = Gsk.Path.parse(SIGNS[name])
    snap.save()
    snap.translate(point(x - size / 2, y - size / 2))
    if size != 24:
        snap.scale(size / 24, size / 24)
    if fill:
        snap.append_fill(p, Gsk.FillRule.WINDING, color)
    stroke = Gsk.Stroke.new(line)
    stroke.set_line_cap(Gsk.LineCap.ROUND)
    stroke.set_line_join(Gsk.LineJoin.ROUND)
    snap.append_stroke(p, stroke, color)
    snap.restore()


def spot(snap, x, y, r, color):
    snap.push_rounded_clip(rounded(x - r, y - r, 2 * r, 2 * r, r))
    snap.append_color(color, rect(x - r, y - r, 2 * r, 2 * r))
    snap.pop()


class Piece:
    """A text that changes: it knows what it was, and slides."""

    def __init__(self, size, weight=900, limit=0, letters=False):
        self.size, self.weight, self.limit, self.letters = size, weight, limit, letters     # letters: only those move that are new
        self.text, self.old = None, ''
        self.color = self.before = WHITE
        self.way = 1                                       # 1: the new comes from below, -1: from above
        self.go, self.wide = Spring(1, 15, .86), Spring(0, 17, .86)

    def set(self, bar, text, color=WHITE, way=1):
        """True if that is something new."""
        if text == self.text:
            changed, self.color = color != self.color, color
            return changed
        first, self.old, self.before = self.text is None, self.text or '', self.color
        self.text, self.color, self.way = text, color, way
        self.wide.t = glyphs(bar, text, self.size, self.weight, self.limit)[1] if text else 0.0
        if first:
            self.wide.snap(self.wide.t)
        else:
            self.go.x, self.go.v, self.go.t = 0.0, 0.0, 1.0
        return True

    def springs(self):
        return self.go, self.wide

    def one(self, snap, bar, text, x, y, color, alpha):
        if text and alpha > .01:
            c = rgba(color, round(clamp(alpha), 2))
            put(snap, glyphs(bar, text, self.size, self.weight, self.limit), x, y, c)

    def draw(self, snap, bar, x, y, alpha=1.0):
        k, rise = self.go.x, 11 * self.way
        if self.go.settled or not self.old and not self.text:
            return self.one(snap, bar, self.text, x, y, self.color, alpha)
        if self.letters and len(self.old) == len(self.text):
            for a, b in zip(self.text, self.old):
                if a == b:
                    self.one(snap, bar, a, x, y, self.color, alpha)
                else:
                    self.one(snap, bar, b, x, y - rise * k, self.before, alpha * (1 - k * 1.5))
                    self.one(snap, bar, a, x, y + rise * (1 - k), self.color, alpha * k)
                x += glyphs(bar, a, self.size, self.weight)[1]
            return None
        self.one(snap, bar, self.old, x, y - rise * k, self.before, alpha * (1 - k * 1.6))
        self.one(snap, bar, self.text, x, y + rise * (1 - k), self.color, alpha * clamp(k * 1.3 - .3))


class Wordy:
    """What they have in common. Goes before the class it stands in for."""
    canvas, capsule, padding = None, False, 0
    says = ()                                              # what of the news concerns it

    def __init__(self, name, bar):
        self.tick_id, self.last, self.seen = 0, None, 0.0
        self.kept = None                                   # (where, its picture)
        self.spots = []                                    # [(name, x from, to)] inside the content, for clicks
        self.over, self.lines = None, {}                   # the spot below the pointer; spot -> Spring of its underline
        self.news = bar.host.news()
        self.prepare()
        super().__init__(name, bar)
        self.news.ears.add(self.heard)
        self.renew()
        self.move_on()

    def prepare(self):
        """Make the pieces."""

    def renew(self):
        """Take the news into the pieces."""

    def heard(self, what):
        if what in self.says:
            self.renew()
            self.move_on()

    def draw(self, snap, x, y, h):
        """The faces at the end of the bar move all the time and have it painted anew: what stands still is only handed over again."""
        key = (round(x, 3), y, h)
        if self.kept is None or self.kept[0] != key or self.tick_id:
            own = Gtk.Snapshot()
            self.show(own, x, y, h)
            self.kept = key, own.to_node()
        if self.kept[1] is not None:
            snap.append_node(self.kept[1])

    def streams(self):
        return ()                                          # the canvas is not looked at, if there is one

    def tick(self, now):
        if now < self.next_check:
            return
        self.next_check = now + 1.0
        wall = time.time()
        if self.canvas:                                    # its island reads what it writes
            self.status = read_json(vol(self.path / self.status_file))
            if wall - self.number(self.status.get('updated')) > 4:
                spawn_once(self.canvas_argv(), 6)
        if self.island and wall - self.number(read_json(vol(self.path / self.alive_file)).get('t')) > 4:
            ensure_island(self.bar.host, self.dir / self.island, 6)

    def stop(self):
        self.news.ears.discard(self.heard)
        if self.tick_id:
            self.bar.remove_tick_callback(self.tick_id)
            self.tick_id = 0

    # --- motion
    def springs(self):
        return ()

    def move_on(self):
        now, self.kept = time.monotonic(), None
        if self.tick_id and now - self.seen > .7:          # the bar was away in between: its clock is another one now
            self.bar.remove_tick_callback(self.tick_id)
            self.tick_id = 0
        if not self.tick_id:
            self.last, self.seen = None, now
            self.tick_id = self.bar.add_tick_callback(self.step)
        self.bar.queue_draw()

    def step(self, _widget, clock):
        t = clock.get_frame_time() / 1e6
        dt = min(.05, t - self.last) if self.last is not None else 1 / 60
        self.last, self.seen, busy = t, time.monotonic(), False
        for s in (*self.springs(), *self.lines.values()):
            s.step(dt)
            busy = busy or not s.settled
        self.bar.queue_draw()
        if busy:
            return True
        self.tick_id, self.kept = 0, None
        self.lines = {k: s for k, s in self.lines.items() if s.t}
        return False

    # --- the pointer: which part of it
    def part(self, x):
        """The spot at 0..1 of the width; between two the nearer one."""
        at = x * max(1.0, self.w)
        return min(self.spots, key=lambda s: max(s[1] - at, at - s[2], 0))[0] if self.spots else None

    def move(self, x, y):
        super().move(x, y)
        self.point_at(self.part(x))

    def leave(self):
        super().leave()
        self.point_at(None)

    def point_at(self, spot):
        if spot != self.over:
            self.over = spot
            for k, s in self.lines.items():
                s.t = 0.0
            if spot is not None:
                self.lines.setdefault(spot, Spring(0, 20, .9)).t = 1.0
            self.move_on()

    def underline(self, snap, x, h):
        """A thin line grows below what the pointer is on."""
        for name, a, b in self.spots:
            s = self.lines.get(name)
            if s is not None and s.x > .01:
                snap.append_color(rgba(WHITE, .85), rect(x + a, h / 2 + 14, (b - a) * clamp(s.x), 2))

    def where(self, part=''):
        """(left, right) on the bar of a spot, or of all of it: the islands grow out of there."""
        hit = next((s for s in self.spots if s[0] == part), None)
        return (self.x + hit[1], self.x + hit[2]) if hit else (self.x, self.x + self.w)


# ------------------------------------------------------------------ the components
class Time(Wordy, Clock):
    """The time, the day and the weather. The time opens the clock, the day the agenda."""
    says = ('weather',)

    def prepare(self):
        self.time, self.timer, self.day, self.sky = Piece(28, letters=True), Piece(15.5, 800), Piece(15.5, 800), Piece(15.5, 800)
        self.ind = None

    def springs(self):
        return (*self.time.springs(), *self.timer.springs(), *self.day.springs(), *self.sky.springs())

    def renew(self):
        t = time.localtime()
        ind = self.timer_state()
        self.ind = ind
        a = self.time.set(self.bar, self.format_time('%H:%M'))
        tm_col = (ind[4] or self.colors['accent']) if ind else WHITE
        tm_txt = (('🍅 ' if ind[0] == 'pm' else '⏱ ' if ind[0] == 'sw' else '⏳ ') + ind[2]) if ind else ''
        d = self.timer.set(self.bar, tm_txt, tm_col)
        b = self.day.set(self.bar, '周%s %s' % ('一二三四五六日'[t.tm_wday], lunar_like(t.tm_mday)))
        c = self.sky.set(self.bar, self.news.weather().replace('-', '−'), PALE)
        return a or b or c or d

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def width(self):
        x = self.time.wide.x
        self.spots = [('time', 0, x)]
        if self.timer.wide.x > 1:
            self.spots.append((self.ind[1] if self.ind else 'timer', x + 14, x + 14 + self.timer.wide.x))
            x += 14 + self.timer.wide.x
        x += 20
        self.spots.append(('day', x, x + self.day.wide.x))
        x += self.day.wide.x
        if self.sky.wide.x > 1:
            self.spots.append(('sky', x + 20, x + 20 + self.sky.wide.x))
            x += 20 + self.sky.wide.x
        return x

    def show(self, snap, x, y, h):
        c = y + h / 2
        self.width()
        tm_name = self.ind[1] if self.ind else 'timer'
        for piece, base, name in ((self.time, 10, 'time'), (self.timer, 6.5, tm_name), (self.day, 6.5, 'day'), (self.sky, 6.5, 'sky')):
            at = next((s[1] for s in self.spots if s[0] == name), None)
            if at is not None:
                piece.draw(snap, self.bar, x + at, c + base)
        self.underline(snap, x, h)

    def click(self, button, x, y):
        if button == 1:
            part = self.part(x)
            if part == 'day':
                other = next((c for c in self.bar.all() if c.name == 'agenda'), None)
                if other is not None:
                    return other.click(1, .5, .5)
            if part in ('timer', 'pomodoro', 'stopwatch'):
                return command_file(self.path / 'cmd.json', dict(cmd=part))
        super().click(button, x, y)

    def tooltip(self):
        return {'day': '点一下打开日程', 'sky': '点一下打开时钟岛看天气'}.get(self.over, '点一下打开时钟、计时器和日历')


def lunar_like(n):
    """The day of the month the way calendars write it: 初五, 十二, 廿五."""
    d = '日一二三四五六七八九十'
    return '初' + d[n] if n <= 10 else '十' + d[n - 10] if n < 20 else '二十' if n == 20 else '廿' + d[n - 20] if n < 30 else '三十' if n == 30 else '卅一'


class Next(Wordy, Agenda):
    """What is on now, or comes next today. Without anything it is not there; the day opens the agenda then."""
    says = ('events',)

    def prepare(self):
        self.line = Piece(15.5, 800, limit=230)

    def springs(self):
        return self.line.springs()

    def renew(self):
        now = time.time()
        rows = [e for e in self.news.events if not e['done'] and e['until'] > now]
        e = rows[0] if rows else None
        return self.line.set(self.bar, '%d:%02d %s' % (e['minute'] // 60, e['minute'] % 60, ' '.join(e['title'].split())) if e else '', PALE)

    def tick(self, now):
        super().tick(now)
        if self.renew():
            self.move_on()

    def width(self):
        self.spots = [('event', 0, self.line.wide.x)]
        return self.line.wide.x if self.line.wide.x > 1 else 0

    def show(self, snap, x, y, h):
        self.line.draw(snap, self.bar, x, y + h / 2 + 6.5)
        self.underline(snap, x, h)


class Song(Wordy, Media):
    canvas = None
    says = ('song',)

    def prepare(self):
        self.line, self.lit = Piece(18, limit=300), Spring(1, 12, 1)

    def springs(self):
        return (*self.line.springs(), self.lit)

    def renew(self):
        s = self.news.song
        self.lit.t = 1.0 if s.get('playing') else .5
        return self.line.set(self.bar, ' '.join(s.get('title', '').split()))

    def tick(self, now):
        Wordy.tick(self, now)

    def width(self):
        self.spots = [('song', 0, self.line.wide.x)]
        return self.line.wide.x if self.line.wide.x > 1 else 0

    def show(self, snap, x, y, h):
        self.line.draw(snap, self.bar, x, y + h / 2 + 7.5, self.lit.x)
        self.underline(snap, x, h)

    def click(self, button, x, y):
        if button == 1:
            self.command('toggle')
        elif button in (2, 3):
            self.news.media_action('Next' if button == 2 else 'PlayPause')

    def tooltip(self):
        s = self.news.song
        return '%s%s\n点击打开播放面板 · 中键下一首 · 右键播放/暂停' % (s.get('title', ''), '\n' + s['artist'] if s.get('artist') else '')

    def stop(self):
        Wordy.stop(self)


class Here(Wordy, Ruler):
    """The program of the workspace you are in, between a dot for every other one."""
    says = ('windows',)
    STEP = 17.0

    def prepare(self):
        self.name_, self.note = Piece(21, limit=280), Piece(16.5, 800, limit=280)
        self.dots, self.index, self.said, self.next_note = {}, None, '', 0.0      # id -> [Spring from the middle, how much it is there]
        self.talk, self.room = Spring(0, 17, .9), Spring(0, 17, .9)

    def configure(self):
        self.send_nothing = True                           # the ruler's canvas does not run

    def send(self, **values):
        self.input.update(values)

    def springs(self):
        return (*self.name_.springs(), *self.note.springs(), self.talk, self.room, *(s for d in self.dots.values() for s in d[:2]))

    def renew(self):
        rows = self.news.on_output(self.bar.output)
        here = next((i for i, r in enumerate(rows) if r[1]), 0)
        text = rows[here][2] if rows else ''
        self.name_.set(self.bar, text or '桌面', WHITE if text else '#8d8aa0', 1 if self.index is None or here >= self.index else -1)
        self.index = here
        half = self.name_.wide.t / 2 + 20
        for i, (number, _on, _name, windows) in enumerate(rows):
            d = self.dots.get(number)
            at = 0.0 if i == here else (i - here) * self.STEP + (half - self.STEP if i > here else self.STEP - half)
            if d is None:
                d = self.dots[number] = [Spring(at, 16, .84), Spring(0, 16, 1), 0]
            d[0].t, d[1].t, d[2] = at, 0.0 if i == here else 1.0 if windows else .38, i
        for number in [n for n in self.dots if n not in [r[0] for r in rows]]:
            self.dots[number][1].t = 0.0
        self.room.t = 2 * max([abs(d[0].t) for d in self.dots.values() if d[1].t] + [self.name_.wide.t / 2]) + 14

    def tick(self, now):
        if now >= self.next_note:                          # four times a second: microphone, lock keys, power mode ...
            self.next_note = now + .24
            said = self.news.announce(now) if self.opts.get('events') is True else ''
            if said != self.said:
                self.said = said
                if said:
                    self.note.set(self.bar, said)
                self.talk.t = 1.0 if said else 0.0
                self.move_on()
        for number in [n for n, d in self.dots.items() if d[1].t == 0 and d[1].settled and n not in self.news.spaces]:
            del self.dots[number]

    def width(self):
        w = max(self.room.x, (self.note.wide.x + 30) * self.talk.x)
        m, half = w / 2, self.name_.wide.x / 2
        self.spots = [('name', m - half, m + half)] + [('dot:%d' % n, m + d[0].x - 5, m + d[0].x + 5) for n, d in self.dots.items() if d[1].t]
        return w

    def show(self, snap, x, y, h):
        c, m, k = y + h / 2, x + self.width() / 2, clamp(self.talk.x)
        if k < .99:
            self.name_.draw(snap, self.bar, m - self.name_.wide.x / 2, c + 9 - 12 * k, 1 - k * 1.4)
        if k > .01:
            self.note.draw(snap, self.bar, m - self.note.wide.x / 2, c + 7 + 12 * (1 - k), k)
        for number, (at, here, _i) in self.dots.items():
            a = here.x * (1 - k)
            if a > .02:
                hot = self.lines.get('dot:%d' % number)
                spot(snap, m + at.x, c + 1, 3.5 + (1.5 * hot.x if hot else 0), rgba(WHITE, round(clamp(.69 * a + (.3 * hot.x if hot else 0)), 2)))
        s = self.lines.get('name')
        if s is not None and s.x > .01 and k < .5:
            w = self.name_.wide.x
            snap.append_color(rgba(WHITE, .85), rect(m - w / 2, h / 2 + 14, w * clamp(s.x), 2))

    def near(self, on):
        pass

    def leave(self):
        Wordy.point_at(self, None)
        self.hovered = False

    def move(self, x, y):
        self.hovered = True
        self.point_at(self.part(x))

    def click(self, button, x, y):
        part = self.part(x)
        if button == 3:
            spawn(['python3', HERE.parent / 'settings-app/ds_app.py'])
        elif button == 1 and part and part.startswith('dot:'):
            self.news.act(FocusWorkspace=dict(reference=dict(Id=int(part[4:]))))
        elif button == 1:
            self.news.act(ToggleOverview={})

    def scroll(self, steps, axis, starts):
        if starts and steps:
            down = steps > 0
            self.news.act(**({('FocusColumnRight' if down else 'FocusColumnLeft'): {}} if axis == 'horizontal' else {('FocusWorkspaceDown' if down else 'FocusWorkspaceUp'): {}}))

    def tooltip(self):
        if self.over and self.over.startswith('dot:'):
            row = next((r for r in self.news.on_output(self.bar.output) if str(r[0]) == self.over[4:]), None)
            return '切到这个工作区' + ('：%s%s' % (row[2], ' 等 %d 个窗口' % row[3] if row[3] > 1 else '') if row and row[2] else '（空的）')
        return '点一下看全部窗口 · 滚轮切工作区 · 横向滚轮切窗口 · 右键设置'


class Input(Wordy, Tray):
    """The input method, and a small arrow for the tray."""
    says = ('ime',)

    def prepare(self):
        self.word = Piece(17)

    def springs(self):
        return self.word.springs()

    def renew(self):
        return self.word.set(self.bar, self.news.ime)

    def width(self):
        self.spots = [('chev', 0, 16), ('ime', 24, 24 + self.word.wide.x)]
        return 24 + self.word.wide.x

    def show(self, snap, x, y, h):
        c = y + h / 2
        hot = self.lines.get('chev')
        sign(snap, 'chevron', x + 8, c + 1, rgba(WHITE, round(.55 + .45 * (clamp(hot.x) if hot else 0), 2)), 18, 3.0)
        self.word.draw(snap, self.bar, x + 24, c + 7)
        self.underline(snap, x, h)

    def cell(self, x):
        return self.part(x)

    def tooltip(self):
        return '展开托盘' if self.over == 'chev' else '点一下切换中英文'


class Notices(Wordy, Bell):
    says = ('notices',)

    def prepare(self):
        self.count, self.there, self.bump = 0, Spring(0, 18, .7), Spring(0, 18, .32)

    def springs(self):
        return self.there, self.bump

    def renew(self):
        n = self.news.unread
        if n > self.count:
            self.bump.v = 9.0
        self.count = n or self.count if not n else n
        self.there.t = 1.0 if n else 0.0

    def width(self):
        self.spots = [('bell', 0, 20)]
        return 20 + 10 * clamp(self.there.x)

    def show(self, snap, x, y, h):
        c = y + h / 2
        sign(snap, 'bell', x + 10, c, rgba(WHITE, .45 if self.news.dnd else 1.0))
        if self.news.dnd:
            sign(snap, 'slash', x + 10, c, rgba(WHITE, .8))
        k = self.there.x
        if k > .02:
            r = 8 * k * (1 + .5 * self.bump.x)
            text = str(self.count) if self.count < 10 else '9+'
            spot(snap, x + 22, c - 8, max(.5, r), rgba(PINK))
            hit = glyphs(self.bar, text, 11 if self.count < 10 else 9.5, 800)
            put(snap, hit, x + 22 - hit[1] / 2, c - 4 - (.5 if self.count > 9 else 0), rgba(WHITE, round(clamp(k), 2)))
        self.underline(snap, x, h)


class Signs(Wordy, Status):
    """Wi-Fi and volume; Bluetooth while something is connected."""
    canvas = None
    says = ('volume', 'net')

    def prepare(self):
        self.bars, self.blue, self.known = 3, Spring(0, 16, .9), False
        self.level, self.quiet = Spring(0, 20, 1), Spring(0, 18, 1)

    def springs(self):
        return self.blue, self.level, self.quiet

    def renew(self):
        bars, bt_on = self.news.net()
        blue = bool(bt_on and self.news.bt_names)
        if (bars, float(blue)) != (self.bars, self.blue.t):
            self.bars, self.blue.t = bars, float(blue)
        self.level.t, self.quiet.t = round(self.news.volume * 100), 1.0 if self.news.muted else 0.0
        if not self.known and self.news.heard:
            self.known = True
            self.level.snap(self.level.t)
            self.quiet.snap(self.quiet.t)

    def tick(self, now):
        due = now >= self.next_check
        super().tick(now)
        if due:
            bars, bt_on = self.news.net()
            blue = bool(bt_on and self.news.bt_names)
            if (bars, float(blue)) != (self.bars, self.blue.t):
                self.bars, self.blue.t = bars, float(blue)
                self.move_on()

    def number(self, v=None):
        return CanvasComponent.number(v)

    def width(self):
        b = 34 * clamp(self.blue.x)
        w = glyphs(self.bar, str(round(self.level.x)), 16)[1]
        self.spots = ([('bluetooth', 0, 20)] if self.blue.t else []) + [('wifi', b, b + 22), ('volume', b + 40, b + 66 + w)]
        return b + 66 + w

    def show(self, snap, x, y, h):
        c = y + h / 2
        self.width()
        if self.blue.x > .02:
            sign(snap, 'blue', x + 10, c, rgba(WHITE, round(clamp(self.blue.x), 2)), 22)
        at = {s[0]: s[1] for s in self.spots}
        m = x + at['wifi'] + 11
        for i in (1, 2, 3):
            sign(snap, 'arc%d' % i, m, c, rgba(WHITE, 1.0 if self.bars is not None and self.bars >= i else .32))
        if self.bars is None:
            sign(snap, 'slash', m, c, rgba(WHITE, .9))
        q, v = clamp(self.quiet.x), self.level.x
        m = x + at['volume'] + 9
        sign(snap, 'speaker', m, c, rgba(WHITE))
        for name, a in (('wave1', clamp(v / 12) * (1 - q)), ('wave2', clamp((v - 55) / 12) * (1 - q)), ('cross', q)):
            if a > .02:
                sign(snap, name, m, c, rgba(WHITE, round(a, 2)))
        put(snap, glyphs(self.bar, str(round(v)), 16), x + at['volume'] + 26, c + 6.5, rgba(WHITE, round(1 - .55 * q, 2)))
        self.underline(snap, x, h)

    def click(self, button, x, y):
        part = self.part(x) or 'wifi'
        if button == 1:
            self.last_cell = part
            self.command('open', cell=part)
        elif button == 2 and part == 'volume':
            self.news.mute()
            self.heard('volume')
        elif button in (2, 3):
            super().click(button, x, y)

    def scroll(self, steps, axis, starts):
        if self.over != 'wifi':
            self.news.set_volume(self.news.volume - .02 * steps)
            self.heard('volume')

    def tooltip(self):
        if self.over == 'volume':
            v = '已静音' if self.news.muted else ('音量 %d%%' % round(self.news.volume * 100))
            return v + '\n滚轮调节 · 点击打开面板 · 中键静音'
        if self.over == 'bluetooth':
            return ('蓝牙：已开启' if self.blue.t else '蓝牙：未连接') + '\n点击打开面板'
        return ('Wi‑Fi：已连接' if self.bars is not None else 'Wi‑Fi：未连接') + '\n点击打开面板'


class Charge(Battery):
    """Always there in this look, with how full it is as its filling."""
    capsule, padding = False, 0

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.kept = None

    def width(self):
        return 0 if self.level is None else 23

    def draw(self, snap, x, y, h):
        key = (round(x, 3), y, h, self.level, self.plugged, self.state)
        if self.kept is None or self.kept[0] != key:
            own = Gtk.Snapshot()
            self.show(own, x, y, h)
            self.kept = key, own.to_node()
        snap.append_node(self.kept[1])

    def show(self, snap, x, y, h):
        c, m = y + h / 2, x + 11
        low = self.level <= 15 and not self.plugged
        sign(snap, 'cell', m, c, rgba(RED if low else WHITE))
        w = 10.5 * clamp(self.level / 100)
        snap.append_color(rgba(RED if low else MINT), rect(m - 6.75, c - 2, max(1.5, w), 5))
        if self.state == 'Charging':
            sign(snap, 'bolt', m, c + .2, rgba('#0b0912'), 24, 2.0)

    def click(self, button, x, y):
        other = next((c for c in self.bar.all() if c.name == 'status'), None)
        if button == 1 and other is not None:
            other.command('open', cell='brightness')

    def tooltip(self):
        return '电量 %d%%%s' % (self.level, ' · 正在充电' if self.state == 'Charging' else ' · 插着电' if self.plugged else '')


FACES = dict(clock=Time, agenda=Next, media=Song, ruler=Here, tray=Input, bell=Notices, status=Signs, battery=Charge)
