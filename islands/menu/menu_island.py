#!/usr/bin/env python3
"""The menu island: a list, a row or a cloud of things to press, growing out of the component it belongs to.

It is told what to show over $XDG_RUNTIME_DIR/archipel/menu.sock, one JSON line per message (bar/menus.py):
  {"open": {"title", "sub", "look": "list" | "row" | "chips", "items": [...], "x", "from_width", "width", ...}}
  {"close": "name"}
An open menu that is sent again, or replaced by another one, changes over in place.
"""
import fcntl
import json
import math
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    _env.setdefault('GSK_RENDERER', 'gl')
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[2] / 'islands/kit/run.py')] + sys.argv, _env)
os.environ['LD_PRELOAD'] = os.environ.get('LD_PRELOAD', '').replace(_LAYER, '').strip()
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'notifd'))

import cairo  # noqa: E402
import gi  # noqa: E402

for _n, _v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Gtk4LayerShell', '1.0')):
    gi.require_version(_n, _v)
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import gfx  # noqa: E402
from live import through  # noqa: E402
from gfx import INK, THEME, Spring, clamp, hex_rgb, lerp, mix, rrect  # noqa: E402

RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel'
PAD, R, CAP_Y, CAP_H = 36, 28.0, 4.0, 26.0
WIN_W, WIN_H = 560, 640
REST = 600                       # seconds without a menu before this program ends itself


class Item:
    def __init__(self, d, delay=0.0):
        self.d, self.key = d, str(d.get('text') or d.get('icon'))
        self.x, self.y = Spring(0, 20, .8), Spring(0, 20, .8)
        self.here, self.hover, self.press = Spring(0, 19, .68), Spring(0, 22, 1.0), Spring(0, 30, .5)
        self.sure = Spring(0, 20, 1.0)               # asking for the second press
        self.born, self.asked, self.leaving, self.placed = time.monotonic() + delay, 0.0, False, False
        self.w = self.h = 0.0

    def springs(self):
        return self.x, self.y, self.here, self.hover, self.press, self.sure


class Menu:
    def __init__(self, app):
        self.app, self.win = app, None
        self.spec, self.items, self.is_open = {}, [], False
        self.sx, self.sy = Spring(0, 17, .8), Spring(0, 17, .8)
        self.sw, self.sh = Spring(0, 17, .74), Spring(0, 15, .76)
        self.head = Spring(0, 18, 1.0)
        self.tick_id, self.last, self.region, self.pointer, self.chosen = None, None, None, None, None
        self.closed_at, self.used = 0.0, time.monotonic()
        self.serve()
        GLib.timeout_add_seconds(30, self.rest)

    def rest(self):
        if not self.is_open and time.monotonic() - self.used > REST:
            self.app.quit()
        return True

    # ---------------------------------------------------------------- messages
    def serve(self):
        path = RUN / 'menu.sock'
        path.unlink(missing_ok=True)
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self.incoming)
        self.service.start()

    def incoming(self, _service, conn, _source):
        def got(stream, result):
            try:
                m = json.loads(stream.read_line_finish_utf8(result)[0] or '{}')
                if 'open' in m:
                    self.show(m['open'])
                elif self.is_open and m.get('close') in (self.spec.get('name'), 'all'):
                    self.close()
                conn.close(None)
            except Exception:
                self.report()
        Gio.DataInputStream.new(conn.get_input_stream()).read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    @staticmethod
    def report():
        try:
            (RUN / 'menu-error.txt').write_text(traceback.format_exc())
        except OSError:
            pass

    # ----------------------------------------------------------------- windows
    def build(self):
        if self.win is not None:
            return
        css = Gtk.CssProvider()
        css.load_from_string('window.mn { background: transparent; } window.mn-catcher { background: rgba(0,0,0,.004); }')
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.catcher = Gtk.Window(application=self.app, decorated=False)
        self.catcher.add_css_class('mn-catcher')
        LS.init_for_window(self.catcher)
        LS.set_layer(self.catcher, LS.Layer.TOP)
        LS.set_namespace(self.catcher, 'menu-island-catcher')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(self.catcher, e, True)
        LS.set_exclusive_zone(self.catcher, -1)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda _g, _n, x, y: (through(self.catcher, x, y, self.spec.get('name') or 'menu'), self.close()))
        blank.add_controller(click)
        self.catcher.set_child(blank)
        self.win = Gtk.Window(application=self.app, decorated=False)
        self.win.add_css_class('mn')
        LS.init_for_window(self.win)
        LS.set_layer(self.win, LS.Layer.OVERLAY)
        LS.set_namespace(self.win, 'menu-island')
        LS.set_anchor(self.win, LS.Edge.TOP, True)
        LS.set_anchor(self.win, LS.Edge.LEFT, True)
        LS.set_exclusive_zone(self.win, -1)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.ON_DEMAND)
        self.da = Gtk.DrawingArea()
        self.da.set_content_width(WIN_W)
        self.da.set_content_height(WIN_H)
        self.da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        self.da.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect('pressed', lambda _g, _n, x, y: self.down(x, y))
        click.connect('released', lambda _g, _n, x, y: self.up(x, y))
        self.da.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        self.win.set_child(self.da)

    def show(self, spec):
        """Open a menu, or change the open one over to this."""
        self.build()
        same = self.is_open and spec.get('name') == self.spec.get('name')
        fresh = [d for d in spec.get('items') or [] if isinstance(d, dict)]
        if spec.get('done'):
            fresh.append(dict(text='完成', icon='object-select-symbolic', run=spec['done'], main=True))
        if self.is_open and not same and spec.get('toggle') is not False and spec.get('x') != self.spec.get('x'):
            pass                                             # another component's menu: the island travels there
        elif same and spec.get('grab') is not False:
            self.close()                                     # its own component was pressed again
            return
        old = {i.key: i for i in self.items if not i.leaving} if same else {}
        keep = []
        for n, d in enumerate(fresh):
            i = old.pop(str(d.get('text') or d.get('icon')), None)
            if i is None:
                i = Item(d, 0 if same else (.10 if self.is_open else .16) + n * .032)
            i.d = d
            keep.append(i)
        for i in self.items:
            if i not in keep:
                i.leaving = True
                keep.append(i)
        self.items, self.spec, self.chosen, self.used = keep, spec, None, time.monotonic()
        if not same:
            self.head.snap(0)
        self.head.t = 1
        self.arrange()
        screen = float(spec.get('width') or 1755)
        x = float(spec.get('x') or screen / 2)
        if not self.is_open:
            self.left = int(max(0, min(x - WIN_W / 2, screen - WIN_W)))
            LS.set_margin(self.win, LS.Edge.LEFT, self.left)
            fw = max(30.0, float(spec.get('from_width') or 60))
            self.top = int(max(0, float(spec.get('height') or 1000) - WIN_H)) if spec.get('bottom') else 0
            LS.set_margin(self.win, LS.Edge.TOP, self.top)
            self.from_ = (x - fw / 2 - self.left, WIN_H - float(spec['bottom']) + 6 if spec.get('bottom') else CAP_Y, fw, CAP_H)
            for s, v in zip((self.sx, self.sy, self.sw, self.sh), self.from_):
                s.snap(v)
            THEME.refresh(force=True)
            gfx.glass_prepare()
        self.is_open = True
        mid = x - self.left
        self.goal = (max(10.0, min(mid - self.w / 2, WIN_W - self.w - 10)), WIN_H - float(spec['bottom']) - self.h if spec.get('bottom') else 46 if spec.get('grab') is False else 6, self.w, self.h)
        if spec.get('grab') is False:
            self.catcher.set_visible(False)
        else:
            self.catcher.present()
        self.win.present()
        self.run()

    def close(self):
        if not self.is_open:
            return
        self.is_open, self.closed_at, self.used = False, time.monotonic(), time.monotonic()
        self.catcher.set_visible(False)
        self.run()

    # ------------------------------------------------------------------ layout
    def arrange(self):
        """Give every item its place and find the size of the island."""
        look = self.spec.get('look') or 'list'
        self.items_top = 20.0
        if self.spec.get('title'):
            self.items_top += 26
        if self.spec.get('sub'):
            self.sub = gfx.make_layout(str(self.spec['sub']), 12, False, 330, 2)
            self.items_top += gfx.text_size(self.sub)[1] + 6
        here = [i for i in self.items if not i.leaving]
        y = self.items_top
        if look == 'row':
            self.w = max(180.0, 32 + 78.0 * len(here))
            for n, i in enumerate(here):
                self.put(i, 16 + n * 78, y, 78, 84)
            y += 84
        elif look == 'chips':
            self.w = 400.0
            x, row = 18.0, 36.0
            for i in here:
                w = gfx.text_size(gfx.text_layout(str(i.d.get('text') or ''), 13))[0] + 46
                if i.d.get('main'):
                    y += row + 12 if x > 18 else 4
                    self.put(i, self.w - 18 - w, y, w, row)
                    x = 18.0 + self.w
                    continue
                if x + w > self.w - 18:
                    x, y = 18.0, y + row + 8
                self.put(i, x, y, w, row)
                x += w + 8
            y += row
        else:
            wide = [gfx.text_size(gfx.text_layout(str(i.d.get('text') or ''), 14))[0] for i in here]
            self.w = max(190.0, min(420.0, max(wide, default=0) + 88))
            for i in here:
                h = 52.0 if i.d.get('sub') else 40.0
                self.put(i, 10, y, self.w - 20, h)
                y += h + 2
        self.h = min(WIN_H - 60.0, y + 16)

    @staticmethod
    def put(i, x, y, w, h):
        i.w, i.h = w, h
        i.x.t, i.y.t = x, y
        if not i.placed:
            i.x.snap(x)
            i.y.snap(y)
            i.placed = True

    # ------------------------------------------------------------------ frames
    def run(self):
        if self.tick_id is None:
            self.last = None
            self.tick_id = self.da.add_tick_callback(self.frame)

    def frame(self, _w, clock):
        now, real = clock.get_frame_time() / 1e6, time.monotonic()
        shape = (self.sx, self.sy, self.sw, self.sh)
        moving = not self.is_open or not all(s.settled for s in (*shape, self.head)) \
            or any(not s.settled or real < i.born for i in self.items for s in i.springs())
        if self.last is not None and now - self.last < (.005 if moving or gfx.changing() or gfx.fresh() else .030):
            return GLib.SOURCE_CONTINUE
        dt = min(.05, now - self.last) if self.last is not None else 1 / 60
        self.last = now
        THEME.refresh()
        goal = self.goal if self.is_open else self.from_
        for s, v, o in zip(shape, goal, (17, 17, 17, 15)):
            s.t, s.o = v, o if self.is_open else 25
            s.z = .78 if self.is_open else .95
        self.head.t = 1.0 if self.is_open else 0.0
        for s in (*shape, self.head):
            s.step(dt)
        hot = self.hit(*self.pointer) if self.pointer else self.chosen
        for i in list(self.items):
            i.here.t = 1.0 if self.is_open and not i.leaving and real >= i.born else 0.0
            if not self.is_open:
                i.here.o = 34
            i.hover.t = 1.0 if i is hot else 0.0
            if i.asked and real - i.asked > 3:
                i.asked = 0.0
            i.sure.t = 1.0 if i.asked else 0.0
            for s in i.springs():
                s.step(dt)
            if i.leaving and i.here.x < .02:
                self.items.remove(i)
        self.da.queue_draw()
        surface = self.win.get_surface()
        if surface is not None:
            key = (int(self.sx.x), int(self.sy.x), int(self.sw.x), int(self.sh.x)) if self.is_open else None
            if key != self.region:
                self.region = key
                surface.set_input_region(cairo.Region([cairo.RectangleInt(*key)]) if key else cairo.Region())
        if not self.is_open and (all(s.settled for s in shape) or abs(self.sw.x - self.from_[2]) < 4 and abs(self.sh.x - CAP_H) < 3
                                 or real - self.closed_at > .8):
            self.win.set_visible(False)
            gfx.glass_gone()
            self.tick_id = self.region = None
            self.items = []
            return GLib.SOURCE_REMOVE
        if self.is_open and not moving and not gfx.flowing():
            self.tick_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # ------------------------------------------------------------------- input
    def point(self, at):
        self.pointer = at
        self.da.set_cursor_from_name('pointer' if at and self.hit(*at) else None)
        self.run()

    def hit(self, x, y):
        x, y = x - self.sx.x, y - self.sy.x
        return next((i for i in self.items if not i.leaving and i.x.x <= x <= i.x.x + i.w and i.y.x <= y <= i.y.x + i.h), None)

    def down(self, x, y):
        i = self.hit(x, y)
        if i:
            i.press.t = 1.0
            self.run()

    def up(self, x, y):
        for i in self.items:
            if i.press.t:
                i.press.x, i.press.t = max(i.press.x, .7), 0.0
                if self.hit(x, y) is i:
                    self.do(i)
        self.run()

    def do(self, i):
        if not self.is_open:
            return
        if i.d.get('confirm') and not i.asked:
            for o in self.items:
                o.asked = 0.0
            i.asked = time.monotonic()
            return
        i.asked = 0.0
        run = i.d.get('run')
        if isinstance(run, str) and run.strip():
            try:
                subprocess.Popen(['sh', '-c', run], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            except OSError:
                self.report()
        if i.d.get('once'):                                  # done with: the others close the gap
            i.leaving = True
            self.arrange()
            self.goal = (self.goal[0], self.goal[1], self.w, self.h)
        if not i.d.get('stay'):
            GLib.timeout_add(110, lambda: self.close() or False)

    def key(self, _c, key, _code, _mods):
        here = [i for i in self.items if not i.leaving]
        if key == Gdk.KEY_Escape:
            self.close()
            if self.spec.get('done'):
                subprocess.Popen(['sh', '-c', self.spec['done']], start_new_session=True)
        elif key in (Gdk.KEY_Down, Gdk.KEY_Right, Gdk.KEY_Tab, Gdk.KEY_Up, Gdk.KEY_Left) and here:
            step = -1 if key in (Gdk.KEY_Up, Gdk.KEY_Left) else 1
            at = here.index(self.chosen) if self.chosen in here else (-1 if step > 0 else 0)
            self.chosen, self.pointer = here[(at + step) % len(here)], None
        elif key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space) and self.chosen in here:
            self.chosen.press.x = 1.0
            self.do(self.chosen)
        else:
            return False
        self.run()
        return True

    # ----------------------------------------------------------------- drawing
    @staticmethod
    def light():
        return gfx.style() == 'liquid' and gfx._liq['src'] is not None and bool(gfx._liq['light'])

    def draw(self, _a, cr, _w, _h):
        try:
            self.paint(gfx.skin(cr, _a))
        except Exception:
            self.report()

    def paint(self, cr):
        if self.region is None and not self.is_open and self.tick_id is None:
            return
        x, y, w, h = self.sx.x, self.sy.x, max(8.0, self.sw.x), max(8.0, self.sh.x)
        far = clamp(max(abs(w - self.from_[2]) / 60, (h - CAP_H) / 40))
        if far < .01:
            return
        gfx.glass_origin(self.left, self.top)
        gfx.fade_begin(cr, far)
        k = clamp((h - CAP_H) / 90)
        r = min(lerp(13.0, R, k), h / 2)
        cr.save()
        cr.translate(x, y)
        cr.scale(w / self.w, h / self.h)
        gfx.shadow(cr, 0, 0, self.w, self.h, R, 1.3, 9, k)
        cr.restore()
        rrect(cr, x, y, w, h, r)
        gfx.panel_fill(cr)
        cr.save()
        rrect(cr, x, y, w, h, r)
        cr.clip()
        cr.translate(x + (w - self.w) / 2, y)
        self.content(cr)
        cr.restore()
        gfx.fade_end(cr, far)

    def content(self, cr):
        txt, a = THEME.text, clamp(self.head.x)
        if a > .01 and (self.spec.get('title') or self.spec.get('sub')):
            gfx.fade_begin(cr, a)
            ty = 16 + (1 - a) * 8
            if self.spec.get('title'):
                gfx.draw_layout(cr, gfx.text_layout(str(self.spec['title']), 16, True), 20, ty, (*txt, 1))
                ty += 26
            if self.spec.get('sub'):
                gfx.draw_layout(cr, self.sub, 20, ty, (*txt, .7))
            gfx.fade_end(cr, a)
        look = self.spec.get('look') or 'list'
        for i in self.items:
            p = clamp(i.here.x * 1.25 - .25)
            if p < .01:
                continue
            size = lerp(.72, 1.0, i.here.x) * (1 - .07 * i.press.x)
            cr.save()
            cr.translate(i.x.x + i.w / 2, i.y.x + i.h / 2 + (1 - i.here.x) * 7)
            cr.scale(size, size)
            cr.translate(-i.w / 2, -i.h / 2)
            gfx.fade_begin(cr, p)
            (self.badge if look == 'row' else self.chip if look == 'chips' else self.row)(cr, i, txt)
            gfx.fade_end(cr, p)
            cr.restore()

    def ground(self, i, base):
        """Fill of an item: grey, brighter under the pointer, in its own colour when it is on, main or asks again."""
        light, own = gfx.shade(), hex_rgb(i.d.get('color'), THEME.accent)
        *c, a = gfx.two((.30, .30, .33, base + (1 - base) * i.hover.x), (1, 1, 1, base + (.98 - base) * i.hover.x))
        strong = max(clamp(i.sure.x), 1.0 if i.d.get('on') or i.d.get('main') else 0.0)
        ink = mix(mix((1, 1, 1), INK, light), (1, 1, 1), strong)
        return (*mix(c, own, strong), lerp(a, 1, strong)), ink

    def icon(self, cr, name, cx, cy, size, ink):
        """A themed icon in the colour of the text, a picture, or an emoji."""
        name = str(name or '')
        surf = gfx.icon_surface(os.path.expanduser(name), size) if '-' in name or '/' in name else None
        if surf is None:
            lay = gfx.text_layout(name, size - 1)
            tw, th = gfx.text_size(lay)
            gfx.draw_layout_raw(cr, lay, cx - tw / 2, cy - th / 2, (*ink, 1))
        elif name.endswith('-symbolic'):
            k = size / max(1, surf.get_width())                # it comes at twice the size, for sharp screens
            cr.save()
            cr.translate(cx - size / 2, cy - size / 2)
            cr.scale(k, k)
            cairo.Context.set_source_rgba(cr, *ink, 1)
            cairo.Context.mask_surface(cr, surf, 0, 0)
            cr.restore()
        else:
            gfx.draw_surface_fit(cr, surf, cx, cy, size)

    def words(self, cr, i, size, x, y, w, ink, align=0.0):
        """The label; while a second press is wanted, "再点一次" takes its place."""
        for text, a in ((str(i.d.get('text') or ''), 1 - clamp(i.sure.x)), ('再点一次', clamp(i.sure.x))):
            if a < .02:
                continue
            lay = gfx.text_layout(text, size)
            tw = gfx.text_size(lay)[0]
            if tw > w:
                lay = gfx.make_layout(text, size, False, w, 1)
                tw = w
            up = (1 - a) * (-6 if text != '再点一次' else 6)
            gfx.draw_layout_raw(cr, lay, x + (w - tw) * align, y + up, (*ink, a))

    def badge(self, cr, i, txt):
        fill, ink = self.ground(i, lerp(.82, .72, gfx.shade()))
        cr.new_path()
        cr.arc(i.w / 2, 27, 25 + 1.5 * i.hover.x, 0, math.tau)
        cairo.Context.set_source_rgba(cr, *fill)
        cairo.Context.fill(cr)
        self.icon(cr, i.d.get('icon'), i.w / 2, 27, 21, ink)
        dark = (cr.ink(4, 60, i.w - 8, 16), cr.level)[1] if isinstance(cr, gfx.Skin) else 0.0
        self.words(cr, i, 12, 2, 60, i.w - 4, mix((1, 1, 1), INK, dark), .5)

    def chip(self, cr, i, txt):
        fill, ink = self.ground(i, lerp(.82, .72, gfx.shade()))
        rrect(cr, 0, 0, i.w, i.h, i.h / 2)
        cairo.Context.set_source_rgba(cr, *fill)
        cairo.Context.fill(cr)
        self.icon(cr, i.d.get('icon'), 19, i.h / 2, 15, ink)
        self.words(cr, i, 13, 32, i.h / 2 - 9, i.w - 44, ink)

    def row(self, cr, i, txt):
        fill, ink = self.ground(i, 0.0)
        if fill[3] > .01:
            rrect(cr, 0, 0, i.w, i.h, 14)
            cairo.Context.set_source_rgba(cr, *fill)
            cairo.Context.fill(cr)
        strong = i.sure.x > .5 or i.d.get('on')
        if not strong and i.hover.x < .5 and isinstance(cr, gfx.Skin):
            cr.ink(40, 8, i.w - 60, 20)
            ink = mix((1, 1, 1), INK, cr.level)
        x = 14.0
        if i.d.get('icon'):
            self.icon(cr, i.d['icon'], 24, i.h / 2, 18, ink)
            x = 44.0
        sub = i.d.get('sub')
        self.words(cr, i, 14, x, 7 if sub else i.h / 2 - 10, i.w - x - 14, ink)
        if sub:
            gfx.draw_layout_raw(cr, gfx.make_layout(str(sub), 11.5, False, i.w - x - 14, 1), x, 28, (*ink, .62))


def main():
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(RUN / 'menu.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []
    app.connect('activate', lambda a: (a.hold(), keep.append(Menu(a))) if not keep else None)
    app.run([])


if __name__ == '__main__':
    gfx.by_cpu()
    main()
