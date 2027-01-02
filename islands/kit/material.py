"""The colours of the Material style: Google's way of making a whole set out of one colour ("tonal spot").

One hue, a few strengths of it, and tones from black (0) to white (100). A tone is the lightness L* of CIE, so what is 40
apart can always be read on each other. No GTK here: the bar, the canvases and gfx all ask this file.
"""
import json
import math
import os
import time
from functools import lru_cache
from pathlib import Path

STYLE_FILE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'desk-style/style.json'
PRIMARY, SECONDARY, NEUTRAL, VARIANT, ERROR = .092, .036, .010, .017, .19         # strengths, as chroma in Oklab


def _linear(v):
    return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4


def _coded(v):
    return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055


def _oklab(rgb):
    r, g, b = (_linear(v) for v in rgb)
    l, m, s = (c ** (1 / 3) for c in (.4122214708 * r + .5363325363 * g + .0514459929 * b, .2119034982 * r + .6806995451 * g + .1073969566 * b,
                                      .0883024619 * r + .2817188376 * g + .6299787005 * b))
    return (.2104542553 * l + .7936177850 * m - .0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s,
            .0259040371 * l + .7827717662 * m - .8086757660 * s)


def _from_oklab(L, a, b):
    l, m, s = ((L + .3963377774 * a + .2158037573 * b) ** 3, (L - .1055613458 * a - .0638541728 * b) ** 3, (L - .0894841775 * a - 1.2914855480 * b) ** 3)
    return (4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s,
            -.0041960863 * l - .7034186147 * m + 1.7076147010 * s)


def hue(rgb):
    """(hue, strength)"""
    _L, a, b = _oklab(rgb)
    return math.atan2(b, a), math.hypot(a, b)


@lru_cache(600)
def tone(h, chroma, t):
    """The colour of this hue and tone, as strong as asked for or as the screen can show it."""
    if t >= 100:
        return 1.0, 1.0, 1.0
    light = ((t + 16) / 116) ** 3 if t > 8 else t / 903.3           # the luminance of that tone
    for _ in range(40):
        lo, hi = 0.0, 1.0
        for _ in range(22):
            L = (lo + hi) / 2
            c = _from_oklab(L, chroma * math.cos(h), chroma * math.sin(h))
            lo, hi = (L, hi) if .2126 * c[0] + .7152 * c[1] + .0722 * c[2] < light else (lo, L)
        if min(c) > -.0015 and max(c) < 1.0015:
            break
        chroma *= .92
    return tuple(_coded(min(1, max(0, v))) for v in c)


@lru_cache(32)
def roles(accent, dark):
    """The set of colours for one accent (r, g, b). Names as in Material 3; `card` and `button` say where we use them."""
    h, strong = hue(accent)
    k = min(1, strong / .04)                                        # a grey accent makes a grey set
    p, s, n, v = (lambda t, c=c * k: tone(h, c, t) for c in (PRIMARY, SECONDARY, NEUTRAL, VARIANT))
    e = lambda t: tone(.45, ERROR, t)
    if dark:
        return dict(dark=True, primary=p(80), on_primary=p(20), primary_container=p(30), on_primary_container=p(90), button=s(30), on_button=s(90),
                    surface=n(6), panel=n(12), card=n(19), high=n(17), top=n(24), track=v(30), text=n(90), quiet=v(80), outline=v(60), error=e(80), on_error=e(20))
    return dict(dark=False, primary=p(40), on_primary=p(100), primary_container=p(90), on_primary_container=p(30), button=s(90), on_button=s(20),
                surface=n(98), panel=n(94), card=n(99), high=n(96), top=n(90), track=s(86), text=n(10), quiet=v(30), outline=v(50), error=e(40), on_error=e(100))


def on(rgb):
    """What can be read on this colour: white, or a dark tone of the same hue."""
    y = .2126 * _linear(rgb[0]) + .7152 * _linear(rgb[1]) + .0722 * _linear(rgb[2])
    if y < .30:
        return 1.0, 1.0, 1.0
    h, c = hue(rgb)
    return tone(round(h, 2), round(min(c, .09), 3), 15)


@lru_cache(200)
def container(rgb, dark):
    """(a quiet ground of the hue of rgb, the words on it, rgb itself as words on a panel)"""
    h, c = hue(rgb)
    c = min(c, PRIMARY)
    return tone(h, c, 30 if dark else 90), tone(h, c, 90 if dark else 20), tone(h, min(hue(rgb)[1], .15), 80 if dark else 40)


_seen = dict(at=-9.0, mt=None, d={}, gio=None, dark=False, col_accent=None)
SETTINGS_FILE = Path.home() / '.config/archipel/settings.json'

PARTS = ('bar', 'bar_islands', 'dock', 'osd', 'launcher', 'switch', 'notif', 'menu')
_PROC_PART = {
    'bar': 'bar',
    'clock_island': 'bar_islands',
    'media_island': 'bar_islands',
    'status_island': 'bar_islands',
    'notion_island': 'bar_islands',
    'tray_island': 'bar_islands',
    'ruler_panel': 'bar_islands',
    'grok_island': 'bar_islands',
    'control_island': 'bar_islands',
    'dock_island': 'dock',
    'osd_island': 'osd',
    'launcher_island': 'launcher',
    'switch_island': 'switch',
    'notifd': 'notif',
    'menu_island': 'menu',
    'card': 'menu',
    'agent': 'menu',
}


def norm_style(v):
    if v == 'glass':
        return 'liquid'
    return v if v in ('black', 'liquid', 'material') else 'black'


def part_for_process(argv0=None):
    import sys
    try:
        return _PROC_PART.get(Path(argv0 if argv0 is not None else sys.argv[0]).stem)
    except (IndexError, TypeError, ValueError):
        return None


def _read_style_dict(force=False):
    now = time.monotonic()
    try:
        mt = STYLE_FILE.stat().st_mtime_ns
    except OSError:
        mt = None
    if force or mt != _seen['mt'] or now - _seen['at'] > 1.0:
        _seen['at'], _seen['mt'] = now, mt
        try:
            d = json.loads(STYLE_FILE.read_text())
            _seen['d'] = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            _seen['d'] = {}
    return _seen['d']


def style_of(part=None, data=None, force=False):
    """Effective material style ('black' | 'liquid' | 'material') for a given area (or current process)."""
    d = data if isinstance(data, dict) else _read_style_dict(force=force)
    base = norm_style(d.get('style', 'black'))
    p = part if part is not None else part_for_process()
    if p:
        parts = d.get('parts')
        if isinstance(parts, dict):
            ov = parts.get(p)
            if ov in ('black', 'liquid', 'glass', 'material'):
                return norm_style(ov)
    return base


def look(part=None):
    """(is the Material style chosen for this area, dark?, the accent chosen in the settings or None)."""
    now = time.monotonic()
    was_at = _seen['at']
    d = _read_style_dict()
    if _seen['at'] != was_at or now - was_at > 1.0:
        try:
            col = json.loads(SETTINGS_FILE.read_text()).get('colors')
            a = col.get('accent') if isinstance(col, dict) else None
            _seen['col_accent'] = a if isinstance(a, str) and a.startswith('#') and len(a) == 7 else None
        except (OSError, ValueError, AttributeError):
            _seen['col_accent'] = None
        mode = d.get('mode')
        _seen['dark'] = mode == 'dark' if mode in ('dark', 'light') else _system_dark()
    own = _seen['col_accent'] or d.get('accent')
    return style_of(part, d) == 'material', _seen['dark'], own if isinstance(own, str) and own.startswith('#') and len(own) == 7 else None


def _system_dark():
    try:
        if _seen['gio'] is None:
            from gi.repository import Gio
            source = Gio.SettingsSchemaSource.get_default()
            known = source and source.lookup('org.gnome.desktop.interface', True)
            _seen['gio'] = Gio.Settings.new('org.gnome.desktop.interface') if known else False
        return bool(_seen['gio']) and _seen['gio'].get_string('color-scheme') == 'prefer-dark'
    except (ImportError, ValueError):
        return False


def from_hex(v):
    return tuple(int(v[i:i + 2], 16) / 255 for i in (1, 3, 5))


def to_hex(rgb):
    return '#%02x%02x%02x' % tuple(round(255 * v) for v in rgb)
