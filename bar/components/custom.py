"""A component described in settings.json or config.toml instead of programmed:

    [custom.my_cpu]
    title = "CPU"                       # its name in the settings
    icon = "🔥"                          # an emoji, a letter, a picture file, or the name of a symbolic icon
    text = "…"                          # fixed text
    command = "…"                       # or the first line a command prints, every `every` seconds
    every = 5
    click = "kitty btop"                # also: right, middle, up, down (wheel). "menu:NAME" opens a menu
    color = "#ff8800"
    [[custom.my_cpu.menu]]              # click = "menu:my_cpu" shows these
    text = "…"
    run = "…"

A command may also print JSON: {"text", "icon", "color", "tooltip", "progress": 0..1, "hidden": true}.
"""
import json
import re
import time
from pathlib import Path

import cairo
from gi.repository import Gdk, Gio, GLib, Gtk

from components.base import Component
from draw import point, rect, rgba
from motion import Spring

SIZE = 13.5
WHEN = {1: 'click', 2: 'middle', 3: 'right'}


class Custom(Component):
    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.out, self.next, self.running = {}, 0.0, False
        self.shown, self.before = None, None                  # (icon, text): what is there now, what it replaces
        self.swap, self.wide, self.ring = Spring(1, 16, .85), Spring(0, 18, .8), Spring(0, 12, 1.0)
        self.tick_id, self.last = 0, None
        self.pictures = {}
        self.load_options()

    def load_options(self):
        self.opts = dict(self.bar.settings.custom(self.name) or {}, **self.bar.settings.options(self.name))

    def changed(self):
        super().changed()
        self.next = 0.0
        self.refresh()

    # --- what to show
    def get(self, key, default=''):
        v = self.out.get(key, self.opts.get(key, default))
        return v if v is not None else default

    def refresh(self):
        new = (str(self.get('icon')), str(self.get('text'))[:80])
        if self.get('hidden', False) is True or new == ('', ''):
            new = None
        progress = self.get('progress', None)
        self.ring.t = max(0.0, min(1.0, float(progress))) if isinstance(progress, (int, float)) else 0.0
        if new != self.shown:
            self.before, self.shown = self.shown if new else None, new
            if new:
                w = self.measure(*new)
                if self.before is None:
                    self.wide.snap(w)
                    self.swap.snap(1)
                else:                                         # the new one rolls in from below, the old one out at the top
                    self.wide.t = w
                    self.swap.x, self.swap.v, self.swap.t = 0.0, 0.0, 1.0
        self.wake()
        self.bar.frame()

    def wake(self):
        if not self.tick_id and not all(s.settled for s in (self.swap, self.wide, self.ring)):
            self.last = None
            self.tick_id = self.bar.add_tick_callback(self.step)

    def step(self, _w, clock):
        now = clock.get_frame_time() / 1e6
        dt = min(.05, now - self.last) if self.last is not None else 1 / 60
        self.last = now
        for s in (self.swap, self.wide, self.ring):
            s.step(dt)
        self.bar.frame()
        if all(s.settled for s in (self.swap, self.wide, self.ring)):
            self.before, self.tick_id = None, 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def tick(self, now):
        if self.opts.get('state') == 'awake':                 # kept by the bar itself: no command needed
            on = self.bar.host.awake
            out = dict(icon='☕' if on else '💤', color=self.colors['accent' if on else 'text'],
                       tooltip='防休眠已打开：不会自动关屏、锁屏和睡眠' if on else '防休眠已关闭 · 点击打开')
            if out != self.out:
                self.out = out
                self.refresh()
            return
        command = self.opts.get('command')
        if self.shown is None and not self.out and now >= self.next:
            self.refresh()
        if not command or self.running or now < self.next:
            return
        self.next = now + max(1.0, self.num('every', 10, .5, 86400))
        self.running = True
        try:
            proc = Gio.Subprocess.new(['sh', '-c', str(command)], Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self.running = False
            return
        late = GLib.timeout_add_seconds(15, lambda: proc.force_exit() or True)

        def done(p, result):
            GLib.source_remove(late)
            self.running = False
            try:
                text = p.communicate_utf8_finish(result)[1] or ''
            except GLib.Error:
                return
            text = text.strip()
            try:
                out = json.loads(text) if text.startswith('{') else dict(text=text.split('\n')[0])
            except ValueError:
                out = dict(text=text.split('\n')[0])
            if isinstance(out, dict) and out != self.out:
                self.out = out
                self.refresh()
        proc.communicate_utf8_async(None, None, done)

    # --- measuring and drawing
    def picture(self, icon):
        """A themed symbolic icon, a file, or None for plain text such as an emoji."""
        if icon in self.pictures:
            return self.pictures[icon]
        found = None
        theme = Gtk.IconTheme.get_for_display(self.bar.get_display())
        if re.fullmatch(r'[A-Za-z0-9.-]+-[A-Za-z0-9.-]+', icon) and theme.has_icon(icon):
            found = theme.lookup_icon(icon, None, 16, 2, Gtk.TextDirection.NONE, 0)
        elif '/' in icon and Path(icon).expanduser().is_file():
            try:
                found = Gdk.Texture.new_from_filename(str(Path(icon).expanduser()))
            except GLib.Error:
                pass
        self.pictures[icon] = found
        return found

    def measure(self, icon, text):
        limit = self.num('max_width', 220, 20, 800)
        a = 0 if not icon else 16 if self.picture(icon) else self.bar.text(icon, SIZE)[1]
        b = min(limit, self.bar.text(text, SIZE)[1]) if text else 0
        return a + b + (6 if a and b else 0)

    def width(self):
        if self.shown is None:
            return 0
        return max(16.0, self.wide.x) + 6

    def draw(self, snap, x, y, h):
        if self.shown is None:
            return
        x += 3
        color = rgba(self.get('color') or self.colors['text'])
        k = max(0.0, min(1.0, self.swap.x))
        snap.push_clip(rect(x - 3, y, self.width(), h))
        if self.before is not None and k < 1:
            self.one(snap, self.before, x, y - 9 * k, h, color, 1 - k)
        self.one(snap, self.shown, x, y + 9 * (1 - self.swap.x), h, color, k)
        snap.pop()
        if self.ring.x > .002:
            w = self.width() - 6
            cr = snap.append_cairo(rect(x, y + h - 9, w, 4))
            for part, alpha in ((1.0, .18), (self.ring.x, 1.0)):
                cr.set_source_rgba(color.red, color.green, color.blue, alpha)
                cr.set_line_width(2)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.move_to(x + 1, y + h - 7)
                cr.line_to(x + 1 + max(.1, (w - 2) * part), y + h - 7)
                cr.stroke()

    def one(self, snap, what, x, y, h, color, alpha):
        icon, text = what
        snap.push_opacity(alpha)
        if icon:
            pic = self.picture(icon)
            if pic is not None:
                snap.save()
                snap.translate(point(x, y + (h - 16) / 2))
                if isinstance(pic, Gtk.IconPaintable):
                    pic.snapshot_symbolic(snap, 16, 16, [color])
                else:
                    pic.snapshot(snap, 16, 16)
                snap.restore()
                x += 22
            else:
                x += self.write(snap, icon, x, y, h, color) + 6
        if text:
            self.write(snap, text, x, y, h, color)
        snap.pop()

    def write(self, snap, text, x, y, h, color):
        layout, w, th = self.bar.text(text, SIZE)
        snap.save()
        snap.translate(point(x, y + (h - th) / 2))
        snap.append_layout(layout, color)
        snap.restore()
        return w

    # --- pointer
    def do(self, when):
        what = self.opts.get(when)
        if not isinstance(what, str) or not what.strip():
            return
        if what.startswith('menu:'):
            self.bar.host.menu(what[5:].strip() or self.name, self)
            return
        from components.base import spawn
        spawn(['sh', '-c', what])
        self.next = min(self.next, time.monotonic() + .35)      # show soon what it did

    def click(self, button, x, y):
        if button in WHEN:
            self.do(WHEN[button])

    def scroll(self, steps, axis, starts):
        for _ in range(min(5, abs(steps))):
            self.do('down' if steps > 0 else 'up')

    def tooltip(self):
        return str(self.get('tooltip') or self.opts.get('title') or '')

    def stop(self):
        if self.tick_id:
            self.bar.remove_tick_callback(self.tick_id)
            self.tick_id = 0
        super().stop()
