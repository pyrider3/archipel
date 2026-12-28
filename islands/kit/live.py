"""Asking the system without starting a program for every question, and a place in memory for files that change all the time.

Only the standard library is needed to import this; dbus-python is loaded when something is asked over D-Bus.
"""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import desk

desk.adopt()

RUN = Path(os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid())
STATE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
_made = set()


def vol(path):
    """The place in memory for a state file that is only of use while we run: "I am alive", what is shown just now.
    Written once a second by a dozen programs they came to gigabytes a day on the disk."""
    path = Path(path)
    try:
        rel = path.relative_to(STATE)
    except ValueError:
        try:
            rel = path.relative_to(Path.home() / '.local/state')
        except ValueError:
            return path
    out = RUN / 'archipel/state' / rel
    if out.parent not in _made:
        try:
            out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            return path
        _made.add(out.parent)
    return out


_store = {'mt': None, 'framed': False}


def framed():
    """Is the frame (islands/frame) the desktop's face, instead of the bar? The settings app says so in settings.json."""
    path = Path.home() / '.config/archipel/settings.json'
    try:
        mt = path.stat().st_mtime_ns
        if mt != _store['mt']:
            frame = json.loads(path.read_text()).get('frame')
            _store.update(mt=mt, framed=isinstance(frame, dict) and frame.get('enabled') is True)
    except (OSError, ValueError, AttributeError):
        pass
    return _store['framed']


def niri(ask, wait=1.0):
    """The answer to a request like 'Outputs' or {'Action': …} over niri's own socket, or None."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(wait)
            s.connect(os.environ['NIRI_SOCKET'])
            s.sendall((json.dumps(ask) + '\n').encode())
            return next(iter(json.loads(s.makefile().readline())['Ok'].values()))
    except (OSError, KeyError, ValueError, StopIteration, AttributeError, TypeError):
        return None


def follow(argv, **more):
    """Start a program whose output is read as it comes. It ends with the thread that started it, whatever happens to us."""
    return subprocess.Popen(['setpriv', '--pdeathsig', 'TERM', '--', *argv], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **more)


class Bus:
    """Questions over D-Bus, from one thread. Raises OSError when there is no answer."""

    def __init__(self, system=False):
        self.system, self.bus = system, None

    def call(self, name, path, interface, method, *args):
        import dbus
        try:
            if self.bus is None:
                self.bus = (dbus.SystemBus if self.system else dbus.SessionBus)(private=True)
            return self.bus.call_blocking(name, path, interface, method, '' if not args else None, args, timeout=1.5)
        except dbus.DBusException as e:
            if self.bus is not None and not self.bus.get_is_connected():
                self.bus = None
            raise OSError(str(e))

    def get(self, name, path, interface, prop):
        import dbus
        try:
            if self.bus is None:
                self.bus = (dbus.SystemBus if self.system else dbus.SessionBus)(private=True)
            return self.bus.call_blocking(name, path, 'org.freedesktop.DBus.Properties', 'Get', 'ss', (interface, prop), timeout=1.5)
        except dbus.DBusException as e:
            if self.bus is not None and not self.bus.get_is_connected():
                self.bus = None
            raise OSError(str(e))


def input_method(bus):
    """The name of fcitx's current input method, such as pinyin or keyboard-us."""
    return str(bus.call('org.fcitx.Fcitx5', '/controller', 'org.fcitx.Fcitx.Controller1', 'CurrentInputMethod'))


def power_profile(bus):
    for name, path in (('org.freedesktop.UPower.PowerProfiles', '/org/freedesktop/UPower/PowerProfiles'), ('net.hadess.PowerProfiles', '/net/hadess/PowerProfiles')):
        try:
            return str(bus.get(name, path, name, 'ActiveProfile'))
        except OSError:
            pass
    return None


def wifi(bus):
    """(is it switched on, strength 0..100 or None, name of the network)"""
    nm = 'org.freedesktop.NetworkManager'
    root = '/org/freedesktop/NetworkManager'
    on = bool(bus.get(nm, root, nm, 'WirelessEnabled'))
    if on:
        for dev in bus.get(nm, root, nm, 'Devices'):
            if int(bus.get(nm, dev, nm + '.Device', 'DeviceType')) != 2:
                continue
            point = str(bus.get(nm, dev, nm + '.Device.Wireless', 'ActiveAccessPoint'))
            if point != '/':
                name = bytes(int(b) for b in bus.get(nm, point, nm + '.AccessPoint', 'Ssid')).decode('utf-8', 'replace')
                return on, int(bus.get(nm, point, nm + '.AccessPoint', 'Strength')), name
    return on, None, ''


def bluetooth(bus):
    """(is it switched on, names of what is connected)"""
    on, names = False, []
    for _path, faces in bus.call('org.bluez', '/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects').items():
        if 'org.bluez.Adapter1' in faces:
            on = on or bool(faces['org.bluez.Adapter1'].get('Powered'))
        d = faces.get('org.bluez.Device1')
        if d and d.get('Connected'):
            names.append(str(d.get('Alias') or d.get('Name') or d.get('Address')))
    return on, names if on else []


_watch = {'fd': None, 'libc': None, 'dirs': {}}               # dirs: number of the watch -> {name of a file: [what to call]}


def on_change(path, look, every=1500):
    """Call look() at once when the file changes, instead of looking 20 times a second; now and then without a reason, in case
    a message got lost. For programs with a GLib main loop. It speaks to inotify itself: GFileMonitor holds back files that
    are put in place by renaming for 100 ms, and that is how all commands arrive."""
    import ctypes

    from gi.repository import GLib
    path = Path(path)
    try:
        if _watch['fd'] is None:
            _watch['libc'] = ctypes.CDLL(None, use_errno=True)
            fd = _watch['libc'].inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if fd < 0:
                raise OSError
            _watch['fd'] = fd
            GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, fd, GLib.IOCondition.IN, _changed)
        path.parent.mkdir(parents=True, exist_ok=True)
        number = _watch['libc'].inotify_add_watch(_watch['fd'], os.fsencode(path.parent), 0x80 | 0x8)      # moved here, written and closed
        if number < 0:
            raise OSError
        _watch['dirs'].setdefault(number, {}).setdefault(path.name, []).append(look)
    except (OSError, AttributeError):
        every = 60
    GLib.timeout_add(every, lambda: look() or True)


def _changed(fd, _why):
    import struct
    names = []
    try:
        data = os.read(fd, 65536)
    except OSError:
        return True
    at = 0
    while at + 16 <= len(data):
        number, _mask, _cookie, size = struct.unpack_from('iIII', data, at)
        name = os.fsdecode(data[at + 16:at + 16 + size].rstrip(b'\0'))
        if (number, name) not in names:
            names.append((number, name))
        at += 16 + size
    for number, name in names:
        for look in list(_watch['dirs'].get(number, {}).get(name, ())):
            look()
    return True


# ------------------------------------------------------------------ islands
def note(what=None):
    """Write down what went wrong: nobody sees what an island prints. With no text: the exception that is being handled."""
    import time
    import traceback
    path = STATE / 'archipel/errors.log'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 200_000:
            path.write_text(path.read_text(errors='replace')[-60_000:])
        with open(path, 'a') as f:
            f.write('%s %s: %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), Path(sys.argv[0] or '?').name, what or traceback.format_exc()))
    except OSError:
        pass


def _hook(kind, value, tb):
    import traceback
    if not issubclass(kind, KeyboardInterrupt):
        note(''.join(traceback.format_exception(kind, value, tb)))
    sys.__excepthook__(kind, value, tb)


sys.excepthook = _hook                                    # also gets what is raised in callbacks of GTK


def awake(isle):
    """Before an island is told what to do: does it only think that it is open? Then the first click would close what
    nobody sees."""
    import time
    if isle.is_open and time.monotonic() - isle.open_t > .5 and (isle.win is None or not isle.win.get_mapped()):
        note('was open without a window')
        isle.is_open = False
        if isle.frame_tick is not None:
            isle.da.remove_tick_callback(isle.frame_tick)
            isle.frame_tick = None


def through(catcher, x, y, name):
    """A click beside an open island closes it. If it was on the bar it also does there what it would have done, so that one
    click leads from one island to the next. name: the component the island belongs to; a click on that only closes."""
    import socket
    import threading
    surface = catcher.get_surface()
    monitor = surface and catcher.get_display().get_monitor_at_surface(surface)
    line = 'press %.1f %.1f %s %s\n' % (x, y, monitor and monitor.get_connector() or '-', name)

    def tell():
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1)
                s.connect(str(RUN / 'archipel/ctl.sock'))
                s.sendall(line.encode())
                s.recv(200)
        except OSError:
            pass
    if y < 80:
        threading.Thread(target=tell, daemon=True).start()
