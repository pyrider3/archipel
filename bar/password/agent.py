#!/usr/bin/env python3
"""The program polkit asks for an administrator's password. card.py is the window; it is only loaded when needed.

polkitd calls BeginAuthentication over the system bus and waits for the answer. The password goes to polkit's own helper
(PolkitAgent.Session), which checks it with PAM; it is kept nowhere and written nowhere. The helper is started only when a
password has been entered, so that closing the window does not count as a wrong password.
"""
import os
import resource
import sys
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[2] / 'islands/kit/run.py')] + sys.argv,
               dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip()))
os.environ['LD_PRELOAD'] = os.environ.get('LD_PRELOAD', '').replace(_LAYER, '').strip()
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))                 # a crash must not leave a password in a core dump
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(Path(__file__).resolve().parents[2] / 'notifd'), str(Path(__file__).resolve().parents[2] / 'islands/kit')]

import threading  # noqa: E402
import time  # noqa: E402

import gi  # noqa: E402

for _n in ('Polkit', 'PolkitAgent'):
    gi.require_version(_n, '1.0')
from gi.repository import Gio, GLib, Polkit, PolkitAgent  # noqa: E402

import fprint  # noqa: E402

PATH = '/dev/pr/DeskPassword'
XML = '''<node><interface name="org.freedesktop.PolicyKit1.AuthenticationAgent">
<method name="BeginAuthentication"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a{ss}" direction="in"/><arg type="s" direction="in"/><arg type="a(sa{sv})" direction="in"/></method>
<method name="CancelAuthentication"><arg type="s" direction="in"/></method></interface></node>'''
AUTHORITY = ('org.freedesktop.PolicyKit1', '/org/freedesktop/PolicyKit1/Authority', 'org.freedesktop.PolicyKit1.Authority')
CANCELLED = 'org.freedesktop.PolicyKit1.Error.Cancelled'


def _friendly_fp_note(text, is_error=False):
    low = (text or '').lower()
    if any(k in low for k in ('locked', '锁定')):
        return text.strip()
    if any(k in low for k in ('timeout', 'timed out', '超时')):
        return '指纹识别超时，请输入密码'
    if any(k in low for k in ('match', '匹配', 'fail', '失败')):
        return '指纹不匹配，请再试一次或输入密码'
    if any(k in low for k in ('center', '居中', 'retry', 'again', 'swipe', '重试', '再')):
        return '未能清晰识别，请再轻触一次'
    if any(k in low for k in ('place', 'finger', 'reader', 'sensor', '指纹')):
        return '轻触指纹传感器，或直接输入密码'
    return text.strip() if is_error else ''


class Request:
    """One question from polkit, from asking to answering. The window calls submit and cancel."""

    def __init__(self, action, message, details, cookie, uid, done):
        self.action, self.message, self.details, self.cookie, self.uid, self.done = action, message, details, cookie, uid, done
        self.session = self.secret = None
        self.wrong, self.note, self.view = 0, '', None
        self.fprint_pam = (uid == os.getuid()) and fprint.pam_enabled('polkit')
        self.fprint_active = False
        self.awaiting_prompt = False
        self._suppress_cancel = False
        self._blocker = None
        self._gen = 0

    def new_session(self):
        return PolkitAgent.Session.new(Polkit.UnixUser.new(self.uid), self.cookie)

    def _release_blocker(self):
        rel, self._blocker = self._blocker, None
        if rel:
            threading.Thread(target=rel, daemon=True).start()
        return False

    def _start_session(self, fprint_mode=False):
        self._gen += 1
        gen = self._gen
        self.fprint_active = fprint_mode
        self.awaiting_prompt = False
        self._suppress_cancel = False
        self.session = s = self.new_session()
        s.connect('request', lambda _s, p, e, g=gen: self.asked(_s, p, e, g))
        s.connect('show-error', lambda _s, t, g=gen: self.told(_s, t, True, g))
        s.connect('show-info', lambda _s, t, g=gen: self.told(_s, t, False, g))
        s.connect('completed', lambda _s, ok, g=gen: self.completed(_s, ok, g))
        s.initiate()

    def arm_fprint(self):
        """When polkit-1 PAM has pam_fprintd enabled and user has enrolled fingers, start listening immediately."""
        if not self.fprint_pam or self.done is None or self.session is not None:
            return
        gen = self._gen

        def check():
            has_fp = fprint.has_enrolled()
            if not has_fp:
                return

            def begin():
                if self.done is None or self._gen != gen or self.session is not None or self.secret is not None:
                    return False
                self._start_session(fprint_mode=True)
                if self.view:
                    self.view.fprint_state(True, '轻触指纹传感器，或直接输入密码')
                return False

            GLib.idle_add(begin)

        threading.Thread(target=check, daemon=True).start()

    def submit(self, text):
        self.secret, self.note = text, ''
        if self.session is not None and self.awaiting_prompt:
            self.answer()
            return
        # If polkit-1 has pam_fprintd enabled, either we are currently waiting on pam_fprintd
        # or starting a fresh session after a failed password: briefly claim fprintd so
        # pam_fprintd returns PAM_AUTHINFO_UNAVAIL immediately and falls straight to pam_unix.
        if self.fprint_pam:
            old, self.session = self.session, None
            self.fprint_active = False
            self.awaiting_prompt = False
            if old is not None:
                self._suppress_cancel = True
                self._gen += 1
                old.cancel()
            gen = self._gen

            def bypass_and_start():
                rel = None
                for _ in range(6):
                    if self.done is None or self._gen != gen:
                        break
                    rel = fprint.claim_briefly()
                    if rel is not None:
                        break
                    time.sleep(0.06)

                def go():
                    if self.done is None or self._gen != gen:
                        if rel:
                            threading.Thread(target=rel, daemon=True).start()
                        return False
                    self._release_blocker()
                    self._blocker = rel
                    GLib.timeout_add(3000, self._release_blocker)
                    self._start_session(fprint_mode=False)
                    return False

                GLib.idle_add(go)

            threading.Thread(target=bypass_and_start, daemon=True).start()
            return
        self._start_session(fprint_mode=False)

    def answer(self):
        text, self.secret = self.secret, None
        self.awaiting_prompt = False
        self.session.response(text)

    def asked(self, _s, prompt, _echo, gen):
        if gen != self._gen or self.done is None:
            return
        self._release_blocker()
        was_fp = self.fprint_active
        self.fprint_active = False
        self.awaiting_prompt = True
        if self.secret is not None:
            self.answer()
        elif self.view:
            if was_fp:
                self.view.fprint_state(False, self.note or '')
            self.view.ask(prompt.strip().rstrip(':：'))

    def told(self, _s, text, is_error, gen):
        if gen != self._gen or self.done is None:
            return
        raw = (text or '').strip()
        if self.fprint_active:
            msg = _friendly_fp_note(raw, is_error=is_error)
            if is_error:
                self.note = msg or raw
            if msg and self.view:
                self.view.fprint_state(True, msg, is_error=is_error)
        elif raw:
            self.note = raw

    def completed(self, _s, ok, gen):
        if gen != self._gen:
            return
        self._release_blocker()
        self.session = self.secret = None
        self.fprint_active = False
        self.awaiting_prompt = False
        if self.done is None or self._suppress_cancel:
            return
        if ok:
            self.finish(True)
        else:
            self.wrong += 1
            self.view.failed(self.wrong, self.note)

    def cancel(self):
        self._gen += 1
        self._suppress_cancel = True
        self.fprint_active = False
        self.awaiting_prompt = False
        s, self.session, self.secret = self.session, None, None
        if s is not None:
            s.cancel()
        self._release_blocker()
        self.finish(False)

    def finish(self, ok):
        self._release_blocker()
        done, self.done = self.done, None
        if done:
            done(ok)
            self.view and self.view.end(ok)


class Agent:
    def __init__(self):
        self.waiting, self.now, self.card = [], None, None
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], self.call, None, None)
        # polkitd may be restarted: register again whenever it appears
        Gio.bus_watch_name_on_connection(self.bus, AUTHORITY[0], Gio.BusNameWatcherFlags.AUTO_START,
                                         lambda *_: self.register(), None)

    def register(self):
        session = os.environ.get('XDG_SESSION_ID') or self.session_id()
        subject = ('unix-session', {'session-id': GLib.Variant('s', session)})
        lang = os.environ.get('DESK_PASSWORD_LANG', 'zh_CN.UTF-8')
        try:
            self.bus.call_sync(*AUTHORITY, 'RegisterAuthenticationAgent', GLib.Variant('((sa{sv})ss)', (subject, lang, PATH)),
                               None, Gio.DBusCallFlags.NONE, 5000, None)
            print('registered', flush=True)
        except GLib.Error as e:                      # somebody else is this session's agent
            print('not registered: ' + e.message, flush=True)
            sys.exit(3)

    def session_id(self):
        """The graphical session of this user (a user service belongs to none)."""
        path = '/org/freedesktop/login1/user/self'
        v = self.bus.call_sync('org.freedesktop.login1', path, 'org.freedesktop.DBus.Properties', 'Get',
                               GLib.Variant('(ss)', ('org.freedesktop.login1.User', 'Display')), None, Gio.DBusCallFlags.NONE, 3000, None)
        return v.unpack()[0][0]

    def call(self, _bus, sender, _path, _iface, method, params, invocation):
        if sender != self.owner():                   # only polkitd may put up this window
            invocation.return_dbus_error('org.freedesktop.DBus.Error.AccessDenied', 'not polkit')
            return
        if method == 'CancelAuthentication':
            cookie = params.unpack()[0]
            for r in self.waiting + [self.now]:
                if r is not None and r.cookie == cookie:
                    r.cancel()
            invocation.return_value(None)
            return
        action, message, _icon, details, cookie, identities = params.unpack()
        uids = [i[1].get('uid') for i in identities if i[0] == 'unix-user' and isinstance(i[1].get('uid'), int)]
        if not uids:
            invocation.return_dbus_error('org.freedesktop.PolicyKit1.Error.Failed', 'no user to ask')
            return
        uid = os.getuid() if os.getuid() in uids else 0 if 0 in uids else uids[0]
        box = []

        def done(ok):
            if ok:
                invocation.return_value(None)
            else:
                invocation.return_dbus_error(CANCELLED, 'dismissed')
            if box[0] in self.waiting:
                self.waiting.remove(box[0])
            if box[0] is self.now:
                self.now = None
        box.append(Request(action, message, details, cookie, uid, done))
        self.waiting.append(box[0])
        self.next()

    def owner(self):
        try:
            return self.bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner',
                                      GLib.Variant('(s)', (AUTHORITY[0],)), None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
        except GLib.Error:
            return None

    def next(self):
        """Show the oldest question, one at a time."""
        if self.now is None and self.waiting and (self.card is None or not self.card.busy):
            if self.card is None:
                from card import Card
                self.card = Card(lambda: self.next())
            self.now = self.waiting.pop(0)
            try:
                self.card.show(self.now)
            except Exception:
                import traceback
                traceback.print_exc()
                self.now.cancel()                    # never leave polkit waiting for a window that is not there
        return False


if __name__ == '__main__':
    agent = Agent()
    GLib.MainLoop().run()
