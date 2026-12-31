"""Shared persistent backlight driver (org.freedesktop.login1.Session.SetBrightness via Gio.DBus).

Provides:
- Fast coalesced latest-value-wins D-Bus writes (zero `busctl` subprocess forks)
- Smooth 60 Hz ease-out hardware backlight ramping for keyboard Fn keys (retargets seamlessly on key repeat)
- Preserves 0% minimum when requested by keyboard Fn keys, and writes $XDG_RUNTIME_DIR/archipel/brightness for OSD/bar sync
"""
import os
import threading
import time
from pathlib import Path

from gi.repository import Gio, GLib

_LOGIN1 = ('org.freedesktop.login1', '/org/freedesktop/login1/session/auto', 'org.freedesktop.login1.Session')


def backlight_info():
    """Return (device_name, sysfs_path, max_raw) for the primary backlight, or (None, None, 1)."""
    root = Path('/sys/class/backlight')
    if not root.is_dir():
        return None, None, 1
    cands = sorted(root.glob('*'), key=lambda d: (0 if d.name == 'intel_backlight' else 1 if d.name.startswith('amdgpu_bl') else 2, d.name))
    for d in cands:
        mx_p = d / 'max_brightness'
        if mx_p.is_file():
            try:
                mx = max(1, int(mx_p.read_text().strip()))
                return d.name, d, mx
            except (OSError, ValueError):
                continue
    return None, None, 1


def read_raw(path=None):
    if path is None:
        _, path, _ = backlight_info()
    if path is None:
        return None
    try:
        return int((Path(path) / 'brightness').read_text().strip())
    except (OSError, ValueError):
        return None


def read_frac():
    name, path, mx = backlight_info()
    raw = read_raw(path)
    if raw is None:
        return None, name, mx
    return max(0.0, min(1.0, raw / mx)), name, mx


def note_path():
    run = Path(os.environ.get('XDG_RUNTIME_DIR') or ('/run/user/%d' % os.getuid())) / 'archipel'
    run.mkdir(parents=True, exist_ok=True, mode=0o700)
    return run / 'brightness'


def write_note(raw, max_raw):
    try:
        p = note_path()
        tmp = p.with_name('brightness.tmp')
        tmp.write_text('%d %d\n' % (int(raw), int(max_raw)))
        os.replace(tmp, p)
    except OSError:
        pass


class LightDriver:
    """Coalescing system-bus backlight writer + smooth ease-out ramper on a single worker thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._started = False
        self._bus = None
        # Direct mode: (name, raw)
        self._direct = None
        # Smooth ramp mode: dict(name, cur, start, target, t0, dur, last_raw)
        self._ramp = None
        self._last_target = None
        self._last_target_at = 0.0

    def _ensure_thread_locked(self):
        if not self._started:
            self._started = True
            threading.Thread(target=self._run, daemon=True).start()

    def set_raw(self, name, raw):
        """Immediately schedule a coalesced hardware write (cancels any active ramp)."""
        if not name:
            return
        r = max(0, int(raw))
        with self._lock:
            self._ramp = None
            self._direct = (name, r)
            self._last_target = r
            self._last_target_at = time.monotonic()
            self._ensure_thread_locked()
            self._wake.set()

    def ramp_to(self, name, target_raw, max_raw=None, duration=0.095, write_note_file=False):
        """Smoothly ease hardware backlight to target_raw over `duration` seconds (~60 Hz)."""
        if not name:
            return
        tgt = max(0, int(target_raw))
        if max_raw is not None:
            tgt = min(int(max_raw), tgt)
        now = time.monotonic()
        with self._lock:
            if self._ramp is not None and self._ramp['name'] == name:
                cur = self._ramp['cur']
                last_raw = self._ramp['last_raw']
            else:
                path = Path('/sys/class/backlight') / name
                raw_now = read_raw(path)
                cur = float(tgt if raw_now is None else raw_now)
                last_raw = raw_now
            self._direct = None
            self._last_target = tgt
            self._last_target_at = now
            self._ramp = dict(name=name, cur=cur, start=cur, target=float(tgt),
                              t0=now, dur=max(0.03, float(duration)), last_raw=last_raw)
            self._ensure_thread_locked()
            self._wake.set()
        if write_note_file and max_raw:
            write_note(tgt, max_raw)

    def step_percent(self, direction, pct=5, allow_zero=True, duration=0.095, write_note_file=True):
        """Adjust primary backlight by `pct` percent ('up'/'down'/'set') with smooth hardware ramp."""
        name, path, mx = backlight_info()
        if not name:
            return None
        try:
            amount = float(pct)
        except (TypeError, ValueError):
            amount = 5.0
        now = time.monotonic()
        with self._lock:
            if self._last_target is not None and now - self._last_target_at < 0.8:
                base = self._last_target
            else:
                raw_now = read_raw(path)
                base = mx if raw_now is None else raw_now
        lo = 0 if allow_zero else 1
        if direction == 'set':
            new_raw = round(mx * max(0.0, min(100.0, amount)) / 100.0)
        else:
            step = max(1, round(mx * max(0.5, amount) / 100.0))
            new_raw = base + step if direction == 'up' else base - step
        new_raw = max(lo, min(mx, int(new_raw)))
        self.ramp_to(name, new_raw, max_raw=mx, duration=duration, write_note_file=write_note_file)
        return new_raw, mx

    def _dbus_write(self, name, raw):
        try:
            if self._bus is None:
                self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._bus.call_sync(
                *_LOGIN1, 'SetBrightness',
                GLib.Variant('(ssu)', ('backlight', name, int(raw))),
                None, Gio.DBusCallFlags.NONE, 1000, None,
            )
            return True
        except GLib.Error:
            self._bus = None
            return False

    def _run(self):
        while True:
            self._wake.wait()
            while True:
                direct = None
                ramp_step = None
                sleep_s = 0.0
                with self._lock:
                    if self._direct is not None:
                        direct, self._direct = self._direct, None
                    elif self._ramp is not None:
                        r = self._ramp
                        now = time.monotonic()
                        p = min(1.0, max(0.0, (now - r['t0']) / r['dur']))
                        eased = 1.0 - (1.0 - p) ** 2.4
                        r['cur'] = r['start'] + (r['target'] - r['start']) * eased
                        want = int(round(r['target'] if p >= 1.0 else r['cur']))
                        if want != r['last_raw']:
                            r['last_raw'] = want
                            ramp_step = (r['name'], want)
                        if p >= 1.0:
                            self._ramp = None
                        else:
                            sleep_s = 0.014
                    else:
                        self._wake.clear()
                        break
                if direct is not None:
                    self._dbus_write(*direct)
                elif ramp_step is not None:
                    self._dbus_write(*ramp_step)
                if sleep_s > 0:
                    # Wait up to 14 ms unless a fresh retarget/direct command wakes us immediately
                    self._wake.clear()
                    self._wake.wait(sleep_s)


LIGHT = LightDriver()


def set_light(name, raw):
    LIGHT.set_raw(name, raw)
