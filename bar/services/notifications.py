"""Keeps the notification service (notifd/) running, unless another program shows the notifications."""
from gi.repository import Gio

from components.base import spawn_once
from settings import HERE

NAME = 'org.freedesktop.Notifications'


class Service:
    def __init__(self, host):
        self.owner, self.missing = False, None
        Gio.bus_watch_name(Gio.BusType.SESSION, NAME, Gio.BusNameWatcherFlags.NONE,
                           lambda *_: self.seen(True), lambda *_: self.seen(False))

    def seen(self, there):
        self.owner = there

    def tick(self, now, alone):
        if not alone:
            self.missing = None
            return
        if self.owner:
            self.missing = None
            return
        self.missing = self.missing or now
        if now - self.missing >= 1:
            spawn_once(['python3', HERE.parent / 'notifd/notifd.py'], 8)

    def state(self):
        return dict(running=self.owner)
