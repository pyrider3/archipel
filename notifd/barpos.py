"""Find a bar widget on screen by looking for the marker pixels its canvas draws (no API gives widget positions)."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / 'islands/kit'))
from live import niri  # noqa: E402



_bar = {'t': -1e9, 'info': (None, 1755.0, 0, 0)}


def _bar_area():
    """(output, logical width, x, y) of the bar's monitor; asked again every 30 s at most."""
    if time.monotonic() - _bar['t'] > 30:
        name, lw, _ = screen_info()
        x = y = 0
        try:
            out = niri('Outputs') or {}
            lg = (out.get(name) or {}).get('logical') or {}
            x, y = int(lg.get('x') or 0), int(lg.get('y') or 0)
        except (OSError, ValueError, subprocess.SubprocessError, AttributeError, TypeError):
            pass
        _bar.update(t=time.monotonic(), info=(name, lw, x, y))
    return _bar['info']


def screen_info():
    """(output name, logical width, scale) of the bar's monitor."""
    try:
        out = niri('Outputs') or {}
        items = out.items() if isinstance(out, dict) else [(o.get('name'), o) for o in out]
        for name, o in items:
            lg = o.get('logical') or {}
            if lg.get('width'):
                return name, float(lg['width']), float(lg.get('scale') or 1.0)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError, TypeError):
        pass
    return None, 1755.0, 1.75


def ask_bar(rgb, min_run, vchecks):
    """The same answer from the bar, which knows where it put things. False: it does not see it, None: it does not run."""
    return _tell('find %d %d %d %d %s' % (*rgb[:3], min_run, ','.join(str(v) for v in vchecks)))


def component(name):
    """(left, right, width of the bar) of a component of the bar, or None."""
    return _tell('where ' + name)


def words(name, part=''):
    """(left, right, width of the bar) of a word on the bar, or None if the bar shows capsules (bar.face in the settings)."""
    return _tell(('words %s %s' % (name, part)).strip()) or None


def _tell(question):
    path = os.path.join(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid()), 'archipel/ctl.sock')
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(.25)
            s.connect(path)
            s.sendall((question + '\n').encode())
            r = json.loads(s.makefile().readline())
        return (r['left'], r['right'], float(r['width'])) if r.get('left') is not None else False
    except (OSError, ValueError, KeyError, TypeError):
        return None


def find_marker(rgb, min_run=3, vchecks=(2, 4), timeout=10):
    """Find a solid block of exactly this colour in a screenshot of the bar.

    The bar canvases draw part of their own icon in a colour that differs from the icon's visible colour by 1/255 in
    one channel, so the marker is invisible but exact. Returns (left, right, screen logical width) in layout px.
    Only the bar's strip is captured (tens of ms), so an island can ask right before it opens.
    """
    found = ask_bar(rgb, min_run, vchecks)
    if found is not None:                     # the bar runs: when it does not see it, neither does a screenshot
        return found or None
    return find_on_screen(rgb, min_run, vchecks, timeout)


def find_on_screen(rgb, min_run=3, vchecks=(2, 4), timeout=10):
    """The answer from a screenshot of the bar (tens of ms), for when the bar is not running."""
    _, lw, ox, oy = _bar_area()
    px = bytes(rgb[:3])
    pattern = px * min_run
    gw = int(lw) // 4 * 4                     # multiples of 4 are whole pixels at every quarter scale: colours stay exact
    try:
        ppm = subprocess.check_output(['grim', '-t', 'ppm', '-g', '%d,%d %dx40' % (ox, oy, gw), '-'],
                                      timeout=timeout, stderr=subprocess.DEVNULL)
        magic, size, _, data = ppm.split(b'\n', 3)
        w, rows = (int(v) for v in size.split())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if magic != b'P6' or len(data) < w * rows * 3:
        return None
    scale, stride, run = w / gw, w * 3, 3 * min_run
    for y in range(rows):
        row = data[y * stride:(y + 1) * stride]
        at = row.find(pattern)
        while at >= 0:
            if at % 3 == 0 and all(y + dy < rows and data[(y + dy) * stride + at:(y + dy) * stride + at + run] == pattern
                                   for dy in vchecks):
                end = at + run
                while row[end:end + 3] == px:
                    end += 3
                return at / 3 / scale, end / 3 / scale, lw
            at = row.find(pattern, at + 1)
    return None
