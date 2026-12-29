"""What the newer islands share: starting up, layer windows, a message socket, frames."""
import fcntl
import json
import os
import sys
import time
import traceback
from pathlib import Path

import desk

desk.adopt()

ROOT = Path(__file__).resolve().parents[2]
_LAYER = '/usr/lib/libgtk4-layer-shell.so'


def start():
    """Call before importing gi: the layer-shell library has to be loaded first of all."""
    if 'gi.repository.Gtk4LayerShell' in sys.modules:
        return
    if _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
        env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
        env.setdefault('GSK_RENDERER', 'gl')
        os.execvpe(sys.executable, [sys.executable, str(ROOT / 'islands/kit/run.py')] + sys.argv, env)
    os.environ['LD_PRELOAD'] = os.environ.get('LD_PRELOAD', '').replace(_LAYER, '').strip()
    sys.path.insert(0, str(ROOT / 'notifd'))
    import gi
    for n, v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Gsk', '4.0'), ('Graphene', '1.0'), ('Gtk4LayerShell', '1.0')):
        gi.require_version(n, v)
    from gi.repository import Gtk4LayerShell  # noqa: F401  (marks layer-shell loaded so hosted islands never re-exec)


RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel'
STORE = Path.home() / '.config/archipel/settings.json'
_store = {'mt': None, 'data': {}}


def option(path, default):
    """A value from settings.json, such as option('dock.size', 46). Read again when the file changes."""
    try:
        mt = STORE.stat().st_mtime_ns
        if mt != _store['mt']:
            _store.update(data=json.loads(STORE.read_text()), mt=mt)
    except (OSError, ValueError):
        pass
    d = _store['data']
    for k in path.split('.'):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d if isinstance(d, type(default)) or isinstance(default, float) and isinstance(d, int) else default


def report(name):
    try:
        (RUN / (name + '-error.txt')).write_text(traceback.format_exc())
    except OSError:
        pass


def only_one(name):
    """The lock that keeps a second copy from starting, or None if there is one."""
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    f = open(RUN / (name + '.lock'), 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return None
    return f


def run_app(name, make):
    from gi.repository import Gio, Gtk
    lock = only_one(name)
    if lock is None:
        return
    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    keep = []
    app.connect('activate', lambda a: (a.hold(), keep.append(make(a))) if not keep else None)
    app.run([])


_css_seen = set()


def css(text):
    if text in _css_seen:
        return
    from gi.repository import Gdk, Gtk
    disp = Gdk.Display.get_default()
    if disp is None:
        return
    _css_seen.add(text)
    p = Gtk.CssProvider()
    p.load_from_string(text)
    Gtk.StyleContext.add_provider_for_display(disp, p, Gtk.STYLE_PROVIDER_PRIORITY_USER)


def layer(app, name, edges='', level='OVERLAY', keys='NONE', zone=-1, clicks=False):
    """A layer-shell window. edges: some of t, b, l, r. clicks: an invisible window that has to get clicks."""
    from gi.repository import Gtk
    from gi.repository import Gtk4LayerShell as LS
    css('window.kit { background: transparent; } window.kit-clicks { background: rgba(0,0,0,.004); }')
    real_app = getattr(app, '_real', app)
    w = Gtk.Window(application=real_app, decorated=False)
    if hasattr(app, '_track_win'):
        app._track_win(w)
    w.add_css_class('kit-clicks' if clicks else 'kit')
    LS.init_for_window(w)
    LS.set_layer(w, getattr(LS.Layer, level))
    LS.set_namespace(w, name)
    for k, e in (('t', LS.Edge.TOP), ('b', LS.Edge.BOTTOM), ('l', LS.Edge.LEFT), ('r', LS.Edge.RIGHT)):
        if k in edges:
            LS.set_anchor(w, e, True)
    LS.set_exclusive_zone(w, zone)
    LS.set_keyboard_mode(w, getattr(LS.KeyboardMode, keys))
    return w


def region(window, *rects):
    """Where the window takes the pointer; nothing given: nowhere."""
    import cairo
    s = window.get_surface()
    if s is not None:
        s.set_input_region(cairo.Region([cairo.RectangleInt(*(int(v) for v in r)) for r in rects]))


class Listener:
    """Hands every JSON line that arrives on RUN/<name>.sock to `heard`."""

    def __init__(self, name, heard):
        from gi.repository import Gio
        path = RUN / (name + '.sock')
        path.unlink(missing_ok=True)
        self.name, self.heard, self.path = name, heard, path
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(str(path)), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self.incoming)
        self.service.start()

    def close(self):
        try:
            self.service.stop()
            self.service.close()
        except Exception:
            pass
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def incoming(self, _service, conn, _source):
        from gi.repository import Gio, GLib

        def got(stream, result):
            try:
                self.heard(json.loads(stream.read_line_finish_utf8(result)[0] or '{}'))
                conn.close(None)
            except Exception:
                report(self.name)
        Gio.DataInputStream.new(conn.get_input_stream()).read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True


def tell(name, message, script=None, wait=4.0):
    """Send a message to an island; start `script` first if it is not there. For programs without a main loop."""
    import socket
    import subprocess
    end, begun = time.monotonic() + wait, False
    while True:
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(.5)
                s.connect(str(RUN / (name + '.sock')))
                s.sendall((json.dumps(message, ensure_ascii=False) + '\n').encode())
            return True
        except OSError:
            if script is None or time.monotonic() > end:
                return False
            if not begun:
                begun = True
                subprocess.Popen(['python3', str(script)], start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(.03)


class Frames:
    """Calls step(dt) for every picture while it returns True, then stops until wake() is called again."""

    def __init__(self, widget, step, calm=lambda: 0):
        self.widget, self.step, self.calm = widget, step, calm
        self.id, self.last = 0, None

    def wake(self):
        if not self.id:
            self.last = None
            self.id = self.widget.add_tick_callback(self.tick)

    def tick(self, _w, clock):
        now = clock.get_frame_time() / 1e6
        if self.last is not None and now - self.last < self.calm():
            return True
        dt = min(.05, now - self.last) if self.last is not None else 1 / 60
        self.last = now
        if self.step(dt):
            return True
        self.id = 0
        return False
