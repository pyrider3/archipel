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
sys.path[:0] = [str(HERE), str(Path(__file__).resolve().parents[2] / 'notifd')]

import gi  # noqa: E402

for _n in ('Polkit', 'PolkitAgent'):
    gi.require_version(_n, '1.0')
from gi.repository import Gio, GLib, Polkit, PolkitAgent  # noqa: E402

PATH = '/dev/pr/DeskPassword'
XML = '''<node><interface name="org.freedesktop.PolicyKit1.AuthenticationAgent">
<method name="BeginAuthentication"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a{ss}" direction="in"/><arg type="s" direction="in"/><arg type="a(sa{sv})" direction="in"/></method>
<method name="CancelAuthentication"><arg type="s" direction="in"/></method></interface></node>'''
AUTHORITY = ('org.freedesktop.PolicyKit1', '/org/freedesktop/PolicyKit1/Authority', 'org.freedesktop.PolicyKit1.Authority')
CANCELLED = 'org.freedesktop.PolicyKit1.Error.Cancelled'


class Request:
    """One question from polkit, from asking to answering. The window calls submit and cancel."""

    def __init__(self, action, message, details, cookie, uid, done):
        self.action, self.message, self.details, self.cookie, self.uid, self.done = action, message, details, cookie, uid, done
        self.session = self.secret = None
        self.wrong, self.note, self.view = 0, '', None

    def new_session(self):
        return PolkitAgent.Session.new(Polkit.UnixUser.new(self.uid), self.cookie)

    def submit(self, text):
        self.secret, self.note = text, ''
        if self.session is not None:             # the helper has asked something more
            self.answer()
            return
        self.session = s = self.new_session()
        s.connect('request', self.asked)
        s.connect('show-error', self.told)
        s.connect('show-info', self.told)
        s.connect('completed', self.completed)
        s.initiate()

    def answer(self):
        text, self.secret = self.secret, None
        self.session.response(text)

    def asked(self, _s, prompt, _echo):
        if self.secret is not None:
            self.answer()
        else:
            self.view.ask(prompt.strip().rstrip(':：'))

    def told(self, _s, text):
        self.note = text.strip()

    def completed(self, _s, ok):
        self.session = self.secret = None
        if self.done is None:
            return
        if ok:
            self.finish(True)
        else:
            self.wrong += 1
            self.view.failed(self.wrong, self.note)

    def cancel(self):
        s, self.session, self.secret = self.session, None, None
        if s is not None:
            s.cancel()
        self.finish(False)

    def finish(self, ok):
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
