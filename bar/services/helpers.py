"""Starts the islands that belong to no component: the volume and brightness pop-up, the dock,
the launcher and the screenshots (so that they come up without a wait). They end themselves
when they are switched off."""

from components.base import spawn_once
from settings import HERE, table

ISLANDS = dict(osd=('osd/osd_island.py', True), dock=('dock/dock_island.py', False),
               frame=('frame/frame_island.py', False),
               snap=('snap/snap_island.py', True), launcher=('launcher/launcher_island.py', True))        # program, on unless told otherwise


class Service:
    def __init__(self, host):
        self.host, self.next = host, 0.0
        self.gone = None                     # since when the frame is missing

    def tick(self, now, alone):
        if not alone or now < self.next:
            return
        self.next = now + 3
        for name, (path, usual) in ISLANDS.items():
            if name == 'osd' and self.host.settings.framed:
                continue                     # the frame shows that itself
            if table(self.host.settings.store.get(name)).get('enabled', usual) and not self.runs(name):
                spawn_once(['python3', HERE.parent / 'islands' / path], 8)

        # a desktop without a face must not be: while the frame does not come up, there is the bar
        self.gone = (self.gone or now) if self.host.settings.framed and not self.runs('frame') else None
        self.host.stand_in(self.gone is not None and now - self.gone > 12)

    @staticmethod
    def runs(name):
        import fcntl
        from menus import SOCK
        try:
            with open(SOCK.parent / (name + '.lock'), 'a') as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
        except BlockingIOError:
            return True
        except OSError:
            return False

    def state(self):
        return {n: self.runs(n) for n in ISLANDS}
