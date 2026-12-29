#!/usr/bin/env python3
"""The Grok Bot squad as an island: the bots' faces, their chats, and a box to write to them.

It also is the one that watches the bots (grok_model.py) and tells the strip on the bar what it sees (snapshot.json).
Commands arrive on RUN/island.sock: toggle, close, read_all, focus, refresh, quit, state.
"""
import fcntl
import json
import math
import os
import sys
import threading
import time
import traceback
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if 'gi.repository.Gtk4LayerShell' not in sys.modules and _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    _env.setdefault('GSK_RENDERER', 'gl')
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[2] / 'islands/kit/run.py')] + sys.argv, _env)
os.environ['LD_PRELOAD'] = os.environ.get('LD_PRELOAD', '').replace(_LAYER, '').strip()   # not for what we start
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(Path(__file__).resolve().parents[2] / 'notifd')]

import cairo  # noqa: E402
import gi  # noqa: E402

for _n, _v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Gtk4LayerShell', '1.0'), ('Rsvg', '2.0'), ('Pango', '1.0'), ('GLibUnix', '2.0')):
    gi.require_version(_n, _v)
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Rsvg  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
from live import through  # noqa: E402
import grok_faces as F  # noqa: E402
import grok_model as M  # noqa: E402
from gfx import THEME, Spring, clamp, lerp, rrect  # noqa: E402
from markup import markup  # noqa: E402
from settings import Settings  # noqa: E402

PW, PILL_W, PILL_H = 560.0, 124.0, 36.0
TOP, RIGHT, PAD, RADIUS = 48.0, 53.4, 36, 30.0
CHAT_H = 466.0
COLS, PAGE = 8, 32
CELL, ROW = 66.0, 90.0
FACE = 44.0
BUBBLE_W = 430.0                       # widest text in a bubble
INK = gfx.INK


def ease_back(t):
    t = clamp(t)
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


def ease_out(t):
    return 1 - (1 - clamp(t)) ** 3


class Island:
    def __init__(self, app):
        self.app = app
        self.settings = Settings()
        self.opts = {}
        self.load_options()
        self.bots = M.Bots(lambda: self.opts, lambda title, body: M.quiet(['notify-send', '-a', 'Grok Bot', title, body]))
        self.faces, self.pixels = F.Faces(), {}
        self.pins = M.pins()
        self.is_open, self.win, self.tick_id, self.region = False, None, None, None
        self.w, self.h = Spring(PILL_W, omega=15, zeta=.62), Spring(PILL_H, omega=12.5, zeta=.66)
        self.t, self.last = 0.0, None
        self.pointer, self.zones, self.pressed = None, [], {}
        self.page, self.pin_mode = 0, False
        self.shown_at = self.closed_at = None
        self.chat = self.selected = None        # chat: the open one; selected: also while it is folding away
        self.chat_at = self.text_at = 0.0
        self.hover = {}
        self.drafts, self.busy, self.notice, self.pending = {}, set(), '', {}
        self.msgs, self.msg_error, self.msgs_at = [], '', 0.0
        self.seen, self.bubbles = {}, {}
        self.scroll, self.follow, self.content_h, self.view_h = Spring(0, omega=20, zeta=.95), True, 0.0, 1.0
        self.preedit, self.touched = False, 0.0       # touched: when the pointer or a key last did something
        self.screen_w = 1755.0
        self.update()
        GLib.timeout_add(1000, self.update)
        gfx.warm_on(F.RUN / 'near.json')
        self.seat, self.small, self.top, self.right = None, (PILL_W, PILL_H), TOP, RIGHT
        if self.opts.get('autostart_bridge') is not False:
            M.bridge('ensure')
        self.serve()

    def load_options(self):
        self.opts = self.settings.options('grok', HERE, 'local/grok-bot', 'grok-bot')

    # ------------------------------------------------------------------- state
    def update(self):
        try:
            if self.settings.changed():
                self.settings.load()
                self.load_options()
            snap = self.bots.update()
            tmp = F.RUN / 'snapshot.tmp'
            tmp.write_text(json.dumps(snap, ensure_ascii=False))
            os.replace(tmp, F.RUN / 'snapshot.json')
            (F.RUN / 'island-alive').write_text(str(time.time()))
            if self.selected and self.agent(self.selected) is None:
                self.fold()
        except Exception:
            self.report()
        return True

    def report(self):
        try:
            (F.RUN / 'island-error.txt').write_text(traceback.format_exc())
        except OSError:
            pass

    @property
    def agents(self):
        return self.bots.snapshot['agents']

    def agent(self, agent_id):
        return next((a for a in self.agents if a['id'] == agent_id), None)

    def visible(self):
        pages = max(1, math.ceil(len(self.agents) / PAGE))
        self.page %= pages
        return self.agents[self.page * PAGE:(self.page + 1) * PAGE], pages

    def compact(self):
        n = len(self.visible()[0])
        return 154 + (max(1, math.ceil(n / COLS)) - 1) * ROW

    # ---------------------------------------------------------------- commands
    def serve(self):
        path = F.RUN / 'island.sock'
        path.unlink(missing_ok=True)
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self.incoming)
        self.service.start()

    def incoming(self, _service, conn, _source):
        def got(stream, result):
            try:
                line = stream.read_line_finish_utf8(result)[0] or ''
                answer = self.command(line.strip())
            except Exception as e:
                self.report()
                answer = dict(error=str(e))
            try:
                conn.get_output_stream().write_all((json.dumps(answer) + '\n').encode(), None)
                conn.close(None)
            except GLib.Error:
                pass
        Gio.DataInputStream.new(conn.get_input_stream()).read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    def command(self, cmd):
        if cmd == 'toggle':
            self.close() if self.is_open else self.open()
        elif cmd == 'close':
            self.close()
        elif cmd == 'read_all':
            self.bots.mark(self.agents)
            self.update()
        elif cmd == 'focus':
            threading.Thread(target=M.open_app, daemon=True).start()
        elif cmd == 'refresh':
            self.update()
        elif cmd == 'quit':
            if not getattr(self.app, '_is_host', False):
                GLib.timeout_add(20, lambda: self.app.quit())
        elif cmd != 'state':
            return dict(error='unknown command')
        return dict(ok=True, open=self.is_open, chat=self.chat is not None)

    # ----------------------------------------------------------------- windows
    def build(self):
        if self.win is not None:
            return
        css = Gtk.CssProvider()
        css.load_from_string('''
            window.gi-win { background: transparent; }
            window.gi-catcher { background: rgba(0,0,0,.004); }
            .gi-box { border-radius: 16px; border: 1px solid transparent; }
            .gi-box textview, .gi-box textview text { background: transparent; font-size: 13px; }
            .gi-box.dark { background: rgba(60,60,64,.94); }
            .gi-box.dark textview { color: #ffffff; caret-color: #ffffff; }
            .gi-box, .gi-box textview, .gi-hint { transition: background-color 450ms, color 450ms; }
            .gi-box.light { background: rgba(255,255,255,.86); border-color: rgba(0,0,0,.10); }
            .gi-box.light textview { color: #17171c; caret-color: #17171c; }
            .gi-box.dark:focus-within, .gi-box.light:focus-within { border-color: #3584e4; }
            .gi-hint { font-size: 13px; opacity: .55; }
            .gi-box.dark .gi-hint { color: #ffffff; } .gi-box.light .gi-hint { color: #17171c; }''')
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        catcher = Gtk.Window(application=self.app, decorated=False)
        catcher.add_css_class('gi-catcher')      # not quite clear: a window with nothing in it gets no clicks
        LS.init_for_window(catcher)
        LS.set_layer(catcher, LS.Layer.TOP)
        LS.set_namespace(catcher, 'grok-island-catcher')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(catcher, e, True)
        LS.set_exclusive_zone(catcher, -1)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda _g, _n, x, y: (through(catcher, x, y, 'grok'), self.close()))
        blank.add_controller(click)
        catcher.set_child(blank)

        win = Gtk.Window(application=self.app, decorated=False)
        win.add_css_class('gi-win')
        LS.init_for_window(win)
        LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_namespace(win, 'grok-island')
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_anchor(win, LS.Edge.LEFT, True)
        LS.set_exclusive_zone(win, -1)
        LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        da = Gtk.DrawingArea()
        da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        da.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect('released', lambda _g, _n, x, y: self.click(x, y))
        da.add_controller(click)
        right = Gtk.GestureClick(button=3)
        right.connect('released', lambda *_: self.close())
        da.add_controller(right)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect('scroll', self.wheel)
        da.add_controller(wheel)

        view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, left_margin=12, right_margin=12,
                            top_margin=9, bottom_margin=9)
        view.get_buffer().connect('changed', self.typed)
        view.connect('preedit-changed', self.composing)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.compose_key)
        view.add_controller(keys)
        rolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=view)
        hint = Gtk.Label(xalign=0, yalign=0, margin_start=12, margin_top=9, can_target=False, ellipsize=Pango.EllipsizeMode.END,
                         halign=Gtk.Align.START, valign=Gtk.Align.START)
        hint.add_css_class('gi-hint')
        box = Gtk.Overlay(child=rolled, halign=Gtk.Align.START, valign=Gtk.Align.START, visible=False,
                          overflow=Gtk.Overflow.HIDDEN)
        box.add_overlay(hint)
        box.add_css_class('gi-box')
        over = Gtk.Overlay(child=da)
        over.add_overlay(box)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self.key)
        win.add_controller(keys)
        win.set_child(over)
        self.win, self.da, self.catcher, self.view, self.box, self.hint = win, da, catcher, view, box, hint

    def open(self):
        if self.is_open:
            return
        self.build()
        self.update()
        _, self.screen_w, _ = barpos.screen_info()
        self.is_open, self.touched = True, time.monotonic()
        self.pins = M.pins()
        self.seat = gfx.join('grok', PW)                   # what the bar says about its place there, or None
        s = self.seat
        self.small = (s['r'] - s['l'], s['high']) if s else (PILL_W, PILL_H)
        self.top, self.right = (s['top'], self.screen_w - s['x'] - PW) if s else (TOP, RIGHT)
        self.w.snap(self.small[0])
        self.h.snap(self.small[1])
        self.w.o, self.w.z, self.h.o, self.h.z = 15, .62, 12.5, .66
        self.shown_at, self.pin_mode, self.chat, self.selected, self.notice = None, False, None, None, ''
        self.hover.clear()
        self.left = int(max(0, self.screen_w - self.right - PW - PAD))
        LS.set_margin(self.win, LS.Edge.LEFT, self.left)
        self.da.set_content_width(int(PW + 2 * PAD))
        self.da.set_content_height(int(TOP + self.compact() + CHAT_H + PAD + 8))
        THEME.refresh(force=True)
        gfx.glass_prepare()
        self.catcher.present()
        self.win.present()
        self.run()

    def close(self):
        if not self.is_open:
            return
        self.is_open, self.chat, self.closed_at = False, None, time.monotonic()
        gfx.leave()
        self.w.o, self.w.z, self.h.o, self.h.z = 25, .9, 22, .9
        self.keep_draft()
        self.box.set_visible(False)
        self.catcher.set_visible(False)
        self.run()

    def run(self):
        if self.tick_id is None:
            self.last = None
            self.tick_id = self.da.add_tick_callback(self.frame)

    def frame(self, _widget, clock):
        now = clock.get_frame_time() / 1e6
        moving = not (self.w.settled and self.h.settled and self.scroll.settled) or not self.is_open \
            or any(not s.settled for s in self.hover.values()) or time.monotonic() - (self.shown_at or time.monotonic()) < .9 \
            or time.monotonic() - self.chat_at < 1.0
        # settled: 30 pictures a second, and 20 once nobody has touched it for a while
        calm = 0 if gfx.changing() or gfx.fresh() else .030 if time.monotonic() - max(self.touched, self.chat_at) < 4 else .045
        if self.last is not None and now - self.last < (.0145 if moving else calm):
            return GLib.SOURCE_CONTINUE
        dt = min(.05, now - self.last) if self.last is not None else 1 / 60
        self.last = now
        self.t += dt
        THEME.refresh()
        if self.is_open:
            self.w.t, self.h.t = PW, self.compact() + (CHAT_H if self.chat else 0)
        else:
            self.w.t, self.h.t = self.small
            if self.w.x < self.small[0] + 50:
                gfx.back()
        for s in (self.w, self.h, self.scroll, *self.hover.values()):
            s.step(dt)
        if self.chat is None and self.selected and self.h.x <= self.compact() + 2:
            self.selected = None
        self.place_box()
        self.da.queue_draw()
        self.input_region()
        if not self.is_open and (self.w.settled and self.h.settled or time.monotonic() - self.closed_at > .9
                                 or self.w.x < self.small[0] + 5 and self.h.x < self.small[1] + 4):
            self.win.set_visible(False)
            gfx.glass_gone()
            self.tick_id = self.region = None
            self.selected = None
            self.pixels.clear()
            self.bubbles.clear()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def rect(self):
        w, h = max(8.0, self.w.x), max(8.0, self.h.x)
        return self.screen_w - self.right - w - self.left, self.top, w, h

    def input_region(self):
        surface = self.win.get_surface()
        if surface is None:
            return
        key = tuple(int(v) for v in self.rect()) if self.is_open else None
        if key != self.region:
            self.region = key
            surface.set_input_region(cairo.Region([cairo.RectangleInt(*key)]) if key else cairo.Region())

    # ------------------------------------------------------------------- input
    def key(self, _c, key, _code, _mods):
        if key == Gdk.KEY_Escape:
            self.fold() if self.chat else self.close()
            return True
        return False

    def compose_key(self, _c, key, _code, mods):
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not self.preedit:
            if mods & Gdk.ModifierType.SHIFT_MASK:
                b = self.view.get_buffer()
                b.delete_selection(True, True)
                b.insert_at_cursor('\n')
                self.view.scroll_mark_onscreen(b.get_insert())
            else:
                self.submit()
            return True
        return False

    def composing(self, _view, text):
        self.preedit = bool(text)
        self.hint.set_visible(not text and self.view.get_buffer().get_char_count() == 0)

    def typed(self, buffer):
        self.touched = time.monotonic()
        self.hint.set_visible(buffer.get_char_count() == 0 and not self.preedit)

    def text(self):
        b = self.view.get_buffer()
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def keep_draft(self):
        if self.selected:
            self.drafts[self.selected] = self.text()

    def point(self, at):
        self.pointer, self.touched = at, time.monotonic()
        self.da.set_cursor_from_name('pointer' if at and self.hit(*at) else None)

    def hit(self, x, y):
        for key, zx, zy, zw, zh in reversed(self.zones):
            if zx <= x <= zx + zw and zy <= y <= zy + zh:
                return key
        return None

    def click(self, x, y):
        key = self.hit(x, y)
        if not key or not self.is_open:
            return
        kind, _, arg = key.partition(':')
        if kind == 'bot':
            if self.pin_mode:
                M.toggle_pin(arg)
                self.pins = M.pins()
            elif self.chat == arg:
                self.fold()
            else:
                self.unfold(arg)
        elif kind == 'up':
            self.close()
        elif kind == 'fold':
            self.fold()
        elif kind == 'pins':
            self.pin_mode = not self.pin_mode
            if self.pin_mode:
                self.fold()
        elif kind == 'page':
            self.fold()
            self.page += 1
            self.shown_at = time.monotonic()
        elif kind == 'send':
            self.submit()

    def wheel(self, controller, _dx, dy):
        if not self.chat:
            return False
        step = dy * (1 if controller.get_unit() == Gdk.ScrollUnit.SURFACE else 56)
        end = max(0.0, self.content_h - self.view_h)
        self.scroll.t = clamp(self.scroll.t + step, 0, end)
        self.follow = self.scroll.t >= end - 4
        self.touched = time.monotonic()
        return True

    # -------------------------------------------------------------------- chat
    def unfold(self, agent_id):
        self.keep_draft()
        self.chat = self.selected = agent_id
        self.chat_at, self.text_at, self.notice = time.monotonic(), 0.0, ''
        self.msgs_at, self.follow = 0.0, True
        self.seen.clear()
        self.bubbles.clear()
        self.read_chat()
        self.scroll.snap(0)
        self.jump = True                              # the first picture starts at the newest message
        self.view.get_buffer().set_text(self.drafts.get(agent_id, ''))
        self.hint.set_text('给 %s 写消息…（Enter 发送，Shift+Enter 换行）' % (self.agent(agent_id) or {}).get('name', 'BOT'))

    def fold(self):
        if self.chat:
            self.keep_draft()
            self.chat = None
            self.box.set_visible(False)

    def read_chat(self):
        self.msgs_at = time.monotonic()
        self.msgs, self.msg_error = self.bots.messages(self.selected)
        limit = int(max(6, min(60, M.number(self.opts.get('chat_messages'), 24))))
        self.msgs = self.msgs[-limit:]
        sent = self.pending.get(self.selected)
        if sent and (any(m['mine'] and m['text'].strip() == sent[0].strip() and m['id'] not in sent[2] for m in self.msgs)
                     or time.monotonic() - sent[1] > 15):
            del self.pending[self.selected]

    def submit(self):
        agent_id, text = self.chat, self.text()
        if not agent_id or agent_id in self.busy:
            return
        if not text.strip():
            self.notice = '请输入消息'
            return
        if not self.bots.snapshot['bridgeConnected']:
            self.notice = '桥接未连接，草稿已保留'
            return
        self.busy.add(agent_id)
        self.drafts[agent_id] = text
        self.notice = '正在提交…'
        known = {m['id'] for m in self.msgs}

        def work():
            reply = M.send(agent_id, text)
            GLib.idle_add(self.sent, agent_id, text, known, reply)
        threading.Thread(target=work, daemon=True).start()

    def sent(self, agent_id, text, known, reply):
        self.busy.discard(agent_id)
        here = self.chat == agent_id
        if reply.get('ok'):
            self.pending[agent_id] = (text, time.monotonic(), known)
            if self.drafts.get(agent_id) == text:
                self.drafts[agent_id] = ''
            if here:
                if self.text() == text:                # not what was typed since
                    self.view.get_buffer().set_text('')
                self.notice, self.follow = '已提交应用发送队列，等待回复', True
        elif here:
            self.notice = str(reply.get('error') or '发送失败，草稿已保留')
        return False

    def place_box(self):
        x, y, w, h = self.rect()
        ready = self.chat is not None and self.is_open and self.h.x > self.compact() + CHAT_H * .93
        if ready:
            self.box.set_margin_start(int(x + w - PW + 14))
            self.box.set_margin_top(int(y + self.compact() + CHAT_H - 14 - 32 - 8 - 66))
            self.box.set_size_request(int(PW - 28), 66)
            light = self.light()
            for name, on in (('light', light), ('dark', not light)):
                (self.box.add_css_class if on else self.box.remove_css_class)(name)
            if not self.box.get_visible():
                self.box.set_visible(True)
                self.view.grab_focus()
        elif self.box.get_visible():
            self.box.set_visible(False)

    # ----------------------------------------------------------------- drawing
    @staticmethod
    def light():
        return gfx.is_light()

    def draw(self, _area, cr, _w, _h):
        try:
            self.paint(gfx.skin(cr, _area))
        except Exception:
            self.report()

    def paint(self, cr):
        x, y, w, h = self.rect()
        a = 1.0 if self.seat else clamp((w - PILL_W) / (PW - PILL_W) * 4)
        self.zones = []
        if a < .01:
            return
        gfx.glass_origin(self.left, 0)
        gfx.fade_begin(cr, a)
        r = min(RADIUS, h / 2)
        cr.save()                              # one shadow picture, stretched: a new one for every step would fill the memory
        full = self.compact() + (CHAT_H if self.selected else 0)
        cr.translate(x, y)
        cr.scale(w / PW, h / full)
        gfx.shadow(cr, 0, 0, PW, full, RADIUS, 1.2, 8, 1)
        cr.restore()
        rrect(cr, x, y, w, h, r)
        gfx.panel_fill(cr)
        compact = self.compact()
        pw, ph = (w - PILL_W) / (PW - PILL_W), (h - PILL_H) / max(1, compact - PILL_H)
        ca = clamp((min(pw, ph) - .86) / .1)
        if not self.is_open:
            ca = min(ca, 1 - clamp((time.monotonic() - self.closed_at) / .13))
        if ca > .001:
            if self.shown_at is None:
                self.shown_at = time.monotonic()
            cr.save()
            rrect(cr, x, y, w, h, r)
            cr.clip()
            gfx.fade_begin(cr, ca)
            left = x + w - PW
            self.grid(cr, left, y)
            self.footer(cr, left, y + compact - 44)
            open_ = clamp((h - compact) / CHAT_H)
            if self.selected and open_ > .01:
                self.draw_chat(cr, left, y + compact, open_)
            gfx.fade_end(cr, ca)
            cr.restore()
        gfx.fade_end(cr, a)

    def zone(self, key, x, y, w, h):
        self.zones.append((key, x, y, w, h))
        p = self.pointer
        return p is not None and x <= p[0] <= x + w and y <= p[1] <= y + h

    def label(self, cr, text, size, x, y, rgba, bold=False, align=0.0, width=None):
        """Text with its left edge (align 0), middle (.5) or right edge (1) at x. Returns its width."""
        lay = gfx.text_layout(text, size, bold) if width is None else gfx.make_layout(text, size, bold, width, 1)
        tw = gfx.text_size(lay)[0]
        gfx.draw_layout(cr, lay, x - tw * align, y, rgba)
        return tw

    def face(self, state, a, size, frame):
        """The face as a picture of FACE px (drawn a little larger or smaller afterwards)."""
        path = self.faces.path(state, 9999, a['avatarShape'], a['avatarColor'], frame, self.opts.get('animate') is not False,
                               dict(accent='#3584e4', error='#ff5c61', text='#ffffff'), time.time() * 1000)
        surf = self.pixels.get(path)
        if surf is None:
            if len(self.pixels) > 64:
                self.pixels.clear()
            px = 100
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, px, px)
            box = Rsvg.Rectangle()
            box.x = box.y = 0
            box.width = box.height = px
            Rsvg.Handle.new_from_file(str(path)).render_document(cairo.Context(surf), box)
            self.pixels[path] = surf
        return surf

    def draw_face(self, cr, a, cx, cy, size, alpha=1.0):
        state = a['state'] if self.bots.snapshot['running'] else 'asleep'
        seed = 0
        for c in a['id'].encode():
            seed = (seed * 31 + c) % 36000
        surf = self.face(state, a, size, F.frame_at(time.time() * 1000, seed % 1080) // 2 * 2)
        k = size / surf.get_width()
        cr.save()
        cr.translate(cx - size / 2, cy - size / 2)
        cr.scale(k, k)
        cr.set_source_surface(surf, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BILINEAR)
        cr.paint_with_alpha(alpha)
        cr.restore()

    @staticmethod
    def blob(cr, cx, cy, rx, ry, rgb, alpha):
        g = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
        for at, k in ((0, 1), (.35, .86), (.6, .5), (.8, .18), (1, 0)):
            g.add_color_stop_rgba(at, *rgb, alpha * k)
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        cairo.Context.set_source(cr, g)
        cr.rectangle(-1, -1, 2, 2)
        cairo.Context.fill(cr)
        cr.restore()

    def grid(self, cr, left, top):
        snap, txt = self.bots.snapshot, THEME.text
        shown, _pages = self.visible()
        if not shown:
            text = '还没有 BOT，先打开 Grok Bot 开始聊天'
            if snap['running'] and not snap['bridgeConnected']:
                text = '暂时读不到 BOT：退出 Grok Bot，再从这里打开'
            self.label(cr, text, 12, left + PW / 2, top + 48, (*txt, .9), align=.5)
            return
        since = time.monotonic() - (self.shown_at or time.monotonic())
        liquid = gfx.style() == 'liquid'
        for i, a in enumerate(shown):
            row, col = divmod(i, COLS)
            n = min(COLS, len(shown) - row * COLS)
            cx, cy = left + PW / 2 + (col - (n - 1) / 2) * CELL, top + 12 + row * ROW + 28.5
            reveal = clamp((since - row * .07 - col * .034) / .42)
            hot = self.zone('bot:' + a['id'], cx - 31, cy - 28, 62, 84) and self.is_open
            chosen = self.chat == a['id']
            s = self.hover.setdefault(a['id'], Spring(0, omega=18, zeta=.45))
            s.t = (1 if hot else 0) + (.7 if chosen else 0)
            state = a['state'] if snap['running'] else 'asleep'
            pulse = .05 * math.sin(self.t / .26) if state == 'working' else .09 * abs(math.sin(self.t / .32)) if state == 'waiting' else 0
            dim = .45 if self.chat and not chosen else 1.0
            size = min(56.0, max(2.0, FACE * ease_back(reveal) * (1 + .2 * s.x + pulse)))
            show = clamp(reveal * 2.5) * dim
            if show < .01:
                continue
            if a['waiting'] or hot or chosen:
                rrect(cr, cx - 30, cy - 27, 60, 85, 14)
                if a['waiting']:
                    cr.set_source_rgba(1, .30, .33, .10 + .12 * abs(math.sin(self.t / .32)))
                    cairo.Context.fill(cr)
                else:
                    cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .13), (0, 0, 0, .09)))
                    cairo.Context.fill(cr)
            if liquid:
                self.blob(cr, cx, cy + size * .07, size * .72, size * .70, (.05, .06, .12), .20 * show)
            self.draw_face(cr, a, cx, cy, size, show)
            name = M.clean(a['name'], 7)
            if self.pin_mode:
                name = ('✓ ' if self.pins.get(a['id']) else '○ ') + name
            self.label(cr, name, 11, cx, cy + 27, (*(THEME.accent if hot else txt), show), align=.5)
            note = '等你处理' if a['waiting'] else '%d 未读' % a['unread'] if a['unread'] else ''
            if note:
                self.label(cr, note, 9.5, cx, cy + 42, (*((1, .36, .38) if a['waiting'] else THEME.accent), show), align=.5)

    def chip(self, cr, key, right, y, glyph=None, text=''):
        """A round button whose right edge is at `right`. Returns its left edge."""
        lay = gfx.text_layout(text, 11) if text else None
        w = 32.0 if not text else gfx.text_size(lay)[0] + (42 if glyph else 24)
        x = right - w
        hot = self.zone(key, x, y, w, 32)
        light = self.light()
        rrect(cr, x, y, w, 32, 16)
        c = gfx.two((.30, .30, .32, .97) if hot else (.235, .235, .25, .95), (1, 1, 1, .95 if hot else .74))
        cairo.Context.set_source_rgba(cr, *c)
        cairo.Context.fill(cr)
        ink = gfx.two((1, 1, 1, 1), (*INK, 1))
        if glyph:
            glyph(cr, x + 16, y + 16, ink)
        if text:
            gfx.draw_layout_raw(cr, lay, x + (32 if glyph else 12), y + 16 - gfx.text_size(lay)[1] / 2, ink)
        return x

    @staticmethod
    def pen(cr, ink, width=1.7):
        cairo.Context.set_source_rgba(cr, *ink)
        cr.set_line_width(width)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)

    def g_up(self, cr, x, y, ink):
        self.pen(cr, ink)
        cr.move_to(x - 4.5, y + 2.2)
        cr.line_to(x, y - 2.3)
        cr.line_to(x + 4.5, y + 2.2)
        cairo.Context.stroke(cr)

    def g_check(self, cr, x, y, ink):
        self.pen(cr, ink, 1.9)
        cr.move_to(x - 4.8, y + .2)
        cr.line_to(x - 1.4, y + 3.6)
        cr.line_to(x + 5, y - 3.6)
        cairo.Context.stroke(cr)

    def g_pin(self, cr, x, y, ink):
        self.pen(cr, ink, 1.6)                          # a drawing pin: keeps a bot on the bar
        cr.move_to(x - 3, y - 6)
        cr.line_to(x + 3, y - 6)
        cr.move_to(x - 2, y - 6)
        cr.line_to(x - 2.4, y - .8)
        cr.line_to(x - 4.8, y + 1.8)
        cr.line_to(x + 4.8, y + 1.8)
        cr.line_to(x + 2.4, y - .8)
        cr.line_to(x + 2, y - 6)
        cr.move_to(x, y + 1.8)
        cr.line_to(x, y + 6.4)
        cairo.Context.stroke(cr)

    def footer(self, cr, left, y):
        x = left + PW - 12
        x = self.chip(cr, 'pins', x, y, self.g_check if self.pin_mode else self.g_pin) - 8
        x = self.chip(cr, 'up', x, y, self.g_up) - 8
        if self.chat:
            x = self.chip(cr, 'fold', x, y, None, '收起聊天') - 8
        pages = self.visible()[1]
        if pages > 1:
            x = self.chip(cr, 'page', x, y, None, '%d/%d' % (self.page % pages + 1, pages)) - 8
        hot = self.hit(*self.pointer) if self.pointer else None
        text = '点头像切换常驻 · 最多显示 10 位' if self.pin_mode else '点击成员查看消息' if (hot or '').startswith('bot:') \
            else M.summary(self.bots.snapshot)
        if self.bots.snapshot['error']:
            text = self.bots.snapshot['error']
        self.label(cr, text, 11, left + 14, y + 8, (*THEME.text, .85), width=max(60, x - left - 20))

    # --- the chat below the faces
    def bubble(self, m, name):
        """(layout, text width, height with padding) of a message, kept until the chat is closed."""
        key = (m['id'], len(m['text']))
        hit = self.bubbles.get(key)
        if hit is None:
            lay = gfx.make_layout(markup(m['text']), 13, False, BUBBLE_W, markup=True)
            lay.set_spacing(int(2.5 * Pango.SCALE))
            tw, th = gfx.text_size(lay)
            hit = self.bubbles[key] = (lay, min(BUBBLE_W, tw), th + 20)
        return hit

    def draw_chat(self, cr, left, top, open_):
        a = self.agent(self.selected)
        if a is None:
            return
        now, light, txt = time.monotonic(), self.light(), THEME.text
        if self.chat and now - self.msgs_at >= 1:
            self.read_chat()
        show = clamp(open_ * 1.4 - .1)
        gfx.fade_begin(cr, show)
        cr.rectangle(left + 14, top - 1, PW - 28, 1)
        cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .18), (0, 0, 0, .12)))
        cairo.Context.fill(cr)
        self.draw_face(cr, a, left + 31, top + 25, max(2.0, 32 * ease_back((now - self.chat_at) / .38)))
        self.label(cr, M.clean(a['name'], 24), 16, left + 56, top + 13, (*txt, 1), bold=True)
        state = a['state'] if self.bots.snapshot['running'] else 'asleep'
        lively = state in ('working', 'waiting')
        self.label(cr, M.LABELS[state], 11.5, left + PW - 18, top + 17,
                   (*(THEME.accent if lively else txt), .65 + (.35 * (.5 + .5 * math.sin(self.t / .3)) if state == 'working' else 0)), align=1)
        bottom = top + CHAT_H - 14                      # from here up: buttons, the box, the messages
        self.messages(cr, a, left + 14, top + 48, PW - 28, bottom - 32 - 8 - 66 - 10 - (top + 48), open_)
        busy = a['id'] in self.busy
        ok = self.bots.snapshot['bridgeConnected'] and not busy
        lay = gfx.text_layout('提交中…' if busy else '发送', 12, True)
        bw = gfx.text_size(lay)[0] + 36
        bx, by = left + PW - 14 - bw, bottom - 32
        hot = self.zone('send', bx, by, bw, 32) and ok
        rrect(cr, bx, by, bw, 32, 16)
        cairo.Context.set_source_rgba(cr, *THEME.accent, (1 if hot else .92) if ok else .40)
        cairo.Context.fill(cr)
        gfx.draw_layout_raw(cr, lay, bx + 18, by + 16 - gfx.text_size(lay)[1] / 2, (1, 1, 1, 1 if ok else .7))
        note = self.notice or ('本机桥接已连接 · 消息交由应用发送' if self.bots.snapshot['bridgeConnected'] else '桥接未连接，草稿会保留')
        self.label(cr, note, 11, left + 18, by + 8, (*txt, .8), width=bx - left - 30)
        gfx.fade_end(cr, show)

    def messages(self, cr, a, x, y, w, h, open_):
        now, light = time.monotonic(), self.light()
        self.view_h = h
        if open_ >= .6 and not self.text_at:
            self.text_at = now
        rows, total = [], 6.0
        for m in self.msgs:
            lay, tw, bh = self.bubble(m, a['name'])
            rows.append((m['id'], m['mine'], lay, tw, bh, total))
            total += bh + 8
        sent = self.pending.get(a['id'])
        if sent:
            lay, tw, bh = self.bubble(dict(id='sending', text=sent[0]), '')
            rows.append(('sending', True, lay, tw, bh, total))
            total += bh + 8
        working = a['state'] == 'working' and self.bots.snapshot['running']
        if working:
            total += 26
        # stay at the newest message unless the reader has scrolled up
        self.content_h = total
        end = max(0.0, total - h)
        if self.follow:
            self.scroll.t = end
            if getattr(self, 'jump', False):
                self.scroll.snap(end)
                self.jump = False
        else:
            self.scroll.t = min(self.scroll.t, end)
        cr.save()
        cr.rectangle(x - 2, y, w + 4, h)
        cr.clip()
        if not rows and not working:
            self.label(cr, self.msg_error or '还没有消息', 13, x + w / 2, y + h / 2 - 10, (*THEME.text, .7), align=.5)
        first = self.text_at and now - self.text_at < .3
        off = y - self.scroll.x
        for i, (mid, mine, lay, tw, bh, at) in enumerate(rows):
            if mid not in self.seen and self.text_at:
                late = i - (len(rows) - 6)
                self.seen[mid] = now + late * .045 if first and late >= 0 else now - 9 if first else now
            p = ease_out((now - self.seen[mid]) / .26) if mid in self.seen else 0
            top = off + at + (1 - p) * 10
            if p <= .01 or top > y + h or top + bh < y:
                continue
            bw = tw + 24
            bx = x + w - bw if mine else x
            fill = (*THEME.accent, 1) if mine else gfx.two((.20, .20, .22, .96), (1, 1, 1, .86))
            gfx.fade_begin(cr, p * (.7 if mid == 'sending' else 1))
            rrect(cr, bx, top, bw, bh, 15)
            cairo.Context.set_source_rgba(cr, *fill)
            cairo.Context.fill(cr)
            gfx.draw_layout_raw(cr, lay, bx + 12, top + 10, (1, 1, 1, 1) if mine else gfx.two((1, 1, 1, 1), (*INK, 1)))
            gfx.fade_end(cr, p * (.7 if mid == 'sending' else 1))
        if working:
            dy = off + total - 16
            for k in range(3):
                b = .5 + .5 * math.sin(self.t / .18 - k * .9)
                cr.arc(x + 10 + k * 10, dy - 2 * b, 3.2, 0, math.tau)
                cairo.Context.set_source_rgba(cr, *THEME.accent, .45 + .5 * b)
                cairo.Context.fill(cr)
            self.label(cr, '%s 正在工作…' % M.clean(a['name'], 16), 11, x + 42, dy - 9, (*THEME.text, .8))
        cr.restore()
        if total > h + 1:                               # where we are in the chat
            bar = max(24.0, h * h / total)
            rrect(cr, x + w + 4, y + (h - bar) * clamp(self.scroll.x / max(1, end)), 3, bar, 1.5)
            cairo.Context.set_source_rgba(cr, *gfx.two((1, 1, 1, .28), (0, 0, 0, .22)))
            cairo.Context.fill(cr)
        # an open chat that shows its newest message has been read
        if self.chat and self.is_open and open_ >= .95 and self.follow and not self.msg_error and (a['unread'] or a['hasUnread']):
            if self.bots.mark_chat(a, self.msgs):
                GLib.idle_add(lambda: self.update() and False)


def main():
    F.RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(F.RUN / 'island.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []

    def activate(a):
        if not keep:
            a.hold()
            keep.append(Island(a))
    app.connect('activate', activate)
    app.run([])


if __name__ == '__main__':
    gfx.by_cpu()
    main()
