"""Zihui (字绘) native lock screen view: 25,000-character GPU living typography + frosted unlock pill."""
import ctypes
import gc
import json
import math
import threading
import time
from pathlib import Path

import cairo
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango, PangoCairo

import common as C
import facts
import picture
import spectrum
from letters import Letters, paper, surface_bytes
from live import STATE
from spring import Spring, clamp

FONT, K = 'Noto Sans CJK SC', 1.2
WHITE, PINK, GOLD, CREAM, BLUE, PALE, GREY = '#ffffff', '#ff5fae', '#ffd45f', '#ffe9a8', '#7fe9ff', '#d8f6ff', '#a9a4d8'
LARGE = '雨夜光海风灯梦星月雪听写画等醒安慢远'
IN, OUT = 1.65, 0.42


def _rgb(text):
    return tuple(int(text[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def _chinese(n):
    d = '零一二三四五六七八九'
    return d[n] if n < 10 else ('' if n < 20 else d[n // 10]) + '十' + (d[n % 10] if n % 10 else '')


def _spoken(t):
    h = '两' if t.tm_hour in (2, 14) else _chinese(t.tm_hour % 12 or 12) if t.tm_hour else '零'
    return h + '点' + ('半' if t.tm_min == 30 else '' if t.tm_min == 0 else ('零' if t.tm_min < 10 else '') + _chinese(t.tm_min) + '分')


def _short(text, most):
    text = ' '.join(str(text).split())
    return text if len(text) <= most else text[:most - 1].rstrip() + '…'


def _tidy():
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _history():
    try:
        rows = json.loads((STATE / 'notifd/history.json').read_text())
        return [r for r in rows if isinstance(r, dict) and time.time() - r.get('ts', 0) < 86400]
    except (OSError, ValueError, TypeError):
        return []


class ZihuiLockView(Gtk.Widget):
    """Full GPU 25,000-character Zihui typography canvas adapted safely for session lock."""
    __gtype_name__ = 'ArchipelZihuiLockView'

    def __init__(self, state, facts_obj, ls, output_name=None, shot=None, primary=True):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.state = state
        self.facts = facts_obj
        self.ls = ls
        self.output = output_name
        self.shot = shot
        self.primary = primary
        self.accent = C.accent_rgb()

        self.gl = None
        self.gl_failed = False
        self.fallback_bg = None
        self.fallback_size = (0, 0)
        self.picture = None
        self.next_pic = None
        self.kind = str(ls.get('zihui_source') or 'wall')
        if self.kind not in ('wall', 'cover', 'screen'):
            self.kind = 'wall'

        self.t = 0.0
        self.last_tick = None
        self.open_ = 0.0 if shot is not None else 0.72
        self.closing = False
        self.where = (0.0, 0.0)
        self.W, self.H, self.scale = 1755.0, 1097.0, 1.0
        self.Z = (self.W * K, self.H * K)
        self.left = False

        self.lens = Spring(0.0, 9.0, 0.9)
        self.mx = Spring(0.0, 20.0, 1.0)
        self.my = Spring(0.0, 20.0, 1.0)
        self.level = Spring(0.0 if facts_obj.muted else facts_obj.volume, 15.0, 0.9)
        self.play = Spring(1.0, 5.0, 1.0)
        self.pill_s = Spring(0.0, 15.0, 0.78)
        self.shake_s = Spring(0.0, 42.0, 0.28)
        self.wrong_flash = Spring(0.0, 10.0, 0.90)
        self.caps_s = Spring(1.0 if state.caps else 0.0, 16.0, 0.78)
        self.dot_springs = []

        self.swap = 0.0
        self.turned = False
        self.said = None
        self.shown = 0
        self.mixing = 1.0
        self.ripples = []
        self.fresh = [0.0] * 24
        self.bars = [0.0] * 24
        self.at = None
        self.moved = -9.0
        self.drag = None
        self.rolled = 0.0
        self.boxes = {}
        self.zones = {}
        self.hover_zone = None
        self.last_notif = None
        self.dnd = False
        self.art = None
        self.began = False

        self._news()
        self._setup_controllers()
        self.add_tick_callback(self._tick)
        self._news_id = GLib.timeout_add_seconds(5, self._poll_news)
        self._sync_spectrum()

    def _setup_controllers(self):
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self._point(x, y, False))
        motion.connect('motion', lambda _c, x, y: self._point(x, y, True))
        self.add_controller(motion)

        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda g, _n, x, y: self._press(g.get_current_button(), x, y))
        click.connect('released', lambda _g, _n, x, y: self._release())
        click.connect('unpaired-release', lambda *_: self._release())
        self.add_controller(click)

        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect('scroll', self._wheel)
        self.add_controller(wheel)

    def cleanup(self):
        if self._news_id:
            GLib.source_remove(self._news_id)
            self._news_id = 0
        spectrum.want(self, 0, None)
        if self.gl is not None:
            try:
                self.gl.forget()
            except Exception:
                pass
        self.picture = self.next_pic = self.shot = None

    def _poll_news(self):
        self._news()
        return True

    def _news(self):
        rows = _history()
        self.last_notif = rows[-1] if rows and time.time() - rows[-1]['ts'] < 6 * 3600 else None
        self.dnd = bool(facts.read(STATE / 'notifd/state.json').get('dnd'))

    def _sync_spectrum(self):
        if not self.primary or not self.ls.get('zihui_spectrum', True):
            spectrum.want(self, 0, None)
            return
        m = self.facts.music if self.facts else {}
        spectrum.want(self, 24 if m.get('playing') else 0, self._on_sound)

    def _on_sound(self, bands):
        self.fresh = bands

    def on_facts_changed(self, what):
        self._sync_spectrum()
        if self.primary and self.kind == 'cover' and what == 'music' and self.facts:
            m = self.facts.music
            if m.get('art') != self.art:
                self.art = m.get('art')
                self.turn_to('cover' if self.facts.cover() else 'wall')
        self.queue_draw()

    def on_state_event(self, kind):
        w, h = float(self.get_width() or self.W), float(self.get_height() or self.H)
        if kind == 'char':
            self.dot_springs.append(Spring(0.15, omega=26.0, zeta=0.45))
            self.dot_springs[-1].t = 1.0
            if self.ls.get('zihui_key_ripple', True):
                # Subtle kinetic ripple radiating from the password pill!
                ox = w * 0.5 + ((self.state.key_seq * 37) % 140 - 70)
                self._ripple(ox, h - 86.0, 0.52)
        elif kind == 'backspace':
            if self.dot_springs:
                self.dot_springs.pop()
        elif kind == 'clear':
            self.dot_springs.clear()
        elif kind == 'wrong':
            self.dot_springs.clear()
            self.shake_s.v = 680.0
            self.wrong_flash.snap(1.0)
            self.wrong_flash.t = 0.0
            self._ripple(w * 0.5, h - 86.0, 1.15)
        elif kind == 'unlocked':
            self.closing = True
            self._ripple(w * 0.5, h * 0.5, 1.0)
        self.queue_draw()

    def handle_tab(self):
        """Cycle canvas source: wallpaper -> album cover -> screen capture."""
        if not self.primary or self.gl_failed:
            return False
        kinds = ['wall'] + (['cover'] if self.facts and self.facts.cover() else []) + (['screen'] if self.shot is not None else [])
        if len(kinds) <= 1:
            return True
        nxt = kinds[(kinds.index(self.kind) + 1) % len(kinds)] if self.kind in kinds else 'wall'
        self.turn_to(nxt)
        return True

    # ------------------------------------------------------------------ Zihui picture pipeline
    def _find_image(self, kind):
        from PIL import Image
        if kind == 'screen':
            if self.shot is None:
                return None
            w, h = self.shot.get_width(), self.shot.get_height()
            return Image.frombuffer('RGBX', (w, h), bytes(self.shot.get_data()), 'raw', 'BGRX', self.shot.get_stride(), 1).convert('RGB').resize((1404, max(1, 1404 * h // w)))
        path = self.facts.cover() if (kind == 'cover' and self.facts) else picture.wallpaper(self.output, lambda: GLib.idle_add(self._better))
        try:
            with Image.open(path) as im:
                im.seek(0)
                return im.convert('RGB')
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    def _better(self):
        if self.kind == 'wall' and not self.closing:
            self.turn_to('wall')
        return False

    def _make_pic(self, kind):
        im = self._find_image(kind)
        if im is None and kind != 'wall':
            im = self._find_image('wall')
            kind = 'wall'
        if im is None:
            from PIL import Image, ImageOps
            im = ImageOps.colorize(Image.linear_gradient('L'), '#1b2a7a', '#ff7fb0')
        return picture.Picture(im, *self.Z, [(b[0], b[1], b[2], b[3]) for b in self._plan(self.left)])

    def turn_to(self, kind):
        if self.next_pic is not None or self.swap > 0 or self.open_ < 0.95 or self.closing:
            return

        def work():
            try:
                p = self._make_pic(kind)
            except Exception:
                p = None
            GLib.idle_add(ready, p)

        def ready(p):
            if p is not None and not self.closing:
                self.next_pic, self.kind, self.swap, self.turned = p, kind, 0.001, False
            return False

        threading.Thread(target=work, daemon=True).start()

    def _show_pic(self, p):
        self.picture = p
        self.gl.load('WL', *p.size, p.rgba)
        small, large = self._alphabet()
        self.gl.fill(*p.letters(small, large))

    def _phrases(self):
        f, t = self.facts, time.localtime()
        out = [_spoken(t), '%s月%s日' % (_chinese(t.tm_mon), _chinese(t.tm_mday)), '周' + '一二三四五六日'[t.tm_wday]]
        if f:
            out.append(f.weather())
            m = f.music
            if m:
                out += [m['title'], m['artist']]
            out += [_spoken(time.struct_time((*t[:3], e['minute'] // 60, e['minute'] % 60, 0, *t[6:]))) + e['title'] for e in f.events]
            out.append('音量' + _chinese(min(99, round(f.volume * 100))))
            b = f.battery()
            if b:
                out.append('电量' + _chinese(min(99, b[0])))
        for r in _history()[-14:]:
            out += [_short(r.get('app') or '', 10), _short(r.get('summary') or '', 18), _short(r.get('body') or '', 24)]
        for w in (facts.niri('Windows') or [])[:16]:
            out.append(_short(w.get('title') or '', 24))
        return [''.join(c for c in p if c.isprintable() and not c.isspace() and ord(c) < 0x1f000) for p in out if p]

    def _alphabet(self):
        text = ''.join(self._phrases()) or LARGE
        text = (text * (1 + 400 // len(text)))[:6000]
        numbers = {}
        for c in text + LARGE:
            if c not in numbers and len(numbers) < 256:
                numbers[c] = len(numbers)
        own = list(numbers)
        s = cairo.ImageSurface(cairo.FORMAT_A8, 2048, 2048)
        cr = cairo.Context(s)
        lay = self._layout(cr, 116)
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

    def _layout(self, cr, size, text=''):
        lay = PangoCairo.create_layout(cr)
        f = Pango.FontDescription(FONT)
        f.set_absolute_size(size * Pango.SCALE)
        f.set_weight(Pango.Weight(900))
        lay.set_font_description(f)
        lay.set_text(text, -1)
        return lay

    def _plan(self, left):
        w, h = self.Z
        q = min(w / 2106.0, h / 1316.0)
        x = 70 * q if left else w - 976 * q
        y = h / 2 - 378 * q
        song = w - 640 * q if left else 60 * q
        return [(x, y, 540 * q, 820 * q), (x + 530 * q, y, 330 * q, 640 * q), (x, y + 780 * q, 660 * q, 190 * q), (song, h - 250 * q, 580 * q, 200 * q)]

    def _words(self):
        f, t = self.facts, time.localtime()
        m = f.music if f else {}
        fig, side, _below, song = self._plan(self.left)
        q = fig[2] / 540.0
        x, y = fig[0], fig[1]
        rows = [('time', '%02d' % t.tm_hour, x, y + 360 * q, 430, WHITE, 0), ('time', '%02d' % t.tm_min, x, y + 770 * q, 430, WHITE, 0)]
        sx = side[0]
        rows += [('date', '周' + '一二三四五六日'[t.tm_wday], sx, y + 86 * q, 58, WHITE, 0), ('date', _chinese(t.tm_mday) + '号', sx, y + 158 * q, 58, WHITE, 0)]
        sky = (f.weather() if f else '').split(' ')
        if len(sky) == 2:
            n = int(sky[1].rstrip('°'))
            rows += [('date', sky[0], sx, y + 256 * q, 58, WHITE, 0), ('date', ('零下' if n < 0 else '') + _chinese(min(99, abs(n))) + '度', sx, y + 328 * q, 58, WHITE, 0)]
        muted = f.muted if f else False
        rows += [('volume', '%d' % round(self.level.x * 100), sx, y + 510 * q, 150, GREY if muted else GOLD, 0), ('volume', '静音' if muted else '音量', sx + 2 * q, y + 578 * q, 38, GREY if muted else CREAM, 0)]
        evts = f.events if f else []
        nxt = next((e for e in evts if e['minute'] > t.tm_hour * 60 + t.tm_min and not e['done']), None)
        plan = '%s，%s' % (_spoken(time.struct_time((*t[:3], nxt['minute'] // 60, nxt['minute'] % 60, 0, *t[6:]))), _short(nxt['title'], 12)) if nxt else '接下来没有安排'
        rows.append(('plan', plan, x, y + 870 * q, 64 if nxt else 46, BLUE, 800))
        if self.dnd:
            rows.append(('news', '勿扰开着', x, y + 946 * q, 38, GREY, 800))
        elif self.last_notif:
            n = self.last_notif
            who = str(n.get('app') or '')
            rows.append(('news', ('' if who in ('', 'notify-send') else _short(who, 10) + '：') + _short(n.get('summary') or n.get('body') or '', 18), x, y + 946 * q, 38, PALE, 800))
        if m:
            on = m['playing']
            rows += [('song', _short(m['title'], 12), song[0], self.Z[1] - 148 * q, 96, PINK if on else GREY, 800), ('song', _short((m['artist'] + '，' if m['artist'] else '') + ('正在放' if on else '停在这里'), 24), song[0] + 4 * q, self.Z[1] - 90 * q, 40, '#ff9fce' if on else GREY, 560)]
        return [(n, s, a, b, size * q, c, most * q) for n, s, a, b, size, c, most in rows]

    def _write_words(self, now=False):
        rows = self._words()
        key = [r[:2] + r[5:6] for r in rows]
        if key == self.said and not now:
            return
        number = self.said is not None and [k for k in key if k[0] != 'volume'] == [k for k in self.said if k[0] != 'volume']
        if self.mixing < 1 and not now and not number:
            return
        self.said = key
        w, h = round(self.Z[0]), round(self.Z[1])
        s = paper(w, h)
        cr = cairo.Context(s)
        boxes = {}
        for name, text, x, y, size, c, most in rows:
            lay = self._layout(cr, size, text)
            tw, _th = lay.get_pixel_size()
            k = min(1, most / tw) if most and tw else 1
            cr.save()
            cr.translate(x, y)
            cr.scale(k, k)
            cr.move_to(0, -lay.get_baseline() / Pango.SCALE)
            cr.set_source_rgb(*_rgb(c))
            PangoCairo.show_layout(cr, lay)
            cr.restore()
            b = boxes.get(name)
            new = (x, y - size * k * 0.86, x + tw * k, y + size * k * 0.16)
            boxes[name] = new if b is None else (min(b[0], new[0]), min(b[1], new[1]), max(b[2], new[2]), max(b[3], new[3]))
        self.boxes = boxes
        if number:
            self.gl.load('MB' if self.shown else 'MA', w, h, surface_bytes(s), 'cairo')
            return
        self.shown ^= 1
        self.gl.load('MB' if self.shown else 'MA', w, h, surface_bytes(s), 'cairo')
        self.mixing = 1.0 if now else 0.0

    # ------------------------------------------------------------------ pointer & safe lock interactions
    def _ripple(self, x, y, much=1.0):
        self.ripples = [(x * K, y * K, self.t, much), *self.ripples][:3]

    def _hit_word(self, x, y):
        zx, zy = x * K, y * K
        if self.open_ < 0.95:
            return None
        return next((n for n in ('volume', 'song') if n in self.boxes and self.boxes[n][0] - 12 < zx < self.boxes[n][2] + 12 and self.boxes[n][1] < zy < self.boxes[n][3] + 6), None)

    def _hit_zone(self, x, y):
        for name, (zx, zy, zw, zh) in self.zones.items():
            if zx <= x <= zx + zw and zy <= y <= zy + zh:
                return name
        return None

    def _point(self, x, y, real=True):
        if real and (self.at is None or math.hypot(x - self.at[0], y - self.at[1]) > 0.5):
            self.moved = time.monotonic()
        self.at = (x, y)
        if self.drag and self.facts:
            value = clamp(self.drag[1] + (self.drag[0] - y) / 260.0)
            if abs(y - self.drag[0]) > 4 or self.drag[2]:
                self.drag[2] = True
                self.facts.set_volume(value)
        z = self._hit_zone(x, y)
        self.hover_zone = z
        wname = None if z else self._hit_word(x, y)
        if wname == 'volume':
            self.set_cursor(Gdk.Cursor.new_from_name('ns-resize'))
        elif z or wname:
            self.set_cursor(Gdk.Cursor.new_from_name('pointer'))
        else:
            self.set_cursor(None)

    def _press(self, button, x, y):
        self.at = (x, y)
        if button == 3:
            # Right-click toggles unlock pill cleanly (never closes lock!)
            if self.state.input_open and not self.state.password:
                self.state.clear(hide_input=True)
            else:
                self.state.open_input()
            return
        z = self._hit_zone(x, y)
        if z == 'unlock_hint':
            self.state.open_input()
            return
        if z == 'eye':
            self.state.toggle_reveal()
            return
        if z == 'submit':
            self.state.submit()
            return
        if z == 'tab_btn':
            self.handle_tab()
            return
        wname = self._hit_word(x, y)
        if wname == 'volume' and self.facts:
            self.drag = [y, 0.0 if self.facts.muted else self.facts.volume, False]
        elif wname == 'song' and self.facts:
            self.facts.play('PlayPause')
            self._ripple(x, y)
        else:
            self._ripple(x, y)

    def _release(self):
        drag, self.drag = self.drag, None
        if drag and not drag[2] and self.facts:
            self.facts.mute()

    def _wheel(self, c, _dx, dy):
        if not self.facts or not self.at:
            return False
        smooth = c.get_unit() == Gdk.ScrollUnit.SURFACE
        wname = self._hit_word(*self.at)
        if wname == 'volume':
            self.facts.set_volume(self.facts.volume - dy * (0.0022 if smooth else 0.04))
            return True
        if wname == 'song' and self.facts.music:
            self.rolled += dy / (40.0 if smooth else 1.0)
            if abs(self.rolled) >= 1.0:
                self.facts.play('Next' if self.rolled > 0 else 'Previous')
                self.rolled = 0.0
                self._ripple(*self.at, 0.6)
            return True
        return False

    # ------------------------------------------------------------------ frames & GL init
    def _begin_gl(self, w, h):
        native = self.get_native()
        surf = native.get_surface() if native else None
        if surf is None:
            return
        self.began = True
        try:
            self.W, self.H = w, h
            self.Z = (self.W * K, self.H * K)
            self.where = (self.Z[0] * 0.5, self.Z[1] * 0.5)
            self.gl = Letters(surf)
            g = self.gl
            if self.shot is not None:
                g.load('SC', self.shot.get_width(), self.shot.get_height(), surface_bytes(self.shot), 'cairo')
            else:
                g.load('SC', 2, 2, bytes([24, 20, 60, 255]) * 4)
            zw, zh = round(self.Z[0]), round(self.Z[1])
            empty = paper(zw, zh)
            for name in ('MA', 'MB'):
                g.load(name, zw, zh, surface_bytes(empty), 'cairo')
            self.left = False
            p = self._make_pic(self.kind)
            a, b = self._plan(False)[0], self._plan(True)[0]
            if p.busy(*b) * 1.3 < p.busy(*a):
                self.left = True
                p = self._make_pic(self.kind)
            self._show_pic(p)
            self._write_words(True)
        except Exception:
            self.gl_failed = True
            self.gl = None

    def _tick(self, _w, clock):
        now_frame = clock.get_frame_time() / 1e6
        dt = 1.0 / 60.0 if self.last_tick is None else min(0.05, max(0.001, now_frame - self.last_tick))
        self.last_tick = now_frame
        self.t += dt
        now = time.monotonic()

        # Sync dot springs across monitors
        want_dots = len(self.state.password)
        while len(self.dot_springs) < want_dots:
            s = Spring(0.2, omega=26.0, zeta=0.45)
            s.t = 1.0
            self.dot_springs.append(s)
        while len(self.dot_springs) > want_dots:
            self.dot_springs.pop()

        if self.picture is not None:
            self.open_ = max(0.0, self.open_ - dt / OUT) if self.closing else min(1.0, self.open_ + dt / IN)
        if self.swap > 0:
            self.swap += dt / 1.5
            if self.swap >= 0.5 and not self.turned:
                self.turned = True
                self._show_pic(self.next_pic)
            if self.swap >= 1.0:
                self.swap, self.next_pic = 0.0, None
                GLib.idle_add(lambda: _tidy() or False)
        self.mixing = min(1.0, self.mixing + dt * 0.95)

        show_pill = self.state.input_open or want_dots > 0 or self.state.phase in ('checking', 'wrong', 'unlocked')
        self.pill_s.t = 1.0 if show_pill else 0.0
        self.caps_s.t = 1.0 if self.state.caps else 0.0

        # Lens dims gently when password pill is open so unlock UI stays razor-clean
        lens_on = (
            self.at is not None
            and now - self.moved < 3.2
            and self.open_ > 0.97
            and not self.closing
            and self.swap == 0
            and not (self.hover_zone is not None)
        )
        self.lens.t = (0.35 if show_pill else 1.0) if lens_on else 0.0
        if self.at:
            if self.lens.x < 0.02:
                self.mx.snap(self.at[0] * K)
                self.my.snap(self.at[1] * K)
            self.mx.t, self.my.t = self.at[0] * K, self.at[1] * K

        m = self.facts.music if self.facts else {}
        self.play.t = 1.0 if m.get('playing') or not m else 0.0
        self.level.t = 0.0 if (not self.facts or self.facts.muted) else self.facts.volume

        for sp in (self.lens, self.mx, self.my, self.level, self.play, self.pill_s, self.shake_s, self.wrong_flash, self.caps_s):
            sp.step(dt)
        for ds in self.dot_springs:
            ds.step(dt)
        for i, v in enumerate(self.fresh):
            v = math.sqrt(max(0.0, v)) * 0.8 if m.get('playing') else 0.0
            self.bars[i] += (v - self.bars[i]) * (1.0 - math.exp(-dt * (16.0 if v > self.bars[i] else 6.0)))

        self.queue_draw()
        return True

    def do_snapshot(self, snap):
        w, h = float(self.get_width()), float(self.get_height())
        if w < 10 or h < 10:
            return
        scale = float(self.get_scale_factor() or 1.0)
        self.scale = scale

        if self.primary and not self.gl_failed:
            if not self.began:
                self._begin_gl(w, h)
            if self.gl is not None and self.picture is not None:
                if self.swap == 0:
                    self._write_words()
                t = self.gl.picture(round(w * scale), round(h * scale), dict(
                    T=self.t % 4000.0, open=self.open_, play=clamp(self.play.x), lens=clamp(self.lens.x, 0.0, 1.1),
                    swap=math.sin(math.pi * self.swap) if self.swap else 0.0,
                    mt=(lambda v: v if self.shown else 1.0 - v)(self.mixing * self.mixing * (3.0 - 2.0 * self.mixing)),
                    M=(self.mx.x, self.my.x), O=self.where, Z=self.Z,
                    RP=[v for r in (*self.ripples, *[(0.0, 0.0, 0.0, 0.0)] * 3)[:3] for v in r],
                    SP=self.bars))
                snap.append_texture(t, Graphene.Rect().init(0, 0, w, h))
        else:
            # Secondary monitor or safe GL fallback
            pw, ph = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            if (pw, ph) != self.fallback_size:
                self.fallback_size = (pw, ph)
                self.fallback_bg = C.load_backdrop_texture(self.ls, min(pw, 1920), min(ph, 1200))
            if self.fallback_bg is not None:
                snap.append_texture(self.fallback_bg, Graphene.Rect().init(0, 0, w, h))

        # Overlay Cairo UI (password capsule / subtle poster hint / preview badge)
        cr = snap.append_cairo(Graphene.Rect().init(0, 0, w, h))
        try:
            self._paint_overlay(cr, w, h)
        finally:
            del cr

    def _paint_overlay(self, cr, w, h):
        u = C.clamp(min(w / 1440.0, h / 900.0), 0.72, 1.38)
        self.zones = {}

        if not self.primary or self.gl_failed:
            if self.fallback_bg is None:
                cr.set_source_rgb(0.05, 0.06, 0.10)
                cr.rectangle(0, 0, w, h)
                cr.fill()
            cr.set_source_rgba(0.02, 0.03, 0.06, 0.36)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            C.draw_text(cr, C.format_clock('%H:%M'), w * 0.5, h * 0.36, 92 * u, (1, 1, 1, 0.92), weight=Pango.Weight.ULTRABOLD)
            C.draw_text(cr, C.format_date(), w * 0.5, h * 0.36 + 70 * u, 18 * u, (1, 1, 1, 0.76))

        fade = 0.0 if self.closing and self.open_ < 0.25 else clamp((self.open_ - 0.55) / 0.35 if self.primary and not self.gl_failed else 1.0)
        if fade <= 0.02:
            return

        # Preview badge top-left
        if self.state.preview:
            txt = '字绘锁屏预览 · 直接打字弹出密码框 · Tab 切画布 · Esc 退出'
            lay = C.make_layout(cr, txt, 12.5 * u, Pango.Weight.MEDIUM)
            tw, th = lay.get_pixel_size()
            pw, ph = tw + 24 * u, th + 12 * u
            C.rrect(cr, 24 * u, 24 * u, pw, ph, ph * 0.5)
            cr.set_source_rgba(0.06, 0.07, 0.12, 0.68 * fade)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.22 * fade)
            cr.set_line_width(1.0)
            cr.stroke()
            C.draw_text(cr, txt, 24 * u + pw * 0.5, 24 * u + ph * 0.5, 12.5 * u, (1, 1, 1, 0.90 * fade), shadow=0)

        # Caps Lock pill top-right
        ck = clamp(self.caps_s.x)
        if ck > 0.02:
            txt = 'CAPS 大写锁定'
            lay = C.make_layout(cr, txt, 12.5 * u, Pango.Weight.SEMIBOLD)
            tw, _ = lay.get_pixel_size()
            cw, ch = tw + 24 * u, 30 * u
            cx, cy = w - 26 * u - cw, 26 * u
            C.rrect(cr, cx, cy, cw, ch, ch * 0.5)
            cr.set_source_rgba(1.0, 0.68, 0.22, 0.28 * ck * fade)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 0.76, 0.30, 0.72 * ck * fade)
            cr.set_line_width(1.2)
            cr.stroke()
            C.draw_text(cr, txt, cx + cw * 0.5, cy + ch * 0.5, 12.5 * u, (1.0, 0.90, 0.62, 0.96 * ck * fade),
                        weight=Pango.Weight.SEMIBOLD, shadow=0)

        pk = clamp(self.pill_s.x)
        cx = w * 0.5

        # Poster-mode whisper hint when password pill is folded away
        if pk < 0.95:
            ha = (1.0 - pk) * fade
            hint = '键入密码解锁 · Tab 切换画布'
            lay = C.make_layout(cr, hint, 13 * u, Pango.Weight.MEDIUM)
            tw, _ = lay.get_pixel_size()
            hw, hh = tw + 30 * u, 32 * u
            hx, hy = cx - hw * 0.5, h - 46 * u - hh * 0.5
            self.zones['unlock_hint'] = (hx, hy, hw, hh)
            hot = self.hover_zone == 'unlock_hint'
            C.rrect(cr, hx, hy, hw, hh, hh * 0.5)
            cr.set_source_rgba(0.05, 0.06, 0.11, (0.64 if hot else 0.44) * ha)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, (0.34 if hot else 0.18) * ha)
            cr.set_line_width(1.0)
            cr.stroke()
            C.draw_text(cr, hint, cx, hy + hh * 0.5, 13 * u, (1, 1, 1, (0.94 if hot else 0.76) * ha), shadow=0)

        # Spring-animated frosted glass password pill
        if pk > 0.02:
            pa = pk * fade
            wrong_k = clamp(self.wrong_flash.x)
            ar, ag, ab = self.accent
            if wrong_k > 0.01:
                ar, ag, ab = C.lerp(ar, 1.0, wrong_k), C.lerp(ag, 0.34, wrong_k), C.lerp(ab, 0.38, wrong_k)
            elif self.state.phase == 'unlocked':
                ar, ag, ab = 0.24, 0.88, 0.58

            shake_x = self.shake_s.x * u * 0.055
            pw, ph = 348 * u, 52 * u
            lift = (1.0 - pk) * 28.0 * u
            px = cx + shake_x - pw * 0.5
            py = h - 108 * u + lift

            # Shadow
            C.rrect(cr, px - 2 * u, py + 6 * u, pw + 4 * u, ph + 2 * u, ph * 0.5)
            cr.set_source_rgba(0, 0, 0, 0.45 * pa)
            cr.fill()

            # Obsidian glass body
            C.rrect(cr, px, py, pw, ph, ph * 0.5)
            cr.set_source_rgba(0.06, 0.07, 0.12, 0.78 * pa)
            cr.fill_preserve()
            sheen = cairo.LinearGradient(px, py, px, py + ph)
            sheen.add_color_stop_rgba(0.0, 1, 1, 1, 0.14 * pa)
            sheen.add_color_stop_rgba(0.5, 1, 1, 1, 0.02 * pa)
            sheen.add_color_stop_rgba(1.0, 1, 1, 1, 0.05 * pa)
            cr.set_source(sheen)
            cr.fill_preserve()
            cr.set_source_rgba(ar, ag, ab, (0.72 + 0.20 * wrong_k) * pa)
            cr.set_line_width(1.6 * u)
            cr.stroke()

            mid_y = py + ph * 0.5
            n = len(self.state.password)
            if self.state.phase == 'checking':
                C.draw_text(cr, '正在验证…', cx + shake_x, mid_y, 14.5 * u, (1, 1, 1, 0.92 * pa), shadow=0)
            elif self.state.phase == 'unlocked':
                C.draw_text(cr, '欢迎回来', cx + shake_x, mid_y, 15 * u, (0.70, 1.0, 0.84, 0.96 * pa),
                            weight=Pango.Weight.SEMIBOLD, shadow=0)
            elif n == 0:
                ph_txt = str(self.ls.get('placeholder') or '输入密码')
                C.draw_text(cr, ph_txt, cx + shake_x, mid_y, 14.5 * u, (1, 1, 1, 0.48 * pa), shadow=0)
            elif self.state.reveal:
                C.draw_text(cr, self.state.password[-22:], cx + shake_x - 24 * u, mid_y, 15 * u,
                            (1, 1, 1, 0.95 * pa), shadow=0, max_w=pw - 110 * u)
            else:
                vis = min(n, 20)
                step = 13.0 * u
                total_w = (vis - 1) * step
                sx0 = min(cx + shake_x - total_w * 0.5, px + pw - 86 * u - total_w)
                sx0 = max(px + 24 * u, sx0)
                for i in range(vis):
                    sp_idx = n - vis + i
                    sc = self.dot_springs[sp_idx].x if sp_idx < len(self.dot_springs) else 1.0
                    cr.set_source_rgba(1, 1, 1, 0.95 * pa)
                    cr.arc(sx0 + i * step, mid_y, 4.3 * u * max(0.15, sc), 0, math.tau)
                    cr.fill()

            if n > 0 and self.state.phase not in ('checking', 'unlocked'):
                # Eye reveal button
                ex, ey, er = px + pw - 60 * u, mid_y, 13.5 * u
                self.zones['eye'] = (ex - er, ey - er, er * 2, er * 2)
                if self.hover_zone == 'eye':
                    cr.set_source_rgba(1, 1, 1, 0.14 * pa)
                    cr.arc(ex, ey, er, 0, math.tau)
                    cr.fill()
                cr.save()
                cr.set_source_rgba(1, 1, 1, (0.86 if self.state.reveal else 0.56) * pa)
                cr.set_line_width(1.5)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                rr = 7.2 * u
                cr.move_to(ex - rr, ey)
                cr.curve_to(ex - rr * 0.45, ey - rr * 0.68, ex + rr * 0.45, ey - rr * 0.68, ex + rr, ey)
                cr.curve_to(ex + rr * 0.45, ey + rr * 0.68, ex - rr * 0.45, ey + rr * 0.68, ex - rr, ey)
                cr.stroke()
                cr.arc(ex, ey, rr * 0.28, 0, math.tau)
                cr.fill()
                if not self.state.reveal:
                    cr.move_to(ex - rr * 0.85, ey + rr * 0.72)
                    cr.line_to(ex + rr * 0.85, ey - rr * 0.72)
                    cr.stroke()
                cr.restore()

                # Submit button
                sx, sy, sr = px + pw - 26 * u, mid_y, 15.5 * u
                self.zones['submit'] = (sx - sr, sy - sr, sr * 2, sr * 2)
                cr.set_source_rgba(ar, ag, ab, (0.96 if self.hover_zone == 'submit' else 0.82) * pa)
                cr.arc(sx, sy, sr, 0, math.tau)
                cr.fill()
                cr.set_source_rgba(1, 1, 1, 0.96 * pa)
                cr.set_line_width(2.0 * u)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.move_to(sx - 4.2 * u, sy)
                cr.line_to(sx + 4.2 * u, sy)
                cr.move_to(sx + 0.8 * u, sy - 4.0 * u)
                cr.line_to(sx + 4.6 * u, sy)
                cr.line_to(sx + 0.8 * u, sy + 4.0 * u)
                cr.stroke()

            # Error or hint right under pill
            sub_y = py + ph + 20 * u
            if self.state.phase == 'wrong':
                C.draw_text(cr, self.state.error_msg, cx + shake_x, sub_y, 13.5 * u,
                            (1.0, 0.56, 0.58, 0.96 * pa), weight=Pango.Weight.SEMIBOLD, shadow=0.35)
            elif self.state.phase not in ('checking', 'unlocked'):
                C.draw_text(cr, 'Enter 确认 · Esc 收起', cx + shake_x, sub_y, 12 * u, (1, 1, 1, 0.62 * pa), shadow=0.3)
