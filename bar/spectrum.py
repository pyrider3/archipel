"""The sound spectrum, from cava. It runs only while something is playing, once for all monitors."""
import os
import subprocess
import tempfile

from gi.repository import GLib

CONFIG = """[general]
bars = %d
framerate = 30
sleep_timer = 1
[input]
method = pipewire
source = auto
[output]
method = raw
raw_target = /dev/stdout
data_format = binary
bit_format = 8bit
channels = mono
[smoothing]
noise_reduction = 60
"""
_users = {}                     # component -> (bands, callback)
_run = dict(proc=None, bands=0, watch=0, conf=None, retry=0.0)


def want(user, bands, callback):
    if bands:
        _users[user] = (bands, callback)
    else:
        _users.pop(user, None)
    need = max((b for b, _ in _users.values()), default=0)
    if _run['proc'] is not None and need != _run['bands']:
        stop()
    if need and _run['proc'] is None and GLib.get_monotonic_time() / 1e6 >= _run['retry']:
        start(need)


def start(bands):
    _run['retry'] = GLib.get_monotonic_time() / 1e6 + 10
    fd, conf = tempfile.mkstemp(prefix='archipel-cava-', dir=os.environ.get('XDG_RUNTIME_DIR'))
    os.write(fd, (CONFIG % bands).encode())
    os.close(fd)
    try:
        proc = subprocess.Popen(['cava', '-p', conf], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:                      # not installed: the capsule simply has no spectrum
        os.unlink(conf)
        return
    os.set_blocking(proc.stdout.fileno(), False)
    _run.update(proc=proc, bands=bands, conf=conf,
                watch=GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, proc.stdout.fileno(),
                                            GLib.IOCondition.IN | GLib.IOCondition.HUP, _ready))


def _ready(fd, _cond):
    n = _run['bands']
    try:
        data = os.read(fd, 65536)
    except BlockingIOError:
        return True
    except OSError:
        data = b''
    if not data:
        _run['watch'] = 0
        stop()
        return False
    if len(data) >= n:
        end = len(data) // n * n
        bands = [round(b / 255, 3) for b in data[end - n:end]]
        for want_n, callback in list(_users.values()):
            callback(bands[:want_n])
    return True


def stop():
    proc = _run['proc']
    if _run['watch']:
        GLib.source_remove(_run['watch'])
    _run.update(proc=None, watch=0, bands=0)
    if proc is not None:
        proc.terminate()
        try:
            proc.wait(1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    if _run['conf']:
        try:
            os.unlink(_run['conf'])
        except OSError:
            pass
        _run['conf'] = None
