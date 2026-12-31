#!/usr/bin/env python3
"""字绘 as the lock screen: what is on the screen breaks into letters, which stay until the password puts it together again.

It is the picture of zihui_island.py. Here every key drops a letter of the day into a row; a wrong password makes everything
fly up. Only the time, the weather, the song and numbers are to be read: no message, no plan, no window title.

The compositor keeps the screen locked (ext-session-lock), whatever becomes of this program: bin/archipel-lock starts swaylock
when it ends without the right password. It ends itself when it can not draw or hangs. Way out: pkill -USR1 -f zihui_lock.py
from another console. --quick: without the coming, before the computer sleeps. --up FILE is written when it is locked,
--open FILE when it has been unlocked.
"""
import argparse
import json
import math
import os
import random
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
import gi  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402  (before zihui_island, whose kit.start() would start all over)

gi.require_version('Gtk4SessionLock', '1.0')
import zihui_island as Z  # noqa: E402
from gi.repository import Gdk, Gio, GLib, GLibUnix, Graphene, Gtk, Gtk4SessionLock, Pango  # noqa: E402

import capture  # noqa: E402
import facts  # noqa: E402
import fprint  # noqa: E402
import password  # noqa: E402
import pix  # noqa: E402
import spectrum  # noqa: E402
from live import note  # noqa: E402
from spring import Spring, clamp  # noqa: E402

K = Z.K
RED = '#ff5a66'


def color(text, alpha=1.0):
    c = Gdk.RGBA()
    c.red, c.green, c.blue = Z.rgb(text)
    c.alpha = alpha
    return c


class Veil(Gtk.Widget):
    """On the desktop's side: shows nothing, and at the end the last picture, so that nothing flashes between the lock and the
    way back. It has to be there before the lock, a window made while the screen is locked would never be seen."""
    __gtype_name__ = 'ArchipelZihuiVeil'

    def __init__(self, lock):
        super().__init__(hexpand=True, vexpand=True)
        self.lock, self.drawn = lock, False

    def do_snapshot(self, s):
        if self.lock.unlocked and self.lock.last_picture is not None:
            self.drawn = True
            s.append_texture(self.lock.last_picture, Graphene.Rect().init(0, 0, self.get_width(), self.get_height()))


class Lock(Z.Zihui):
    __gtype_name__ = 'ArchipelZihuiLock'

    def __init__(self, app, args):
        self.args, self.row, self.secret, self.phase, self.text = args, [], '', 'idle', ''
        self.touched = self.began = time.monotonic()
        self.since, self.beat, self.asleep = time.time(), time.monotonic(), 0.0
        self.jolt, self.shake, self.hint = Spring(0, 7, .8), Spring(0, 26, .28), Spring(0, 9, 1)
        self.unlocked, self.locked, self.windows, self.veil = False, False, [], None
        self.fp, self.fp_ready, self.fp_note, self.fp_note_until = None, False, '', 0.0
        self.fp_enabled = self._read_fp_enabled()
        super().__init__(app)
        self.frames = kit.Frames(self, self.step, self.pace)
        self.add_css_class('zihui-lock')
        kit.css('window.zihui-lock { background: #000; }')
        GLibUnix.signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1, lambda: self.release_screen() or True)
        GLib.timeout_add(1000, self.pulse)
        threading.Thread(target=self.guard, daemon=True).start()

    # ------------------------------------------------------------------ never stand in the way
    def listen(self):
        pass                                               # nobody but the keyboard may close it

    def home(self):
        return Gdk.Display.get_default()

    @staticmethod
    def _read_fp_enabled():
        try:
            ls = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('lockscreen') or {}
            if isinstance(ls, dict):
                return bool(ls.get('fingerprint', True))
        except Exception:
            pass
        return True

    def pulse(self):
        self.beat = time.monotonic()
        away = time.clock_gettime(time.CLOCK_BOOTTIME) - self.beat
        if self.asleep and away - self.asleep > 3 and not self.unlocked:
            if self.gl and self.picture is not None:
                self.gl.forget()                               # the computer has slept: graphics memory may be lost
                self.picture = self.next = None
                self.swap = 0.0
            if self.fp:
                self.fp.ensure_awake(delay_ms=1500)            # backup in case PrepareForSleep(False) was missed
        self.asleep = away
        self.wake()
        return True

    def guard(self):
        while True:
            time.sleep(2)
            if time.monotonic() - self.beat > 20:          # hangs: swaylock takes over
                note('the lock screen hung and ended itself')
                os._exit(3)

    def look(self):
        if Z.held() > 1500:
            note('the lock screen ended itself, it held %d MB of graphics memory' % Z.held())
            os._exit(0 if self.unlocked else 3)
        if self.is_open:
            self.news()
            self.wake()
        return True

    # ------------------------------------------------------------------ lock
    def build(self):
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
        self.win = None

    def begin_lock(self):
        out = facts.niri('FocusedOutput') or {}
        self.output = out.get('name')
        self.shot = capture.output(self.output) if self.output and not self.args.quick else None
        self.measure(out.get('logical') or {})
        self.is_open, self.open_ = True, 1.0 if self.args.quick else 0.0
        self.where = self.Z[0] / 2, self.Z[1] / 2
        self.level.snap(0 if self.facts.muted else self.facts.volume)
        self.facts.watch(True)
        self.news()
        self.veil, self.cover = kit.layer(self.app, 'zihui-island', 'tl', 'OVERLAY'), Veil(self)
        for m in self.get_display().get_monitors():
            if m.get_connector() == self.output:
                LS.set_monitor(self.veil, m)
        self.cover.set_size_request(*self.whole)
        self.veil.set_child(self.cover)
        self.veil.present()
        kit.region(self.veil)
        self.lock = Gtk4SessionLock.Instance.new()
        self.lock.connect('monitor', self.monitor)
        self.lock.connect('locked', self.is_locked)
        self.lock.connect('failed', lambda *_: self.app.quit())
        self.lock.connect('unlocked', self.back)
        if not Gtk4SessionLock.is_supported() or not self.lock.lock():
            self.app.quit()

    def measure(self, lay):
        k = self.scale = round(float(lay.get('scale') or 1) * 120) / 120
        gw, gh = lay.get('width') or 1755, lay.get('height') or 1097
        self.W, self.H = round(gw * k) / k, round(gh * k) / k
        self.Z = self.W * K, self.H * K
        self.whole = pix.whole(gw, k), pix.whole(gh, k)    # not asked for here: a lock window has to have exactly the size it is given

    def monitor(self, _lock, monitor):
        """A screen wants a window; also one that is plugged in later."""
        name = monitor.get_connector()
        w = Gtk.Window(application=self.app, decorated=False)
        w.add_css_class('zihui-lock')
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        w.add_controller(keys)
        self.windows.append(w)
        if self.win is None or name == self.output or not self.win.get_mapped():
            if self.win is not None:
                self.win.set_child(None)
            if name != self.output:
                g = monitor.get_geometry()
                self.output = name
                self.measure(dict(scale=monitor.get_scale(), width=g.width, height=g.height))
                self.picture = None
            self.win = w
            w.set_child(self)
        self.lock.assign_window_to_monitor(w, monitor)
        self.grab_focus()
        self.wake()

    def is_locked(self, _lock):
        self.locked = True
        if self.args.up:
            Path(self.args.up).touch()
        if self.fp_enabled and self.fp is None and not self.unlocked:
            self.fp = fprint.Verifier(self._fp_match, self._fp_state, max_tries=5, watch_sleep=True)
            self.fp.start()

    def _fp_match(self):
        if self.unlocked:
            return
        self.touched = time.monotonic()
        self.fp_note = ''
        self.ripple(*self.middle(), 1.0)
        self.release_screen()

    def _fp_state(self, kind, text):
        if self.unlocked:
            return
        self.touched = time.monotonic()
        if kind == 'ready':
            self.fp_ready = True
        elif kind == 'unavailable':
            self.fp_ready = False
        elif kind == 'no-match':
            self.fp_note = text
            self.fp_note_until = time.monotonic() + 2.8
            self.jolt.x, self.shake.x = .42, .85
            self.ripple(*self.middle(), .75)
        elif kind == 'retry':
            self.fp_note = text
            self.fp_note_until = time.monotonic() + 2.5
        elif kind in ('locked-out', 'error'):
            self.fp_ready = False
            self.fp_note = text
            self.fp_note_until = time.monotonic() + 4.0
        self.wake()

    # ------------------------------------------------------------------ unlock
    def release_screen(self):
        """The password was right: first the same picture on the desktop's side, then the lock goes."""
        if self.unlocked:
            return
        if self.fp:
            self.fp.stop()
        self.unlocked, self.phase, self.secret, self.fp_note = True, 'open', '', ''
        if not self.locked:
            self.app.quit()
            return
        self.cover.queue_draw()
        self.till = time.monotonic() + .5
        GLib.timeout_add(20, self.unlock)

    def unlock(self):
        if not self.cover.drawn and time.monotonic() < self.till:
            return True
        GLib.timeout_add(40, lambda: self.lock.unlock() or False)                  # that picture has to arrive
        return False

    def back(self, _lock):
        self.unlocked = True
        if self.args.open:
            Path(self.args.open).touch()
        try:
            self.win.set_child(None)
            self.win = self.veil
            self.set_size_request(*self.whole)
            self.veil.set_child(self)
            kit.region(self.veil)
            self.is_open, self.open_, self.drag = False, min(self.open_, 1.0), None
            if self.at:
                self.where = self.at[0] * K, self.at[1] * K
            self.facts.watch(False)
            spectrum.want(self, 0, None)
            GLib.timeout_add(int(Z.OUT * 1000) + 1500, self.app.quit)              # whatever happens
            self.wake()
        except Exception:
            kit.report('zihui-lock')
            self.app.quit()

    def gone(self):
        if self.fp:
            self.fp.stop()
        if self.veil:
            self.veil.set_visible(False)
        self.app.quit()

    # ------------------------------------------------------------------ what may be read
    def news(self):
        self.last, self.dnd = None, False
        hide_cnt = False
        try:
            n_cfg = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('notifications') or {}
            hide_cnt = bool(n_cfg.get('lockscreen_hide_count', False))
        except Exception:
            pass
        self.waiting = 0 if hide_cnt else sum(1 for r in Z.history() if r.get('ts', 0) > self.since)

    def phrases(self):
        t, out = time.localtime(), []
        out += [Z.spoken(t), '%s月%s日' % (Z.chinese(t.tm_mon), Z.chinese(t.tm_mday)), '星期' + '一二三四五六日'[t.tm_wday], self.facts.weather()]
        m = self.facts.music
        if m:
            out += [m['title'], m['artist']]
        out.append('音量' + Z.chinese(min(99, round(self.facts.volume * 100))))
        b = self.facts.battery()
        if b:
            out.append('电量' + Z.chinese(min(99, b[0])))
        return [''.join(c for c in p if c.isprintable() and not c.isspace() and ord(c) < 0x1f000) for p in (*out, Z.LARGE) if p]

    def words(self):
        rows, t = [r for r in super().words() if r[0] != 'news'], time.localtime()
        left = sum(1 for e in self.facts.events if e['minute'] > t.tm_hour * 60 + t.tm_min and not e['done'])
        q = self.plan(self.left)[0][2] / 540
        for i, r in enumerate(rows):
            if r[0] == 'plan':
                rows[i] = (r[0], '今天还有%s件事' % Z.chinese(min(99, left)) if left else '今天没有别的安排', r[2], r[3], 46 * q, r[5], r[6])
                if self.waiting:
                    rows.append(('news', '锁屏后来了%s条消息' % Z.chinese(min(99, self.waiting)), r[2], r[3] + 72 * q, 38 * q, Z.PALE, r[6]))
        return rows

    # ------------------------------------------------------------------ keys and pointer
    def key(self, _c, val, _code, state):
        self.touched = time.monotonic()
        self.wake()
        if self.unlocked or self.phase == 'asking':
            return True
        ctrl = bool(state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK))
        if val in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.secret:
                self.phase, self.text, secret, self.secret = 'asking', '', self.secret, ''
                password.ask(secret, lambda *a: GLib.idle_add(self.answer, *a))
        elif val == Gdk.KEY_Escape or val == Gdk.KEY_BackSpace and ctrl or val in (Gdk.KEY_u, Gdk.KEY_U) and ctrl:
            self.secret = ''
            self.drop(0)
        elif val == Gdk.KEY_BackSpace:
            self.secret = self.secret[:-1]
            self.drop(len(self.secret))
        elif val in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            if not self.secret:
                self.turn_to('wall' if self.kind == 'cover' or not self.facts.cover() else 'cover')
        elif not ctrl:
            c = chr(Gdk.keyval_to_unicode(val))
            if c.isprintable() and c != '\0' and len(self.secret) < 256:
                self.secret += c
                self.phase, self.text, self.fp_note = 'typing', '', ''
                self.put()
        return True

    def put(self):
        have = ''.join(c for p in self.phrases() for c in p if '\u4e00' <= c <= '\u9fff') or Z.LARGE
        last = self.row[-1]['c'] if self.row else ''
        c = random.choice([c for c in have if c != last] or [last])
        self.row.append(dict(c=c, x=Spring(0, 17, .85), s=Spring(0, 20, .55), y=Spring(-46, 17, .7), end=None, new=True, turn=random.uniform(-5, 5)))
        x, y = self.middle()
        self.ripple(x + random.uniform(-90, 90), y, .55)

    def drop(self, keep):
        now = [r for r in self.row if r['end'] is None]
        for r in now[keep:]:
            r['end'] = self.t

    def answer(self, right, text):
        if self.unlocked:
            return False
        self.touched = time.monotonic()
        if right:
            self.release_screen()
        else:
            self.phase, self.text = 'wrong', text
            self.jolt.x, self.shake.x = .62, 1.0           # they swing back to 0
            self.ripple(*self.middle(), 1.0)
            self.drop(0)
        self.wake()
        return False

    def press(self, button, x, y):
        self.at, self.touched = (x, y), time.monotonic()
        name = self.hit(x, y)
        if name in ('volume', 'song') and button == 1:
            super().press(button, x, y)
        else:
            self.ripple(x, y)

    def point(self, x, y, real=True):
        if self.unlocked:
            return
        super().point(x, y, real)
        if self.moved > self.touched:
            self.touched = self.moved
        if self.hit(x, y) not in ('volume', 'song'):
            self.set_cursor(None)

    # ------------------------------------------------------------------ frames
    def pace(self):
        """Seconds between two pictures. Nobody there: few, it may stay for hours."""
        if time.monotonic() - self.touched > 30 and self.is_open and self.open_ >= 1:
            return .040 if self.facts.music.get('playing') else .090
        return .0125 if self.lively or self.row or self.jolt.x > .01 else .030

    def loose(self):
        return max(super().loose(), clamp(self.jolt.x))

    def middle(self):
        """Where the row is, in logical pixels: beside the large words."""
        return self.W * (.735 if self.left else .27), self.H * .47

    def step(self, dt):
        for s in (self.jolt, self.shake, self.hint):
            s.step(dt)
        if self.fp_note and time.monotonic() >= self.fp_note_until:
            self.fp_note = ''
        self.hint.t = 1.0 if not self.secret and self.phase == 'idle' and self.open_ >= 1 and self.is_open and time.monotonic() - self.touched < 6 else 0.0
        live = [r for r in self.row if r['end'] is None]
        gap = min(74, self.W * .40 / max(1, len(live)))
        for i, r in enumerate(live):
            r['x'].t, r['s'].t, r['y'].t = (i - (len(live) - 1) / 2) * gap, 1.0, 0.0
            if r['new']:
                r['x'].snap(r['x'].t)
                r['new'] = False
            r['gap'] = gap
        for r in self.row:
            for k in 'xsy':
                r[k].step(dt)
        self.row = [r for r in self.row if r['end'] is None or self.t - r['end'] < .7]
        return super().step(dt)

    def do_snapshot(self, s):
        fade = 1.0 if self.is_open else clamp(self.open_ / .35)      # below it the desktop is as it is now
        if fade < 1:
            s.push_opacity(fade)
        super().do_snapshot(s)
        if self.open_ > .5:
            try:
                self.row_paint(s)
            except Exception:
                kit.report('zihui-lock')
        if fade < 1:
            s.pop()

    def line(self, s, text, x, y, size, c, alpha, weight=900):
        lay = self.create_pango_layout(text)
        f = Pango.FontDescription(Z.FONT)
        f.set_absolute_size(size * Pango.SCALE)
        f.set_weight(Pango.Weight(weight))
        lay.set_font_description(f)
        w, h = lay.get_pixel_size()
        s.save()
        s.translate(Graphene.Point().init(x - w / 2, y - h / 2))
        s.append_layout(lay, color(c, alpha))
        s.restore()

    def row_paint(self, s):
        x, y = self.middle()
        caps = self.capitals()
        fp_msg = self.fp_note if (self.fp_note and time.monotonic() < self.fp_note_until) else ''
        idle_hint = '轻触指纹或输入密码' if self.fp_ready else '直接输入密码'
        if caps and self.phase != 'wrong':
            text, c, alpha = '大写锁定开着', Z.GOLD, 1.0
        elif self.phase == 'wrong':
            text, c, alpha = self.text, RED, 1.0
        elif fp_msg:
            is_bad = ('不匹配' in fp_msg or '过多' in fp_msg or '断开' in fp_msg)
            text, c, alpha = fp_msg, (RED if is_bad else Z.GOLD), 1.0
        else:
            text, c, alpha = idle_hint, Z.WHITE, clamp(self.hint.x)
        there = clamp((self.open_ - .5) * 2) if not self.is_open else 1.0
        n = sum(1 for r in self.row if r['end'] is None)
        ground = max(clamp(sum(r['s'].x for r in self.row)), alpha if text else 0) * there
        if ground > .01:                                   # calm behind it
            from gi.repository import Gsk
            rx, ry = max(230, n * 40 + 170), 130
            stops = []
            for at, a in ((0, .82), (.45, .62), (1, 0)):
                q = Gsk.ColorStop()
                q.offset, q.color = at, color('#000000', a * ground)
                stops.append(q)
            s.append_radial_gradient(Graphene.Rect().init(x - rx, y - ry + 14, rx * 2, ry * 2), Graphene.Point().init(x, y + 14), rx, ry, 0, 1, stops)
        for r in self.row:
            gone = 0 if r['end'] is None else clamp((self.t - r['end']) / .7)
            size, px, py = min(62, r.get('gap', 74) * .84), x + r['x'].x, y + r['y'].x
            px += self.shake.x * 26
            col = RED if self.phase == 'wrong' and r['end'] is not None else Z.WHITE
            if self.phase == 'asking':
                py += math.sin(self.t * 7 - r['x'].x * .02) * 7
            s.save()
            s.translate(Graphene.Point().init(px, py + gone * gone * 210))
            s.rotate(r['turn'] * (1 + gone * 9) if gone else r['turn'] * (1 - clamp(r['s'].x)) * 6)
            s.scale(max(.01, r['s'].x), max(.01, r['s'].x))
            self.line(s, r['c'], 0, 0, size, col, (1 - gone) * there)
            s.restore()
        if text and alpha > .01:
            self.line(s, text, x, y + (64 if n or caps or self.phase == 'wrong' or fp_msg else 0), 24 if self.phase != 'idle' or caps or fp_msg else 30, c, alpha * there, 800)

    def capitals(self):
        try:
            return self.get_display().get_default_seat().get_keyboard().get_caps_lock_state()
        except AttributeError:
            return False

    def wake(self):
        self.frames.wake()


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--quick', action='store_true')
    a.add_argument('--up')
    a.add_argument('--open')
    args = a.parse_args()
    kit.RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []

    def go(app):
        app.hold()
        try:
            keep.append(Lock(app, args))
            keep[0].begin_lock()
        except Exception:
            kit.report('zihui-lock')
            app.quit()
    app.connect('activate', go)
    app.run([])
    sys.stdout.flush()
    os._exit(0 if keep and keep[0].unlocked else 3)        # anything else than 0: swaylock takes over


if __name__ == '__main__':
    main()
