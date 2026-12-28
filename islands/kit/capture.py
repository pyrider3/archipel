"""A picture of a monitor, pixel for pixel, straight from the compositor (wlr-screencopy).

grim resamples at fractional scales: it takes the rounded logical size times the scale, which is a pixel off, and the
whole picture gets a little soft.
"""
import contextlib
import json
import mmap
import os
import re
import socket
import struct
import time
from pathlib import Path

import cairo

import desk

SWAP = {0x34324258, 0x34324241}              # XB24, AB24: red and blue the other way round
PLAIN = {0, 1}                               # ARGB8888, XRGB8888


def _text(t):
    b = t.encode() + b'\0'
    return struct.pack('<I', len(b)) + b + b'\0' * (-len(b) % 4)


def output(name, cursor=False, wait=3.0):
    """A cairo surface of the monitor called `name`, or None when it cannot be had this way."""
    display = os.environ.get('WAYLAND_DISPLAY') or 'wayland-0'
    path = display if display.startswith('/') else os.path.join(os.environ.get('XDG_RUNTIME_DIR', ''), display)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    s.settimeout(wait)
    fd = mem = None
    try:
        s.connect(path)
        buf = b''

        def ask(obj, op, body=b'', fds=()):
            socket.send_fds(s, [struct.pack('<IHH', obj, op, 8 + len(body)) + body], fds)

        def events():
            nonlocal buf
            while True:
                while len(buf) >= 8:
                    obj, op, n = struct.unpack('<IHH', buf[:8])
                    if len(buf) < n:
                        break
                    body, buf = buf[8:n], buf[n:]
                    if obj == 1 and op == 0:
                        raise OSError('protocol error')
                    yield obj, op, body
                more = s.recv(65536)
                if not more:
                    raise OSError('closed')
                buf += more

        ask(1, 1, struct.pack('<I', 2))                                  # get_registry
        ask(1, 0, struct.pack('<I', 3))                                  # sync
        found, outs, stream = {}, {}, events()
        for obj, op, body in stream:
            if obj == 2 and op == 0:
                n, size = struct.unpack_from('<II', body)
                kind = body[8:7 + size].decode()
                version = struct.unpack_from('<I', body, 8 + (size + 3) // 4 * 4)[0]
                if kind == 'wl_output' and version >= 4:
                    outs[10 + len(outs)] = n
                found[kind] = n
            elif obj == 3:
                break

        def bind(kind, version, new):
            ask(2, 0, struct.pack('<I', outs[new] if kind == 'wl_output' else found[kind]) + _text(kind) + struct.pack('<II', version, new))
        bind('wl_shm', 1, 4)
        bind('zwlr_screencopy_manager_v1', 1, 5)
        # new ids have to follow each other without a gap
        ids = {}
        for k, old in enumerate(list(outs)):
            ids[6 + k] = outs[old]
        outs = ids
        for new in outs:
            bind('wl_output', 4, new)
        top = 6 + len(outs)
        ask(1, 0, struct.pack('<I', top))
        mine = None
        for obj, op, body in stream:
            if obj in outs and op == 4:                                  # name
                if body[4:3 + struct.unpack_from('<I', body)[0]].decode() == name:
                    mine = obj
            elif obj == top:
                break
        if mine is None:
            return None
        frame, pool, buffer = top + 1, top + 2, top + 3
        ask(5, 0, struct.pack('<IiI', frame, int(cursor), mine))
        flip = False
        for obj, op, body in stream:
            if obj != frame:
                continue
            if op == 0:                                                  # buffer: what the picture is like
                form, w, h, stride = struct.unpack('<IIII', body)
                if form not in SWAP | PLAIN or fd is not None:
                    return None
                fd = os.memfd_create('archipel-shot', os.MFD_CLOEXEC)
                os.ftruncate(fd, stride * h)
                mem = mmap.mmap(fd, stride * h)
                ask(4, 0, struct.pack('<Ii', pool, stride * h), [fd])
                ask(pool, 0, struct.pack('<IiiiiI', buffer, 0, w, h, stride, form))
                ask(frame, 0, struct.pack('<I', buffer))                 # copy
            elif op == 1:
                flip = bool(struct.unpack('<I', body)[0] & 1)
            elif op == 2:
                break
            elif op == 3:
                return None
        import numpy as np
        a = np.frombuffer(mem, np.uint8).reshape(h, stride)[:, :w * 4].reshape(h, w, 4)
        a = (a[::-1] if flip else a).copy()
        if form in SWAP:
            a = a[..., [2, 1, 0, 3]]
        a[..., 3] = 255
        shot = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        np.frombuffer(shot.get_data(), np.uint8).reshape(h, shot.get_stride())[:, :w * 4] = a.reshape(h, w * 4)
        shot.mark_dirty()
        return shot
    except (OSError, KeyError, struct.error, ValueError, ImportError):
        return None
    finally:
        s.close()
        if fd is not None:
            os.close(fd)


# ------------------------------------------------------------------ with the islands
# niri keeps the islands out of captures (niri/archipel.kdl). For a screenshot a second rule lets them in, only as long as
# it takes: later rules win, and "screencast" still keeps them out of recordings. The password card is never let in.
RULES = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'niri'
SHOT = RULES / 'archipel-shot.kdl'
EVERY = '^(clock|media|notion|status|tray|grok|menu|osd|dock|launcher)-island$|^ruler-panel$|^desk-settings$'
HIDE = RULES / 'archipel-hide.kdl'                          # there while the islands of the bar are kept out too


def islands():
    """Which ones are kept out of captures now."""
    try:
        of_bar = 'clock|media|notion|status|tray|grok|' if HIDE.exists() or HIDE.name not in (RULES / 'archipel.kdl').read_text() else ''
    except OSError:
        of_bar = ''
    return '^((%smenu|osd|dock|launcher)-island|ruler-panel|desk-settings)$' % of_bar


UMBRIEL = desk.CONF / 'archipel-shot.toml'               # the same for Umbriel, see umbriel/archipel.toml
HYPR_SHOT = desk.HYPR_CONF / 'archipel-shot.lua'         # the same for Hyprland, see hyprland/archipel.lua
_last = [-9.0]                                             # when the islands were hidden again


def _tell(what):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(1)
        s.connect(os.environ['NIRI_SOCKET'])
        s.sendall((json.dumps(what) + '\n').encode())
        return json.loads(s.makefile().readline())


def _reload(wait=0.0):
    """Have niri read its settings again. True if they were in use within `wait` seconds."""
    order = {'Action': {'LoadConfigFile': {'path': None}}}
    if not wait:
        _tell(order)
        return True
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(wait)
        s.connect(os.environ['NIRI_SOCKET'])
        s.sendall(b'"EventStream"\n')
        lines, till, seen = s.makefile(), time.monotonic() + wait, 0
        while time.monotonic() < till:
            event = json.loads(lines.readline())
            if 'ConfigLoaded' in event:
                # The first one tells how things are. The second may be of a reading that began before our change (niri
                # also looks by itself, twice a second). The third began after that one: it is ours.
                seen += 1
                if seen == 3:
                    return not event['ConfigLoaded']['failed']
                _tell(order)
    return False


@contextlib.contextmanager
def with_islands():
    """While this lasts, captures show the islands that are open. Costs nothing when there are none."""
    changed = False
    if desk.hyprland():
        try:
            if desk.ruled() and any(re.match(EVERY, x['namespace']) for x in _tell('Layers')['Ok']['Layers']):
                changed = True
                HYPR_SHOT.write_text('-- Only for the moment of a screenshot; may be deleted.\n'
                                     'hl.layer_rule({ name = "archipel-shot-reveal", match = { namespace = "%s" }, no_screen_share = false })\n' % EVERY)
                _tell({'Action': {'LoadConfigFile': {'path': None}}})
                time.sleep(.08)
        except (OSError, KeyError, ValueError, TypeError):
            pass
        try:
            yield
        finally:
            if changed:
                tidy()
        return
    if desk.umbriel():
        try:
            if desk.ruled() and any(re.match(EVERY, x['namespace']) for x in _tell('Layers')['Ok']['Layers']):
                changed = True
                UMBRIEL.write_text('# Only for the moment of a screenshot; may be deleted.\n[[layer_rule]]\nmatch.namespace = "%s"\nblock_capture = false\n' % EVERY)
                _tell({'Action': {'LoadConfigFile': {'path': None}}})
                time.sleep(.05)                            # a picture without them may be under way
        except (OSError, KeyError, ValueError, TypeError):
            pass
        try:
            yield
        finally:
            if changed:
                tidy()
        return
    try:
        layers, hidden = _tell('Layers')['Ok']['Layers'], islands()
        if any(re.match(hidden, x['namespace']) for x in layers) and SHOT.name in (RULES / 'archipel.kdl').read_text():
            changed = True
            time.sleep(max(0.0, min(.8, _last[0] + .8 - time.monotonic())))      # niri may still be reading the last change
            SHOT.write_text('// Only for the moment of a screenshot; may be deleted.\nlayer-rule {\n    match namespace="%s"\n'
                            '    block-out-from "screencast" kind="hide"\n}\n' % hidden)
            _reload(.6)
    except (OSError, KeyError, ValueError, TypeError):
        pass                                               # then without them, as before
    try:
        yield
    finally:
        if changed:
            tidy()


def tidy():
    """Hide the islands again; also at the start, should the last one have been cut short."""
    if desk.hyprland():
        if HYPR_SHOT.exists():
            HYPR_SHOT.unlink(missing_ok=True)
            try:
                _tell({'Action': {'LoadConfigFile': {'path': None}}})
            except (OSError, ValueError):
                pass
        return
    if desk.umbriel():
        if UMBRIEL.exists():
            UMBRIEL.unlink(missing_ok=True)
            try:
                _tell({'Action': {'LoadConfigFile': {'path': None}}})
            except (OSError, ValueError):
                pass
        return
    if SHOT.exists():
        try:
            _last[0] = time.monotonic()
            SHOT.unlink(missing_ok=True)
            _reload()
        except (OSError, KeyError, ValueError):
            pass
