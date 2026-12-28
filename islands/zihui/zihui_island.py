#!/usr/bin/env python3
"""字绘: a picture that consists of nothing but letters, and the letters are your day: the time, the song, what is planned,
who wrote, which windows are open. Read closely it is text, from afar it is the wallpaper.

What is on the screen breaks into letters, and they gather into the picture; closing puts the screen together again. The
pointer is a lens. The large words can be used: a click on the song pauses it, on the time, the plan or the message opens
its island; the wheel changes the song, and the volume, which can be dragged too. Tab: the cover of the record, the screen
itself, the wallpaper again. Escape, Space or the right button closes.
It starts when it is called (archipel zihui) and ends itself half a minute after it was closed, so that it holds no memory. Nothing leaves the computer.
"""
import ctypes
import gc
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
import gi  # noqa: E402

gi.require_version('PangoCairo', '1.0')
import cairo  # noqa: E402
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango, PangoCairo  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import capture  # noqa: E402
import facts  # noqa: E402
import picture  # noqa: E402
import pix  # noqa: E402
import spectrum  # noqa: E402
from letters import Letters, paper, surface_bytes  # noqa: E402
from liquid import held  # noqa: E402
from live import STATE, note  # noqa: E402
from spring import Spring, clamp  # noqa: E402

FONT, K = 'Noto Sans CJK SC', 1.2                          # K: units to a logical pixel
WHITE, PINK, GOLD, CREAM, BLUE, PALE, GREY = '#ffffff', '#ff5fae', '#ffd45f', '#ffe9a8', '#7fe9ff', '#d8f6ff', '#a9a4d8'
LARGE = '雨夜光海风灯梦星月雪听写画等醒安慢远'
IN, OUT = 1.75, 1.05                                       # seconds to come and to go


def rgb(text):
    return tuple(int(text[i:i + 2], 16) / 255 for i in (1, 3, 5))


def chinese(n):
    d = '零一二三四五六七八九'
    return d[n] if n < 10 else ('' if n < 20 else d[n // 10]) + '十' + (d[n % 10] if n % 10 else '')


def spoken(t):
    h = '两' if t.tm_hour in (2, 14) else chinese(t.tm_hour % 12 or 12) if t.tm_hour else '零'
    return h + '点' + ('半' if t.tm_min == 30 else '' if t.tm_min == 0 else ('零' if t.tm_min < 10 else '') + chinese(t.tm_min) + '分')


def short(text, most):
    text = ' '.join(str(text).split())
    return text if len(text) <= most else text[:most - 1].rstrip() + '…'


def tidy():
    """Pictures are large: give their memory back at once."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass


def history():
    try:
        rows = json.loads((STATE / 'notifd/history.json').read_text())
        return [r for r in rows if isinstance(r, dict) and time.time() - r.get('ts', 0) < 86400]
    except (OSError, ValueError, TypeError):
        return []


class Zihui(Gtk.Widget):
    __gtype_name__ = 'ArchipelZihui'

    def __init__(self, app):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.app, self.is_open, self.used = app, False, time.monotonic()
        self.facts = facts.Facts(self.changed)
        self.gl, self.picture, self.kind, self.next = None, None, 'wall', None
        self.t, self.open_, self.where = 0.0, 0.0, (0, 0)
        self.lens, self.mx, self.my = Spring(0, 9, .9), Spring(0, 20, 1), Spring(0, 20, 1)
        self.level, self.play = Spring(0, 15, .9), Spring(1, 5, 1)
        self.swap, self.turned, self.said, self.shown, self.mixing = 0.0, False, None, 0, 1.0
        self.ripples, self.fresh, self.bars = [], [0.0] * 24, [0.0] * 24
        self.at, self.moved, self.drag, self.rolled, self.boxes = None, -9.0, None, 0.0, {}
        self.W, self.H, self.scale, self.Z, self.output, self.left = 1755.0, 1097.0, 1.75, (2106.0, 1316.0), None, False
        self.last, self.dnd, self.trouble, self.font, self.last_picture = None, False, 0, {}, None
        self.frames = kit.Frames(self, self.step, lambda: .0125 if self.lively else .030)
        self.lively = True
        self.build()
        self.listen()
        GLib.timeout_add_seconds(5, self.look)

    def listen(self):
        self.listener = kit.Listener('zihui', self.heard)

    def build(self):
        self.win = kit.layer(self.app, 'zihui-island', 'tl', 'OVERLAY')
        self.win.set_child(self)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point(x, y, False))
        motion.connect('motion', lambda _c, x, y: self.point(x, y))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda g, _n, x, y: self.press(g.get_current_button(), x, y))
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
        elif m.get('toggle') or m.get('open'):
            self.open()
        if m.get('turn') in ('wall', 'cover', 'screen') and self.is_open:         # for scripts and tests
            self.turn_to(m['turn'])

    def open(self):
        self.used = time.monotonic()
        if self.is_open:
            return
        out = facts.niri('FocusedOutput') or {}
        lay = out.get('logical') or {}
        k = self.scale = round(float(lay.get('scale') or 1) * 120) / 120
        gw, gh = lay.get('width') or 1755, lay.get('height') or 1097
        self.W, self.H, self.output = round(gw * k) / k, round(gh * k) / k, out.get('name')
        self.Z = self.W * K, self.H * K
        # the screen as it is now: from it everything starts
        shot = capture.output(self.output) if self.output else None
        if self.win.get_visible():                         # it was still going
            self.win.set_visible(False)
        for m in self.win.get_display().get_monitors():
            if m.get_connector() == self.output:
                LS.set_monitor(self.win, m)
        self.set_size_request(pix.whole(gw, k), pix.whole(gh, k))
        self.shot = shot
        self.is_open, self.open_, self.kind, self.swap, self.next, self.said, self.mixing = True, 0.0, 'wall', 0.0, None, None, 1.0
        self.ripples, self.drag, self.boxes = [], None, {}
        self.where = (self.at[0] * K, self.at[1] * K) if self.at else (self.Z[0] / 2, self.Z[1] / 2)
        self.lens.snap(0)
        self.level.snap(0 if self.facts.muted else self.facts.volume)
        self.facts.watch(True)
        self.news()
        self.fresh_file = False
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)
        self.win.present()
        self.win.get_surface().set_input_region(None)      # close() has taken the pointer away from it
        self.grab_focus()
        self.wake()

    def close(self):
        if not self.is_open:
            return
        self.is_open, self.used, self.drag = False, time.monotonic(), None
        self.open_ = min(self.open_, 1.0)
        if self.at:
            self.where = self.at[0] * K, self.at[1] * K
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
        kit.region(self.win)
        self.facts.watch(False)
        spectrum.want(self, 0, None)
        self.wake()

    def gone(self):
        self.win.set_visible(False)
        self.shot = None
        if self.gl:
            self.gl.forget()
        self.picture = self.next = self.last_picture = None
        tidy()

    def look(self):
        if held() > 1500:                                  # whatever goes wrong: never the whole memory
            note('ended itself, it held %d MB of graphics memory' % held())
            __import__('os')._exit(3)
        if self.is_open:
            self.news()
            self.wake()
        elif self.open_ <= 0 and time.monotonic() - self.used > 25:       # starting anew takes a third of a second
            self.app.quit()
        return True

    def news(self):
        rows = history()
        self.last = rows[-1] if rows and time.time() - rows[-1]['ts'] < 6 * 3600 else None
        self.dnd = bool(facts.read(STATE / 'notifd/state.json').get('dnd'))

    # ------------------------------------------------------------------ the picture
    def find(self, kind):
        """The PIL picture for 'wall', 'cover' or 'screen', or None."""
        from PIL import Image
        if kind == 'screen':
            if self.shot is None:
                return None
            w, h = self.shot.get_width(), self.shot.get_height()
            return Image.frombuffer('RGBX', (w, h), bytes(self.shot.get_data()), 'raw', 'BGRX', self.shot.get_stride(), 1).convert('RGB').resize((1404, max(1, 1404 * h // w)))
        path = self.facts.cover() if kind == 'cover' else picture.wallpaper(self.output, lambda: GLib.idle_add(self.better))
        try:
            with Image.open(path) as im:
                im.seek(0)
                return im.convert('RGB')
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    def better(self):
        """The live wallpaper has been photographed."""
        if self.is_open and self.kind == 'wall':
            self.turn_to('wall')
        return False

    def make(self, kind):
        im = self.find(kind)
        if im is None and kind != 'wall':
            return None
        if im is None:                                     # no wallpaper at all: a quiet sky
            from PIL import Image, ImageOps
            im = ImageOps.colorize(Image.linear_gradient('L'), '#1b2a7a', '#ff7fb0')
        return picture.Picture(im, *self.Z, [(b[0], b[1], b[2], b[3]) for b in self.plan(self.left)])

    def turn_to(self, kind):
        """Another picture: the letters fly up, and settle as the new one."""
        if self.next is not None or self.swap > 0 or self.open_ < 1:
            return
        def work():
            try:
                p = self.make(kind)
            except Exception:
                kit.report('zihui')
                p = None
            GLib.idle_add(ready, p)

        def ready(p):
            if p is not None and self.is_open:
                self.next, self.kind, self.swap, self.turned = p, kind, .001, False
                self.wake()
            return False
        threading.Thread(target=work, daemon=True).start()

    def show(self, p):
        self.picture = p
        self.gl.load('WL', *p.size, p.rgba)
        small, large = self.alphabet()
        self.gl.fill(*p.letters(small, large))

    # ------------------------------------------------------------------ the letters
    def phrases(self):
        """Everything the day has said so far."""
        f, t = self.facts, time.localtime()
        out = [spoken(t), '%s月%s日' % (chinese(t.tm_mon), chinese(t.tm_mday)), '周' + '一二三四五六日'[t.tm_wday], f.weather()]
        m = f.music
        if m:
            out += [m['title'], m['artist']]
        out += [spoken(time.struct_time((*t[:3], e['minute'] // 60, e['minute'] % 60, 0, *t[6:]))) + e['title'] for e in f.events]
        for r in history()[-14:]:
            out += [short(r.get('app') or '', 10), short(r.get('summary') or '', 18), short(r.get('body') or '', 24)]
        for w in (facts.niri('Windows') or [])[:16]:
            out.append(short(w.get('title') or '', 24))
        out.append('音量' + chinese(min(99, round(f.volume * 100))))
        b = f.battery()
        if b:
            out.append('电量' + chinese(min(99, b[0])))
        return [''.join(c for c in p if c.isprintable() and not c.isspace() and ord(c) < 0x1f000) for p in out if p]

    def alphabet(self):
        """Draws the letters that occur (256 at most) and returns the numbers for the small and the large cells."""
        text = ''.join(self.phrases()) or LARGE
        text = (text * (1 + 400 // len(text)))[:6000]
        numbers = {}
        for c in text + LARGE:
            if c not in numbers and len(numbers) < 256:
                numbers[c] = len(numbers)
        own = list(numbers)
        s = cairo.ImageSurface(cairo.FORMAT_A8, 2048, 2048)
        cr = cairo.Context(s)
        lay = self.layout(cr, 116)
        for i in range(256):
            lay.set_text(own[i % len(own)], -1)
            w, h = lay.get_pixel_size()
            k = min(1, 122 / max(1, w))
            cr.save()
            cr.translate(i % 16 * 128 + 64, i // 16 * 128 + 64)
            cr.scale(k, k)
            cr.move_to(-w / 2, -h / 2)
            PangoCairo.show_layout(cr, lay)
            cr.restore()
        self.gl.load('AT', 2048, 2048, surface_bytes(s), 'grey')
        big = [numbers[c] for c in dict.fromkeys(text) if c in numbers and '\u4e00' <= c <= '\u9fff'][:40]
        return [numbers[c] for c in text if c in numbers], big or [numbers[c] for c in LARGE if c in numbers]

    def layout(self, cr, size, text=''):
        lay = PangoCairo.create_layout(cr)
        f = Pango.FontDescription(FONT)
        f.set_absolute_size(size * Pango.SCALE)
        f.set_weight(Pango.Weight(900))
        lay.set_font_description(f)
        lay.set_text(text, -1)
        return lay

    # ------------------------------------------------------------------ the large words
    def plan(self, left):
        """Where the large words lie: (x, y, width, height) of the figures, what stands beside them, below them, and the song."""
        w, h = self.Z
        q = min(w / 2106, h / 1316)
        x = 70 * q if left else w - 976 * q
        y = h / 2 - 378 * q
        song = w - 640 * q if left else 60 * q
        return [(x, y, 540 * q, 820 * q), (x + 530 * q, y, 330 * q, 640 * q), (x, y + 780 * q, 660 * q, 190 * q), (song, h - 250 * q, 580 * q, 200 * q)]

    def words(self):
        """[(name, text, x, baseline, size, colour, widest)]"""
        f, t, m = self.facts, time.localtime(), self.facts.music
        fig, side, below, song = self.plan(self.left)
        q = fig[2] / 540
        x, y = fig[0], fig[1]
        rows = [('time', '%02d' % t.tm_hour, x, y + 360 * q, 430, WHITE, 0), ('time', '%02d' % t.tm_min, x, y + 770 * q, 430, WHITE, 0)]
        sx = side[0]
        rows += [('date', '周' + '一二三四五六日'[t.tm_wday], sx, y + 86 * q, 58, WHITE, 0), ('date', chinese(t.tm_mday) + '号', sx, y + 158 * q, 58, WHITE, 0)]
        sky = f.weather().split(' ')
        if len(sky) == 2:
            n = int(sky[1].rstrip('°'))
            rows += [('date', sky[0], sx, y + 256 * q, 58, WHITE, 0), ('date', ('零下' if n < 0 else '') + chinese(min(99, abs(n))) + '度', sx, y + 328 * q, 58, WHITE, 0)]
        rows += [('volume', '%d' % round(self.level.x * 100), sx, y + 510 * q, 150, GREY if f.muted else GOLD, 0), ('volume', '静音' if f.muted else '音量', sx + 2 * q, y + 578 * q, 38, GREY if f.muted else CREAM, 0)]
        nxt = next((e for e in f.events if e['minute'] > t.tm_hour * 60 + t.tm_min and not e['done']), None)
        plan = '%s，%s' % (spoken(time.struct_time((*t[:3], nxt['minute'] // 60, nxt['minute'] % 60, 0, *t[6:]))), short(nxt['title'], 12)) if nxt else '接下来没有安排'
        rows.append(('plan', plan, x, y + 870 * q, 64 if nxt else 46, BLUE, 800))
        if self.dnd:
            rows.append(('news', '勿扰开着', x, y + 946 * q, 38, GREY, 800))
        elif self.last:
            n = self.last
            who = str(n.get('app') or '')
            rows.append(('news', ('' if who in ('', 'notify-send') else short(who, 10) + '：') + short(n.get('summary') or n.get('body') or '', 18), x, y + 946 * q, 38, PALE, 800))
        if m:
            on = m['playing']
            rows += [('song', short(m['title'], 12), song[0], self.Z[1] - 148 * q, 96, PINK if on else GREY, 800), ('song', short((m['artist'] + '，' if m['artist'] else '') + ('正在放' if on else '停在这里'), 24), song[0] + 4 * q, self.Z[1] - 90 * q, 40, '#ff9fce' if on else GREY, 560)]
        return [(n, s, a, b, size * q, c, most * q) for n, s, a, b, size, c, most in rows]

    def write(self, now=False):
        """Draws the large words when they have changed; the letters turn over cell by cell to the new ones."""
        rows = self.words()
        key = [r[:2] + r[5:6] for r in rows]
        if key == self.said and not now:
            return
        number = self.said is not None and [k for k in key if k[0] != 'volume'] == [k for k in self.said if k[0] != 'volume']
        if self.mixing < 1 and not now and not number:
            return                                         # one after the other
        self.said = key
        w, h = round(self.Z[0]), round(self.Z[1])
        s = paper(w, h)
        cr = cairo.Context(s)
        boxes = {}
        for name, text, x, y, size, c, most in rows:
            lay = self.layout(cr, size, text)
            tw, _th = lay.get_pixel_size()
            k = min(1, most / tw) if most and tw else 1
            cr.save()
            cr.translate(x, y)
            cr.scale(k, k)
            cr.move_to(0, -lay.get_baseline() / Pango.SCALE)
            cr.set_source_rgb(*rgb(c))
            PangoCairo.show_layout(cr, lay)
            cr.restore()
            b = boxes.get(name)
            new = (x, y - size * k * .86, x + tw * k, y + size * k * .16)
            boxes[name] = new if b is None else (min(b[0], new[0]), min(b[1], new[1]), max(b[2], new[2]), max(b[3], new[3]))
        self.boxes = boxes
        if number:                                         # a number that is being turned does not wait for that
            self.gl.load('MB' if self.shown else 'MA', w, h, surface_bytes(s), 'cairo')
            return
        self.shown ^= 1
        self.gl.load('MB' if self.shown else 'MA', w, h, surface_bytes(s), 'cairo')
        self.mixing = 1.0 if now else 0.0

    # ------------------------------------------------------------------ what happens
    def changed(self, what):
        if self.is_open:
            m = self.facts.music
            spectrum.want(self, 24 if m.get('playing') else 0, self.sound)
            if self.kind == 'cover' and what == 'music' and m.get('art') != getattr(self, 'art', None):
                self.art = m.get('art')
                self.turn_to('cover' if self.facts.cover() else 'wall')
            self.wake()

    def sound(self, bands):
        self.fresh = bands

    def ripple(self, x, y, much=1.0):
        self.ripples = [(x * K, y * K, self.t, much), *self.ripples][:3]
        self.wake()

    def hit(self, x, y):
        x, y = x * K, y * K
        if self.open_ < 1:
            return None
        return next((n for n in ('volume', 'plan', 'news', 'song', 'date', 'time') if n in self.boxes and self.boxes[n][0] - 12 < x < self.boxes[n][2] + 12 and self.boxes[n][1] < y < self.boxes[n][3] + 6), None)

    def point(self, x, y, real=True):
        if real and (self.at is None or math.hypot(x - self.at[0], y - self.at[1]) > .5):
            self.moved = time.monotonic()
        self.at = x, y
        if self.drag:
            value = clamp(self.drag[1] + (self.drag[0] - y) / 260)
            if abs(y - self.drag[0]) > 4 or self.drag[2]:
                self.drag[2] = True
                self.facts.set_volume(value)
        name = self.hit(x, y)
        self.set_cursor(Gdk.Cursor.new_from_name('ns-resize' if name == 'volume' else 'pointer') if name else None)
        self.wake()

    def press(self, button, x, y):
        self.at = x, y
        if button == 3:
            return self.close()
        name = self.hit(x, y)
        if name == 'volume':
            self.drag = [y, 0 if self.facts.muted else self.facts.volume, False]
        elif name == 'song':
            self.facts.play('PlayPause')
            self.ripple(x, y)
        elif name in ('time', 'date', 'plan', 'news'):
            facts.ask_bar('act ' + dict(time='clock', date='clock', plan='agenda', news='bell')[name])
            self.close()
        else:
            self.ripple(x, y)
        self.wake()

    def release(self, _x, _y):
        drag, self.drag = self.drag, None
        if drag and not drag[2]:
            self.facts.mute()
        self.wake()

    def wheel(self, c, _dx, dy):
        smooth = c.get_unit() == Gdk.ScrollUnit.SURFACE
        name = self.hit(*self.at) if self.at else None
        if name == 'volume':
            self.facts.set_volume(self.facts.volume - dy * (.0022 if smooth else .04))
        elif name == 'song' and self.facts.music:
            self.rolled += dy / (40 if smooth else 1)
            if abs(self.rolled) >= 1:
                self.facts.play('Next' if self.rolled > 0 else 'Previous')
                self.rolled = 0.0
                self.ripple(*self.at, .6)
        self.wake()
        return True

    def key(self, _c, val, _code, _state):
        if val in (Gdk.KEY_Escape, Gdk.KEY_space):
            self.close()
        elif val in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            kinds = ['wall'] + ['cover'] * bool(self.facts.cover()) + ['screen'] * (self.shot is not None)
            self.turn_to(kinds[(kinds.index(self.kind) + 1) % len(kinds)] if self.kind in kinds else 'wall')
        else:
            return False
        return True

    # ------------------------------------------------------------------ frames
    def wake(self):
        self.frames.wake()

    def step(self, dt):
        now = time.monotonic()
        self.t += dt
        if self.picture is not None:                       # it waits for the first picture
            self.open_ = min(1.0, self.open_ + dt / IN) if self.is_open else max(0.0, self.open_ - dt / OUT)
        if self.swap > 0:
            self.swap += dt / 1.5
            if self.swap >= .5 and not self.turned:
                self.turned = True
                self.show(self.next)
            if self.swap >= 1:
                self.swap, self.next = 0.0, None
                GLib.idle_add(lambda: tidy() or False)
        self.mixing = min(1.0, self.mixing + dt * .95)
        self.lens.t = 1.0 if self.at and now - self.moved < 3.2 and self.open_ > .97 and self.is_open and self.swap == 0 else 0.0
        if self.at:
            if self.lens.x < .02:
                self.mx.snap(self.at[0] * K)
                self.my.snap(self.at[1] * K)
            self.mx.t, self.my.t = self.at[0] * K, self.at[1] * K
        m = self.facts.music
        self.play.t = 1.0 if m.get('playing') or not m else 0.0
        self.level.t = 0 if self.facts.muted else self.facts.volume
        for s in (self.lens, self.mx, self.my, self.level, self.play):
            s.step(dt)
        for i, v in enumerate(self.fresh):
            v = math.sqrt(max(0, v)) * .8 if m.get('playing') else 0
            self.bars[i] += (v - self.bars[i]) * (1 - math.exp(-dt * (16 if v > self.bars[i] else 6)))
        self.lively = self.open_ < 1 or self.swap > 0 or self.mixing < 1 or now - self.moved < 4 or bool(m.get('playing')) or any(self.t - r[2] < 3 for r in self.ripples)
        self.queue_draw()
        if not self.is_open and self.open_ <= 0:
            self.gone()
            return False
        return True

    def do_snapshot(self, s):
        try:
            self.paint(s)
        except Exception:
            kit.report('zihui')
            self.trouble += 1
            if self.trouble > 5:                           # rather no picture than a screen that is covered
                note('could not draw: see zihui-error.txt')
                self.app.quit()

    def home(self):
        """What the graphics context belongs to. The lock screen (zihui_lock.py) changes its window and takes the display."""
        return self.win.get_surface()

    def loose(self):
        """How far the letters are out of their places, 0 to 1."""
        return math.sin(math.pi * self.swap) if self.swap else 0.0

    def begin(self):
        """The first picture of this time: everything goes to the graphics card."""
        if self.gl is None:
            self.gl = Letters(self.home())
        g = self.gl
        if self.shot is not None:
            g.load('SC', self.shot.get_width(), self.shot.get_height(), surface_bytes(self.shot), 'cairo')
        else:
            g.load('SC', 2, 2, bytes([24, 20, 60, 255]) * 4)
        w, h = round(self.Z[0]), round(self.Z[1])
        empty = paper(w, h)
        for name in ('MA', 'MB'):
            g.load(name, w, h, surface_bytes(empty), 'cairo')
        self.left = False
        p = self.make('wall')
        a, b = self.plan(False)[0], self.plan(True)[0]
        if p.busy(*b) * 1.3 < p.busy(*a):                  # the words lie where there is less to see
            self.left = True
            p = self.make('wall')
        self.show(p)
        self.write(True)

    def paint(self, s):
        if not self.win.get_mapped() or self.shot is None and not self.is_open and self.picture is None:
            return
        if self.picture is None:
            self.begin()
        elif self.swap == 0:
            self.write()
        ease = self.open_
        t = self.last_picture = self.gl.picture(round(self.W * self.scale), round(self.H * self.scale), dict(
            T=self.t % 4000, open=ease, play=clamp(self.play.x), lens=clamp(self.lens.x, 0, 1.1), swap=self.loose(),
            mt=(lambda v: v if self.shown else 1 - v)(self.mixing * self.mixing * (3 - 2 * self.mixing)), M=(self.mx.x, self.my.x), O=self.where, Z=self.Z,
            RP=[v for r in (*self.ripples, *[(0, 0, 0, 0)] * 3)[:3] for v in r], SP=self.bars))
        s.append_texture(t, Graphene.Rect().init(0, 0, t.get_width() / self.scale, t.get_height() / self.scale))


if __name__ == '__main__':
    kit.run_app('zihui', Zihui)
