"""Shows while the screen is being recorded, wherever the layout puts it: a pulsing dot and the time. A click ends it."""
import json
import math
import os
import signal
import time

from gi.repository import GLib

from components.base import Component
from draw import point, rect, rgba, rounded
from menus import SOCK

NOTE = SOCK.parent / 'recording.json'


class Record(Component):
    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.since = self.pid = None
        self.timer = 0

    def tick(self, now):
        try:
            v = json.loads(NOTE.read_text())
            since, pid = float(v['since']), int(v['pid'])
            os.kill(pid, 0)
        except (OSError, ValueError, KeyError, TypeError):
            since = pid = None
        if since != self.since:
            self.since, self.pid = since, pid
            if since and not self.timer:
                self.timer = GLib.timeout_add(50, self.pulse)
            self.bar.frame()

    def pulse(self):
        if self.since is None:
            self.timer = 0
            return False
        self.bar.frame(False)
        return True

    def width(self):
        return 62 if self.since else 0

    def draw(self, snap, x, y, h):
        t = time.time()
        k = .5 + .5 * math.sin(t * 3.6)
        red = '#ff4d50'
        for r, a in ((4.4 + 3.2 * k, .28 * (1 - k)), (4.4, 1.0)):
            snap.push_rounded_clip(rounded(x + 7 - r, y + h / 2 - r, 2 * r, 2 * r, r))
            snap.append_color(rgba(red, a), rect(x + 7 - r, y + h / 2 - r, 2 * r, 2 * r))
            snap.pop()
        s = int(t - self.since) if self.since else getattr(self, 'last', 0)
        self.last = s
        layout, _w, th = self.bar.text('%d:%02d' % divmod(s, 60) if s < 3600 else '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60), 13)
        snap.save()
        snap.translate(point(x + 20, y + (h - th) / 2))
        snap.append_layout(layout, rgba(self.colors['text']))
        snap.restore()

    def click(self, button, x, y):
        if button == 1 and self.pid:
            try:
                os.kill(self.pid, signal.SIGTERM)
            except OSError:
                pass

    def tooltip(self):
        return '正在录屏 · 点击结束并保存'

    def stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0


COMPONENT = Record
