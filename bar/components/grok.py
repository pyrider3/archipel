import socket
import time

from gi.repository import GLib, Gsk

import grok_faces as G
from components.base import CanvasComponent, ensure_island, spawn_once
from draw import point, rect, rgba
from settings import HERE

ISLAND = HERE / 'grok'
_strip = None


def tell(command):
    """Give the island a command. False: it is not there."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(.3)
            s.connect(str(G.RUN / 'island.sock'))
            s.sendall((command + '\n').encode())
        return True
    except OSError:
        return False


class Grok(CanvasComponent):
    plugin, plugin_id, widget = '../bar/grok', 'local/grok-bot', 'grok-bot'
    capsule, canvas, calm = False, 'strip_canvas.py', True

    def __init__(self, name, bar):
        global _strip
        G.RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
        super().__init__(name, bar)
        self.lead = _strip is None                 # several monitors share one strip; the first one keeps it moving
        _strip = _strip or G.Strip()
        self.snap, self.pins, self.read_at = None, {}, 0.0
        self.layouts = ()
        self.timer = GLib.timeout_add(33, self.animate)

    def state_dir(self):
        return G.RUN

    def canvas_argv(self):
        return ['python3', '-I', ISLAND / 'strip_canvas.py']

    def tick(self, now):
        due = now >= self.next_check
        super().tick(now)
        if due and self.lead:
            try:
                alive = float((G.RUN / 'island-alive').read_text())
            except (OSError, ValueError):
                alive = 0
            if time.time() - alive > 5:
                ensure_island(self.bar.host, ISLAND / 'grok_island.py', 8)

    def animate(self):
        global _strip
        now = time.monotonic()
        if now - self.bar.painted > 1.5 and now < self.read_at:        # out of sight: it only looks twice a second
            return True
        if now >= self.read_at:
            self.read_at = now + .5
            self.snap, self.pins = G.snapshot(), G.pins()
        if _strip is None:                         # the one that kept it moving has gone
            _strip, self.lead = G.Strip(), True
        if self.snap is not None:
            before = (_strip.label, _strip.overflow)
            if self.lead:
                _strip.update(self.snap, self.pins, self.colors, self.opts.get('animate') is not False,
                              self.opts.get('show_name') is not False)
            if self.lead and before != (_strip.label, _strip.overflow):
                self.bar.host.frame_all()
        return True

    def texts(self):
        out = []
        if _strip is None:
            return out
        if _strip.overflow:
            out.append(('+%d' % _strip.overflow, 10, self.colors['accent']))
        if _strip.label:
            out.append((_strip.label, 12, self.colors['error']))
        return out

    def width(self):
        if self.snap is None or (self.snap.get('installed') is False and self.opts.get('hide_missing') is not False):
            return 0
        return super().width() + sum(5 + self.bar.text(t, size)[1] for t, size, _ in self.texts())

    def draw(self, snap, x, y, h):
        faces = self.stream.width
        box = self.stream.texture
        if box is not None:
            snap.append_texture(box, rect(x, y + (h - self.stream.height) / 2, faces, self.stream.height))
        x += faces
        for text, size, color in self.texts():
            layout, w, th = self.bar.text(text, size)
            snap.save()
            snap.translate(point(x + 5, y + (h - th) / 2))
            snap.append_layout(layout, rgba(color))
            snap.restore()
            x += 5 + w

    def click(self, button, x, y):
        tell({1: 'toggle', 2: 'read_all', 3: 'focus'}.get(button, 'state'))

    def tooltip(self):
        s = self.snap
        if s is None:
            return 'Grok Bot · 正在读取状态'
        return G.summary(s) + '\n左键：展开 BOT 小队 · 右键：打开 Grok Bot · 中键：全部标为已读' + ('\n' + s['error'] if s.get('error') else '')

    def stop(self):
        global _strip
        GLib.source_remove(self.timer)
        if self.lead:
            _strip = None
        super().stop()


COMPONENT = Grok
