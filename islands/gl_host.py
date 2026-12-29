#!/usr/bin/env python3
"""Unified hardware-GL island host: runs Switch (Alt+Tab / Win+Tab) and Snap (Screenshots) in one GL process.

Sharing one Mesa/EGL GL context saves ~50+ MB while keeping full 165Hz hardware GPU scaling & blending.
Both islands release their large offscreen/swapchain textures cleanly when idle.
"""
import fcntl
import gc
import importlib.util
import json
import os
import signal
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('GSK_RENDERER', 'gl')
sys.path.insert(0, str(ROOT / 'islands/kit'))
import kit  # noqa: E402

kit.start()
from gi.repository import Gio, GLib, Gtk  # noqa: E402
try:
    from gi.repository import GLibUnix
except Exception:
    GLibUnix = None

import desk  # noqa: E402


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


def _switch_wanted():
    if desk.umbriel():
        return False
    if not kit.option('switch.enabled', True):
        return False
    s_mod = kit.option('switch.style', 'strip')
    s_alt = kit.option('switch.alt_style', s_mod) or s_mod
    return not (s_mod == 'niri' and s_alt == 'niri')


def _snap_wanted():
    return bool(kit.option('snap.enabled', True))


class _GlSlot:
    def __init__(self, host, name, script, factory, lock_name, enabled_fn, extra_paths=()):
        self.host = host
        self.name = name
        self.script = ROOT / script
        self.factory = factory
        self.lock_path = kit.RUN / (lock_name + '.lock')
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
        try:
            return bool(self.enabled_fn())
        except Exception:
            return True

    def start(self):
        if self.inst is not None:
            return True
        self.lock = _try_lock(self.lock_path)
        if self.lock is None:
            return False
        try:
            if self.mod is None:
                for p in (self.script.parent, *self.extra_paths):
                    sp = str(p)
                    if sp not in sys.path:
                        sys.path.insert(0, sp)
                spec = importlib.util.spec_from_file_location('_gl_' + self.name, str(self.script))
                mod = importlib.util.module_from_spec(spec)
                sys.modules['_gl_' + self.name] = mod
                spec.loader.exec_module(mod)
                self.mod = mod
            self.app_proxy = _IslandApp(self.host.app, self.stop)
            self.inst = getattr(self.mod, self.factory)(self.app_proxy)
            return True
        except Exception:
            kit.report('glhost-' + self.name)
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
            pics = getattr(inst, 'pics', None)
            if pics is not None and hasattr(pics, 'stop'):
                try:
                    pics.stop()
                except Exception:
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


class GlHost:
    def __init__(self, app):
        self.app = app
        self.slots = {
            'switch': _GlSlot(self, 'switch', 'islands/switch/switch_island.py', 'Switch', 'switch',
                              _switch_wanted, extra_paths=('bar',)),
            'snap': _GlSlot(self, 'snap', 'islands/snap/snap_island.py', 'Snap', 'snap',
                            _snap_wanted, extra_paths=('islands/snap',)),
        }
        self._start_ctl()
        for slot in self.slots.values():
            if slot.wanted():
                slot.start()
        GLib.timeout_add(2000, self._watch)

    def _watch(self):
        for slot in self.slots.values():
            want = slot.wanted()
            if want and not slot.active:
                slot.start()
            elif not want and slot.active:
                if getattr(slot.inst, 'up', False) or getattr(slot.inst, 'open', False):
                    continue
                slot.stop()
        return True

    def _start_ctl(self):
        path = kit.RUN / 'gl_host.sock'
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
                cmd = req.get('cmd') or 'status'
                if cmd == 'status':
                    ans = dict(ok=True, pid=os.getpid(), active=[n for n, s in self.slots.items() if s.active],
                               slots={n: s.active for n, s in self.slots.items()})
                elif cmd == 'ensure':
                    slot = self.slots.get(req.get('name'))
                    ans = dict(ok=bool(slot and slot.start()))
                elif cmd == 'restart':
                    slot = self.slots.get(req.get('name'))
                    if slot is None:
                        ans = dict(ok=False, error='unknown slot')
                    else:
                        slot.stop()
                        ans = dict(ok=slot.start())
                elif cmd == 'quit':
                    GLib.timeout_add(30, self.quit)
                    ans = dict(ok=True)
                else:
                    ans = dict(ok=False, error='unknown command')
            except Exception as e:
                ans = dict(ok=False, error=str(e))
            try:
                conn.get_output_stream().write_all((json.dumps(ans, ensure_ascii=False) + '\n').encode(), None)
                conn.close(None)
            except Exception:
                pass
        Gio.DataInputStream.new(conn.get_input_stream()).read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    def quit(self):
        for slot in list(self.slots.values()):
            slot.stop()
        self.app.quit()
        return False


def main():
    try:
        import ctypes
        libc = ctypes.CDLL(None)
        libc.mallopt(-8, 2)              # M_ARENA_MAX: keep glibc arenas compact
        libc.mallopt(-3, 1 << 19)        # M_MMAP_THRESHOLD: return freed fullscreen buffers to OS promptly
    except (OSError, AttributeError):
        pass
    lock = kit.only_one('gl_host')
    if lock is None:
        return
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []

    def on_activate(a):
        if not keep:
            a.hold()
            h = GlHost(a)
            keep.append((lock, h))
            if GLibUnix is not None:
                for sig in (signal.SIGTERM, signal.SIGINT):
                    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, h.quit)

    app.connect('activate', on_activate)
    app.run([])


if __name__ == '__main__':
    main()
