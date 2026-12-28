"""The floating pane below the words: the liquid glass of the islands, drawn by niri itself (niri/glass/niri.patch).

It does not flow by itself, unlike that of an island: it is always there, and would keep the graphics card busy for ever. What
moves behind it still moves in it. Where the compositor cannot draw glass, or another style is chosen, it is a plain pane.
"""
import ctypes as c
import json
import os
from pathlib import Path

from gi.repository import Gdk, Gsk

from draw import point, rect, rgba, rounded
from settings import STATE  # this also makes islands/kit known
import desk  # noqa: E402

LIB = Path(__file__).resolve().parents[1] / 'notifd/lens/lens.so'
STYLE = STATE / 'desk-style/style.json'
BEND, BAND, SOFT = (16.0, 6.0), (46.0, 40.0), .8     # how far the edge looks out, how deep that reaches in, softness
# light broken by the edge of the glass, from left to right
SHINE = ((0, '#8fd8ff'), (.16, '#ff7ac8'), (.34, '#8f8bff'), (.52, '#6ff0e0'), (.70, '#ffd27a'), (.85, '#ff7ac8'), (1, '#8fd8ff'))
_lib = {}


def glass():
    """The helper library, or None if this compositor has no glass."""
    if 'lib' not in _lib:
        _lib['lib'] = None
        try:
            lib, gtk, v = c.CDLL(str(LIB)), c.CDLL('libgtk-4.so.1'), c.POINTER(c.c_double)
            of = gtk.gdk_wayland_display_get_wl_display
            of.argtypes, of.restype = (c.c_void_p,), c.c_void_p
            lib.lens_new.restype, lib.lens_start.argtypes, lib.lens_unset.argtypes = c.c_void_p, (c.c_void_p,), (c.c_void_p,)
            lib.lens_tune.argtypes = (c.c_void_p, v)
            lib.lens_set.argtypes = (c.c_void_p, c.c_void_p, v, c.c_double, c.c_int, c.c_int)
            _lib['can'] = lib.lens_start(of(hash(Gdk.Display.get_default())))
            if hasattr(lib, 'lens_shape'):
                lib.lens_shape.argtypes = (c.c_void_p, c.c_int, c.c_int, v)
                lib.lens_lend.argtypes = (c.c_void_p, c.c_int)
            else:
                _lib['can'] = min(4, _lib['can'])
            if _lib['can'] > 1:
                _lib['lib'] = lib
        except (OSError, AttributeError):
            pass
    return _lib['lib']


MELTING = ('light', 'dark', 'black', 'white')              # what niri can melt together (settings.glass)


# how much a body hides that no compositor makes glass of: less where at least the frost behind it is (umbriel/archipel.toml, hyprland/archipel.lua)
VEIL = .62 if desk.foreign() and desk.ruled() else .88


def clay(kind):
    """What such a body is made of: (light?, how much of what is behind it is hidden, light on its edge, its character).
    black/white hide everything and bend nothing: the bar and the islands lay their own colour over them,
    so that only the necks between them are of niri's."""
    if kind == 'black':
        return 0.0, 1.0, 0.0, (0.0, 0.0, 1.0, 1.0, 0.0, 0.0, .87, .8)
    if kind == 'white':
        return 1.0, 1.0, 0.0, (0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0, .8)
    light = kind == 'light'
    return float(light), .72, 1.0 if light else .55, (17.0, 17.0, 6.5, 6.5, 0.0, 0.0, .87, .8)


def melts():
    """Can it draw bodies of glass that melt together?"""
    return bool(glass()) and _lib['can'] >= 5


def stops(rows):
    out = []
    for at, color, alpha in rows:
        s = Gsk.ColorStop()
        s.offset, s.color = at, rgba(color, alpha)
        out.append(s)
    return out


class Pane:
    def __init__(self, widget):
        self.widget, self.lens, self.told = widget, None, None
        self.style, self.stamp = '', None
        self.look()

    def look(self):
        """Which style do the islands have? True if that is news."""
        try:
            stamp = os.stat(STYLE).st_mtime_ns
            if stamp == self.stamp:
                return False
            style = json.loads(STYLE.read_text()).get('style', '')
            self.stamp, was, self.style = stamp, self.style, 'liquid' if style == 'glass' else style
        except (OSError, ValueError, AttributeError):
            return False
        return was != self.style

    def fresh(self):
        """The window has come back: niri knows nothing of it any more."""
        self.told = None

    def gone(self):
        if self.lens and self.told:
            glass().lens_unset(self.lens)
        self.told = None

    def _glass(self, x, y, w, h, r, dark, alpha, zoom):
        native = self.widget.get_native()
        surface = native.get_surface() if native else None
        if self.style != 'liquid' or surface is None or not surface.get_mapped() or not glass():
            self.gone()
            return False
        k, off = zoom                                      # niri counts in the window's own units
        what = (x * k, y * k + off, w * k, h * k, r * k, round(alpha, 3), 0.0, round(dark, 3), .92 - .25 * dark, 1.0, 0.0, 0.0, 0.0)
        if what != self.told:
            lib = glass()
            self.lens = self.lens or lib.lens_new()
            if not lib.lens_set(self.lens, hash(surface), (c.c_double * 13)(*what), 0.0, 1, self.told is None):
                return False
            if self.told is None:
                lib.lens_tune(self.lens, (c.c_double * 8)(*BEND, *BAND, 0.0, 0.0, 0.0, SOFT))
            self.told = what
        return True

    def draw(self, snap, x, y, w, h, r, dark, color, lift=0.0, alpha=1.0, zoom=(1.0, 0.0)):
        """dark: 0 clear .. 1 black; lift: how far the whole bar is moved just now, which niri has to be told."""
        shape = rounded(x, y, w, h, r)
        snap.append_outset_shadow(shape, rgba('#000000', .30), 0, 2, 0, 7)
        if not self._glass(x, y + lift, w, h, r, dark, alpha, zoom):
            fill = color.copy()
            fill.alpha *= 1.0 if self.style != 'liquid' else .45 + .5 * dark
            snap.push_rounded_clip(shape)
            snap.append_color(fill, rect(x, y, w, h))
            snap.pop()
        if self.style == 'liquid':
            snap.push_rounded_clip(shape)                                  # light on its upper half
            snap.append_linear_gradient(rect(x, y, w, h), point(0, y), point(0, y + h * .55), stops(((0, '#ffffff', .13), (1, '#ffffff', 0))))
            snap.pop()
            self.rim(snap, x, y, w, h, r)
        else:
            snap.append_border(shape, [1] * 4, [rgba('#ffffff', .12)] * 4)

    def rim(self, snap, x, y, w, h, r):
        line = 1.25
        path = Gsk.PathBuilder()
        path.add_rounded_rect(rounded(x + line / 2, y + line / 2, w - line, h - line, r - line / 2))
        path = path.to_path()
        snap.push_stroke(path, Gsk.Stroke.new(line))
        snap.append_linear_gradient(rect(x, y, w, h), point(x, 0), point(x + w, 0), stops((at, color, .68) for at, color in SHINE))
        snap.pop()
