"""Hands the notifications to the frame (islands/frame), which shows them in a bulge of the screen's edge.

Has the same calls as the other presenters. When the frame does not answer, an ordinary card is shown instead.
"""
import json
import re
import socket
from html import unescape

from live import RUN
from toasts import ToastLayer

SOCK = str(RUN / 'archipel/frame.sock')
IMAGES = RUN / 'archipel'


class FrameLayer:
    def __init__(self, app, on_action, on_closed):
        self.on_action, self.on_closed = on_action, on_closed
        self.cards = ToastLayer(app, on_action, on_closed, style='card')
        self.shown = {}                       # id -> Notif

    @staticmethod
    def tell(message):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(.3)
                s.connect(SOCK)
                s.sendall((json.dumps(message, ensure_ascii=False) + '\n').encode())
            return True
        except OSError:
            return False

    def ids(self):
        return set(self.shown) | self.cards.ids()

    def show(self, n):
        icon = n.icon
        if n.image is not None:
            icon = str(IMAGES / ('notice-%d.png' % (n.id % 8)))
            try:
                n.image.savev(icon, 'png', [], [])
            except Exception:                 # a picture that cannot be written: without it then
                icon = n.icon
        plain = lambda t: unescape(re.sub(r'<[^>]*>', '', t)).strip()
        seconds = n.seconds()
        if self.tell(dict(notice=dict(id=n.id, app=n.app, title=plain(n.summary), body=plain(n.body), icon=icon, desktop=n.desktop,
                                      actions=n.actions, urgent=n.urgency == 2, seconds=seconds))):
            self.shown[n.id] = n
        else:
            self.cards.show(n)

    def says(self, nid, what):
        """'timeout', 'closed', or 'action:KEY'."""
        n = self.shown.get(nid)
        if n is None:
            return
        if what.startswith('action:'):
            self.on_action(nid, what[7:])
            if n.resident:
                return
        del self.shown[nid]
        self.on_closed(nid, 1 if what == 'timeout' else 2)

    def close_id(self, nid, reason=3):
        if self.shown.pop(nid, None) is not None:
            self.tell(dict(close=nid))
            self.on_closed(nid, reason)
        self.cards.close_id(nid, reason)

    def clear(self):
        self.tell(dict(clear=True))
        self.shown = {}
        self.cards.clear()

    def shutdown(self):
        self.clear()
        self.cards.shutdown()
