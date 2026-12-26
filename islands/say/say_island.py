#!/usr/bin/env python3
"""The desktop as a few sentences: no controls, only words. Every coloured word can be used.

Numbers are dragged or turned with the wheel and grow with their value; a click on a word changes it or leads to its island;
below one goes on writing: "把音乐关了，九点叫我" (speech.py understands it, do.py does it). What its rules do not know is asked of a chat
model if there is a key (ai.py); Ctrl+Enter always asks it. Escape or a click beside closes.
It starts when it is called (archipel say) and ends itself after a quarter of an hour unused.
"""
import datetime
import json
import math
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
sys.path += [str(kit.ROOT / 'bar'), str(kit.ROOT / 'islands/frame')]
import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango, PangoCairo  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import do  # noqa: E402
import facts  # noqa: E402
import mind  # noqa: E402
import pix  # noqa: E402
import spectrum  # noqa: E402
from liquid import held  # noqa: E402
from live import STATE, note  # noqa: E402
from speech import CAREFUL, from_model, loose, understand  # noqa: E402
from spring import Spring, clamp  # noqa: E402

FONT, DIGITS = 'Noto Sans CJK SC', 'Inter Tight, Inter Display, Noto Sans CJK SC'
WHITE, DIM, PINK, BLUE, YELLOW, GREEN = '#ffffff', '#8582a8', '#ff5fae', '#7fd4ff', '#ffd45f', '#7dffc0'
NIGHT = '#0b0a33'
BASE, WAVE = 100, 15                              # the size words are laid out in; bars of the little wave
STOPS = '，。、；：！？”》'
_c = {}


def color(text, alpha=1.0):
    key = (text, round(alpha, 3))
    if key not in _c:
        c = Gdk.RGBA()
        c.parse(text)
        c.alpha = clamp(alpha)
        if len(_c) > 500:
            _c.clear()
        _c[key] = c
    return _c[key]


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def spot(x, y):
    return Graphene.Point().init(x, y)


def chinese(n):
    """0..99 in characters."""
    d = '零一二三四五六七八九'
    return d[n] if n < 10 else ('' if n < 20 else d[n // 10]) + '十' + (d[n % 10] if n % 10 else '')


def spoken(hour, minute, part=True):
    names = ((5, '凌晨'), (8, '早上'), (12, '上午'), (13, '中午'), (18, '下午'), (24, '晚上'))
    at = next(n for h, n in names if hour < h) if part else ''
    h = 12 if hour in (0, 12) and part else hour % 12 if part else hour
    h = '零' if hour == 0 and part else '两' if h == 2 else chinese(h)
    m = '整' if minute == 0 else '半' if minute == 30 else ('零' if minute < 10 else '') + chinese(minute)
    return '%s%s点%s' % (at, h, '' if m == '整' else m)


def short(text, most):
    text = ' '.join(text.split())
    return text if len(text) <= most else text[:most - 1].rstrip() + '…'


class Word:
    """A piece of the text that keeps its identity while the text changes."""

    def __init__(self, key):
        self.key, self.text, self.old = key, None, None
        self.x, self.y, self.size = Spring(0, 15, .8), Spring(0, 15, .8), Spring(1, 17, .7)
        self.here, self.swap, self.hot = Spring(0, 13, 1), Spring(1, 14, 1), Spring(0, 20, .9)
        self.born, self.placed = 0.0, False
        self.face = self.old_face = None                       # the picture of the text, see Say.face()
        self.color, self.act, self.hint, self.kind, self.wide = WHITE, None, '', 'text', 0.0

    def springs(self):
        return self.x, self.y, self.size, self.here, self.swap, self.hot


class Say(Gtk.Widget):
    __gtype_name__ = 'ArchipelSay'

    def __init__(self, app):
        super().__init__(hexpand=True, vexpand=True)
        self.app, self.is_open, self.used = app, False, time.monotonic()
        self.facts = facts.Facts(self.changed)
        self.facts.light = do.light()
        self.words, self.order, self.layouts = {}, [], {}
        self.faces = {}                                        # (text, colour, digits, size in pixels) -> picture
        self.net, self.power, self.last, self.dnd, self.later = None, None, None, False, []
        self.W, self.H, self.unit = 1755.0, 1097.0, 75.0
        self.veil, self.answer = Spring(0, 11, 1), Spring(0, 14, 1)
        self.level, self.lamp = Spring(0, 20, .75), Spring(0, 20, .75)
        self.reply, self.reply_till, self.deeds, self.pre, self.fine = '', 0.0, [], '', True
        self.bars, self.fresh = [0.0] * WAVE, [0.0] * WAVE
        self.mind = self.asking = None                         # who is asked (mind.py), and a mark for the question under way
        self.thinks, self.asked, self.soon = '', 0.0, 0        # the question, when the last one was, a timer
        self.pending, self.past = [], []                       # what waits for a second Enter; [[line, answer]] of this conversation
        self.said, self.voice = '', Spring(0, 13, 1)           # what the model says, above the line
        self.at, self.under, self.drag, self.rolled = None, None, None, 0.0
        self.back = None
        self.frames = kit.Frames(self, self.step, lambda: 0 if self.moving else .030)
        self.moving = True
        self.build()
        self.listener = kit.Listener('say', self.heard)
        GLib.timeout_add_seconds(5, self.clock)

    def build(self):
        kit.css('text.say { background: none; color: #fff; caret-color: %s; font-family: "%s"; font-size: 29px; font-weight: 600; } text.say > placeholder { color: rgba(255,255,255,.34); }'
                'text.say > selection { background: %s; color: %s; }' % (PINK, FONT, PINK, NIGHT))
        self.win = kit.layer(self.app, 'say-island', 'tl', 'OVERLAY')
        self.entry = Gtk.Text(halign=Gtk.Align.START, valign=Gtk.Align.START, placeholder_text='把音乐关了，九点叫我')
        self.entry.add_css_class('say')
        self.entry.connect('changed', lambda _e: self.typed())
        self.entry.connect('preedit-changed', lambda _e, p: self.typed(p))
        self.entry.connect('activate', lambda _e: self.go())
        over = Gtk.Overlay(child=self)
        over.add_overlay(self.entry)
        self.win.set_child(over)
        self.win.connect('map', lambda *_: GLib.idle_add(self.whole))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point(x, y))
        motion.connect('motion', lambda _c, x, y: self.point(x, y))
        motion.connect('leave', lambda _c: self.point(None, None))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect('pressed', lambda _g, _n, x, y: self.press(x, y))
        click.connect('released', lambda _g, _n, x, y: self.release(x, y))
        click.connect('unpaired-release', lambda *_: self.release(None, None))
        self.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect('scroll', self.wheel)
        self.add_controller(wheel)

    # ------------------------------------------------------------------ open and close
    def heard(self, m):
        if m.get('close') or m.get('toggle') and self.is_open:
            self.close()
        elif m.get('toggle') or 'open' in m:
            self.open(str(m.get('open') or ''))
        if m.get('enter') and self.is_open:                    # for scripts and tests
            self.go()

    def open(self, text=''):
        self.used = time.monotonic()
        out = facts.niri('FocusedOutput') or {}
        lay = out.get('logical') or {}
        k = round(float(lay.get('scale') or 1) * 120) / 120
        gw, gh = lay.get('width') or 1755, lay.get('height') or 1097
        self.W, self.H = round(gw * k) / k, round(gh * k) / k
        for m in self.win.get_display().get_monitors():
            if m.get_connector() == out.get('name'):
                LS.set_monitor(self.win, m)
        self.set_size_request(pix.whole(gw, k), pix.whole(gh, k))
        self.left = self.W * .27
        self.entry.set_margin_start(int(self.left + 134))
        self.entry.set_margin_top(int(self.H - 112))
        self.entry.set_size_request(int(self.W - self.left - 134 - 190), 44)
        self.picture()
        if not self.is_open:
            self.is_open = True
            self.words, self.reply, self.reply_till = {}, '', 0.0
            self.pending, self.past, self.said = [], [], ''
            self.voice.snap(0)
            self.answer.snap(0)
            self.level.snap(0 if self.facts.muted else self.facts.volume)
            self.facts.light = do.light()
            self.lamp.snap(self.facts.light or 0)
            self.look()
            self.facts.watch(True)
            threading.Thread(target=self.ask, daemon=True).start()
        self.veil.t, self.veil.o = 1.0, 11
        self.compose()
        self.entry.set_text(text)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)
        self.win.present()
        self.whole()
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self.wake()

    def whole(self):
        """All of it takes the pointer again; closing had given that up."""
        if self.is_open:
            kit.region(self.win, (0, 0, math.ceil(self.W) + 4, math.ceil(self.H) + 4))
        return False

    def close(self):
        if not self.is_open:
            return
        self.is_open, self.used, self.drag = False, time.monotonic(), None
        self.asking = None
        self.leave_mind()
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
        kit.region(self.win)                                  # the click after the last one belongs to the windows
        self.facts.watch(False)
        spectrum.want(self, 0, None)
        self.veil.t, self.veil.o = 0.0, 22
        for w in self.words.values():
            w.here.t, w.here.o = 0.0, 26
        self.wake()

    def picture(self):
        """The wallpaper, blurred: the lock screen has it already."""
        path = STATE / 'archipel/lock.png'
        try:
            stamp = path.stat().st_mtime_ns
            if self.back is None or self.back[0] != stamp:
                self.back = stamp, Gdk.Texture.new_for_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 640, 400, True))
        except (OSError, GLib.Error):
            self.back = None

    def clock(self):
        mb = held()
        if mb > 900:                                           # whatever goes wrong: never the computer's whole memory
            note('ended itself, it held %d MB of graphics memory' % mb)
            __import__('os')._exit(3)
        if self.mind and not self.asking and time.monotonic() - self.asked > 180:
            self.leave_mind()                                  # it takes 110 MB while it waits
        if self.is_open:
            self.look()
            self.compose()
            threading.Thread(target=self.ask, daemon=True).start()
        elif time.monotonic() - self.used > 900:
            self.app.quit()
        return True

    # ------------------------------------------------------------------ what there is to say
    def look(self):
        self.power, self.later = do.battery(), do.reminders()
        try:
            rows = json.loads((STATE / 'notifd/history.json').read_text())
            self.last = rows[-1] if rows and time.time() - rows[-1].get('ts', 0) < 6 * 3600 else None
        except (OSError, ValueError, TypeError, AttributeError):
            self.last = None
        self.dnd = bool(facts.read(STATE / 'notifd/state.json').get('dnd'))

    def ask(self):
        """What takes a moment, beside the main loop."""
        net = do.network()
        try:
            do.ready()
        except Exception:
            kit.report('say')

        def tell():
            if net != self.net:
                self.net = net
                self.compose()
            self.typed()
            return False
        GLib.idle_add(tell)

    def changed(self, what):
        if self.is_open:
            m = self.facts.music
            spectrum.want(self, WAVE if m.get('playing') else 0, self.heard_bands)
            self.compose()

    def heard_bands(self, bands):
        self.fresh = bands

    def event(self):
        """(when, title) of the next thing planned, in words."""
        rows = facts.read(self.facts.plan).get('events')
        now, best = time.time(), None
        for e in rows if isinstance(rows, list) else ():
            if isinstance(e, dict) and isinstance(e.get('start'), (int, float)) and not e.get('all_day') and not e.get('done') and e['start'] > now and (best is None or e['start'] < best['start']):
                best = e
        if best is None:
            return None
        t, today = time.localtime(best['start']), time.localtime()
        days = round((time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)) - time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1))) / 86400)
        if days > 2:
            return None
        return ('今天', '明天', '后天')[days], spoken(t.tm_hour, t.tm_min), short(str(best.get('title') or '日程'), 12)

    def lines(self):
        """The text: lines of (key, text, colour, act, hint[, kind]). A key keeps its word when the words change."""
        f, t, m = self.facts, time.localtime(), self.facts.music
        rows = []
        say = lambda *words: rows.append([w for w in words if w])
        weather = f.weather().split(' ')
        sky, degrees = (weather[0], weather[1]) if len(weather) == 2 else ('', '')
        n = int(degrees.rstrip('°')) if degrees else 0
        say(('time', spoken(t.tm_hour, t.tm_min), YELLOW, 'clock', '打开时钟、计时器和日历'), ('time.', '，' if degrees else '。', WHITE), degrees and ('sky', '外面' + sky, WHITE),
            degrees and ('degrees', ('零下' if n < 0 else '') + chinese(abs(n)) + '度', BLUE, 'clock', '打开时钟岛看天气'), degrees and ('degrees.', '。', WHITE))
        if m:
            say(('plays', '正在放' if m['playing'] else '停在', WHITE, 'play', '点一下' + ('暂停' if m['playing'] else '接着放')), ('song', '《%s》' % short(m['title'], 13), PINK, 'song', '滚轮换歌，点一下打开音乐岛'),
                m['playing'] and ('wave', '', PINK, 'play', '点一下暂停', 'wave'), ('song.', '，', WHITE))
        else:
            say(('plays', '没有在放', WHITE), ('song', '音乐', PINK, 'song', '打开音乐岛'), ('song.', '，', WHITE))
        light = f.light is not None
        if f.muted:
            say(('loud', '声音', WHITE), ('volume', '关着', PINK, 'volume', '点一下打开声音，往上拖也行'), ('volume.', '，' if light else '。', WHITE), light and ('lamp', '屏幕', WHITE),
                light and ('light', '%d' % round(f.light * 100), YELLOW, 'light', '按住上下拖，或者滚轮', 'number'), light and ('light.', '。', WHITE))
        else:
            say(('loud', '音量开到', WHITE), ('volume', '%d' % round(f.volume * 100), PINK, 'volume', '按住上下拖，字越大声音越大；点一下静音', 'number'), ('volume.', '，' if light else '。', WHITE),
                light and ('lamp', '屏幕', WHITE), light and ('light', '%d' % round(f.light * 100), YELLOW, 'light', '按住上下拖，或者滚轮', 'number'), light and ('light.', '。', WHITE))
        net, power = self.net, self.power
        first = []
        if net is not None:
            first = [('wifi', 'Wi-Fi', GREEN, 'status', '打开状态岛，换网络')]
            first += [('net', '连着', WHITE), ('ssid', short(net[2], 14), GREEN, 'status', '打开状态岛，换网络')] if net[0] and net[2] else [('net', '开着，没连上' if net[0] else '关着', WHITE)]
            first.append(('ssid.', '，' if power else '。', WHITE))
        if power:
            level, how, hours = power
            if how == 'running' and hours and hours < 30:
                left = '%s小时' % ('两' if round(hours) == 2 else chinese(round(hours))) if hours >= 1.5 else '一个多小时' if hours >= 1 else '%s分钟' % chinese(min(59, max(1, round(hours * 60))))
                first += [('power', '电还够', WHITE), ('left', left, GREEN if level > 20 else PINK, 'status', '电量 %d%%' % level), ('left.', '。', WHITE)]
            else:
                first += [('power', {'charging': '正在充电，', 'plugged': '插着电，', 'running': '电还有'}[how], WHITE), ('left', '%d%%' % level, GREEN if level > 20 else PINK, 'status', '电量 %d%%' % level), ('left.', '。', WHITE)]
        say(*first)
        e = self.event()
        if e:
            say(('day', e[0], DIM), ('hour', e[1], BLUE, 'agenda', '打开日程'), ('has', '有', DIM), ('event', e[2], BLUE, 'agenda', '打开日程'), ('event.', '。', DIM))
        else:
            say(('day', '接下来没有', DIM), ('event', '安排', BLUE, 'agenda', '打开日程'), ('event.', '。', DIM))
        for r in self.later[:2]:
            t2 = time.localtime(r['at'])
            far = t2.tm_yday != t.tm_yday
            say(('r%d' % r['at'], ('明天' if r['at'] - time.time() < 86400 * 1.5 else '%d号' % t2.tm_mday) * far + spoken(t2.tm_hour, t2.tm_min), YELLOW, 'forget:%s' % r['at'], '点一下取消这个提醒'),
                ('w%d' % r['at'], '叫您' + short(r.get('what') or '', 12), WHITE), ('w%d.' % r['at'], '。', WHITE))
        n = self.last
        if self.dnd:
            say(('news', '现在', DIM), ('dnd', '谁也不许打扰', PINK, 'dnd', '点一下恢复通知'), ('dnd.', '。', DIM))
        elif n:
            who = str(n.get('app') or '')
            who = '电脑' if who in ('', 'notify-send') else short(who, 12)
            say(('news', '刚才', DIM), ('who', who, GREEN, 'bell', '打开通知中心'), ('said', '说', DIM), ('what', '“%s”' % short(str(n.get('summary') or n.get('body') or ''), 14), WHITE, 'bell', '打开通知中心'), ('what.', '。', DIM))
        else:
            say(('news', '没有新', DIM), ('who', '消息', WHITE, 'bell', '打开通知中心'), ('who.', '。', DIM))
        return [r for r in rows if r]

    # ------------------------------------------------------------------ setting the words
    def glyphs(self, text, digits=False):
        key = (text, digits)
        hit = self.layouts.get(key)
        if hit is None:
            lay = self.create_pango_layout(text)
            f = Pango.FontDescription(DIGITS if digits else FONT)
            f.set_absolute_size(BASE * Pango.SCALE)
            f.set_weight(Pango.Weight(800))
            lay.set_font_description(f)
            w, _h = lay.get_pixel_size()
            if len(self.layouts) > 150:
                self.layouts.clear()
            hit = self.layouts[key] = (lay, w / BASE, lay.get_baseline() / Pango.SCALE / BASE)
        return hit

    def compose(self):
        """Where every word goes. The text is made smaller until it fits."""
        if not self.is_open:
            return
        rows, wide, tall = self.lines(), self.W - self.left - 56, self.H - 74 - 176
        if self.said:
            tall -= self.para(self.said)[2] + 22
        loud = 0 if self.facts.muted else clamp(self.facts.volume)
        grow = {'volume': 1 if self.facts.muted else .72 + 1.65 * loud, 'light': .66 + .62 * (self.facts.light or 0)}
        # rather a little smaller than one word alone on a line; only then in more lines
        for step, whole in [(i, True) for i in range(12)] + [(i, False) for i in range(26)]:
            unit = 76 * self.H / 1097 * (1 - .025 * step)
            placed, y = [], 74.0
            for row in rows:
                line, x, high = [], 0.0, 1.0
                for k, w in enumerate(row):
                    kind = w[5] if len(w) > 5 else 'text'
                    size = unit * grow.get(w[0], 1)
                    if kind == 'wave':
                        need, room = unit * 1.9, unit * .1
                    else:
                        need, room = self.glyphs(w[1], kind == 'number')[1] * size, size * .10 + unit * .06 if kind == 'number' else unit * .06 if w[0] in ('wifi', 'ssid') else 0
                    stop = w[1][:1] in STOPS and w[1] != ''
                    if x + need > wide + (unit * .5 if stop else 0) and x > 0 and not stop:
                        placed.append((line, high))
                        line, x, high = [], 0.0, 1.0
                    line.append((w, kind, x + room, size, need))
                    x += need + 2 * room
                    high = max(high, size / unit)
                placed.append((line, high))
            step_y = unit * 1.44
            total = sum(step_y + unit * .80 * (h - 1) for _l, h in placed)
            if whole and len(placed) > len(rows):
                continue
            if total <= tall and all(l[-1][2] + l[-1][4] <= wide + unit for l, _h in placed):
                break
        gap = min(unit * .16, (tall - total) / max(1, len(placed)))
        self.unit, keep, now, self.order = unit, set(), time.monotonic(), []
        for line, high in placed:
            y += step_y + unit * .80 * (high - 1)
            for w, kind, x, size, need in line:
                key = w[0]
                keep.add(key)
                self.order.append(key)
                o = self.words.get(key)
                if o is None:
                    o = self.words[key] = Word(key)
                    o.born = now + .016 * len(self.order) if self.veil.x < .5 else now
                if o.text != w[1]:
                    if o.text is not None and kind != 'number' and o.kind != 'wave':
                        o.old, o.old_face = (o.text, o.color, o.kind), o.face
                        o.swap.x, o.swap.v, o.swap.t = 0.0, 0.0, 1.0
                    o.text = w[1]
                o.color, o.act, o.hint, o.kind = w[2], w[3] if len(w) > 3 else None, w[4] if len(w) > 4 else '', kind
                o.x.t, o.y.t, o.size.t, o.wide, o.here.t, o.here.o = self.left + x, y - unit * .36, size, need, 1.0, 13
                if not o.placed:
                    o.placed = True
                    o.x.snap(o.x.t)
                    o.size.snap(size)
                    o.y.x = o.y.t + unit * .5
            y += gap
        for key, o in self.words.items():
            if key not in keep:
                o.here.t, o.act = 0.0, None
        self.wake()

    # ------------------------------------------------------------------ frames
    def wake(self):
        self.moving = True
        self.frames.wake()

    def step(self, dt):
        now = time.monotonic()
        self.level.t, self.lamp.t = 0 if self.facts.muted else self.facts.volume, self.facts.light or 0
        self.answer.t = 1.0 if self.deeds or self.asking or self.pending or now < self.reply_till else 0.0
        self.voice.t = 1.0 if self.said else 0.0
        calm = True
        for key, w in list(self.words.items()):
            w.hot.t = 1.0 if w.act and (key == self.under or self.drag and self.drag[0] == key) else 0.0
            if now < w.born and self.is_open:
                calm = False
                continue
            for s in w.springs():
                s.step(dt)
                calm = calm and s.settled
            if w.here.t == 0 and w.here.x < .01:
                del self.words[key]
        for s in (self.veil, self.answer, self.level, self.lamp, self.voice):
            s.step(dt)
            calm = calm and s.settled
        self.moving = not calm
        playing = self.is_open and bool(self.facts.music.get('playing'))
        for i, v in enumerate(self.fresh):
            v = math.sqrt(max(0, v)) if playing else 0
            self.bars[i] += (v - self.bars[i]) * (1 - math.exp(-dt / (.05 if v > self.bars[i] else .15)))
        self.queue_draw()
        if not self.is_open and self.veil.x < .012:
            self.win.set_visible(False)
            self.words, self.faces = {}, {}
            return False
        if calm and now < self.reply_till:
            GLib.timeout_add(int((self.reply_till - now) * 1000) + 20, lambda: self.wake() or False)
        return not calm or playing or self.asking is not None

    # ------------------------------------------------------------------ the pointer
    def hit(self, x, y):
        best = None
        for key in self.order:
            w = self.words.get(key)
            if w is None or not w.act:
                continue
            top = w.y.x - w.size.x * .92
            if w.x.x - 6 <= x <= w.x.x + w.wide + 6 and top <= y <= w.y.x + w.size.x * .22:
                best = key
        return best

    def point(self, x, y):
        self.at = (x, y) if x is not None else None
        if self.drag and x is not None:
            key, start, value, moved = self.drag
            if abs(y - start) > 4 or moved:
                self.drag[3] = True
                self.give(key, value + (start - y) / 260)
            return
        under = self.hit(x, y) if x is not None else None
        if under != self.under:
            self.under = under
            w = self.words.get(under)
            self.set_cursor(Gdk.Cursor.new_from_name('ns-resize' if w and w.kind == 'number' else 'pointer') if w else None)
            self.wake()

    def give(self, key, value):
        if key == 'volume':
            self.facts.set_volume(value)
        else:
            self.facts.light = clamp(value, .01, 1)
            self.facts.worker.do('light', do.set_light, self.facts.light)
        self.compose()

    def press(self, x, y):
        self.point(x, y)
        key = self.under
        if key is None:
            if x < self.left - 24:                            # not between the words: that is only a missed one
                self.close()
            return
        w = self.words[key]
        w.size.v -= w.size.x * 1.6
        if key in ('volume', 'light'):
            self.drag = [key, y, 0 if key == 'volume' and self.facts.muted else self.facts.volume if key == 'volume' else self.facts.light, False]
        self.wake()

    def release(self, x, y):
        drag, self.drag = self.drag, None
        key = self.under
        if x is None or key is None or self.hit(x, y) != key and not drag:
            return
        if drag and drag[3]:
            return self.point(x, y)
        act = self.words[key].act if key in self.words else None
        if act == 'volume':
            self.facts.mute()
        elif act == 'play':
            self.facts.play('PlayPause')
        elif act == 'dnd':
            do.quiet('busctl', '--user', 'call', 'dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', 'SetDND', 'b', 'false')
            self.dnd = False
        elif act and act.startswith('forget:'):
            do.keep([r for r in do.reminders() if str(r['at']) != act[7:]])
            self.later = do.reminders()
        elif act in ('clock', 'song', 'status', 'agenda', 'bell'):
            facts.ask_bar('act ' + dict(song='media').get(act, act))
            return self.close()
        self.changed('click')

    def wheel(self, c, _dx, dy):
        smooth = c.get_unit() == Gdk.ScrollUnit.SURFACE
        if self.under in ('volume', 'light'):
            now = self.facts.volume if self.under == 'volume' else self.facts.light
            self.give(self.under, now - dy * (.0022 if smooth else .04))
        elif self.under == 'song' and self.facts.music:
            self.rolled += dy / (40 if smooth else 1)
            if abs(self.rolled) >= 1:
                self.facts.play('Next' if self.rolled > 0 else 'Previous')
                self.rolled = 0.0
        return True

    # ------------------------------------------------------------------ going on writing
    def key(self, _c, val, _code, state):
        if val in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.CONTROL_MASK:
            self.go(True)
            return True
        if val == Gdk.KEY_Escape:
            if self.asking or self.pending:
                self.stop_asking()
                self.pending = []
                self.wake()
            elif self.entry.get_text():
                self.entry.set_text('')
            else:
                self.close()
            return True
        return False

    def typed(self, pre=None):
        if pre is not None:
            self.pre = pre
        self.deeds = understand(self.entry.get_text()) if self.entry.get_text().strip() else []
        if self.deeds:
            self.reply_till, self.pending = 0.0, []
            if not self.soon and self.strange() and len(self.entry.get_text().strip()) > 3:
                self.soon = GLib.timeout_add(500, self.prepare)
        self.wake()

    def words_for(self, d):
        if d.kind == 'open':
            app = do.find(d.value)
            return '打开 ' + app.name if app else '在启动器里找“%s”' % d.value
        return d.says

    def strange(self):
        """Is there something in the line that the rules do not know, or may have caught by one word only?"""
        return any(d.kind in ('unknown', 'unsure') for d in self.deeds) or loose(self.entry.get_text())

    def go(self, think=False):
        """Enter. think: ask the model even if the rules have understood."""
        line = self.entry.get_text().strip()
        if self.asking:
            return
        if not line:
            deeds, self.pending = self.pending, []
            if deeds:
                self.carry_out(deeds)
            return
        deeds, self.said = understand(line), ''
        if (think or loose(line) or any(d.kind in ('unknown', 'unsure') for d in deeds)) and do.model():
            self.entry.set_text('')
            return self.think(line)
        self.entry.set_text('')
        if think or any(d.kind == 'unknown' for d in deeds) and kit.option('say.ai', True):
            deeds = [d for d in deeds if d.kind != 'unknown']
            self.said = '没听懂%s。想让 AI 来听，写“设置 AI”就能打开那一页。' % ('' if think else '“%s”' % short(line, 24))
            if not deeds or think:
                return self.compose()
        self.carry_out(deeds)

    def carry_out(self, deeds):
        said, leave = [], False
        for d in deeds:
            try:
                back = do.do(d, self.facts, facts.ask_bar)
            except Exception:
                kit.report('say')
                back = '这件事没做成：' + d.says
            if isinstance(back, tuple):
                leave, back = True, back[1]
            said.append(back or self.words_for(d))
        self.reply, self.reply_till = '；'.join(said), time.monotonic() + 5
        self.fine = all(d.kind not in ('unknown', 'unsure') for d in deeds)
        if leave and self.fine and not self.said:
            return self.close()
        self.look()
        if any(d.kind == 'dnd' for d in deeds):
            self.dnd = next(d.value for d in reversed(deeds) if d.kind == 'dnd')
        if any(d.kind == 'wifi' for d in deeds):
            GLib.timeout_add(1500, lambda: threading.Thread(target=self.ask, daemon=True).start())
        self.changed('said')

    # ------------------------------------------------------------------ the model
    def think(self, line):
        mark = object()
        now, f = datetime.datetime.now(), self.facts
        state = {'音量': round(f.volume * 100), '静音': f.muted, '正在放音乐': bool(f.music.get('playing')), '勿扰': self.dnd}
        if f.light is not None:
            state['屏幕亮度'] = round(f.light * 100)
        order = dict(line=line, now=now.strftime('%Y-%m-%d %H:%M'), day='一二三四五六日'[now.weekday()], state=state, past=self.past)
        self.asking, self.thinks, self.pending, self.asked = mark, line, [], time.monotonic()
        try:
            self.who().ask(order, lambda got: self.thought(mark, got))
        except GLib.Error:
            kit.report('say')
            self.thought(mark, dict(error='AI 没有启动'))
        self.compose()

    def who(self):
        """The one to ask, as the settings have it now."""
        order = do.model()
        if self.mind is None or self.mind[0] != order:
            self.leave_mind()
            self.mind = order, mind.of(order)
        return self.mind[1]

    def leave_mind(self):
        if self.mind is not None:
            self.mind[1].stop()
            self.mind = None

    def prepare(self):
        """Half a second after a line has become one for the model: Claude takes a moment to start."""
        self.soon = 0
        if self.is_open and self.deeds and self.strange() and do.model():
            try:
                self.who().ready()
                self.asked = time.monotonic()
            except GLib.Error:
                kit.report('say')
        return False

    def stop_asking(self):
        if self.asking is not None:
            self.asking = None
            self.leave_mind()

    def thought(self, mark, got):
        if mark is not self.asking:
            return                                             # given up meanwhile
        self.asking = None
        if got.get('error'):
            if not self.entry.get_text():
                self.entry.set_text(self.thinks)               # to try again
                self.entry.set_position(-1)
                self.deeds = []                                # so that the reason is to be seen until something is typed
            self.reply, self.reply_till, self.fine = str(got['error']), time.monotonic() + 7, False
            return self.wake()
        deeds, self.said = from_model(got.get('do')), short(str(got.get('say') or ''), 140)
        self.past = [*self.past, [self.thinks, json.dumps({'do': got.get('do') or [], 'say': got.get('say') or ''}, ensure_ascii=False)]][-4:]
        if not deeds and not self.said:
            self.said = 'AI 也没弄明白，换个说法试试？'
        if any((d.kind, d.value) in CAREFUL for d in deeds):
            self.pending = deeds                               # these cut something off: you say yes first
            self.compose()
        elif deeds:
            self.carry_out(deeds)
        if self.is_open:
            self.compose()

    # ------------------------------------------------------------------ drawing
    def do_snapshot(self, s):
        try:
            self.paint(s)
        except Exception:
            kit.report('say')

    def face(self, text, c, digits, size):
        """The word as a picture: (texture, size, room left of it, height above the baseline, scale).

        Not as text for the graphics card to draw: that keeps every glyph at every size it has ever had, and words that grow and
        shrink then take 35 MB more in every second.
        """
        k = self.win.get_surface().get_scale() if self.win.get_surface() else 1.0
        dots = max(8, round(size * k))
        key = (text, c, digits, dots, k)
        hit = self.faces.pop(key, None)
        if hit is None:
            lay, wide, base = self.glyphs(text, digits)
            edge = math.ceil(dots * .12)
            w, h = math.ceil(wide * dots) + 2 * edge, math.ceil(dots * 1.62)
            up = math.ceil(dots * 1.18)
            sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            cr = cairo.Context(sheet)
            cr.translate(edge, up - base * dots)
            cr.scale(dots / BASE, dots / BASE)
            tone = color(c)
            cr.set_source_rgb(tone.red, tone.green, tone.blue)
            PangoCairo.show_layout(cr, lay)
            sheet.flush()
            t = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, GLib.Bytes.new(bytes(sheet.get_data())), sheet.get_stride())
            hit = (t, dots / k, edge / k, up / k, k)
        self.faces[key] = hit                                  # the one used last is last
        while len(self.faces) > 60:
            self.faces.pop(next(iter(self.faces)))
        return hit

    def put(self, s, face, x, y, size, a):
        """The picture of a word with its baseline at y."""
        t, own, edge, up, k = face
        z = size / own
        w, h = t.get_width() / k * z, t.get_height() / k * z
        x, y = x - edge * z, y - up * z
        if a < .996:
            s.push_opacity(a)
        if abs(z - 1) < .012:                                  # pictures have whole pixels: that near it is meant to be the same
            s.append_texture(t, rect(round(x * k) / k, round(y * k) / k, t.get_width() / k, t.get_height() / k))
        else:
            s.append_scaled_texture(t, Gsk.ScalingFilter.LINEAR, rect(x, y, w, h))
        if a < .996:
            s.pop()

    def small(self, text, size, width=0, weight=600):
        key = (text, size, width, weight)
        hit = self.layouts.get(key)
        if hit is None:
            lay = self.create_pango_layout(text)
            f = Pango.FontDescription(FONT)
            f.set_absolute_size(size * Pango.SCALE)
            f.set_weight(Pango.Weight(weight))
            lay.set_font_description(f)
            if width:
                lay.set_width(int(width * Pango.SCALE))
                lay.set_ellipsize(Pango.EllipsizeMode.END)
            hit = self.layouts[key] = (lay, *lay.get_pixel_size())
        return hit

    def para(self, text):
        """What the model says: up to four lines above the input."""
        key = (text, 'para', round(self.W))
        hit = self.layouts.get(key)
        if hit is None:
            lay = self.create_pango_layout(text)
            f = Pango.FontDescription(FONT)
            f.set_absolute_size(27 * Pango.SCALE)
            f.set_weight(Pango.Weight(600))
            lay.set_font_description(f)
            lay.set_width(int((self.W - self.left - 80) * Pango.SCALE))
            lay.set_wrap(Pango.WrapMode.WORD_CHAR)
            lay.set_height(-4)
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            lay.set_line_spacing(1.12)
            hit = self.layouts[key] = (lay, *lay.get_pixel_size())
        return hit

    def paint(self, s):
        v = clamp(self.veil.x)
        if v < .004:
            return
        W, H = self.W, self.H
        full = rect(0, 0, W + 4, H + 4)
        s.push_opacity(v)
        s.append_color(color(NIGHT), full)
        if self.back:
            t = self.back[1]
            k = max(W / t.get_width(), H / t.get_height()) * (1.12 - .06 * v)
            w, h = t.get_width() * k, t.get_height() * k
            s.append_scaled_texture(t, Gsk.ScalingFilter.LINEAR, rect(-w * .16, (H - h) / 2, w, h))
        stops = []
        for at, a in ((0, .22), (.27, .62), (.52, .90), (.78, .97), (1, 1)):
            g = Gsk.ColorStop()
            g.offset, g.color = at, color(NIGHT, a)
            stops.append(g)
        s.append_linear_gradient(full, spot(0, 0), spot(W, 0), stops)
        s.pop()
        now = time.monotonic()
        for key, w in self.words.items():
            a = clamp(w.here.x)
            if a < .01 or now < w.born:
                continue
            x, y, size, hot = w.x.x, w.y.x, w.size.x, clamp(w.hot.x, 0, 1.2)
            if w.kind == 'wave':
                unit = self.unit
                for i, b in enumerate(self.bars):
                    h = unit * (.10 + .72 * clamp(b))
                    bx, bw = x + i * unit * .127, unit * .076
                    r = Gsk.RoundedRect()
                    r.init_from_rect(rect(bx, y - unit * .36 - h / 2, bw, h), bw / 2)
                    s.push_rounded_clip(r)
                    s.append_color(color(w.color, a), rect(bx, y - unit * .36 - h / 2, bw, h))
                    s.pop()
                continue
            what = (w.text, w.color, w.kind == 'number')
            if w.face is None or w.face[0] != what or not self.moving or not .6 < w.size.t / w.face[1][1] < 1.6:
                w.face = what, self.face(*what, w.size.t if self.moving else size)      # sharp when it stands, scaled while it moves
            swap = clamp(w.swap.x)
            if w.old_face and swap < .99:
                self.put(s, w.old_face[1], x, y - size * .16 * swap, size, a * (1 - swap))
                self.put(s, w.face[1], x, y + size * .16 * (1 - swap), size, a * swap)
            else:
                w.old_face = None
                self.put(s, w.face[1], x, y, size, a)
            if hot > .01:
                wide = w.wide * hot
                s.append_color(color(w.color, a), rect(x, y + size * .13, wide, max(3, self.unit * .055)))
        # the last line is yours
        y, x = H - 136, self.left
        s.push_opacity(v)
        s.append_color(color(WHITE, .18), rect(x, y, W - x - 56, 2))
        self.text(s, self.small('接着说：', 29), x, H - 111, color(WHITE, .55))
        word = self.words.get(self.under)
        if self.said:
            self.shown_said = self.said
        if self.voice.x > .01 and getattr(self, 'shown_said', ''):
            hit, a = self.para(self.shown_said), clamp(self.voice.x)
            top = y - 24 - hit[2] + 14 * (1 - a)
            self.around(s, x, top, hit)
            s.append_color(color(GREEN, a), rect(x, top + 4, 4, hit[2] - 8))
            self.text(s, hit, x + 24, top, color(WHITE, .94 * a))
        ai = bool(self.deeds) and self.strange() and do.model() is not None
        hint = self.small(word.hint if word and word.hint else '回车，问问 AI' if ai else '回车就照做', 17)
        self.text(s, hint, W - 56 - hint[1], H - 101, color(word.color if word and word.hint else WHITE, .9 if word and word.hint else .45))
        if self.answer.x > .01:
            if self.asking:
                n = int(time.monotonic() * 3) % 4
                self.shown = '“%s” 让我想想%s' % (short(self.thinks, 30), '·' * n), BLUE
            elif self.pending:
                self.shown = 'AI 听成：%s。回车照做，Esc 算了' % '  ·  '.join(self.words_for(d) for d in self.pending), YELLOW
            elif ai:
                self.shown = '→  这句交给 AI 来听', BLUE
            elif self.deeds:
                known = [d for d in self.deeds if d.kind not in ('unknown', 'unsure')]
                text, c = '→  ' + '  ·  '.join(self.words_for(d) for d in self.deeds), GREEN if len(known) == len(self.deeds) else YELLOW
                self.shown = text, c
            elif time.monotonic() < self.reply_till:
                self.shown = ('好：' + self.reply, GREEN) if self.fine else (self.reply, YELLOW)
            text, c = getattr(self, 'shown', ('', GREEN))
            line = self.small(text, 19, int(W - x - 60))
            self.around(s, x, H - 60 + 8 * (1 - self.answer.x), line)
            self.text(s, line, x, H - 60 + 8 * (1 - self.answer.x), color(c, clamp(self.answer.x)))
        s.pop()

    @staticmethod
    def around(s, x, y, hit):
        """An unseen sheet below words that come and go: letters reach a little beyond what GTK takes for their box, and what it does
        not know of it does not wipe away."""
        s.append_color(color(NIGHT, .005), rect(x - 6, y - 8, hit[1] + 44, hit[2] + 16))

    @staticmethod
    def text(s, hit, x, y, c):
        s.save()
        s.translate(spot(x, y))
        s.append_layout(hit[0], c)
        s.restore()


if __name__ == '__main__':
    kit.run_app('say', Say)
