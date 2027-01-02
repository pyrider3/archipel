#!/usr/bin/env python3
"""Unified Cairo island host: runs all Cairo-rendered desktop islands inside one shared GTK4 process.

Sharing one Python interpreter, one GTK4 Cairo renderer, one Pango/IconTheme cache, and one Wayland
lens.so display connection cuts Archipel's physical RAM by ~350+ MB while preserving 100% of every
island's 165Hz springs, same-frame compositor liquid glass, bar fusion, and per-area material rules.

Each island gets its own isolated gfx module context (so _SURFACE_PART, _glass, _join, _liq, THEME
never collide across concurrent islands like Dock + OSD + Notif + Bar Islands + Launcher).
"""
import fcntl
import gc
import importlib.util
import json
import os
import signal
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'islands/kit'))
import kit  # noqa: E402

kit.start()

# Configure D-Bus GLib main loop once before any island touches dbus.SessionBus() (e.g. notifd).
try:
    from dbus.mainloop.glib import DBusGMainLoop
    DBusGMainLoop(set_as_default=True)
except Exception:
    pass

from gi.repository import Gio, GLib, Gtk  # noqa: E402
try:
    from gi.repository import GLibUnix
except Exception:
    GLibUnix = None

import gfx as _base_gfx  # noqa: E402
from live import framed  # noqa: E402

STATE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
RUNTIME_DIR = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid()))


def _try_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    f = open(path, 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


def _unlock(f):
    if f is None:
        return
    try:
        fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        f.close()
    except OSError:
        pass


class _IslandApp:
    """Per-island proxy around the shared Gtk.Application so calling app.quit() stops ONLY this island."""

    def __init__(self, real_app, on_stop):
        self._real = real_app
        self._on_stop = on_stop
        self._windows = []

    def _track_win(self, win):
        self._windows.append(win)

    def quit(self):
        self._on_stop()

    def hold(self):
        pass

    def __getattr__(self, name):
        return getattr(self._real, name)


def _load_module(mod_name, path, extra_paths, gfx_mod):
    """Import an island script from `path` with `sys.modules['gfx']` bound to `gfx_mod`."""
    saved_gfx = sys.modules.get('gfx')
    added = []
    for p in extra_paths:
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
            added.append(sp)
    sys.modules['gfx'] = gfx_mod
    try:
        spec = importlib.util.spec_from_file_location(mod_name, str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        if saved_gfx is not None:
            sys.modules['gfx'] = saved_gfx


class _Slot:
    """Lifecycle + isolation wrapper for one hosted island."""

    def __init__(self, host, name, script, factory, part, *,
                 gfx_group=None, lock_path=None, proxy=False, enabled_fn=None, extra_paths=()):
        self.host = host
        self.name = name
        self.script = ROOT / script
        self.factory = factory
        self.part = part
        self.gfx_group = gfx_group or name
        self.lock_path = lock_path
        self.proxy = proxy
        self.enabled_fn = enabled_fn
        self.extra_paths = [ROOT / p for p in extra_paths]
        self.mod = None
        self.inst = None
        self.lock = None
        self.app_proxy = None

    @property
    def active(self):
        return self.inst is not None

    def wanted(self):
        if self.enabled_fn is None:
            return True
        try:
            return bool(self.enabled_fn())
        except Exception:
            return True

    def start(self):
        if self.inst is not None:
            return True
        if self.lock_path is not None:
            self.lock = _try_lock(self.lock_path)
            if self.lock is None:
                return False                        # standalone copy is currently running
        try:
            gfx_mod = self.host.gfx_for(self.gfx_group, self.part)
            saved_gfx = sys.modules.get('gfx')
            sys.modules['gfx'] = gfx_mod
            try:
                if self.mod is None:
                    mod_name = 'clock_island' if self.name == 'clock' else ('_hosted_' + self.name)
                    paths = [self.script.parent, *self.extra_paths]
                    self.mod = _load_module(mod_name, self.script, paths, gfx_mod)
                if self.proxy:
                    self.app_proxy = _IslandApp(self.host.app, self.stop)
                    target_app = self.app_proxy
                else:
                    target_app = self.host.app
                fn = getattr(self.mod, self.factory)
                self.inst = fn(target_app)
            finally:
                if saved_gfx is not None:
                    sys.modules['gfx'] = saved_gfx
            if self.inst is None:
                self.stop()
                return False
            return True
        except Exception:
            kit.report('host-' + self.name)
            traceback.print_exc(file=sys.stderr)
            self.stop()
            return False

    def stop(self):
        inst = self.inst
        self.inst = None
        if inst is not None:
            if hasattr(inst, 'stop'):
                try:
                    inst.stop()
                except Exception:
                    pass
            for attr in ('listener', 'ear'):
                obj = getattr(inst, attr, None)
                if obj is not None and hasattr(obj, 'close'):
                    try:
                        obj.close()
                    except Exception:
                        pass
            watcher = getattr(inst, 'watcher', None)
            if watcher is not None:
                try:
                    watcher.terminate()
                except OSError:
                    pass
            if self.app_proxy is not None:
                for w in list(self.app_proxy._windows):
                    try:
                        w.destroy()
                    except Exception:
                        pass
                self.app_proxy._windows.clear()
        self.app_proxy = None
        _unlock(self.lock)
        self.lock = None
        gc.collect()


class Host:
    def __init__(self, app):
        self.app = app
        self.app._is_host = True
        self._gfx_pool = {}
        self._hidden_since = {}
        self.slots = {}
        self._register_all()
        self._start_ctl()
        for slot in self.slots.values():
            if slot.wanted():
                slot.start()
        GLib.timeout_add(1800, self._watch)

    def gfx_for(self, group, part):
        mod = self._gfx_pool.get(group)
        if mod is None:
            mod = _base_gfx.make_context(part, group)
            self._gfx_pool[group] = mod
        return mod

    def _register_all(self):
        # Load clock FIRST so media/notion/status/tray can `from clock_island import dl, ...`
        # sharing the single `bar_islands` gfx context (only one bar island opens at a time).
        defs = [
            ('clock', 'islands/clock-island/clock_island.py', 'Island', 'bar_islands',
             dict(gfx_group='bar_islands', lock_path=STATE / 'clock-island/island.lock')),
            ('notion', 'islands/notion-now/notion_island.py', 'NotionIsland', 'bar_islands',
             dict(gfx_group='bar_islands', lock_path=STATE / 'notion-now/island.lock',
                  extra_paths=('islands/clock-island',))),
            ('media', 'islands/media-capsule/media_island.py', 'MediaIsland', 'bar_islands',
             dict(gfx_group='bar_islands', lock_path=STATE / 'media-capsule/island.lock',
                  extra_paths=('islands/clock-island',))),
            ('tray', 'islands/tray-island/tray_island.py', 'Island', 'bar_islands',
             dict(gfx_group='bar_islands', lock_path=STATE / 'tray-island/island.lock',
                  extra_paths=('islands/clock-island',))),
            ('status', 'islands/status-capsule/status_island.py', 'StatusIsland', 'bar_islands',
             dict(gfx_group='bar_islands', lock_path=STATE / 'status-capsule/island.lock',
                  extra_paths=('islands/clock-island',))),
            ('grok', 'bar/grok/grok_island.py', 'Island', 'bar_islands',
             dict(gfx_group='grok', lock_path=RUNTIME_DIR / 'grok-bot-strip/island.lock',
                  extra_paths=('bar', 'bar/grok'))),
            ('notifd', 'notifd/notifd.py', 'attach', 'notif',
             dict(gfx_group='notif', extra_paths=('notifd',))),
            ('osd', 'islands/osd/osd_island.py', 'Osd', 'osd',
             dict(gfx_group='osd', lock_path=kit.RUN / 'osd.lock', proxy=True,
                  enabled_fn=lambda: bool(kit.option('osd.enabled', True)) and not framed())),
            ('dock', 'islands/dock/dock_island.py', 'Dock', 'dock',
             dict(gfx_group='dock', lock_path=kit.RUN / 'dock.lock', proxy=True,
                  enabled_fn=lambda: bool(kit.option('dock.enabled', False)))),
            ('launcher', 'islands/launcher/launcher_island.py', 'Launcher', 'launcher',
             dict(gfx_group='launcher', lock_path=kit.RUN / 'launcher.lock', proxy=True,
                  enabled_fn=lambda: bool(kit.option('launcher.enabled', True)))),
            ('control', 'islands/control/control_island.py', 'ControlIsland', 'bar_islands',
             dict(gfx_group='control', lock_path=kit.RUN / 'control.lock', proxy=True,
                  extra_paths=('settings-app',))),
        ]
        for name, script, factory, part, kw in defs:
            self.slots[name] = _Slot(self, name, script, factory, part, **kw)

    def _watch(self):
        for slot in self.slots.values():
            want = slot.wanted()
            if want and not slot.active:
                slot.start()
            elif not want and slot.active and slot.proxy:
                # Let launcher finish gracefully if currently open
                if slot.name == 'launcher' and getattr(slot.inst, 'is_open', False):
                    continue
                slot.stop()
        self._reclaim_hidden_shm()
        return True

    def _reclaim_hidden_shm(self):
        """Release /memfd:gdk-wayland SHM buffers (~20 MB each) on windows hidden for >= 8 s.

        GTK4 Cairo windows retain their full-screen wl_shm buffers after set_visible(False). Calling
        unrealize() frees the GdkSurface/SHM pool while preserving the GTK widget tree & layer-shell
        config; the next present() re-realizes cleanly in ~2-3 ms with zero visual or animation loss.
        """
        now = time.monotonic()
        wins = list(self.app.get_windows())
        alive = set(wins)
        for w in list(self._hidden_since):
            if w not in alive:
                self._hidden_since.pop(w, None)
        reclaimed = False
        for w in wins:
            if w.get_visible() or w.get_mapped() or not w.get_realized():
                self._hidden_since.pop(w, None)
                continue
            since = self._hidden_since.setdefault(w, now)
            if now - since < 8.0:
                continue
            for g in self._gfx_pool.values():
                lens = g._lenses.get(w)
                if lens is not None:
                    try:
                        lens.off()
                    except Exception:
                        pass
            for slot in self.slots.values():
                lens = getattr(slot.inst, 'lens', None)
                if lens is not None and getattr(lens, 'window', None) is w:
                    try:
                        lens.off()
                    except Exception:
                        pass
            try:
                w.unrealize()
                reclaimed = True
            except Exception:
                pass
            self._hidden_since.pop(w, None)
        if reclaimed:
            gc.collect()
            try:
                import ctypes
                ctypes.CDLL(None).malloc_trim(0)
            except (OSError, AttributeError):
                pass

    def _start_ctl(self):
        path = kit.RUN / 'host.sock'
        path.unlink(missing_ok=True)
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self._incoming)
        self.service.start()

    def _incoming(self, _svc, conn, _src):
        def got(stream, result):
            try:
                line = stream.read_line_finish_utf8(result)[0] or '{}'
                req = json.loads(line)
                ans = self._handle(req)
            except Exception as e:
                ans = dict(ok=False, error=str(e))
            try:
                conn.get_output_stream().write_all((json.dumps(ans, ensure_ascii=False) + '\n').encode(), None)
                conn.close(None)
            except Exception:
                pass
        Gio.DataInputStream.new(conn.get_input_stream()).read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    def _handle(self, req):
        cmd = req.get('cmd') or 'status'
        if cmd == 'status':
            return dict(ok=True, pid=os.getpid(), active=[n for n, s in self.slots.items() if s.active],
                        slots={n: s.active for n, s in self.slots.items()})
        if cmd == 'ensure':
            name = req.get('name')
            slot = self.slots.get(name)
            return dict(ok=bool(slot and slot.start()))
        if cmd == 'restart':
            name = req.get('name')
            slot = self.slots.get(name)
            if slot is None:
                return dict(ok=False, error='unknown slot')
            if slot.proxy:
                slot.stop()
                return dict(ok=slot.start())
            # Bar islands / notifd hold DBus/GTK globals: restart the host cleanly; helpers.py brings it back in <3s.
            GLib.timeout_add(30, self.quit)
            return dict(ok=True, restarting_host=True)
        if cmd == 'quit':
            GLib.timeout_add(30, self.quit)
            return dict(ok=True)
        return dict(ok=False, error='unknown command')

    def quit(self):
        for slot in list(self.slots.values()):
            if slot.proxy:
                slot.stop()
            else:
                _unlock(slot.lock)
                slot.lock = None
        self.app.quit()
        return False


def main():
    _base_gfx.by_cpu()
    lock = kit.only_one('host')
    if lock is None:
        return
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []

    def on_activate(a):
        if not keep:
            a.hold()
            h = Host(a)
            keep.append((lock, h))
            if GLibUnix is not None:
                for sig in (signal.SIGTERM, signal.SIGINT):
                    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, h.quit)

    app.connect('activate', on_activate)
    app.run([])


if __name__ == '__main__':
    main()
