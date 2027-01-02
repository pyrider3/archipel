"""What a bar component can do. A component draws itself, or (CanvasComponent) shows the stream of a canvas process."""
import json
import os
import subprocess
import time
from pathlib import Path

from gi.repository import GLib, Gsk

from draw import rect
from settings import HERE, STATE, read_json
from live import vol
from stream import Stream

PLUGINS = HERE.parent / 'islands'
_HOST_ARGV = ('python3', str(PLUGINS / 'host.py'))
_GL_HOST_ARGV = ('python3', str(PLUGINS / 'gl_host.py'))
_HOSTED_ISLANDS = frozenset({
    'clock_island.py', 'notion_island.py', 'media_island.py',
    'tray_island.py', 'status_island.py', 'grok_island.py', 'notifd.py', 'control_island.py',
})
_children = []
_spawned = {}                 # argv -> monotonic time of the last start, shared by all monitors


def lock_held(name):
    """True while `RUN/<name>.lock` is held by a running process."""
    import fcntl
    run = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel'
    try:
        with open(run / (name + '.lock'), 'a') as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def host_running(name='host'):
    """True when the unified island host is active or was spawned within the last 8 s."""
    argv = _GL_HOST_ARGV if name == 'gl_host' else _HOST_ARGV
    return lock_held(name) or (time.monotonic() - _spawned.get(argv, -1e9) < 8.0)


def ensure_host(name='host'):
    """Start the unified Cairo (`host`) or hardware-GL (`gl_host`) island host if not running."""
    argv = _GL_HOST_ARGV if name == 'gl_host' else _HOST_ARGV
    if not host_running(name):
        spawn_once(list(argv), 8)


def ensure_island(bar_host, script_path, gap=6):
    """Ensure a bar island is running: hosted inside islands/host.py when Archipel runs alone, standalone otherwise."""
    p = Path(script_path)
    if p.name in _HOSTED_ISLANDS and not getattr(bar_host, 'other_shell', False):
        if not getattr(bar_host, 'known', False):
            return                               # wait one tick for other_shell probe so we don't race-spawn standalone
        ensure_host('host')
        return
    spawn_once(['python3', p], gap)


def toggle_control(output=None):
    """Toggle the Archipel Control Center (速控中心) asynchronously without blocking the bar."""
    import socket
    import threading
    run = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel'
    payload = (json.dumps(dict(toggle=True, output=output or ''), ensure_ascii=False) + '\n').encode()

    def work():
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(0.4)
                s.connect(str(run / 'control.sock'))
                s.sendall(payload)
            return
        except OSError:
            pass
        # Try asking host.py to ensure the control slot, else fall back to standalone
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(0.6)
                s.connect(str(run / 'host.sock'))
                s.sendall(b'{"cmd":"ensure","name":"control"}\n')
                s.makefile().readline()
        except OSError:
            spawn_once(['python3', PLUGINS / 'control/control_island.py'], 4)
        for _ in range(25):
            time.sleep(0.05)
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(0.4)
                    s.connect(str(run / 'control.sock'))
                    s.sendall(payload)
                return
            except OSError:
                pass

    threading.Thread(target=work, daemon=True).start()


def spawn(argv):
    """Start a program on its own."""
    _children[:] = [p for p in _children if p.poll() is None]        # collect the ones that ended
    try:
        _children.append(subprocess.Popen([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, start_new_session=True))
    except OSError as e:
        print('archipel: cannot start %s: %s' % (argv[0], e), flush=True)


def spawn_once(argv, gap):
    """Start it unless that was tried less than `gap` seconds ago."""
    key, now = tuple(str(a) for a in argv), time.monotonic()
    if now - _spawned.get(key, -1e9) >= gap:
        _spawned[key] = now
        spawn(argv)


def write_json(path, value):
    """In place, like the widgets did: the readers keep the last good value if they catch it half-written."""
    try:
        path.write_text(json.dumps(value, ensure_ascii=False))
    except OSError:
        pass


def command_file(path, value):
    """A command for an island: whole or not at all, because it is only read once."""
    tmp = path.with_name('%s.%d.tmp' % (path.name, os.getpid()))
    try:
        tmp.write_text(json.dumps(dict(seq=int(time.time() * 1000), **value), ensure_ascii=False))
        os.replace(tmp, path)
    except OSError:
        pass


class Component:
    plugin = plugin_id = widget = None       # directory in islands/, and the names of its options in settings.json
    capsule = True
    padding = None                           # None: the bar's capsule_padding

    def __init__(self, name, bar):
        self.name, self.bar = name, bar
        self.x = self.w = 0.0                # content box on the bar, set by the layout
        self.hovered = False
        self.load_options()

    @property
    def dir(self):
        return PLUGINS / self.plugin

    def load_options(self):
        self.opts = self.bar.settings.options(self.name, self.dir if self.plugin else None, self.plugin_id, self.widget)

    def num(self, key, default, lo=-1e9, hi=1e9):
        try:
            v = float(self.opts.get(key, default))
        except (TypeError, ValueError):
            v = default
        return max(lo, min(hi, v))

    @property
    def colors(self):
        return self.bar.settings.colors

    def changed(self):
        """The options or colours changed."""
        self.load_options()

    def width(self):
        return 0

    def draw(self, snap, x, y, h):
        pass

    def tick(self, now):
        """About four times a second."""

    def streams(self):
        return ()

    def tooltip(self):
        return ''

    # pointer: x, y are 0..1 inside the content box
    def move(self, x, y):
        self.hovered = True

    def leave(self):
        self.hovered = False

    def near(self, on):
        """The pointer has come or gone: a click may follow."""

    def click(self, button, x, y):
        pass

    def scroll(self, steps, axis, starts):
        pass

    def stop(self):
        for s in self.streams():
            s.close()


class CanvasComponent(Component):
    """Shows a canvas process and keeps it and its island running."""
    state = None                             # directory name in ~/.local/state
    canvas = island = None                   # script names in the plugin directory
    sock, status_file, alive_file = 'canvas.sock', 'status.json', 'island-alive.json'
    straight = calm = False
    zoom = 1.0

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.path = self.state_dir()
        self.path.mkdir(parents=True, exist_ok=True)
        self.stream = Stream(self.path / self.sock, bar.frame, self.straight, self.calm)
        self.status = {}
        self.next_check = 0.0
        self.lost = None                     # since when there is no connection to the canvas
        self.input, self.dirty, self.last_sent = {}, False, 0.0

    def state_dir(self):
        return STATE / self.state

    def streams(self):
        return (self.stream,)

    def width(self):
        return self.stream.width * self.zoom

    def draw(self, snap, x, y, h):
        t = self.stream.texture
        if t is not None:
            hh = self.stream.height * self.zoom
            k = getattr(self.bar, 'scale', 1.0)                # whole pixels: the picture is shown dot for dot
            box = rect(x, round((y + (h - hh) / 2) * k) / k, self.width(), hh)
            snap.append_texture(t, box)                        # append_scaled_texture would blur it: GTK shrinks it first

    def canvas_argv(self):
        return ['python3', self.dir / self.canvas]

    def tick(self, now):
        self.stream.poll()
        if now < self.next_check:
            return
        self.next_check = now + 1.0
        wall = time.time()
        self.status = read_json(vol(self.path / self.status_file))
        self.lost = None if self.stream.sock is not None else self.lost or now
        gone = self.lost is not None and now - self.lost >= 1      # it ended just now: its status still looks fresh
        if self.canvas and (gone or wall - self.number(self.status.get('updated')) > 3):
            spawn_once(self.canvas_argv(), 5)
        if self.island and wall - self.number(read_json(vol(self.path / self.alive_file)).get('t')) > 4:
            ensure_island(self.bar.host, self.dir / self.island, 6)

    @staticmethod
    def number(v):
        return v if isinstance(v, (int, float)) else 0

    def tooltip(self):
        self.status = read_json(vol(self.path / self.status_file)) or self.status
        return str(self.status.get('tooltip') or '')

    # --- what the canvas needs to know (input.json); pointer moves are merged to one write per frame
    def send(self, **values):
        self.input.update(values)
        if not self.dirty:
            self.dirty = True
            GLib.timeout_add(max(0, int(14 - (time.monotonic() - self.last_sent) * 1000)), self.flush)

    def near(self, on):
        write_json(vol(self.path / 'near.json'), dict(on=on, t=time.time()))         # the island gets ready (gfx.warm_on)

    def flush(self):
        self.dirty, self.last_sent = False, time.monotonic()
        write_json(vol(self.path / 'input.json'), self.input)
        self.stream.poke()
        return False

    def command(self, cmd, **more):
        command_file(self.path / 'island-cmd.json', dict(cmd=cmd, **more))
