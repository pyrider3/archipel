"""Starts the islands that belong to no component: the volume and brightness pop-up, the dock,
the launcher and the screenshots (so that they come up without a wait). They end themselves
when they are switched off."""

from components.base import ensure_host, spawn_once
from settings import HERE, table                          # it also makes islands/kit known
import desk

ISLANDS = dict(osd=('osd/osd_island.py', True), dock=('dock/dock_island.py', False),
               frame=('frame/frame_island.py', False),
               snap=('snap/snap_island.py', True), switch=('switch/switch_island.py', True), launcher=('launcher/launcher_island.py', True))        # program, on unless told otherwise


class Service:
    def __init__(self, host):
        self.host, self.next = host, 0.0
        self.gone = None                     # since when the frame is missing

    def tick(self, now, alone):
        ours = alone or self.host.known and self.host.settings.service_enabled('helpers')
        if not ours or now < self.next:
            return
        self.next = now + 3
        if alone:
            # Unified Cairo host (osd, dock, launcher + bar islands + notifd) & unified hardware-GL host (switch + snap).
            ensure_host('host')
            sw = table(self.host.settings.store.get('switch'))
            want_switch = (table(self.host.settings.store.get('switch')).get('enabled', True)
                           and not desk.umbriel()
                           and not (sw.get('style') == 'niri' and (sw.get('alt_style') or sw.get('style')) == 'niri'))
            want_snap = bool(table(self.host.settings.store.get('snap')).get('enabled', True))
            if want_switch or want_snap:
                ensure_host('gl_host')
            if table(self.host.settings.store.get('frame')).get('enabled', False) and not self.runs('frame'):
                spawn_once(['python3', HERE.parent / 'islands' / ISLANDS['frame'][0]], 8)
        else:
            # Another shell runs its own osd/dock/launcher/snap; keep only switch standalone when requested.
            sw = table(self.host.settings.store.get('switch'))
            if (not desk.umbriel()
                    and not (sw.get('style') == 'niri' and (sw.get('alt_style') or sw.get('style')) == 'niri')
                    and sw.get('enabled', True) and not self.runs('switch')):
                spawn_once(['python3', HERE.parent / 'islands' / ISLANDS['switch'][0]], 8)

        if not alone:
            return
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
