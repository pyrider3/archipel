#!/usr/bin/env python3
"""The volume and brightness pop-up: a small pill that rises when a key changes one of them.

Volume changes are heard from the sound server, whoever makes them; brightness from bin/archipel-brightness. While the
status island is open or its capsule is being used nothing pops up: there one sees it anyway.
"""
import json
import math
import subprocess
import sys
import threading
import time
from pathlib import Path
import sys as _sys
_sys.path.append(str(Path(__file__).resolve().parents[2] / 'islands/kit'))
from live import follow, framed, niri, vol  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
import cairo  # noqa: E402
from gi.repository import Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
from gfx import INK, THEME, Spring, clamp, lerp, mix, rrect  # noqa: E402

W, H, PAD = 250.0, 48.0, 34
STATUS = Path.home() / '.local/state/status-capsule'


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


class Osd:
    def __init__(self, app):
        self.app = app
        self.win = kit.layer(app, 'osd-island', 'tl')
        self.w = W
        self.da = Gtk.DrawingArea()
        self.da.set_content_width(int(self.w + 2 * PAD))
        self.da.set_content_height(int(H + 2 * PAD + 20))
        self.da.set_draw_func(self.draw)
        self.win.set_child(self.da)
        self.win.connect('map', lambda *_: GLib.idle_add(lambda: kit.region(self.win) or False))
        self.frames = kit.Frames(self.da, self.step)
        self.here, self.value = Spring(0, 19, .66), Spring(0, 24, .9)
        self.bump, self.muted, self.which = Spring(0, 34, .28), Spring(0, 22, 1.0), Spring(0, 20, 1.0)
        self.kind, self.until, self.t = 'volume', 0.0, 0.0
        self.volume = None
        self._stopped = False
        self._proc = None
        threading.Thread(target=self.listen, daemon=True).start()
        self.note = kit.RUN / 'brightness'
        self.note.touch()
        self.monitor = Gio.File.new_for_path(str(self.note)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.set_rate_limit(20)
        self.monitor.connect('changed', lambda *_: self.brightness())
        GLib.timeout_add_seconds(2, self.wanted)

    def stop(self):
        self._stopped = True
        try:
            self.monitor.cancel()
        except Exception:
            pass
        if self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def wanted(self):
        if self._stopped:
            return False
        if not kit.option('osd.enabled', True) or framed():
            self.stop()
            self.app.quit()
            return False
        return True

    # ------------------------------------------------------------------ hearing
    def listen(self):
        while not self._stopped:
            self.ask(first=True)
            try:
                p = self._proc = follow(['pactl', 'subscribe'])
                for line in p.stdout:
                    if self._stopped:
                        break
                    if 'on sink #' in line or 'on server' in line:
                        self.ask(first='on server' in line)
                p.wait()
            except OSError:
                pass
            if not self._stopped:
                time.sleep(3)

    def ask(self, first=False):
        try:
            out = subprocess.run(['wpctl', 'get-volume', '@DEFAULT_AUDIO_SINK@'], capture_output=True, text=True, timeout=2).stdout
            now = (float(out.split()[1]), '[MUTED]' in out)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return
        old, self.volume = self.volume, now
        if not first and old is not None:
            GLib.idle_add(self.show, 'volume', *now, now == old)

    def brightness(self):
        try:
            now, top = (int(v) for v in self.note.read_text().split())
        except (OSError, ValueError):
            return
        self.show('brightness', now / max(1, top), False, False)

    def on_bar(self):
        """Does the bar show it itself (bar.face "fused"), and is the bar to be seen?"""
        if kit.option('bar.default.face', 'capsules') != 'fused' or (kit.RUN / 'hidden').exists() or not barpos.words('status', 'volume'):
            return False
        try:
            w = niri('FocusedWindow') or {}
            return not w or not self.full(w)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return True

    @staticmethod
    def full(w):
        out = niri('FocusedOutput') or {}
        return w['layout']['window_size'][1] >= float(out['logical']['height']) - 1

    def busy_elsewhere(self):
        return self.on_bar() or read(vol(STATUS / 'island-alive.json')).get('open') is True or read(vol(STATUS / 'input.json')).get('hovered') is True

    # ------------------------------------------------------------------ showing
    def show(self, kind, value, muted, same):
        if same and self.here.t == 0 or self.busy_elsewhere():      # some players report without changing anything
            return False
        value = clamp(value, 0, 1.5)
        hidden = self.here.x < .02
        edge = value >= (1 if kind == 'volume' else .995) or value <= .011
        if edge and (hidden is False) and abs(self.value.t - value) < .004:
            self.bump.v = 260 if value > .5 else -260             # there is no more: a little nudge
        if hidden:
            self.value.snap(value)
            self.muted.snap(1.0 if muted else 0.0)
            self.which.snap(1.0 if kind == 'brightness' else 0.0)
            self.place()
        self.kind = kind
        self.value.t, self.muted.t, self.which.t = value, 1.0 if muted else 0.0, 1.0 if kind == 'brightness' else 0.0
        self.here.t, self.here.o, self.here.z = 1.0, 19, .66
        self.until = time.monotonic() + kit.option('osd.seconds', 1.4)
        self.frames.wake()
        return False

    def place(self):
        name, sw, _ = barpos.screen_info()
        sh = next((m.get_geometry().height for m in self.win.get_display().get_monitors() if m.get_connector() == name), 1000)
        self.w = float(max(180, min(380, kit.option('osd.width', W) or W)))
        self.da.set_content_width(int(self.w + 2 * PAD))
        self.top = kit.option('osd.position', 'bottom') == 'top'
        self.left = int(sw / 2 - self.w / 2 - PAD)
        self.y = int(52 - PAD if self.top else sh - 92 - H - PAD)
        LS.set_margin(self.win, LS.Edge.LEFT, self.left)
        LS.set_margin(self.win, LS.Edge.TOP, self.y)
        THEME.refresh(force=True)
        gfx.glass_prepare()
        self.win.present()

    def step(self, dt):
        self.t += dt
        if time.monotonic() > self.until and self.here.t:
            self.here.t, self.here.o, self.here.z = 0.0, 24, 1.0
        for s in (self.here, self.value, self.bump, self.muted, self.which):
            s.step(dt)
        self.da.queue_draw()
        if self.here.t == 0 and self.here.x < .015:
            self.win.set_visible(False)
            gfx.glass_gone()
            return False
        return True

    # ------------------------------------------------------------------ drawing
    def draw(self, _a, cr, _w, _h):
        try:
            if self.here.x > .01:
                self.paint(gfx.skin(cr, _a))
        except Exception:
            kit.report('osd')

    def paint(self, cr):
        pw = self.w
        k = max(0.0, self.here.x)
        a = clamp(k * 1.6 - .2)
        slide = (1 - k) * (-26 if self.top else 26) + (0 if self.top else 10)
        size = lerp(.78, 1, k)
        gfx.glass_origin(self.left, self.y)
        gfx.fade_begin(cr, a)
        cr.translate(PAD + pw / 2 + self.bump.x, PAD + H / 2 + slide)
        cr.scale(size, size)
        cr.translate(-pw / 2, -H / 2)
        gfx.shadow(cr, 0, 0, pw, H, H / 2, 1.3, 8, 1)
        rrect(cr, 0, 0, pw, H, H / 2)
        gfx.panel_fill(cr)
        shade = gfx.shade()
        ink = mix((1, 1, 1), INK, shade)
        w = clamp(self.which.x)
        for part, alpha in ((self.speaker, 1 - w), (self.sun, w)):
            if alpha > .02:
                cr.save()
                cr.translate(27, H / 2)
                cr.scale(lerp(.6, 1, alpha), lerp(.6, 1, alpha))
                part(cr, ink, alpha)
                cr.restore()
        x0, x1, y = 50.0, pw - 58, H / 2
        quiet = clamp(self.muted.x)
        if gfx.paper():
            loud = self.value.x > 1.001
            gfx.paper_slider(cr, x0 + 7, x1 - 7, y, self.value.x, 0, 12, (1.0, .62, .22) if loud else None, lerp(1, .45, quiet))
        for end, alpha in () if gfx.paper() else ((x1, lerp(.26, .22, shade)), (x0 + (x1 - x0) * clamp(self.value.x), lerp(1, .35, quiet))):
            if end - x0 < .5:
                continue
            cr.new_path()
            cr.set_line_width(6)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(x0 + 3, y)
            cr.line_to(max(x0 + 3.01, end - 3), y)
            c = ink if end == x1 or self.value.x <= 1.001 else (1.0, .62, .22)              # louder than 100 %
            cairo.Context.set_source_rgba(cr, *c, alpha)
            cairo.Context.stroke(cr)
        lay = gfx.text_layout('%d' % round(self.value.x * 100), 15, True)
        tw, th = gfx.text_size(lay)
        gfx.draw_layout_raw(cr, lay, pw - 20 - tw, H / 2 - th / 2, (*ink, lerp(1, .45, quiet)))
        gfx.fade_end(cr, a)

    def speaker(self, cr, ink, alpha):
        v, m = clamp(self.value.x), clamp(self.muted.x)
        cairo.Context.set_source_rgba(cr, *ink, alpha)
        cr.new_path()
        for x, y in ((-9, -3), (-5, -3), (0, -7.5), (0, 7.5), (-5, 3), (-9, 3)):
            cr.line_to(x, y)
        cr.close_path()
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(1.6)
        cairo.Context.fill_preserve(cr)
        cairo.Context.stroke(cr)
        cr.set_line_width(1.9)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for r, start in ((5, .02), (9, .5)):                     # the waves grow with the volume and go when muted
            k = clamp((v - start) * 6) * (1 - m)
            if k > .02:
                cr.new_path()
                cr.arc(1, 0, r * lerp(.7, 1, k), -.75, .75)
                cairo.Context.set_source_rgba(cr, *ink, alpha * k)
                cairo.Context.stroke(cr)
        if m > .02:
            cairo.Context.set_source_rgba(cr, *ink, alpha)
            cr.move_to(5, -4)
            cr.line_to(5 + 8 * m, -4 + 8 * m)
            cr.move_to(13, -4)
            cr.line_to(13 - 8 * m, -4 + 8 * m)
            cairo.Context.stroke(cr)

    def sun(self, cr, ink, alpha):
        v = clamp(self.value.x)
        cairo.Context.set_source_rgba(cr, *ink, alpha)
        cr.arc(0, 0, lerp(3.4, 4.6, v), 0, math.tau)
        cairo.Context.fill(cr)
        cr.set_line_width(1.9)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for n in range(8):
            a = n * math.pi / 4 + v * 1.2
            r = lerp(7.4, 10.5, v)
            cr.move_to(7.2 * math.cos(a), 7.2 * math.sin(a))
            cr.line_to(r * math.cos(a), r * math.sin(a))
        cairo.Context.stroke(cr)


if __name__ == '__main__':
    gfx.by_cpu()
    kit.run_app('osd', Osd)
