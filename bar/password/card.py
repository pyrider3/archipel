"""The window of agent.py: a glass card in the middle of the screen."""
import math
import os
import pwd
import time

import cairo
import gi

for _n, _v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Gtk4LayerShell', '1.0'), ('Pango', '1.0')):
    gi.require_version(_n, _v)
os.environ.setdefault('GSK_RENDERER', 'gl')
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
from gfx import INK, THEME, Spring, clamp, rrect  # noqa: E402

gfx.by_cpu()
W, PAD, R = 380.0, 40, 30.0
RED = (1.0, .36, .38)


class Card:
    def __init__(self, free):
        self.free = free                          # called when the next question can be shown
        self.busy, self.req, self.tick = False, None, None
        self.zoom, self.shake, self.open = Spring(.9, omega=17, zeta=.68), Spring(0, omega=34, zeta=.22), Spring(0, omega=15, zeta=.5)
        self.alpha = Spring(0, omega=22, zeta=1.0)
        self.zones, self.pointer, self.t, self.last = [], None, 0.0, None
        self.checking, self.error, self.prompt, self.closing = False, '', '', False
        self.fp_active, self.fp_note = False, ''
        Gtk.init()
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
        self.build()

    def build(self):
        css = Gtk.CssProvider()
        css.load_from_string('''
            window.pw-win { background: transparent; }
            window.pw-dim { background: rgba(0,0,0,.004); transition: background 260ms ease; }
            window.pw-dim.on { background: rgba(0,0,0,.32); }
            entry.pw, entry.pw:focus-within { border-radius: 21px; min-height: 40px; padding: 0 16px; font-size: 15px;
                border: 1px solid transparent; outline: none; box-shadow: none; }
            .pw.dark { background: rgba(60,60,64,.94); color: #fff; caret-color: #fff; }
            .pw { transition: background-color 450ms, color 450ms; }
            .pw.light { background: rgba(255,255,255,.86); border-color: rgba(0,0,0,.12); color: #17171c; caret-color: #17171c; }
            .pw.dark:focus-within, .pw.light:focus-within { border-color: #3584e4; }
            .pw.bad.dark, .pw.bad.light { border-color: #ff5c61; }''')
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.dim = Gtk.Window(decorated=False)
        self.dim.add_css_class('pw-dim')
        LS.init_for_window(self.dim)
        LS.set_layer(self.dim, LS.Layer.OVERLAY)
        LS.set_namespace(self.dim, 'desk-password-dim')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(self.dim, e, True)
        LS.set_exclusive_zone(self.dim, -1)
        self.win = Gtk.Window(decorated=False)
        self.win.add_css_class('pw-win')
        LS.init_for_window(self.win)
        LS.set_layer(self.win, LS.Layer.OVERLAY)
        LS.set_namespace(self.win, 'desk-password')
        LS.set_anchor(self.win, LS.Edge.TOP, True)
        LS.set_anchor(self.win, LS.Edge.LEFT, True)
        LS.set_exclusive_zone(self.win, -1)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)       # what is typed must land here and nowhere else
        self.da = Gtk.DrawingArea()
        self.da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        self.da.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect('released', lambda _g, _n, x, y: self.click(x, y))
        self.da.add_controller(click)
        self.entry = Gtk.PasswordEntry(show_peek_icon=True, halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.entry.add_css_class('pw')
        self.entry.connect('activate', lambda _e: self.submit())
        self.entry.connect('changed', lambda _e: self.typed())
        over = Gtk.Overlay(child=self.da)
        over.add_overlay(self.entry)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
        self.win.set_child(over)

    # ------------------------------------------------------------------- state
    def show(self, req):
        self.req, req.view, self.busy, self.closing = req, self, True, False
        self.checking, self.error, self.prompt = False, '', ''
        self.fp_active, self.fp_note = False, ''
        self.entry.set_text('')
        self.entry.set_sensitive(True)
        self.layout(req)
        screen, self.sw, _ = barpos.screen_info()
        self.sh = self.height_of(screen)
        self.left, self.top = int((self.sw - W) / 2 - PAD), int((self.sh - self.h) * .42 - PAD)
        LS.set_margin(self.win, LS.Edge.LEFT, self.left)
        LS.set_margin(self.win, LS.Edge.TOP, self.top)
        self.da.set_content_width(int(W + 2 * PAD))
        self.da.set_content_height(int(self.h + 2 * PAD))
        self.zoom.snap(.90)
        self.alpha.snap(0)
        self.open.snap(0)
        self.shake.snap(0)
        self.zoom.t = self.alpha.t = 1
        THEME.refresh(force=True)
        gfx.glass_prepare()
        self.dim.present()
        self.win.present()
        GLib.idle_add(lambda: self.dim.add_css_class('on') or False)
        self.entry.grab_focus()
        if self.tick is None:
            self.last = None
            self.tick = self.da.add_tick_callback(self.frame)
        req.arm_fprint()

    @staticmethod
    def height_of(name):
        for m in Gdk.Display.get_default().get_monitors():
            if m.get_connector() == name:
                return m.get_geometry().height
        return 1000

    def layout(self, req):
        """The texts and where everything goes; the card is as tall as they need."""
        tw = W - 48
        text = req.message.replace('`', '“').replace("'", '”') if req.message.count('`') else req.message
        self.message = gfx.make_layout(text, 13.5, False, tw, 4)
        self.message.set_alignment(Pango.Alignment.CENTER)
        d = req.details
        what = d.get('command_line') or d.get('program') or ''
        self.command = gfx.make_layout(what, 12, False, tw - 24, 3) if what else None
        if self.command:
            f = Pango.FontDescription('monospace')
            f.set_absolute_size(12 * Pango.SCALE)
            self.command.set_font_description(f)
        y = 128.0
        self.y_message = y
        y += gfx.text_size(self.message)[1] + 12
        self.y_command = y
        if self.command:
            y += gfx.text_size(self.command)[1] + 16 + 12
        self.y_entry = y + 4
        self.y_note = self.y_entry + 42 + 7
        self.y_buttons = self.y_note + 24
        self.h = self.y_buttons + 40 + 22
        try:
            self.who = pwd.getpwuid(req.uid).pw_name
        except KeyError:
            self.who = str(req.uid)

    def submit(self):
        text = self.entry.get_text()
        if self.checking or self.closing or not text:
            if not text and not self.closing:
                self.shake.v = 420
            return
        self.checking, self.error, self.fp_active, self.fp_note = True, '', False, ''
        self.entry.set_text('')
        self.entry.set_sensitive(False)
        self.entry.remove_css_class('bad')
        self.req.submit(text)

    def fprint_state(self, active, note='', is_error=False):
        if self.closing:
            return
        self.fp_active = active
        if is_error:
            self.error = note
            self.shake.v = 560
        else:
            if active:
                self.fp_note = note
                if not note or '轻触指纹' in note:
                    self.error = ''
            elif note:
                self.error = note
        self.da.queue_draw()

    def ask(self, prompt):                        # the check wants something more than the password
        self.checking = False
        self.prompt = '' if prompt.lower() in ('password', '密码') else prompt
        self.ready()

    def failed(self, times, note):
        self.checking = False
        self.error = note or ('密码不对。再错一次可能会暂时锁住账号' if times == 2 else '密码不对，再试一次')
        self.shake.v = 900
        self.entry.add_css_class('bad')
        self.ready()

    def ready(self):
        self.entry.set_sensitive(True)
        self.entry.grab_focus()

    def typed(self):
        if self.error and self.entry.get_text():
            self.error = ''
            self.entry.remove_css_class('bad')

    def end(self, ok):
        """The question is settled. On success the lock springs open before the card goes."""
        self.checking, self.closing, self.fp_active, self.fp_note = False, True, False, ''
        self.entry.set_text('')
        self.entry.remove_css_class('bad')
        self.entry.set_sensitive(False)
        if ok:
            self.open.t = 1
        GLib.timeout_add(330 if ok else 1, self.leave)

    def leave(self):
        self.dim.remove_css_class('on')
        self.alpha.t, self.zoom.t = 0, .94
        self.alpha.o = 30
        return False

    # ------------------------------------------------------------------- input
    def key(self, _c, key, _code, _mods):
        if key == Gdk.KEY_Escape and not self.closing:
            self.req.cancel()
            return True
        return False

    def point(self, at):
        self.pointer = at
        self.da.set_cursor_from_name('pointer' if at and self.hit(*at) else None)

    def hit(self, x, y):
        return next((k for k, zx, zy, zw, zh in self.zones if zx <= x <= zx + zw and zy <= y <= zy + zh), None)

    def click(self, x, y):
        key = self.hit(x, y)
        if key == 'no' and not self.closing:
            self.req.cancel()
        elif key == 'yes':
            self.submit()

    # ----------------------------------------------------------------- drawing
    def frame(self, _w, clock):
        now = clock.get_frame_time() / 1e6
        springs = (self.zoom, self.alpha, self.shake, self.open)
        calm = all(s.settled for s in springs) and not self.checking and not self.fp_active
        if self.last is not None and now - self.last < (.030 if calm and not gfx.changing() and not gfx.fresh() else .0145):
            return GLib.SOURCE_CONTINUE
        dt = min(.05, now - self.last) if self.last is not None else 1 / 60
        self.last = now
        self.t += dt
        for s in springs:
            s.step(dt)
        light = self.light()
        for name, on in (('light', light), ('dark', not light)):
            (self.entry.add_css_class if on else self.entry.remove_css_class)(name)
        self.entry.set_opacity(clamp(self.alpha.x * 1.4 - .4))
        self.entry.set_margin_start(int(PAD + 24 + self.shake.x))
        self.entry.set_margin_top(int(PAD + self.y_entry))
        self.entry.set_size_request(int(W - 48), 42)
        self.da.queue_draw()
        if self.closing and self.alpha.t == 0 and self.alpha.x < .02:
            self.win.set_visible(False)
            self.dim.set_visible(False)
            gfx.glass_gone()
            self.alpha.o, self.tick, self.req, self.busy = 22, None, None, False
            GLib.idle_add(self.free)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    @staticmethod
    def light():
        return gfx.is_light()

    def draw(self, _a, cr, _w, _h):
        if self.req is None and not self.closing:
            return
        cr = gfx.skin(cr, _a)
        a = clamp(self.alpha.x)
        if a < .01:
            return
        gfx.glass_origin(self.left, self.top)
        gfx.fade_begin(cr, a)
        cr.translate(PAD + W / 2 + self.shake.x, PAD + self.h / 2)
        cr.scale(self.zoom.x, self.zoom.x)
        cr.translate(-W / 2, -self.h / 2)
        gfx.shadow(cr, 0, 0, W, self.h, R, 1.6, 12, 1)
        rrect(cr, 0, 0, W, self.h, R)
        gfx.panel_fill(cr)
        self.content(cr)
        gfx.fade_end(cr, a)

    def middle(self, cr, text, size, y, rgba, bold=False):
        lay = gfx.text_layout(text, size, bold)
        gfx.draw_layout(cr, lay, W / 2 - gfx.text_size(lay)[0] / 2, y, rgba)

    def content(self, cr):
        txt, acc, light = THEME.text, THEME.accent, self.light()
        self.lock(cr, W / 2, 50, acc)
        self.middle(cr, '需要管理员认证' if self.fp_active else '需要管理员密码', 19, 86, (*txt, 1), True)
        gfx.draw_layout(cr, self.message, 24, self.y_message, (*txt, .85))
        if self.command:
            ch = gfx.text_size(self.command)[1] + 16
            rrect(cr, 24, self.y_command, W - 48, ch, 12)
            cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .09), (0, 0, 0, .07)))
            cairo.Context.fill(cr)
            gfx.draw_layout(cr, self.command, 36, self.y_command + 8, (*txt, .95))
        if self.error:
            self.middle(cr, self.error[:40], 12, self.y_note, (*gfx.two((*RED, 1), (.80, .10, .14, 1))[:3], 1))
        else:
            note = '已通过' if self.open.t else '正在验证…' if self.checking else (self.fp_note if self.fp_active and self.fp_note else self.prompt or '%s 的登录密码' % self.who)
            self.middle(cr, note, 12, self.y_note, (*acc, .92) if (self.fp_active and not self.open.t and not self.checking) else (*txt, .65))
        self.zones = []
        bw, y = (W - 48 - 10) / 2, self.y_buttons
        for key, text, x in (('no', '取消', 24), ('yes', '允许', 24 + bw + 10)):
            self.zones.append((key, PAD + x, PAD + y, bw, 40))
            p = self.pointer
            hot = p is not None and self.hit(*p) == key and not self.closing
            rrect(cr, x, y, bw, 40, 20)
            if key == 'yes':
                c = (*acc, .55 if self.checking else 1 if hot else .93)
            else:
                c = gfx.two((.32, .32, .34, .97) if hot else (.235, .235, .25, .95), (1, 1, 1, .95 if hot else .72))
            cairo.Context.set_source_rgba(cr, *c)
            cairo.Context.fill(cr)
            lay = gfx.text_layout(text, 14, True)
            tw, th = gfx.text_size(lay)
            gfx.draw_layout_raw(cr, lay, x + bw / 2 - tw / 2, y + 20 - th / 2, gfx.two((1, 1, 1, 1), (*INK, 1)) if key == 'no' else (1, 1, 1, 1))

    def lock(self, cr, x, y, acc):
        """A padlock on a round badge. It breathes while the password is checked and springs open when it was right."""
        k = 1 + (.05 * math.sin(self.t * 7) if self.checking else 0)
        o = self.open.x
        good = (.18, .72, .45)
        col = tuple(acc[i] + (good[i] - acc[i]) * clamp(o) for i in range(3))
        cr.save()
        cr.translate(x, y)
        if self.fp_active and not self.checking and not self.open.t:
            wave = (self.t * 0.65) % 1.0
            cr.new_path()
            cr.arc(0, 0, 25 + 11 * wave, 0, math.tau)
            cairo.Context.set_source_rgba(cr, *col, (1 - wave) * .35)
            cr.set_line_width(2.0)
            cairo.Context.stroke(cr)
        cr.scale(k, k)
        cr.new_path()
        cr.arc(0, 0, 25, 0, math.tau)
        cairo.Context.set_source_rgba(cr, *col, 1)
        cairo.Context.fill(cr)
        cairo.Context.set_source_rgba(cr, 1, 1, 1, 1)
        cr.save()
        cr.translate(-6, -2)                      # the shackle turns and lifts around its left leg
        cr.rotate(-.5 * o)
        cr.translate(6, -3.2 * o)
        cr.set_line_width(2.8)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(-6, -1)
        cr.line_to(-6, -5.5)
        cr.arc(0, -5.5, 6, math.pi, 0)
        cr.line_to(6, -1)
        cairo.Context.stroke(cr)
        cr.restore()
        r, x0, y0, w, h = 3.6, -10, -2, 20, 14.5
        cr.new_path()
        for cx, cy, a0 in ((x0 + w - r, y0 + r, -math.pi / 2), (x0 + w - r, y0 + h - r, 0), (x0 + r, y0 + h - r, math.pi / 2), (x0 + r, y0 + r, math.pi)):
            cr.arc(cx, cy, r, a0, a0 + math.pi / 2)
        cr.close_path()
        cairo.Context.fill(cr)
        cairo.Context.set_source_rgba(cr, *col, 1)
        cr.arc(0, 4, 2, 0, math.tau)
        cr.rectangle(-1, 4, 2, 4.6)
        cairo.Context.fill(cr)
        cr.restore()
