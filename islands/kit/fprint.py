"""Fingerprint (fprintd) D-Bus helper shared by lock screens, Polkit password agent, and Desk Settings.

Talks directly to net.reactivated.Fprint over the system bus via Gio.DBus — zero extra dependencies,
never blocks the GTK main thread, and always releases the sensor on stop/exit.
"""
import os
import pwd
import re
import threading
from pathlib import Path

from gi.repository import Gio, GLib

BUS = 'net.reactivated.Fprint'
MGR_PATH = '/net/reactivated/Fprint/Manager'
MGR_IFACE = 'net.reactivated.Fprint.Manager'
DEV_IFACE = 'net.reactivated.Fprint.Device'
PROPS_IFACE = 'org.freedesktop.DBus.Properties'

PAM_FPRINT_SO = '/usr/lib/security/pam_fprintd.so'
PAM_PATHS = {
    'sudo': Path('/etc/pam.d/sudo'),
    'polkit': Path('/etc/pam.d/polkit-1'),
}

FINGERS = [
    ('right-index-finger', '右手食指'),
    ('right-thumb', '右手拇指'),
    ('right-middle-finger', '右手中指'),
    ('right-ring-finger', '右手无名指'),
    ('right-little-finger', '右手小指'),
    ('left-index-finger', '左手食指'),
    ('left-thumb', '左手拇指'),
    ('left-middle-finger', '左手中指'),
    ('left-ring-finger', '左手无名指'),
    ('left-little-finger', '左手小指'),
]
FINGER_NAMES = dict(FINGERS)

RETRY_MESSAGES = {
    'verify-retry-scan': '未能清晰识别，请再轻触一次',
    'verify-swipe-too-short': '按压过短，请稍作停留',
    'verify-too-fast': '动作过快，请稍作停留',
    'verify-finger-not-centered': '手指未居中，请对准传感器重试',
    'verify-remove-and-retry': '请先抬起手指，再轻触一次',
    'enroll-retry-scan': '未能清晰读取，请抬起后再按一次',
    'enroll-swipe-too-short': '按压时间过短，请稍作停留',
    'enroll-too-fast': '动作过快，请稍作停留',
    'enroll-finger-not-centered': '手指偏离中心，请微调位置重试',
    'enroll-remove-and-retry': '请先抬起手指，换微调角度再按',
    'enroll-duplicate': '这根手指已经录入过了',
    'enroll-data-full': '指纹传感器存储空间已满',
}

_ACTIVE_PAM_RE = re.compile(r'^\s*auth\s+\S+\s+pam_fprintd\.so\b')


def current_user():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get('USER', '')


def finger_label(name):
    return FINGER_NAMES.get(name, name)


def pam_enabled(target):
    """True when /etc/pam.d/<target> has an active (uncommented) pam_fprintd.so auth rule."""
    p = PAM_PATHS.get(target)
    if not p or not p.is_file():
        return False
    try:
        return any(_ACTIVE_PAM_RE.match(line) for line in p.read_text(errors='ignore').splitlines())
    except OSError:
        return False


def _system_bus(bus=None):
    return bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def device_path(bus=None):
    try:
        b = _system_bus(bus)
        res = b.call_sync(BUS, MGR_PATH, MGR_IFACE, 'GetDefaultDevice', None, None, Gio.DBusCallFlags.NONE, 3000, None)
        path = res.unpack()[0]
        return path if path else None
    except GLib.Error:
        return None


def _props(bus, path):
    try:
        res = bus.call_sync(BUS, path, PROPS_IFACE, 'GetAll', GLib.Variant('(s)', (DEV_IFACE,)), None, Gio.DBusCallFlags.NONE, 3000, None)
        return res.unpack()[0] or {}
    except GLib.Error:
        return {}


LOGIN1_BUS = 'org.freedesktop.login1'
LOGIN1_PATH = '/org/freedesktop/login1'
LOGIN1_IFACE = 'org.freedesktop.login1.Manager'


def preparing_for_sleep(bus=None):
    """True while systemd-logind is preparing to suspend/hibernate (or mid-resume)."""
    try:
        b = _system_bus(bus)
        res = b.call_sync(LOGIN1_BUS, LOGIN1_PATH, PROPS_IFACE, 'Get',
                          GLib.Variant('(ss)', (LOGIN1_IFACE, 'PreparingForSleep')),
                          None, Gio.DBusCallFlags.NONE, 1500, None)
        val = res.unpack()[0]
        return bool(val.unpack() if isinstance(val, GLib.Variant) else val)
    except GLib.Error:
        return False


def _list_fingers_strict(bus, path, user=None):
    """Call ListEnrolledFingers, returning [] on NoEnrolledPrints and raising GLib.Error on transient/auth failures."""
    who = user if user is not None else current_user()
    try:
        res = bus.call_sync(BUS, path, DEV_IFACE, 'ListEnrolledFingers', GLib.Variant('(s)', (who,)),
                            None, Gio.DBusCallFlags.NONE, 3000, None)
        return list(res.unpack()[0] or [])
    except GLib.Error as e:
        if 'NoEnrolledPrints' in (e.message or ''):
            return []
        raise


def enrolled_fingers(user=None, bus=None, path=None):
    try:
        b = _system_bus(bus)
        p = path or device_path(b)
        if not p:
            return []
        return _list_fingers_strict(b, p, user=user)
    except GLib.Error:
        return []


def status(user=None):
    """Return a plain dict describing fingerprint hardware, enrolled fingers, and PAM rules."""
    out = {
        'available': False,
        'path': None,
        'name': '',
        'scan_type': 'press',
        'stages': 5,
        'fingers': [],
        'pam_so': os.path.exists(PAM_FPRINT_SO),
        'pam_sudo': pam_enabled('sudo'),
        'pam_polkit': pam_enabled('polkit'),
    }
    try:
        b = _system_bus()
        p = device_path(b)
        if not p:
            return out
        pr = _props(b, p)
        out['available'] = True
        out['path'] = p
        out['name'] = str(pr.get('name') or '指纹传感器')
        out['scan_type'] = str(pr.get('scan-type') or 'press')
        out['stages'] = int(pr.get('num-enroll-stages') or 5)
        out['fingers'] = enrolled_fingers(user=user, bus=b, path=p)
    except GLib.Error:
        pass
    return out


def has_enrolled(user=None):
    return bool(enrolled_fingers(user=user))


def claim_briefly(bus=None):
    """Claim the default fprintd device briefly (e.g. so pam_fprintd immediately falls through to password).
    Returns a release() callback (safe to call multiple times), or None if claiming failed.
    """
    try:
        b = _system_bus(bus)
        p = device_path(b)
        if not p:
            return None
        b.call_sync(BUS, p, DEV_IFACE, 'Claim', GLib.Variant('(s)', ('',)), None, Gio.DBusCallFlags.NONE, 1500, None)
    except GLib.Error:
        return None
    released = {'done': False}

    def release():
        if released['done']:
            return
        released['done'] = True
        try:
            b.call_sync(BUS, p, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 1500, None)
        except GLib.Error:
            pass

    return release


def delete_finger(finger):
    """Delete one enrolled finger (or 'all' to delete all enrolled fingers for the current user)."""
    try:
        b = _system_bus()
        p = device_path(b)
        if not p:
            return False, '未检测到指纹传感器'
        claimed = False
        try:
            b.call_sync(BUS, p, DEV_IFACE, 'Claim', GLib.Variant('(s)', ('',)), None, Gio.DBusCallFlags.NONE, 120000, None)
            claimed = True
            if finger == 'all':
                b.call_sync(BUS, p, DEV_IFACE, 'DeleteEnrolledFingers2', None, None, Gio.DBusCallFlags.NONE, 120000, None)
            else:
                b.call_sync(BUS, p, DEV_IFACE, 'DeleteEnrolledFinger', GLib.Variant('(s)', (finger,)), None, Gio.DBusCallFlags.NONE, 120000, None)
            return True, '已清除全部指纹' if finger == 'all' else '已删除 %s' % finger_label(finger)
        finally:
            if claimed:
                try:
                    b.call_sync(BUS, p, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 2000, None)
                except GLib.Error:
                    pass
    except GLib.Error as e:
        msg = e.message or ''
        if 'PermissionDenied' in msg or 'NotAuthorized' in msg or 'Cancelled' in msg:
            return False, '认证已取消，未删除指纹'
        if 'AlreadyInUse' in msg:
            return False, '指纹传感器正被占用，请稍后再试'
        return False, '删除失败：%s' % (msg.splitlines()[0][:60] if msg else '未知错误')


class Verifier:
    """Async fprintd verification watcher for lock screens and test widgets.

    Handles suspend/resume cleanly via logind PrepareForSleep (pauses before sleep, re-arms after wake)
    and retries transient Polkit/USB errors during resume so lid-close -> reopen always works.

    Callbacks are always dispatched onto the GLib main loop via GLib.idle_add:
      on_match()             called once on successful fingerprint match
      on_state(kind, text)   kind in ('ready', 'no-match', 'retry', 'locked-out', 'unavailable', 'error')
    """

    _RETRY_BACKOFF = (0.4, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.0, 2.5, 2.5, 3.0)

    def __init__(self, on_match, on_state=None, max_tries=5, retry_delay_ms=650, watch_sleep=False):
        self.on_match = on_match
        self.on_state = on_state or (lambda _k, _t: None)
        self.max_tries = max_tries
        self.retry_delay_ms = retry_delay_ms
        self.watch_sleep = watch_sleep
        self._lock = threading.Lock()
        self._wake_evt = threading.Event()
        self._closed = False
        self._sleeping = False
        self._locked_out = False
        self._no_prints = False
        self._starting = False
        self._pending = False
        self._bus = None
        self._path = None
        self._sub = None
        self._sleep_bus = None
        self._sleep_sub = None
        self._claimed = False
        self._verifying = False
        self._failures = 0
        self._disconnects = 0
        self._rearm_id = None
        self._gen = 0

    def _emit_state(self, kind, text):
        GLib.idle_add(lambda: (self.on_state(kind, text), False)[1])

    def _emit_match(self):
        GLib.idle_add(lambda: (self.on_match(), False)[1])

    def start(self, delay_ms=0):
        with self._lock:
            self._closed = False
            self._locked_out = False
            self._no_prints = False
            self._failures = 0
            self._disconnects = 0
            self._gen += 1
            gen = self._gen
            self._wake_evt.clear()
        if self.watch_sleep:
            self._ensure_sleep_watch()
        if delay_ms > 0:
            with self._lock:
                self._pending = True
            GLib.timeout_add(delay_ms, lambda: (self._launch(gen), False)[1])
        else:
            self._launch(gen)

    def _ensure_sleep_watch(self):
        with self._lock:
            if self._sleep_sub is not None or self._closed:
                return
        try:
            bus = _system_bus()
            sub = bus.signal_subscribe(LOGIN1_BUS, LOGIN1_IFACE, 'PrepareForSleep', LOGIN1_PATH, None,
                                       Gio.DBusSignalFlags.NONE, self._on_sleep, None)
            with self._lock:
                if self._closed:
                    try:
                        bus.signal_unsubscribe(sub)
                    except Exception:
                        pass
                    return
                self._sleep_bus, self._sleep_sub = bus, sub
        except GLib.Error:
            pass

    def _on_sleep(self, _conn, _sender, _path, _iface, _sig, params, _ud):
        try:
            going_to_sleep = bool(params.unpack()[0])
        except Exception:
            return
        if going_to_sleep:
            with self._lock:
                if self._closed:
                    return
                self._sleeping = True
                self._gen += 1
                self._wake_evt.set()
                self._pause_device_locked()
            self._emit_state('unavailable', '')
        else:
            with self._lock:
                if self._closed or self._locked_out or self._no_prints:
                    return
                self._sleeping = False
                self._failures = 0
                self._disconnects = 0
                self._gen += 1
                gen = self._gen
                self._pending = True
                self._wake_evt.clear()
                self._pause_device_locked()
            GLib.timeout_add(350, lambda: (self._launch(gen), False)[1])

    def ensure_awake(self, delay_ms=600):
        """Fallback re-arm if system resumed without firing PrepareForSleep or sensor settled late."""
        with self._lock:
            if self._closed or self._locked_out or self._no_prints or self._verifying or self._starting or self._pending:
                return
            self._sleeping = False
            self._disconnects = 0
            self._gen += 1
            gen = self._gen
            self._pending = True
            self._wake_evt.clear()
            self._pause_device_locked()
        GLib.timeout_add(delay_ms, lambda: (self._launch(gen), False)[1])

    def restart(self, delay_ms=800):
        """Release and re-arm verification (keeps sleep watcher alive if enabled)."""
        with self._lock:
            if self._closed:
                return
            self._sleeping = False
            self._failures = 0
            self._disconnects = 0
            self._gen += 1
            gen = self._gen
            self._pending = True
            self._wake_evt.clear()
            self._pause_device_locked()
        GLib.timeout_add(delay_ms, lambda: (self._launch(gen), False)[1])

    def _launch(self, gen):
        with self._lock:
            if self._gen == gen:
                self._pending = False
            if self._closed or self._sleeping or self._gen != gen:
                return
            self._starting = True
        threading.Thread(target=self._worker_start, args=(gen,), daemon=True).start()

    def _still_valid(self, gen):
        with self._lock:
            return not self._closed and not self._sleeping and self._gen == gen

    def _worker_start(self, gen):
        try:
            bus = _system_bus()
            if self.watch_sleep and preparing_for_sleep(bus):
                with self._lock:
                    if self._gen == gen and not self._closed:
                        self._sleeping = True
                return

            last_err = ''
            attempts = len(self._RETRY_BACKOFF) + 1
            for attempt in range(attempts):
                if not self._still_valid(gen):
                    return
                if self.watch_sleep and preparing_for_sleep(bus):
                    with self._lock:
                        if self._gen == gen and not self._closed:
                            self._sleeping = True
                    return
                try:
                    path = device_path(bus)
                    if not path:
                        # On initial cold start without sleep watch, no device means unavailable;
                        # when watching sleep (lockscreen), USB sensor may still be re-enumerating after resume.
                        if not self.watch_sleep:
                            self._emit_state('unavailable', '')
                            return
                        last_err = 'no-device'
                        raise GLib.Error('no device yet')

                    fingers = _list_fingers_strict(bus, path)
                    if not fingers:
                        with self._lock:
                            self._no_prints = True
                        self._emit_state('unavailable', '')
                        return

                    bus.call_sync(BUS, path, DEV_IFACE, 'Claim', GLib.Variant('(s)', ('',)),
                                  None, Gio.DBusCallFlags.NONE, 3000, None)
                    with self._lock:
                        if self._closed or self._sleeping or self._gen != gen:
                            try:
                                bus.call_sync(BUS, path, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                            except GLib.Error:
                                pass
                            return
                        self._bus, self._path, self._claimed = bus, path, True
                        self._sub = bus.signal_subscribe(BUS, DEV_IFACE, 'VerifyStatus', path, None,
                                                         Gio.DBusSignalFlags.NONE, self._on_signal, gen)
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'VerifyStart', GLib.Variant('(s)', ('any',)),
                                      None, Gio.DBusCallFlags.NONE, 3000, None)
                    except GLib.Error:
                        with self._lock:
                            self._pause_device_locked()
                        raise

                    with self._lock:
                        if self._closed or self._sleeping or self._gen != gen:
                            self._pause_device_locked()
                            return
                        self._verifying = True
                    self._emit_state('ready', '轻触指纹或直接输入密码')
                    return
                except GLib.Error as e:
                    msg = e.message or ''
                    last_err = msg
                    if attempt < len(self._RETRY_BACKOFF):
                        if self._wake_evt.wait(self._RETRY_BACKOFF[attempt]):
                            return
                        continue
                    break

            if not self._still_valid(gen):
                return
            if last_err == 'no-device':
                self._emit_state('unavailable', '')
            elif 'AlreadyInUse' in last_err:
                self._emit_state('error', '指纹设备正被占用')
            else:
                self._emit_state('error', '指纹服务暂时不可用')
        finally:
            with self._lock:
                if self._gen == gen:
                    self._starting = False

    def _on_signal(self, _conn, _sender, _path, _iface, _sig, params, gen):
        with self._lock:
            if self._closed or self._sleeping or self._gen != gen:
                return
        try:
            result, done = params.unpack()
        except Exception:
            return
        if result == 'verify-match':
            self.stop()
            self._emit_match()
            return
        if result == 'verify-no-match':
            with self._lock:
                self._verifying = False
                self._failures += 1
                tries = self._failures
            if tries >= self.max_tries:
                with self._lock:
                    self._locked_out = True
                self.stop()
                self._emit_state('locked-out', '指纹尝试次数过多，请输入密码')
                return
            left = self.max_tries - tries
            self._emit_state('no-match', '指纹不匹配，还可重试 %d 次' % left)
            self._schedule_rearm(gen)
            return
        if result in RETRY_MESSAGES:
            self._emit_state('retry', RETRY_MESSAGES[result])
            if done:
                with self._lock:
                    self._verifying = False
                self._schedule_rearm(gen)
            return
        if result in ('verify-disconnected', 'verify-unknown-error'):
            with self._lock:
                if self._sleeping:
                    self._pause_device_locked()
                    return
                self._disconnects += 1
                can_retry = self.watch_sleep and self._disconnects <= 3
            if can_retry:
                self.restart(delay_ms=900)
            else:
                with self._lock:
                    self._pause_device_locked()
                self._emit_state('error', '指纹传感器已断开，请输入密码')

    def _schedule_rearm(self, gen):
        def trigger():
            with self._lock:
                self._rearm_id = None
                if self._closed or self._sleeping or self._gen != gen:
                    return False
            threading.Thread(target=self._worker_rearm, args=(gen,), daemon=True).start()
            return False

        with self._lock:
            if self._rearm_id is not None:
                GLib.source_remove(self._rearm_id)
            self._rearm_id = GLib.timeout_add(self.retry_delay_ms, trigger)

    def _worker_rearm(self, gen):
        with self._lock:
            if self._closed or self._sleeping or self._gen != gen or not self._bus or not self._path:
                return
            bus, path = self._bus, self._path
        try:
            try:
                bus.call_sync(BUS, path, DEV_IFACE, 'VerifyStop', None, None, Gio.DBusCallFlags.NONE, 1500, None)
            except GLib.Error:
                pass
            if not self._still_valid(gen):
                return
            bus.call_sync(BUS, path, DEV_IFACE, 'VerifyStart', GLib.Variant('(s)', ('any',)), None, Gio.DBusCallFlags.NONE, 3000, None)
            with self._lock:
                self._verifying = True
        except GLib.Error:
            if self.watch_sleep and self._still_valid(gen):
                self.restart(delay_ms=800)
            else:
                with self._lock:
                    self._pause_device_locked()
                self._emit_state('error', '指纹验证已暂停，请输入密码')

    def _pause_device_locked(self):
        bus, path, sub = self._bus, self._path, self._sub
        claimed, verifying = self._claimed, self._verifying
        self._bus = self._path = self._sub = None
        self._claimed = self._verifying = False
        if self._rearm_id is not None:
            try:
                GLib.source_remove(self._rearm_id)
            except Exception:
                pass
            self._rearm_id = None
        if bus and sub is not None:
            try:
                bus.signal_unsubscribe(sub)
            except Exception:
                pass
        if bus and path and (claimed or verifying):
            def release():
                if verifying:
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'VerifyStop', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                    except GLib.Error:
                        pass
                if claimed:
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                    except GLib.Error:
                        pass
            threading.Thread(target=release, daemon=True).start()

    def stop(self):
        with self._lock:
            self._closed = True
            self._sleeping = False
            self._pending = False
            self._gen += 1
            self._wake_evt.set()
            self._pause_device_locked()
            sbus, ssub = self._sleep_bus, self._sleep_sub
            self._sleep_bus = self._sleep_sub = None
        if sbus and ssub is not None:
            try:
                sbus.signal_unsubscribe(ssub)
            except Exception:
                pass


class Enroller:
    """Interactive fingerprint enrollment helper for Desk Settings.

    Callbacks are dispatched onto the GLib main loop via GLib.idle_add:
      on_progress(stage, total, text)
      on_done(ok, text)
    """

    def __init__(self, finger, on_progress, on_done):
        self.finger = finger
        self.on_progress = on_progress
        self.on_done = on_done
        self._lock = threading.Lock()
        self._closed = False
        self._bus = None
        self._path = None
        self._sub = None
        self._claimed = False
        self._enrolling = False
        self._stage = 0
        self._total = 5

    def _emit_progress(self, stage, total, text):
        GLib.idle_add(lambda: (self.on_progress(stage, total, text), False)[1])

    def _emit_done(self, ok, text):
        GLib.idle_add(lambda: (self.on_done(ok, text), False)[1])

    def start(self):
        threading.Thread(target=self._worker_start, daemon=True).start()

    def _worker_start(self):
        try:
            bus = _system_bus()
            path = device_path(bus)
            if not path:
                self._emit_done(False, '未检测到指纹传感器')
                return
            pr = _props(bus, path)
            self._total = max(1, int(pr.get('num-enroll-stages') or 5))
            self._emit_progress(0, self._total, '正在申请指纹权限…')
            bus.call_sync(BUS, path, DEV_IFACE, 'Claim', GLib.Variant('(s)', ('',)), None, Gio.DBusCallFlags.NONE, 120000, None)
            with self._lock:
                if self._closed:
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                    except GLib.Error:
                        pass
                    return
                self._bus, self._path, self._claimed = bus, path, True
                self._sub = bus.signal_subscribe(BUS, DEV_IFACE, 'EnrollStatus', path, None, Gio.DBusSignalFlags.NONE, self._on_signal, None)
            bus.call_sync(BUS, path, DEV_IFACE, 'EnrollStart', GLib.Variant('(s)', (self.finger,)), None, Gio.DBusCallFlags.NONE, 120000, None)
            with self._lock:
                if self._closed:
                    self._cleanup_locked()
                    return
                self._enrolling = True
            self._emit_progress(0, self._total, '请将「%s」轻放在指纹传感器上（0/%d）' % (finger_label(self.finger), self._total))
        except GLib.Error as e:
            self.cancel()
            msg = e.message or ''
            if 'PermissionDenied' in msg or 'NotAuthorized' in msg or 'Cancelled' in msg:
                self._emit_done(False, '认证已取消，未录入指纹')
            elif 'AlreadyInUse' in msg:
                self._emit_done(False, '指纹传感器正被占用，请稍后重试')
            else:
                self._emit_done(False, '无法开始录入：%s' % (msg.splitlines()[0][:60] if msg else '未知错误'))

    def _on_signal(self, _conn, _sender, _path, _iface, _sig, params, _ud):
        with self._lock:
            if self._closed:
                return
        try:
            result, done = params.unpack()
        except Exception:
            return
        if result == 'enroll-stage-passed':
            self._stage += 1
            self._emit_progress(self._stage, self._total, '已采集 %d/%d，请抬起手指微调角度再按' % (self._stage, self._total))
            return
        if result == 'enroll-completed':
            self.cancel()
            self._emit_done(True, '「%s」指纹录入完成' % finger_label(self.finger))
            return
        if result in RETRY_MESSAGES and not done:
            self._emit_progress(self._stage, self._total, '%s（%d/%d）' % (RETRY_MESSAGES[result], self._stage, self._total))
            return
        self.cancel()
        msg = RETRY_MESSAGES.get(result) or ('指纹传感器断开' if result == 'enroll-disconnected' else '指纹录入失败，请重试')
        self._emit_done(False, msg)

    def _cleanup_locked(self):
        bus, path, sub = self._bus, self._path, self._sub
        claimed, enrolling = self._claimed, self._enrolling
        self._bus = self._path = self._sub = None
        self._claimed = self._enrolling = False
        if bus and sub is not None:
            try:
                bus.signal_unsubscribe(sub)
            except Exception:
                pass
        if bus and path and (claimed or enrolling):
            def release():
                if enrolling:
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'EnrollStop', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                    except GLib.Error:
                        pass
                if claimed:
                    try:
                        bus.call_sync(BUS, path, DEV_IFACE, 'Release', None, None, Gio.DBusCallFlags.NONE, 1500, None)
                    except GLib.Error:
                        pass
            threading.Thread(target=release, daemon=True).start()

    def cancel(self):
        with self._lock:
            self._closed = True
            self._cleanup_locked()
