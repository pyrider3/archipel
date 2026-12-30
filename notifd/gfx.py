"""Shared drawing helpers for the notification toasts and centre."""
import hashlib
import json
import math
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
import sys as _sys
_sys.path.append(str(Path(__file__).resolve().parents[1] / 'islands/kit'))
import desk  # noqa: E402
from live import vol  # noqa: E402

import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1] / 'islands/kit'))
import pix  # noqa: E402
import material as M  # noqa: E402
from spring import Spring, clamp  # noqa: E402

pix.fit()                                # windows of a size that is whole pixels on the screen: anything else is blurred



def by_cpu():
    """Have GTK put this program's windows together without the graphics driver. Call it once, before the first window.

    What an island shows is drawn with cairo anyway and the glass is niri's, so the driver would only pass a finished
    picture on, and it takes 15 to 30 MB in every program for that. Not for the bar, the screenshot and the settings:
    they scale and fade large pictures. ARCHIPEL_RENDERER=gl brings the driver back.
    """
    before = os.environ.get('GSK_RENDERER')
    os.environ['GSK_RENDERER'] = os.environ.get('ARCHIPEL_RENDERER') or 'cairo'
    w = Gtk.Window()
    w.realize()                          # GTK looks at the variable now, once
    w.destroy()
    if before is None:                   # the programs we start keep what they would have had
        del os.environ['GSK_RENDERER']
    else:
        os.environ['GSK_RENDERER'] = before
    try:
        import ctypes
        libc = ctypes.CDLL(None)
        libc.mallopt(-8, 2)              # M_ARENA_MAX: threads share their stores
        libc.mallopt(-3, 1 << 19)        # M_MMAP_THRESHOLD: a large picture goes back to the system as soon as it is dropped
    except (OSError, AttributeError):
        pass


TAU = 2 * math.pi
FONT = 'Noto Sans CJK SC'
THEME_FILE = vol(Path.home() / '.local/state/status-capsule/input.json')


def lerp(a, b, t):
    return a + (b - a) * t


def mix(a, b, t):
    return tuple(lerp(a[i], b[i], t) for i in range(3))


def hex_rgb(value, fallback):
    try:
        return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except (TypeError, ValueError, IndexError):
        return fallback


def _lum(rgb):
    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]


# ------------------------------------------------------------------ theme
class Theme:
    """Colours follow the theme (published by the status-capsule widget)."""

    def __init__(self):
        self.accent = (.21, .52, .89)
        self._text = (.95, .95, .95)
        self._bg = (.04, .04, .05)
        self.danger = (1.0, .36, .38)
        self._read = 0.0
        self.refresh(force=True)

    @property
    def bg(self):
        if _join['on'] and _join.get('info') and _join['info'].get('solid'):
            return hex_rgb(_join['info']['solid'], self._bg)
        return self._bg

    @bg.setter
    def bg(self, value):
        self._bg = value

    @property
    def text(self):
        if paper():
            return self._text
        if _join['on'] and _join.get('info'):
            if style() == 'liquid':
                return (.96, .965, .98)
            light = bool(_join['info'].get('light'))
            if (_lum(self._text) < .5) != light:
                return INK if light else (.96, .965, .98)
            return self._text
        if style() == 'liquid':
            return (.96, .965, .98) if _lum(self._text) < .5 else self._text
        light = _lum(self._bg) > .5
        if (_lum(self._text) < .5) != light:
            return INK if light else (.96, .965, .98)
        return self._text

    @text.setter
    def text(self, value):
        self._text = value

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now - self._read < 2.0:
            return
        self._read = now
        try:
            d = json.loads(THEME_FILE.read_text())
        except (OSError, ValueError):
            return
        self.accent = hex_rgb(d.get('accent'), self.accent)
        self.text = hex_rgb(d.get('text'), self.text)
        self.bg = hex_rgb(d.get('bg'), self.bg)
        self.danger = (1.0, .36, .38)
        # Legacy style.json accent (lower priority than explicit settings.json colors)
        try:
            own = json.loads((Path.home() / '.local/state/desk-style/style.json').read_text()).get('accent')
        except (OSError, ValueError, AttributeError):
            own = None
        if isinstance(own, str) and own.startswith('#'):
            self.accent = hex_rgb(own, self.accent)
        # Explicit color overrides from settings.json (single source of truth when set)
        try:
            col = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('colors')
            if isinstance(col, dict):
                if isinstance(col.get('accent'), str) and col['accent'].startswith('#'):
                    self.accent = hex_rgb(col['accent'], self.accent)
                if isinstance(col.get('text'), str) and col['text'].startswith('#'):
                    self.text = hex_rgb(col['text'], self.text)
                if isinstance(col.get('bg'), str) and col['bg'].startswith('#'):
                    self.bg = hex_rgb(col['bg'], self.bg)
                if isinstance(col.get('error'), str) and col['error'].startswith('#'):
                    self.danger = hex_rgb(col['error'], self.danger)
        except (OSError, ValueError, AttributeError):
            pass
        c = paper()
        if c:
            self.accent, self.text, self.bg, self.danger = c['primary'], c['text'], c['panel'], c['error']

    @property
    def card(self):
        if paper():
            return paper()['high']
        return mix(self.bg, self.text, .075)

    @property
    def card_hi(self):
        if paper():
            return paper()['top']
        return mix(self.bg, self.text, .13)




# ----------------------------------------------------------------- shapes
def rrect(cr, x, y, w, h, r):
    if isinstance(cr, Skin) and not cr.plain and 24 <= h <= 58 and w > h * 1.6 and r >= 8:
        r = h / 2                           # clear style: controls are full pills
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


_shadow_cache = {}
_LAYERS = [(1 + i * 2.2, .05 * (1 - i / 8)) for i in range(7)]


def shadow(cr, x, y, w, h, r, strength=1.0, dy=6, alpha=1.0):
    """Soft shadow. One small picture has the corners and a bit of every edge; between them the edges are stretched and
    the middle is one colour, so an island can change its size in every frame without a new picture for each."""
    if _join['on'] and not _join['body']:
        return                                          # niri draws that of the glass itself
    if style() == 'liquid':
        strength *= .5
    strength = round(strength * 2) / 2
    dy = int(dy)
    r = max(0, int(min(r, w / 2, h / 2) * 2) / 2)
    if w < 1 or h < 1 or strength <= 0:
        return
    m, mid = 28, 4                                     # room around the island; the part of the picture that is stretched
    left, top, bottom = m + r, m + r + dy, max(1, m + r - dy)
    key = (r, strength, dy)
    surf, middle = _shadow_cache.get(key) or (None, 0)
    if surf is None:
        if len(_shadow_cache) > 40:
            _shadow_cache.clear()
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(2 * left + mid) * 2, int(top + bottom + mid) * 2)
        surf.set_device_scale(2, 2)
        c = cairo.Context(surf)
        for gp, a in _LAYERS:
            rrect(c, m - gp, m - gp + dy, 2 * r + mid + 2 * gp, 2 * r + mid + 2 * gp, r + gp)
            c.set_source_rgba(0, 0, 0, a * strength)
            c.fill()
        surf.flush()
        middle = surf.get_data()[int(top + mid / 2) * 2 * surf.get_stride() + int(left + mid / 2) * 8 + 3] / 255
        _shadow_cache[key] = surf, middle
    # (from, to, where in the picture, how much of it): the stretched part is taken from the middle of the even part
    cols = [(0, left, 0, left), (left, w + 2 * m - left, left + 1, mid - 2), (w + 2 * m - left, w + 2 * m, left + mid, left)]
    rows = [(0, top, 0, top), (top, h + 2 * m - bottom, top + 1, mid - 2), (h + 2 * m - bottom, h + 2 * m, top + mid, bottom)]
    base = cairo.Context                               # a Skin has its own ideas about colours
    cr.save()
    cr.translate(x - m, y - m)
    cr.set_antialias(cairo.ANTIALIAS_NONE)             # every pixel belongs to exactly one piece: no seams
    for a, (y1, y2, sy, sh) in enumerate(rows):
        for b, (x1, x2, sx, sw) in enumerate(cols):
            if x2 <= x1 or y2 <= y1:
                continue
            cr.save()
            cr.new_path()
            cr.rectangle(x1, y1, x2 - x1, y2 - y1)
            cr.clip()
            if a == b == 1:
                base.set_source_rgba(cr, 0, 0, 0, middle)
            else:
                cr.translate(x1, y1)
                cr.scale((x2 - x1) / sw, (y2 - y1) / sh)
                base.set_source_surface(cr, surf, -sx, -sy)
                base.get_source(cr).set_filter(cairo.FILTER_BILINEAR)
            base.paint_with_alpha(cr, alpha) if alpha < .995 else base.paint(cr)
            cr.restore()
    cr.restore()


def fade_begin(cr, a):
    """What is drawn until fade_end(cr, a) gets the opacity a. At full strength it is drawn directly, without the detour
    over a layer of its own, which costs a millisecond per frame. Like push_group, it keeps the state of cr."""
    _lens_lib['fade'].append(a)
    if a < .995:
        cr.push_group()
    else:
        cr.save()


def fade_end(cr, a):
    if _lens_lib['fade']:
        _lens_lib['fade'].pop()
    if a < .995:
        cr.pop_group_to_source()
        cr.paint_with_alpha(a)
    else:
        cr.restore()


_glow = {}


def glow(cr, x, y, inner, outer, rgb, alpha):
    """A round glow: even up to the radius inner, gone at outer. A small stencil scaled up; a gradient over a whole
    pane takes several milliseconds."""
    if outer < 1 or alpha <= 0:
        return
    k = round(clamp(inner / outer, 0, .95), 2)
    st = _glow.get(k)
    if st is None:
        st = cairo.ImageSurface(cairo.FORMAT_ARGB32, 194, 194)      # one clear pixel all round
        c = cairo.Context(st)
        g = cairo.RadialGradient(97, 97, 96 * k, 97, 97, 96)
        g.add_color_stop_rgba(0, 1, 1, 1, 1)
        g.add_color_stop_rgba(1, 1, 1, 1, 0)
        c.set_source(g)
        c.paint()
        _glow[k] = st
    p = cairo.SurfacePattern(st)
    p.set_filter(cairo.FILTER_BILINEAR)
    p.set_matrix(cairo.Matrix(96 / outer, 0, 0, 96 / outer, 97 - x * 96 / outer, 97 - y * 96 / outer))
    cr.save()
    cr.rectangle(x - outer, y - outer, 2 * outer, 2 * outer)
    cr.clip()
    cr.set_source_rgba(*rgb, alpha)
    cr.mask(p)
    cr.restore()


# ------------------------------------------------------------------- text
_scratch = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


_FONT_OPTS = cairo.FontOptions()
_FONT_OPTS.set_hint_style(cairo.HINT_STYLE_NONE)
_FONT_OPTS.set_hint_metrics(cairo.HINT_METRICS_OFF)   # glyph advances must not change with the scale/rotation
_FONT_OPTS.set_antialias(cairo.ANTIALIAS_GRAY)


def make_layout(text, size, bold=False, width=None, lines=None, markup=False, cr=None):
    lay = PangoCairo.create_layout(cr or _scratch)
    PangoCairo.context_set_font_options(lay.get_context(), _FONT_OPTS)
    desc = Pango.FontDescription.from_string(f'{FONT} {"Bold " if bold else ""}{size}px')
    lay.set_font_description(desc)
    if width is not None:
        lay.set_width(int(width * Pango.SCALE))
        lay.set_wrap(Pango.WrapMode.WORD_CHAR)
    if lines:
        lay.set_height(-lines)
        lay.set_ellipsize(Pango.EllipsizeMode.END)
    if markup:
        try:
            Pango.parse_markup(text, -1, '\0')
            lay.set_markup(text, -1)
        except GLib.Error:
            lay.set_text(strip_markup(text), -1)
    else:
        lay.set_text(text, -1)
    return lay


_small = {}


def text_layout(text, size, bold=False):
    """Cached layout for short, unconstrained strings drawn every frame."""
    heavy = style() == 'liquid' and not paper()             # clear style: everything a step bolder, to hold up over a picture
    key = (text, size, bold, heavy)
    lay = _small.get(key)
    if lay is None:
        if len(_small) > 400:
            _small.clear()
        lay = make_layout(text, size, bold)
        if heavy:
            fd = lay.get_font_description().copy()
            fd.set_weight(Pango.Weight.ULTRABOLD if bold else Pango.Weight.SEMIBOLD)
            lay.set_font_description(fd)
        _small[key] = lay
    return lay


def dark_text(rgba):
    """This text colour as it should be on light glass."""
    if paper():
        return paper_ink(rgba)
    a = rgba[3] if len(rgba) > 3 else 1.0
    a = min(1, a * 1.3 + .14 * clamp(a / .2))               # faint text needs more on white than on black
    if max(rgba[:3]) - min(rgba[:3]) < .2:
        return (*INK, a)
    lum = rgba[0] * .3 + rgba[1] * .59 + rgba[2] * .11      # a light red or blue is too pale on white: as dark as it takes
    return (*mix(rgba[:3], (0, 0, 0), clamp(1 - .40 / max(.01, lum), .12, .45)), a)


def text_tone(rgba, cr=None, x=0, y=0, w=0, h=0):
    """(colour, shadow alpha) for text in the current style. On clear glass text is white and a little firmer, coloured
    text is lighter (white on a coloured chip), and both get a soft shadow; the other styles leave text alone."""
    if paper():
        return paper_ink(rgba, cr.words_on(x + w / 2, y + h / 2) if isinstance(cr, Skin) else None), 0.0
    if style() != 'liquid' or max(rgba[:3]) < .6:
        return rgba, 0.0
    a = rgba[3] if len(rgba) > 3 else 1.0
    skin = isinstance(cr, Skin)
    on = skin and cr.on_colour(x + w / 2, y + h / 2)
    neutral = max(rgba[:3]) - min(rgba[:3]) < .2
    if on:
        return (1, 1, 1, min(1, a * 1.3)), 0.0
    dark_ink, lo, hi = cr.ink(x, y, w, h) if skin else (False, .3, .3)
    m = cr.level if skin else 0.0                       # 0 white, 1 dark, in between while it changes over
    out = dark_text(rgba)
    dark = out, (-.62 if lo < .4 else -.42) * out[3] if lo < .5 else 0.0          # a negative shadow is a light one
    if m >= 1:
        return dark
    if neutral:
        white = (*rgba[:3], min(1, a * 1.35 + .12) if a > .25 else a), (.62 if hi > .55 else .34) * a
    else:
        white = (*mix(rgba[:3], (1, 1, 1), .40), a), .34 * a
    if m <= 0:
        return white
    return tuple(lerp(p, q, m) for p, q in zip(white[0], dark[0])), (dark[1] * (2 * m - 1) if m > .5 else white[1] * (1 - 2 * m))


def halo(sh):
    """(colour, offsets) of the soft edge that text_tone asks for."""
    if sh < 0:
        return (1, 1, 1, -sh), ((-1, 0), (1, 0), (0, -1), (0, 1))
    if sh > .5:
        return (0, 0, 0, sh * .5), ((-.8, 0), (.8, 0), (0, -.6), (0, 1))
    return (0, 0, 0, sh), ((0, .8),)


def draw_layout_raw(cr, lay, x, y, rgba):
    cr.set_source_rgba(*rgba)
    cr.move_to(x, y)
    PangoCairo.update_layout(cr, lay)
    PangoCairo.show_layout(cr, lay)
    cr.new_sub_path()                       # lift the pen: else an arc drawn next is joined to the end of the text by a line


def draw_layout(cr, lay, x, y, rgba):
    rgba, sh = text_tone(rgba, cr, x, y, *text_size(lay)) if style() == 'liquid' else (rgba, 0.0)
    if abs(sh) > .02:
        col, offs = halo(sh)
        for ox, oy in offs:
            draw_layout_raw(cr, lay, x + ox, y + oy, col)
    draw_layout_raw(cr, lay, x, y, rgba)


def text_size(lay):
    return lay.get_pixel_size()


_TAG = re.compile(r'</?(?!b>|i>|u>|/b>|/i>|/u>)[^>]*>')


def strip_markup(s):
    return re.sub(r'<[^>]*>', '', s or '').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')


def safe_markup(body):
    """Keep <b>/<i>/<u>, drop every other tag, escape stray ampersands."""
    s = body or ''
    s = _TAG.sub('', s)
    s = re.sub(r'&(?!amp;|lt;|gt;|quot;|apos;|#\d+;)', '&amp;', s)
    return s


def ago(ts):
    d = max(0, int(time.time() - ts))
    if d < 45:
        return '刚刚'
    if d < 3600:
        return f'{d // 60 or 1} 分钟前'
    if d < 86400:
        return f'{d // 3600} 小时前'
    return time.strftime('%m-%d %H:%M', time.localtime(ts))


# ------------------------------------------------------------------ icons
_icon_cache = {}


def _surface_from_pixbuf(pb):
    """GdkPixbuf (straight RGB/RGBA) -> cairo ARGB32 surface (premultiplied BGRA). GTK4 has no helper for this."""
    w, h = pb.get_width(), pb.get_height()
    n = pb.get_n_channels()
    stride = pb.get_rowstride()
    src = pb.get_pixels()
    has_alpha = pb.get_has_alpha()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    dst = surf.get_data()
    dstride = surf.get_stride()
    for y in range(h):
        row = src[y * stride:y * stride + w * n]
        r, g, b = row[0::n], row[1::n], row[2::n]
        a = row[3::n] if has_alpha else bytes([255]) * w
        out = bytearray(w * 4)
        if has_alpha:
            out[0::4] = bytes((bb * aa + 127) // 255 for bb, aa in zip(b, a))
            out[1::4] = bytes((gg * aa + 127) // 255 for gg, aa in zip(g, a))
            out[2::4] = bytes((rr * aa + 127) // 255 for rr, aa in zip(r, a))
        else:
            out[0::4], out[1::4], out[2::4] = b, g, r
        out[3::4] = a
        dst[y * dstride:y * dstride + w * 4] = out
    surf.mark_dirty()
    return surf


def pixbuf_from_image_data(data):
    """freedesktop `image-data` hint: (iiibiiay)."""
    try:
        w, h, stride, alpha, bits, channels, raw = data
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(raw)), GdkPixbuf.Colorspace.RGB,
                                             bool(alpha), int(bits), int(w), int(h), int(stride))
        return pb
    except Exception:
        return None


def _find_user_icon(name):
    """Fallback scan of ~/.local/share/icons/hicolor & pixmaps in case an app dropped an icon without updating icon-theme.cache."""
    base = Path.home() / '.local/share/icons/hicolor'
    for sub in ('scalable/apps', '256x256/apps', '128x128/apps', '64x64/apps', '48x48/apps', '512x512/apps'):
        d = base / sub
        for ext in ('.svg', '.png'):
            p = d / (name + ext)
            if p.is_file():
                return str(p)
    for ext in ('.svg', '.png'):
        p = Path.home() / '.local/share/icons' / (name + ext)
        if p.is_file():
            return str(p)
    return None


def icon_surface(name, size):
    """Cairo surface for an icon name / path, or None."""
    if not name:
        return None
    key = (name, size)
    if key in _icon_cache:
        return _icon_cache[key]
    surf = None
    try:
        path = None
        if name.startswith('file://'):
            path = GLib.filename_from_uri(name)[0]
        elif name.startswith('/'):
            path = name
        else:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            for candidate in (name, name.lower()):
                if theme.has_icon(candidate):
                    info = theme.lookup_icon(candidate, None, size, 2, Gtk.TextDirection.NONE, 0)
                    f = info.get_file()
                    if f is not None:
                        path = f.get_path()
                        break
            if not path:
                for candidate in (name, name.lower()):
                    path = _find_user_icon(candidate)
                    if path:
                        break
        if path and os.path.exists(path):
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(path, size * 2, size * 2)
            surf = _surface_from_pixbuf(pb)
    except Exception:
        surf = None
    if surf is not None:
        _icon_cache[key] = surf
    return surf


_app_icon_cache = {}


def _names_from_gicon(gicon):
    out = []
    try:
        if isinstance(gicon, Gio.ThemedIcon):
            out += list(gicon.get_names())
        elif isinstance(gicon, Gio.FileIcon):
            f = gicon.get_file()
            if f is not None and f.get_path():
                out.append(f.get_path())
    except Exception:
        pass
    return out


def _desktop_info(app, desktop):
    """Find the .desktop entry for a notification: desktop-entry hint first, then by app name."""
    ids = []
    if desktop:
        ids += [desktop if desktop.endswith('.desktop') else desktop + '.desktop']
    for ident in ids:
        try:
            info = Gio.DesktopAppInfo.new(ident)
            if info is not None:
                return info
        except Exception:
            pass
    for q in filter(None, {app, app.lower(), app.replace(' ', '-').lower()}):
        try:
            for group in Gio.DesktopAppInfo.search(q):
                for ident in group:
                    info = Gio.DesktopAppInfo.new(ident)
                    if info is None or info.get_icon() is None:
                        continue
                    # the search is fuzzy: only accept an exact name or an id that starts with the name
                    if info.get_name().lower() == q.lower() or ident.lower().startswith(q.lower()):
                        return info
        except Exception:
            pass
    return None


def app_icon_surface(n, size):
    """Best icon we can find for a notification, or None (the caller falls back to a letter)."""
    key = (n.icon, n.desktop, n.app, size)
    if key in _app_icon_cache:
        return _app_icon_cache[key]
    surf = None
    candidates = [n.icon] if n.icon else []
    if not candidates or icon_surface(n.icon, size) is None:
        candidates = [n.icon] if n.icon else []
        info = _desktop_info(n.app or '', n.desktop or '')
        if info is not None:
            candidates += _names_from_gicon(info.get_icon())
        if n.desktop:
            candidates.append(n.desktop)
        if n.app:
            candidates += [n.app, n.app.lower(), n.app.lower().replace(' ', '-')]
    for name in candidates:
        surf = icon_surface(name, size)
        if surf is not None:
            break
    if len(_app_icon_cache) > 200:
        _app_icon_cache.clear()
    _app_icon_cache[key] = surf
    return surf


def pixbuf_surface(pb, size):
    try:
        w, h = pb.get_width(), pb.get_height()
        k = (size * 2) / max(w, h)
        pb2 = pb.scale_simple(max(1, int(w * k)), max(1, int(h * k)), GdkPixbuf.InterpType.BILINEAR)
        return _surface_from_pixbuf(pb2)
    except Exception:
        return None


def draw_surface_fit(cr, surf, cx, cy, size):
    """Draw a (2x oversampled) surface centred on (cx, cy), fitted to `size`."""
    w, h = surf.get_width(), surf.get_height()
    k = size / max(w, h)
    cr.save()
    cr.translate(cx - w * k / 2, cy - h * k / 2)
    cr.scale(k, k)
    cr.set_source_surface(surf, 0, 0)
    cr.paint()
    cr.restore()


def square(surf):
    """Is it filled right into all four corners?"""
    w, h, line = surf.get_width(), surf.get_height(), surf.get_stride()
    if surf.get_format() != cairo.FORMAT_ARGB32 or min(w, h) < 8:
        return surf.get_format() == cairo.FORMAT_RGB24
    surf.flush()
    data = surf.get_data()
    return all(data[y * line + x * 4 + 3] > 240 for x in (1, w - 2) for y in (1, h - 2))


_toned = {}


def readable_icon(surf):
    """An app icon as it should look on the controls of the current style. White one-coloured icons vanish on light glass
    and black ones on dark: those get the opposite brightness. Icons with colours or a contrast of their own stay as they are."""
    light = style() == 'liquid' and _liq['src'] is not None and _liq['light']
    key = (id(surf), light)
    hit = _toned.get(key)
    if hit is not None and hit[0] is surf:
        return hit[1]
    if len(_toned) > 200:
        _toned.clear()
    out = surf
    try:
        out = _contrasted(surf, .95 if light else .24)
    except (ImportError, TypeError, ValueError, cairo.Error):
        pass
    _toned[key] = (surf, out)                            # keeps surf alive, so its id stays its own
    return out


def _contrasted(surf, ground):
    import numpy as np
    if surf.get_format() != cairo.FORMAT_ARGB32:
        return surf
    surf.flush()
    w, h = surf.get_width(), surf.get_height()
    px = np.frombuffer(surf.get_data(), np.uint8).reshape(h, surf.get_stride())[:, :w * 4].reshape(h, w, 4).astype(np.float32) / 255
    a = px[..., 3]
    rgb = px[..., :3] / np.maximum(a, 1 / 255)[..., None]           # blue, green, red
    lum = rgb @ np.array((.11, .59, .30), np.float32)
    grey = 1 - np.clip((rgb.max(axis=2) - rgb.min(axis=2) - .08) * 5, 0, 1)
    seen = a > .3
    if not seen.any() or grey[seen].mean() < .6 or (np.abs(lum - ground)[seen] > .36).mean() > .12:
        return surf
    turned = np.clip(1 - lum, *((.09, 1) if ground > .5 else (0, .97)))[..., None]
    px[..., :3] = np.clip(rgb + (turned - rgb) * grey[..., None], 0, 1) * a[..., None]
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    np.frombuffer(out.get_data(), np.uint8).reshape(h, out.get_stride())[:, :w * 4] = (px * 255 + .5).astype(np.uint8).reshape(h, -1)
    out.mark_dirty()
    return out


def avatar_colour(name):
    h = int(hashlib.md5((name or '?').encode()).hexdigest()[:6], 16)
    hue = (h % 360) / 360.0
    # pleasant pastel from hue
    import colorsys
    return colorsys.hls_to_rgb(hue, .62, .62)


def initial(name):
    for ch in (name or '?'):
        if ch.isalnum():
            return ch.upper()
    return '•'


# ======================================================================= styles
# One switch (~/.local/state/desk-style/style.json) for every island: black, clear refracting glass, or Material.
STYLE_FILE = M.STYLE_FILE
_SURFACE_PART = None
_style = {'t': 0.0, 'mt': None, 'v': 'black', 'bend': 1.0, 'solid': False, 'paper': None}
_glass = {'ox': 0.0, 'oy': 0.0}


def style(force=False):
    """'black' (default) or 'liquid' (clear, refracting); respects per-area overrides in style.json['parts'].
    Material counts as 'liquid' too: it has the same solid, round controls, on a plain ground in a colour of its own."""
    now = time.monotonic()
    if force or now - _style['t'] > .35:
        _style['t'] = now
        was = _style['v']
        try:
            mt = STYLE_FILE.stat().st_mtime_ns
            if force or mt != _style['mt']:
                _style['mt'] = mt
                d = json.loads(STYLE_FILE.read_text())
                if not isinstance(d, dict):
                    d = {}
                bend = d.get('bend', 100)
                _style['v'] = M.style_of(_SURFACE_PART, d)
                _style['bend'] = clamp(bend / 100, 0, 2.5) if isinstance(bend, (int, float)) else 1.0
        except (OSError, ValueError):
            _style['v'] = 'black'
        _set_paper()
        if was != _style['v']:
            if _style['v'] == 'black':
                _live_stop()
                _liq.update(src=None, at=0.0, light=False, key=None)
                for lens in list(_lenses.values()):
                    lens.off()
            elif _style['v'] == 'liquid' and not _style['paper'] and _warm['open']:
                GLib.idle_add(lambda: glass_prepare(force=True) and False)
    if _flat['on'] or _style['paper']:
        return 'liquid'
    return _style['v']


def _island_dark_override(fallback):
    try:
        cfg = json.loads((Path.home() / '.config/archipel/settings.json').read_text())
        theme = cfg.get('theme') or {}
        tone = theme.get('island_tone', 'auto')
        if tone in ('dark', 'light'):
            return tone == 'dark'
        if tone == 'bar':
            bt = (cfg.get('bar') or {}).get('default', {}).get('tone', 'auto')
            if bt in ('dark', 'light'):
                return bt == 'dark'
        if theme.get('shell_mode') in ('dark', 'light'):
            return theme['shell_mode'] == 'dark'
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return fallback


def _set_paper():
    """Material on or off, light or dark."""
    was, now = _style['paper'], None
    if _style['v'] == 'material':
        _on, dark, own = M.look(_SURFACE_PART)
        dark = _island_dark_override(dark)
        source = own or _source()
        now = M.roles(M.from_hex(source), dark) if source else M.roles((.21, .52, .89), dark)
    if now is was:
        return
    _style['paper'] = now
    if now:
        _live_stop()
        _liq.update(src=(), map=None, light=not now['dark'], turned=-9.0, inks={}, chosen=None)
    elif not _flat['on']:                                # back to glass: it needs a picture of what is behind
        _liq.update(src=None, at=0.0, light=False)
        if _style['v'] == 'liquid' and _warm['open']:
            GLib.idle_add(lambda: glass_prepare(force=True) and False)
    THEME.refresh(force=True)


def _source():
    """The accent the desktop has when nothing is chosen for the islands."""
    try:
        v = json.loads(THEME_FILE.read_text()).get('accent')
        return v if isinstance(v, str) and re.fullmatch('#[0-9a-fA-F]{6}', v) else None
    except (OSError, ValueError, AttributeError):
        return None


def paper():
    """The colours of the Material style (material.roles), or None while another one is chosen."""
    return _style['paper']


def paper_ink(rgba, words=None):
    """Words and lines in Material: those that are white elsewhere are dark on light and light on dark, in a tone that goes
    with the ground. words: the colour for what stands on something coloured."""
    c, a = _style['paper'], rgba[3] if len(rgba) > 3 else 1.0
    if words:
        return (*words, min(1, a * 1.25))
    if max(rgba[:3]) - min(rgba[:3]) < .2:
        if a < .22:                                      # a hairline
            return (*c['outline'], a * 1.5)
        k = clamp((a - .45) / .4)                        # the fainter elsewhere, the quieter here: still easy to read
        return (*mix(c['quiet'], c['text'], k), clamp(.62 + a * .5))
    if tuple(rgba[:3]) in (c['primary'], c['error']):
        return (*rgba[:3], a)
    return (*M.container(tuple(round(v, 3) for v in rgba[:3]), c['dark'])[2], a)


_flat = {'on': False}


def flat(light):
    """For an ordinary window: a plain light or dark ground instead of glass, and controls and words that go with it."""
    now = time.monotonic()
    style()
    if paper():                                         # its own ground, see paper()['panel']
        return paper()['panel']
    if not _flat['on'] or _liq['src'] is None:
        _flat['on'] = True
        _liq.update(src=(), map=None, light=light, turned=-9.0)
    elif _liq['light'] != light:
        _liq.update({'from': shade()}, light=light, turned=now)        # it fades over
    return (lerp(.115, .953, shade()),) * 3


def _solid_bar():
    """Is the bar a solid strip, rather than capsules on nothing?"""
    try:
        bar = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('bar', {}).get('default', {})
        return float(bar.get('background_opacity', 0)) > .3
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def glass_origin(ox, oy):
    """Screen position (logical px) of the window's top-left corner, so the snapshot lines up."""
    _glass['ox'], _glass['oy'] = float(ox), float(oy)


def is_glass():
    """Is there something else than black below what is drawn?"""
    return style() != 'black'


def _capture():
    """The focused screen as (h, w, 3) bytes plus its logical size, or None."""
    try:
        import subprocess
        import numpy as np
        out = json.loads(subprocess.check_output(['niri', 'msg', '--json', 'focused-output'], timeout=2).decode())
        # full-size PPM: letting grim scale or compress it takes several times longer
        _liq['out'] = out['name']
        ppm = subprocess.check_output(['grim', '-t', 'ppm', '-o', out['name'], '-'], timeout=3, stderr=subprocess.DEVNULL)
        head = re.match(rb'P6\s+(\d+)\s+(\d+)\s+255\s', ppm)
        w, h = int(head[1]), int(head[2])
        full = np.frombuffer(ppm, np.uint8, w * h * 3, head.end()).reshape(h, w, 3)
        return full, float(out['logical']['width']), float(out['logical']['height'])
    except Exception:
        return None


# An island opened while another is still on screen would photograph that one into its own glass. So every open island
# leaves, in memory-backed /run/user (private to the user), what the screen looked like without it and which part it
# covers; the next snapshot gets that part put back. Removed when the island is hidden.
_SHARE = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}') / 'desk-glass'
_cover = {'on': False, 'box': None, 'size': None}
_COVER_PAD = 70                                         # the island's shadow


def _cover_write():
    try:
        tmp = _SHARE / f'{os.getpid()}.json.tmp'
        tmp.write_text(json.dumps({'box': _cover['box'], 'size': _cover['size']}))
        tmp.replace(_SHARE / f'{os.getpid()}.json')
    except OSError:
        pass


def _cover_start(full):
    """This island is about to show: keep the clean screen for whoever opens next."""
    try:
        _SHARE.mkdir(mode=0o700, exist_ok=True)
        tmp = _SHARE / f'{os.getpid()}.raw.tmp'
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
            f.write(memoryview(full))
        tmp.replace(_SHARE / f'{os.getpid()}.raw')
    except (OSError, ValueError):
        return
    _cover.update(on=True, box=None, size=list(full.shape[:2]))
    _cover_write()


def _cover_track(cr):
    """Remember the largest area the island has covered since it opened."""
    x1, y1, x2, y2 = cr.path_extents()
    pts = [cr.get_matrix().transform_point(x, y) for x in (x1, x2) for y in (y1, y2)]
    xs, ys = [q[0] + _glass['ox'] for q in pts], [q[1] + _glass['oy'] for q in pts]
    new, old = (min(xs), min(ys), max(xs), max(ys)), _cover['box']
    if old:
        if new[0] >= old[0] - 1 and new[1] >= old[1] - 1 and new[2] <= old[2] + 1 and new[3] <= old[3] + 1:
            return
        new = (min(new[0], old[0]), min(new[1], old[1]), max(new[2], old[2]), max(new[3], old[3]))
    _cover['box'] = [round(v, 1) for v in new]
    _cover_write()


def glass_gone():
    """The island window is hidden now."""
    if _join['on']:
        _unjoin()
    _warm['open'] = False
    _live_stop()
    if _cover['on']:
        _cover.update(on=False, box=None)
        for ext in ('json', 'raw'):
            (_SHARE / f'{os.getpid()}.{ext}').unlink(missing_ok=True)
    _gone['n'] += 1
    GLib.timeout_add(4000, _forget, _gone['n'])


_gone = {'n': 0}


def _forget(n):
    """Some time after an island was closed: give back the pictures of the screen its glass was made of, 40 to 80 MB."""
    if n != _gone['n'] or _cover['on'] or _live['wins'] or paper():
        return False
    _liq.update(src=None, at=0.0, key=None, surf=None, size=None, token=None, inks={}, decided=0)
    for k in ('raw', 'planes', 'lut', 'map', 'glint'):
        _liq.pop(k, None)
    _pane.update(surf=None, texture=None, key=None)
    try:
        import ctypes
        import gc
        gc.collect()
        ctypes.CDLL(None).malloc_trim(0)                 # else the C library keeps it for later
    except (OSError, AttributeError):
        pass
    return False


def _uncover(full, lw):
    """The screenshot without the islands that are still on it."""
    import numpy as np
    k, out = full.shape[1] / lw, full
    for f in sorted(_SHARE.glob('*.json'), key=lambda f: f.name) if _SHARE.is_dir() else ():
        raw = f.with_suffix('.raw')
        try:
            if not Path(f'/proc/{int(f.stem)}').exists():               # it was killed while open
                f.unlink(missing_ok=True)
                raw.unlink(missing_ok=True)
                continue
            d = json.loads(f.read_text())
            if not d['box'] or tuple(d['size']) != full.shape[:2]:
                continue
            clean = np.memmap(raw, np.uint8, 'r', shape=full.shape)
            x1, y1, x2, y2 = d['box']
            rows = slice(max(0, int((y1 - _COVER_PAD) * k)), max(0, int((y2 + _COVER_PAD) * k)))
            cols = slice(max(0, int((x1 - _COVER_PAD) * k)), max(0, int((x2 + _COVER_PAD) * k)))
            if out is full:
                out = full.copy()
            out[rows, cols] = clean[rows, cols]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


_WARM = 5.0                                             # seconds for which a picture taken in advance is good
_warm = {'thread': None, 'on': False, 'open': False, 'lock': threading.Lock()}


def warm_on(path):
    """Have the backdrop ready before the island is opened: taking it takes 70 ms, which one feels after a click. `path` is a
    file the bar writes when the pointer comes to the capsule and when it leaves (Component.near)."""
    from live import on_change

    def look():
        try:
            d = json.loads(Path(path).read_text())
            on = bool(d.get('on')) and time.time() - d.get('t', 0) < 60
        except (OSError, ValueError, AttributeError, TypeError):
            on = False
        if on != _warm['on']:
            _warm['on'] = on
            if on and (_warm['thread'] is None or not _warm['thread'].is_alive()):
                _warm['thread'] = threading.Thread(target=_warm_run, daemon=True)
                _warm['thread'].start()
    on_change(path, look, 20000)


def _warm_run():
    """While the pointer rests there, a new picture every few seconds; nothing while the island is open."""
    while _warm['on'] and _whole() and style() != 'black' and not paper() and not _by_bar():
        with _warm['lock']:
            if not _warm['open'] and time.monotonic() - _liq['at'] > _WARM * .6:
                if _live_first():
                    _live_stop()
                else:
                    shot = _capture()
                    if shot:
                        liquid_load(*shot)
                GLib.idle_add(_warm_done)
        time.sleep(.1)


def _by_bar():
    """Will its glass be drawn with that of the bar? Then it needs no picture of the screen."""
    try:
        bar = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('bar', {}).get('default', {})
        return bar.get('face') == 'fused' and _lens_lib.get('can', 0) >= 5 and M.style_of('bar') == style()
    except (OSError, ValueError, AttributeError):
        return False


def _warm_done():
    if not _warm['open']:
        _gone['n'] += 1
        GLib.timeout_add(6000, _forget, _gone['n'])          # nobody clicked


def glass_prepare(force=False):
    """See _prepare. Whatever goes wrong with the glass, the island has to open."""
    try:
        return _prepare(force)
    except Exception:
        from live import note
        note()
        return False


def _prepare(force):
    """Take a picture of the screen. Call it just before the island window is shown."""
    _gone['n'] += 1                                     # it is needed again: nothing to forget
    if _join['on']:                                     # its glass is that of the bar
        _warm['open'] = True
        return True
    _warm['open'] = True
    if style(force=True) == 'black':
        return False
    if paper():
        return True
    if _warm['lock'].acquire(timeout=.3):               # the pointer has come to the capsule just now: its picture is on the way
        _warm['lock'].release()
    if not force and _whole() and _liq['at'] and time.monotonic() - _liq['at'] < _WARM and _liq['src'] is not None and _liq.get('screen'):
        _live_start(*_liq['screen'])                    # what has changed since then follows within some pictures
        return True
    if not force and _liq['at'] and time.monotonic() - _liq['at'] < .6:
        return True
    if _live_first():
        return True
    shot = _capture()
    if shot is None:
        return False
    if not _whole():
        shot = (_uncover(shot[0], shot[1]), *shot[1:])
        _cover_start(shot[0])
    liquid_load(*shot)
    _live_start(*shot[1:])
    return True


def solid_fill(cr):
    """Fill the current path in the colour of the bar, if that is black and this island a part of it."""
    info = joined()
    solid = info and info.get('solid')
    if solid:
        cr.set_source_rgb(*(int(solid[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        cr.fill()
        if _join['told'] and _join['w'] > 0:
            # The bar is already bringing its own component back on top of its own black: keep that slot clear so it fades in smoothly.
            fade = 1.0 if _join['shared'] else clamp((time.monotonic() - _join['back_at']) / .045)
            if fade > .01:
                pad = 3.5 * info.get('k', 1.0)
                sx, sy = info['l'] + pad - _glass['ox'], info['top'] + 1.0 - _glass['oy']
                sw, sh = info['r'] - info['l'] - 2 * pad, info['high'] - 2.0
                if sw > 1 and sh > 1:
                    m = cr.get_matrix()
                    try:
                        m.invert()
                        (ux0, uy0), (ux1, uy1) = m.transform_point(sx, sy), m.transform_point(sx + sw, sy + sh)
                        cr.save()
                        rrect(cr, ux0, uy0, ux1 - ux0, uy1 - uy0, min(8.0, (uy1 - uy0) / 2))
                        cr.set_operator(cairo.OPERATOR_DEST_OUT)
                        cr.set_source_rgba(0, 0, 0, fade)
                        cr.fill()
                        cr.restore()
                    except cairo.Error:
                        pass
    cr.new_path()


def panel_fill(cr, black=(.016, .016, .022), rim=.07):
    """Fill and rim the CURRENT PATH as an island: black, or liquid glass when the style says so.

    Replaces the usual "set_source_rgb(black); fill_preserve(); set_source_rgba(1,1,1,.07); stroke()" and leaves no path.
    """
    if _cover['on']:
        _cover_track(cr)
    if paper():
        cr.save()
        cairo.Context.set_source_rgb(cr, *paper()['panel'])
        cairo.Context.fill(cr)
        cr.restore()
        return
    if style() == 'liquid' and _liq['src'] is not None:
        return _liquid_fill(cr)
    if _join['on'] and _lens_lib['now'] is not None:     # black, melting with the bar: niri draws the necks, this the body, without a rim
        body = cr.copy_path()
        if _lens_fill(cr):
            cr.new_path()
            cr.append_path(body)
            solid_fill(cr)
            return
        cr.new_path()
        cr.append_path(body)
    use = THEME.bg if sum(THEME.bg) > .03 else black
    cr.set_source_rgb(*use)
    cr.fill_preserve()
    rim_col = (0, 0, 0) if sum(use) > 1.5 else (1, 1, 1)
    cr.set_source_rgba(*rim_col, rim)
    cr.set_line_width(1)
    cr.stroke()


def glass_flat(cr, tint=.62, rim=False):
    """The body of a card that moves about (notifications), for which there is no picture of what is behind: smoked glass, or
    plain Material. Fills the current path; it stays only if the caller wants a rim of its own."""
    if paper():
        cairo.Context.set_source_rgb(cr, *paper()['high'])
    else:
        cr.set_source_rgba(.07, .075, .10, clamp(tint * 1.12))
    cairo.Context.fill_preserve(cr)
    if not rim:                            # drop the path, so the caller's own rim draws nothing
        cr.new_path()


# ======================================================================= liquid (refracting) glass
# Clear glass, no outline: the backdrop stays sharp and colourful, only a little darker; the shape shows because the
# light bends at the edge. Red and blue bend differently, so contrasts get thin coloured fringes across the whole pane.
LIQ_SRC = .85               # backdrop resolution, in pixels per logical pixel
LIQ_SCALE = .62             # lens resolution: the picture is soft and always moving
LIQ_VEIL = .24              # white over light glass
LIQ_CALM = .35             # seconds in which a stirred edge calms down to a third
LIQ_BEND = (14.0, 20.0)     # how far the picture is pulled in at the very edge, sideways and up/down
LIQ_BAND = (46.0, 60.0)     # how deep into the pane that reaches; where it is less than twice the bend, the edge shows a mirror image
LIQ_PIXELS = 105000         # and at most this many pixels
LIQ_FLOW = 5.0              # how far the endless flow carries the picture, in logical pixels
LIQ_PACE = .60              # its speed
LIQ_SOFT = 1.6              # softness, where the compositor draws the glass
LIQ_GLINT = .06             # light and shade that travel with it, so it shows on plain backdrops too
LIQ_BAR = 42                # height of the bar: its capsules are taken out of the backdrop
_liq = {'src': None, 'id': 0, 'at': 0.0, 'key': None, 'surf': None, 'lum': .3, 'light': False, 'decided': 0,
        'size': None, 't': 0.0, 'wob': 0.0, 'token': None, 'gain': 1.0, 'calm': True, 'inks': {}, 'odd': 0.0}
INK = (.09, .09, .11)       # text and icons on light glass


def liquid_load(full, lw, lh):
    """Turn a screenshot (h, w, 3 bytes) of a screen of lw x lh logical pixels into the backdrop the lens samples."""
    import numpy as np
    n = max(1, round(full.shape[1] / lw / LIQ_SRC)) * 2
    h, w = full.shape[0] // n, full.shape[1] // n
    img = np.zeros((h, w, 3), np.uint16)
    for k in range(n):                                  # average along the diagonal of each n x n block
        img += full[k::n, k::n][:h, :w]
    img //= n
    bar = int(LIQ_BAR * h / lh)
    if bar > 6:                                         # the bar: blend its bare top and bottom rows, over the capsules
        a, b = img[0].astype(np.float32), img[bar - 2].astype(np.float32)
        k = np.linspace(0, 1, bar - 1, dtype=np.float32)[:, None, None]
        img[:bar - 1] = (a * (1 - k) + b * k).astype(np.uint16)
    _liquid_take(np, img.astype(np.uint8), n, lw, lh)


def _liquid_take(np, raw, n, lw, lh):
    """A small picture of the screen, n times smaller than its real pixels, becomes the backdrop."""
    img = _soften(np, raw)
    h, w = img.shape[:2]
    _liq.update(screen=(lw, lh), raw=raw, step=n, src=img, token=None, gain=1.0, inks={}, odd=time.monotonic(), sx=w / lw, sy=h / lh, id=_liq['id'] + 1, at=time.monotonic(), key=None)
    _glass.update(lw=lw, lh=lh)


def _load_fast():
    """glass/glass.so: the pixel work in C. Without it (glass/build.sh makes it) numpy does the same, slower."""
    import ctypes as c
    try:
        lib = c.CDLL(str(Path(__file__).resolve().parent / 'glass/glass.so'))
        p, i, f = c.c_void_p, c.c_int, c.c_float
        lib.soften.argtypes, lib.soften.restype = (p, i, i, p), i
        lib.plant.argtypes, lib.plant.restype = (p, i, p, i, i, i, i, p, p, p, i, i, i), None
        lib.lens.argtypes, lib.lens.restype = (p, p, p, i, i, f, f, p, p, p, p, i, i, p, p, p, i, i, p, i), f
        lib.tint.argtypes, lib.tint.restype = (p, i, i, i, f, f, f, f), None
        return lib
    except (OSError, AttributeError):
        return None


_fast = _load_fast()


def _soften(np, img):
    """Soft, like looking through thick glass, but still a picture: small image in, twice as large uint8 out."""
    if _fast:
        a = np.ascontiguousarray(img, np.uint8)
        out = np.empty((a.shape[0] * 2, a.shape[1] * 2, 3), np.uint8)
        if _fast.soften(a.ctypes.data, a.shape[0], a.shape[1], out.ctypes.data):
            return out
    img = img.astype(np.uint16)
    img = _box(np, _box(np, img, 0), 1)
    f = img.astype(np.float32)
    grey = f.mean(axis=2, keepdims=True)
    img = np.clip(grey + (f - grey) * 1.18, 0, 255).astype(np.uint16)
    img = img.repeat(2, axis=0).repeat(2, axis=1)
    return _box(np, _box(np, img, 0), 1).astype(np.uint8)


# ---- what is behind the glass right now
# Best: the whole screen as niri draws it, minus the islands. That needs the layer rule in ~/.config/niri/archipel.kdl
# (block-out-from "screen-capture" kind="hide"), without which an island would see itself; so it is used only with that file.
# Otherwise, window by window:
# The snapshot is only the start. While an island is open, the helper livewin/livewin (see its source) keeps sending the
# picture of every window on screen, and the part behind the pane is repainted with it. Windows are captured one by one,
# so an island never sees itself. The wallpaper and the bar stay as they were in the snapshot.
_LIVE_BIN = Path(__file__).resolve().parent / 'livewin/livewin'
_LIVE_SLOT = 4 << 20
_live = {'gen': 0, 'wins': (), 'mem': None}


def _whole():
    """Do the islands stay out of screen captures?"""
    if desk.foreign():
        return desk.ruled()
    rules = Path.home() / '.config/niri'
    try:
        text = (rules / 'archipel.kdl').read_text()
        if Path(sys.argv[0]).stem in _OF_BAR and 'archipel-hide.kdl' in text:
            text = (rules / 'archipel-hide.kdl').read_text()                  # not there: this island is to be seen in captures
    except OSError:
        return False
    return 'kind="hide"' in text and 'island' in text


_OF_BAR = ('clock_island', 'media_island', 'notion_island', 'status_island', 'tray_island', 'grok_island')


def _niri(what):
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(1)
        c.connect(os.environ['NIRI_SOCKET'])
        c.sendall(json.dumps(what).encode() + b'\n')
        return json.loads(c.makefile().readline())['Ok'][what]


def _live_windows(lw, lh):
    """(id, x, y, w, h) of the windows on screen, lowest first."""
    act = {w['id'] for w in _niri('Workspaces') if w['is_active']}
    out = []
    for w in _niri('Windows'):
        lay = w['layout']
        pos, off, (ww, wh) = lay.get('tile_pos_in_workspace_view'), lay.get('window_offset_in_tile') or (0, 0), lay['window_size']
        if w['workspace_id'] not in act or not pos:
            continue
        x, y = pos[0] + off[0], pos[1] + off[1]
        if x + ww > 2 and y + wh > 2 and x < lw - 2 and y < lh - 2:
            t = w.get('focus_timestamp') or {}
            out.append(((w['is_floating'], w['is_focused'] or 0, t.get('secs', 0)), (w['id'], x, y, ww, wh)))
    return tuple(v for _k, v in sorted(out, key=lambda e: e[0]))[-8:]


def _live_run(gen, n, lw, lh):
    import mmap
    import subprocess
    proc, ids, k = None, None, 0
    whole = 'output:' + _liq['out'] if _liq.get('out') and _whole() else None
    path = None

    def stop():
        if proc:
            proc.stdin.close()                          # it leaves when its stdin closes, also if this island crashes
            try:
                proc.wait(1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    while _live['gen'] == gen:
        try:
            wins = ((whole, 0.0, 0.0, lw, lh),) if whole else _live_windows(lw, lh)
            now = sorted(w[0] for w in wins)
            if now != ids or (proc and proc.poll() is not None and k < 20):
                stop()
                proc, ids, k = None, now, k + 1
                _live.update(wins=(), mem=None)
                if now:
                    path = _SHARE / f'{os.getpid()}-{gen}-{k}.live'
                    proc = subprocess.Popen([str(_LIVE_BIN), str(path), str(n), '12' if _lens_lib['lib'] else '90'] + [str(i) for i in now],
                                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    for _ in range(250):
                        if path.exists() and path.stat().st_size == _LIVE_SLOT * len(now):
                            break
                        time.sleep(.002)
                    with open(path, 'rb') as f:
                        mem = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ)
                    if _live['gen'] == gen:
                        _live['mem'] = mem
            if _live['gen'] == gen:
                _live['wins'] = tuple((ids.index(w[0]), *w[1:]) for w in wins)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(.2)
    stop()


def _live_start(lw, lh):
    if not _LIVE_BIN.exists() or not os.environ.get('NIRI_SOCKET'):
        return
    import threading
    _SHARE.mkdir(mode=0o700, exist_ok=True)
    _live.update(gen=_live['gen'] + 1, wins=(), mem=None)
    threading.Thread(target=_live_run, args=(_live['gen'], _liq['step'], lw, lh), daemon=True).start()


def _live_first():
    """Start the live picture and take its first frame as the backdrop: several times quicker than a screenshot."""
    if not _LIVE_BIN.exists() or not _whole():
        return False
    try:
        import numpy as np
        out = _niri('FocusedOutput')
        log, mode = out['logical'], out['modes'][out['current_mode']]
        if log['transform'] != 'Normal':
            return False
        lw, lh = float(log['width']), float(log['height'])
        n = max(1, round(mode['width'] / lw / LIQ_SRC)) * 2
        _liq.update(out=out['name'], step=n)
        _live_start(lw, lh)
        end = time.monotonic() + .3
        while time.monotonic() < end:
            mem = _live['mem']
            if mem is not None and _live['wins']:
                head = np.frombuffer(mem, np.uint32, 4)
                seq, w, h = (int(v) for v in head[:3])
                if seq and not seq & 1:
                    raw = np.frombuffer(mem, np.uint8, w * h * 3, 16).reshape(h, w, 3)[..., ::-1].copy()
                    if int(head[0]) == seq:
                        _liquid_take(np, raw, n, lw, lh)
                        return True
            time.sleep(.001)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    _live_stop()
    return False


def _live_stop():
    _live.update(gen=_live['gen'] + 1, wins=(), mem=None)


def _live_step(sx, sy, w, h):
    """Repaint the part of the backdrop that this pane can show, if a window there has changed."""
    mem, wins, raw = _live['mem'], _live['wins'], _liq.get('raw')
    if mem is None or not wins or raw is None or 'lut' not in _liq:
        return
    import numpy as np
    H, W = raw.shape[:2]
    k = W / _glass['lw']                                # small pixels per logical pixel
    px, py = (b * _style['bend'] * 1.2 + LIQ_FLOW + 8 for b in LIQ_BEND)
    c0, c1 = max(0, int((sx - px) * k) - 4), min(W, int((sx + w + px) * k) + 5)
    r0, r1 = max(0, int((sy - py) * k) - 4), min(H, int((sy + h + py) * k) + 5)
    if c1 - c0 < 8 or r1 - r0 < 8:
        return
    heads = {i: np.frombuffer(mem, np.uint32, 4, i * _LIVE_SLOT) for i, *_ in wins}
    seen = tuple((i, int(heads[i][0]) & ~1, round(x, 1), round(y, 1)) for i, x, y, _w, _h in wins)
    token = (seen, c0, c1, r0, r1)
    if token == _liq['token'] and _liq['calm'] and time.monotonic() - _liq['odd'] < .5 and not changing():
        return
    part = raw[r0:r1, c0:c1].copy()
    for i, x, y, ww, wh in wins:
        for _try in range(3):
            seq, pw, ph = (int(v) for v in heads[i][:3])
            if seq and not seq & 1:
                if abs(pw - ww * k) > 5 or abs(ph - wh * k) > 5:        # an open menu widens the picture: wait it out
                    break
                pic = np.frombuffer(mem, np.uint8, pw * ph * 3, i * _LIVE_SLOT + 16).reshape(ph, pw, 3)
                ox, oy = round(x * k), round(y * k)
                a0, a1, b0, b1 = max(c0, ox), min(c1, ox + pw), max(r0, oy), min(r1, oy + ph)
                if a1 > a0 and b1 > b0:
                    got = pic[b0 - oy:b1 - oy, a0 - ox:a1 - ox, ::-1].copy()
                    if int(heads[i][0]) != seq:
                        time.sleep(.0005)
                        continue                        # a new picture arrived while copying
                    part[b0 - r0:b1 - r0, a0 - c0:a1 - c0] = got
                break
            time.sleep(.0005)
        else:
            return                                      # keep what is there: the old snapshot would flash up for a moment
    img = _soften(np, part)
    weigh = np.array((.3, .59, .11), np.float32)
    now, first = time.monotonic(), _liq['token'] is None
    # a scene that stays bright or dark for a while turns the glass light or dark; until then, and for scenes in between,
    # the picture is brought to where the text reads well
    plain = float((img[::8, ::8] @ weigh).mean() / 255)
    if (plain > .40) if _liq['light'] else (plain < .66):
        _liq['odd'] = now
    elif now - _liq.get('odd', now) > .9:
        _liq.update({'from': shade()}, light=not _liq['light'], odd=now, turned=now)      # it fades over: see shade()
    # both kinds of glass, each brought to where text reads well on it, and what lies between them during a change
    if _liq.get('curves') is None:
        _liq['curves'] = (_curve(np, False), _curve(np, True))
    kind, gains, luts, was = shade(), [], [], _liq.get('gains') or (None, None)
    pace, busy = math.exp(-min(.2, now - _liq.get('stepped', now)) / .10), False
    for light, curve in enumerate(_liq['curves']):
        lum = float((curve[img[::8, ::8]] @ weigh).mean() / 255)
        want = clamp((1 - .60) / max(.05, 1 - lum), .3, 1) if light else clamp(.46 / max(.05, lum), .3, 1)
        gain = lerp(want, was[light], pace) if was[light] is not None else 1.0 if light == _liq['light'] and first else want
        gains.append(gain)
        busy = busy or light == _liq['light'] and abs(gain - want) >= .01
        curve = curve.astype(np.float32)
        luts.append(255 - (255 - curve) * gain if light else curve * gain)
    _liq.update(token=token, gains=gains, calm=not busy, stepped=now)
    lut = (luts[0] + (luts[1] - luts[0]) * kind).astype(np.uint8)
    m = 4                                               # the rim of the part is not blurred properly
    t, b, lf, rt = (0 if r0 == 0 else m), img.shape[0] - (0 if r1 == H else m), (0 if c0 == 0 else m), img.shape[1] - (0 if c1 == W else m)
    y0, x0 = r0 * 2, c0 * 2
    if _fast:
        _fast.plant(img.ctypes.data, img.shape[1], lut.ctypes.data, t, b, lf, rt, *(p.ctypes.data for p in _liq['planes']), W * 2, y0, x0)
    else:
        for c in range(3):
            _liq['planes'][c][y0 + t:y0 + b, x0 + lf:x0 + rt] = lut[img[t:b, lf:rt, c]]
    gy, gx = -(-(y0 + t) // 8), -(-(x0 + lf) // 8)
    spot = lut[img[gy * 8 - y0:b:8, gx * 8 - x0:rt:8]] @ weigh / 255
    old = _liq['map'][gy:gy + spot.shape[0], gx:gx + spot.shape[1]]
    old += (spot[:old.shape[0], :old.shape[1]] - old) * (1.0 if first else .08)          # slowly: text must not flicker with the scene


def _box(np, a, axis):
    """5-wide box blur of a small uint16 image."""
    a = a if axis == 0 else a.swapaxes(0, 1)
    e = np.concatenate((a[:1], a[:1], a, a[-1:], a[-1:]))
    o = e[:-4] + e[1:-3]
    o += e[2:-2]
    o += e[3:-1]
    o += e[4:]
    o *= 51                                             # /5, without the slow division; 5 * 255 * 51 + 128 still fits
    o += 128
    o >>= 8
    return o if axis == 0 else o.swapaxes(0, 1)


def _pull(np, p, size, start, screen, axis, wob=0.0):
    """How far each position p of a pane looks outwards, along one axis, at its near and its far edge. The rounded edge
    squeezes in what lies beyond it, so a moving edge makes the picture stream. Never beyond the screen: nothing is there."""
    band = min(LIQ_BAND[axis], size * .45)
    bend = LIQ_BEND[axis] * _style['bend'] * band / LIQ_BAND[axis] * (1 + .2 * wob)
    a = np.clip(1 - p / band, 0, 1) ** 2 * min(bend, max(0.0, start))
    b = np.clip(1 - (size - p) / band, 0, 1) ** 2 * min(bend, max(0.0, screen - start - size))
    return a, b


def _seen(span, axis):
    """The stretch of the screen that shows through the resting glass at this stretch of it."""
    import numpy as np
    pane = _liq.get('pane')
    if pane is None:
        return span
    start, size = pane[axis], pane[axis + 2]
    p = np.array(span, np.float32) - start
    if p[1] < 0 or p[0] > size:
        return span
    a, b = _pull(np, np.clip(p, 0, size), size, start, _glass['lh' if axis else 'lw'], axis)
    return tuple(float(v) for v in start + p + b - a)


def _current(np, x, y, t):
    """The endless flow at screen positions x (row) and y (column): sideways shift, downward shift, light (-1..1).
    Long swells whose own phase is bent by other swells: they fold and roll like liquid instead of marching like waves."""
    a = x / 71 + 1.5 * np.sin(y / 88 + .43 * t) + .9 * np.sin((x + y) / 137 - .31 * t)
    b = y / 64 + 1.6 * np.sin(x / 97 - .37 * t) + .8 * np.sin((x - y) / 121 + .29 * t)
    u = .62 * np.sin(b + .71 * t) + .38 * np.sin(a * .8 - b * .6 - .53 * t)
    v = .62 * np.sin(a - .64 * t) + .38 * np.sin(a * .7 + b * .7 + .47 * t)
    return u, v, np.cos(b + .71 * t) * np.cos(a - .64 * t)


_blend = {}


def _spread(np, n, cells, q):
    """Matrix that turns values on a coarse grid into n smooth pixel values."""
    m = _blend.get((n, cells, q))
    if m is None:
        pos = np.linspace(0, cells - 1, n, dtype=np.float32)
        i = np.minimum(pos.astype(int), cells - 2)
        f = pos - i
        m = np.zeros((n, cells), np.float32)
        m[np.arange(n), i], m[np.arange(n), i + 1] = 1 - f, f
        if len(_blend) > 60:
            _blend.clear()
        _blend[(n, cells, q)] = m
    return m


def _lens(sx, sy, w, h, wob=0.0, t=0.0):
    """The refracted, flowing backdrop of a pane at screen position (sx, sy): (picture, light and shade or None when they are
    in the picture already, mean brightness, scale)."""
    import numpy as np
    src = _liq['src']
    H, W = src.shape[:2]
    q = min(LIQ_SCALE, math.sqrt(LIQ_PIXELS / (w * h)))                 # a big window gets a coarser picture, not a slower one
    nw, nh = max(2, math.ceil(w * q) + 1), max(2, math.ceil(h * q) + 1)
    X = (np.arange(nw, dtype=np.float32) + .5) / q
    Y = (np.arange(nh, dtype=np.float32) + .5) / q
    ax, bx = _pull(np, X, w, sx, W / _liq['sx'], 0, wob)
    ay, by = _pull(np, Y, h, sy, H / _liq['sy'], 1, wob)
    cw, ch_ = max(3, int(w / 10) + 1), max(3, int(h / 10) + 1)
    gx = sx + np.linspace(0, nw / q, cw, dtype=np.float32)[None, :]
    gy = sy + np.linspace(0, nh / q, ch_, dtype=np.float32)[:, None]
    u, v, light = _current(np, gx, gy, t * LIQ_PACE)
    amp = LIQ_FLOW * (1 + .5 * wob)
    v = v * (.3 + .7 * np.clip((gy - LIQ_BAR) / 50, 0, 1))              # calmer at the bar, where the title is
    if _fast:                                           # light, shade and tint go straight into the picture
        f32 = lambda a: np.ascontiguousarray(np.broadcast_to(a, (ch_, cw)), np.float32)
        px, py, bx, by = (np.ascontiguousarray(a, np.float32) for a in (sx + X, sy + Y, bx - ax, by - ay))
        u, v, g = f32(u * amp), f32(v * amp), f32(np.sign(light) * np.abs(light) ** 1.5 * LIQ_GLINT)
        f = cairo.ImageSurface(cairo.FORMAT_ARGB32, nw, nh)
        out = np.frombuffer(f.get_data(), np.uint8)
        lum = _fast.lens(*(p.ctypes.data for p in _liq['planes']), W, H, _liq['sx'], _liq['sy'], px.ctypes.data, bx.ctypes.data, py.ctypes.data,
                         by.ctypes.data, nw, nh, u.ctypes.data, v.ctypes.data, g.ctypes.data, cw, ch_, out.ctypes.data, f.get_stride())
        _fast.tint(out.ctypes.data, f.get_stride(), nw, nh, *two((.045, .055, .10, _smoke(lum)), (1, 1, 1, LIQ_VEIL)))
        f.mark_dirty()
        return f, None, lum, q
    My, Mx = _spread(np, nh, ch_, q), _spread(np, nw, cw, q).T
    U, V = My @ (u * amp).astype(np.float32) @ Mx, My @ (v * amp).astype(np.float32) @ Mx
    out = np.empty((nh, nw, 4), np.uint8)
    out[..., 3] = 255
    fx, fy = _liq['sx'], _liq['sy']
    for ch, k in ((0, .93), (1, 1.0), (2, 1.07)):                       # red and blue bend a little differently
        ix = ((sx + X + (bx - ax) * k)[None, :] + U * k) * fx
        iy = ((sy + Y + (by - ay) * k)[:, None] + V * k) * fy
        np.clip(ix, 0, W - 1, out=ix)
        np.clip(iy, 0, H - 1, out=iy)
        out[..., 2 - ch] = _liq['planes'][ch].ravel().take(iy.astype(np.int32) * W + ix.astype(np.int32))
    lum = float((out[::8, ::8, :3] @ np.array((.11, .59, .3), np.float32)).mean() / 255)

    def surface(a):
        f = cairo.ImageSurface(cairo.FORMAT_ARGB32, a.shape[1], a.shape[0])
        np.frombuffer(f.get_data(), np.uint8).reshape(a.shape[0], f.get_stride())[:, :a.shape[1] * 4] = a.reshape(a.shape[0], -1)
        f.mark_dirty()
        return f
    glint = np.zeros((ch_, cw, 4), np.uint8)                            # premultiplied: white where light gathers, black where it thins
    glint[..., 3] = np.abs(light) ** 1.5 * LIQ_GLINT * 255
    glint[..., :3] = np.where(light > 0, glint[..., 3], 0)[..., None]
    return surface(out), surface(glint), lum, q


def _path_radius(cr, x1, y1, x2):
    """Corner radius of the current rounded rectangle: where its top edge starts."""
    best = None
    for kind, pts in cr.copy_path_flat():
        if len(pts) == 2 and abs(pts[1] - y1) < .3:
            best = pts[0] - x1 if best is None else min(best, pts[0] - x1)
    return best if best is not None else 0.0


_TURN = .55                                             # seconds in which the glass goes from light to dark or back
_INK = .32                                              # and the words on it


def paper_slider(cr, x0, x1, y, v, held=0.0, thick=14.0, accent=None, alpha=1.0):
    """The slider of Material: a thick track, cut open around an upright handle that gets thinner while it is held."""
    c, fill, stroke = paper(), cairo.Context.fill, cairo.Context.set_source_rgba
    x, h, gap = lerp(x0, x1, clamp(v)), thick / 2, 6.0
    for a, b, colour, first in ((x0 - h, x - gap, accent or c['primary'], True), (x + gap, x1 + h, c['track'], False)):
        if b - a < 1.5:
            continue
        out, inn = min(h, (b - a) / 2), min(2.5, (b - a) / 2)
        l, r = (out, inn) if first else (inn, out)
        cr.new_sub_path()
        cr.arc(b - r, y - h + r, r, -math.pi / 2, 0)
        cr.arc(b - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(a + l, y + h - l, l, math.pi / 2, math.pi)
        cr.arc(a + l, y - h + l, l, math.pi, 1.5 * math.pi)
        cr.close_path()
        stroke(cr, *colour, alpha)
        fill(cr)
    if x1 - x > gap + 6:                                 # where it ends
        cr.new_sub_path()
        cr.arc(x1, y, 2.0, 0, math.tau)
        stroke(cr, *(accent or c['primary']), alpha)
        fill(cr)
    w, tall = lerp(4.0, 2.4, clamp(held)), thick + 16
    cr.new_sub_path()
    cr.arc(x, y - tall / 2 + w / 2, w / 2, math.pi, 0)
    cr.arc(x, y + tall / 2 - w / 2, w / 2, 0, math.pi)
    cr.close_path()
    stroke(cr, *(accent or c['primary']), alpha)
    fill(cr)


def paper_switch(cr, x, y, w, h, k, held=0.0):
    """The switch of Material: off, a small knob in an outlined track; on, a large one in a full track."""
    c, k = paper(), clamp(k)
    rrect(cr, x, y, w, h, h / 2)
    cairo.Context.set_source_rgb(cr, *mix(c['top'], c['primary'], k))
    cairo.Context.fill(cr)
    if k < .98:
        rrect(cr, x + .9, y + .9, w - 1.8, h - 1.8, h / 2 - .9)
        cairo.Context.set_source_rgba(cr, *c['outline'], 1 - k)
        cr.set_line_width(1.8)
        cairo.Context.stroke(cr)
    cr.new_sub_path()
    cr.arc(lerp(x + h / 2, x + w - h / 2, k), y + h / 2, lerp(h * .27, h * .39, k) + held, 0, math.tau)
    cairo.Context.set_source_rgb(cr, *mix(c['outline'], c['on_primary'], k))
    cairo.Context.fill(cr)


def is_light():
    """True whenever the panel currently being drawn has a light surface (needs dark ink and light controls)."""
    if paper():
        return not paper()['dark']
    if _join['on'] and _join.get('info'):
        return bool(_join['info'].get('light'))
    if style() == 'liquid':
        return _liq['src'] is not None and bool(_liq['light'])
    return _lum(THEME._bg) > .5


def shade():
    """0 on dark glass/panel, 1 on light glass/panel, in between while liquid glass changes from one to the other."""
    if paper():
        return 0.0 if paper()['dark'] else 1.0
    if _join['on'] and _join.get('info'):
        return 1.0 if _join['info'].get('light') else 0.0
    if style() != 'liquid' or _liq['src'] is None:
        return 1.0 if _lum(THEME._bg) > .5 else 0.0
    k = clamp((time.monotonic() - _liq.get('turned', -9)) / _TURN)
    return lerp(_liq.get('from', 0.0), 1.0 if _liq['light'] else 0.0, k * k * (3 - 2 * k))


def two(dark, light):
    """A colour (r, g, b, a) that is one thing on dark glass and another on light glass."""
    c = paper()
    if c and max(dark[:3]) - min(dark[:3]) < .12 and max(light[:3]) - min(light[:3]) < .12:
        a = dark[3] if c['dark'] else light[3]
        if min(dark[:3]) > .9 and max(light[:3]) < .2:   # words, lines and films
            return (*c['text'], a)
        if max(dark[:3]) < .5 and min(light[:3]) > .8:   # a control; stronger while the pointer is there
            return (*mix(c['button'], c['on_button'], .10 * clamp((a - .85) / .15) if a > .85 else 0), 1.0 if a > .6 else a)
    if not c and style() == 'black' and is_light():
        if max(dark[:3]) - min(dark[:3]) < .12 and max(light[:3]) - min(light[:3]) < .12 and max(dark[:3]) < .5 and min(light[:3]) > .8:
            v = .83 if light[3] > .88 else .89           # solid light panel: give white-on-glass controls visible soft grey fill
            return (v, v + .005, v + .015, light[3])
    k = shade()
    if k <= 0 or k >= 1:
        return light if k >= 1 else dark
    a = lerp(dark[3], light[3], k)
    return (*((lerp(p * dark[3], q * light[3], k) / a if a else 0) for p, q in zip(dark[:3], light[:3])), a)


def changing():
    """Is the glass or some text on it changing its colour just now? Then it wants every picture."""
    now = time.monotonic()
    return style() == 'liquid' and bool(_liq['src'] is not None) and (now - _liq.get('turned', -9) < _TURN + .05 or now - _liq.get('inked', -9) < _INK + .05)


def _smoke(lum):
    """Tint strength over dark and medium backdrops; bright ones get light glass instead."""
    k = clamp((lum - .30) / .25)
    return lerp(.10, .34, k * k * (3 - 2 * k))


def _curve(np, light):
    x = np.arange(256, dtype=np.float32) / 255
    return ((x ** .75 if light else x * (1 - .20 * x * x)) * 255).astype(np.uint8)


_room = {'h': 480}                                        # how high an island is once it is open, unless it says otherwise


def glass_room(h):
    """Tell how high the island will be: whether its glass is light or dark is decided by what is behind all of it."""
    _room['h'] = h


def _decide(sx, sy, w, h):
    """Light or dark glass, once per snapshot (so it never flips while the island grows)."""
    import numpy as np
    src, fx, fy = _liq['src'], _liq['sx'], _liq['sy']
    cx = sx + w / 2
    part = src[int(max(0, sy) * fy):int((max(sy + h, sy + _room['h'])) * fy):6, int(max(0, cx - 200) * fx):int((cx + 200) * fx):6]
    lum = float((part @ np.array((.3, .59, .11), np.float32)).mean() / 255) if part.size else .3
    light = lum > .56
    # even out what the text will sit on: light glass lifts dark patches, dark glass calms glaring ones
    _liq['lut'] = _curve(np, light)
    if _fast:
        H, W = src.shape[:2]
        src = np.ascontiguousarray(src)
        _liq['planes'] = [np.empty((H, W), np.uint8) for _c in range(3)]
        _fast.plant(src.ctypes.data, W, _liq['lut'].ctypes.data, 0, H, 0, W, *(p.ctypes.data for p in _liq['planes']), W, 0, 0)
        small = _liq['lut'][src[::8, ::8]]
    else:
        _liq['src'] = _liq['lut'][src]
        _liq['planes'] = [_liq['src'][..., c].copy() for c in range(3)]
        small = _liq['src'][::8, ::8]
    _liq['map'] = (small @ np.array((.3, .59, .11), np.float32)) / 255          # how bright each spot is, for the text on it
    _liq.update(light=light, decided=_liq['id'], size=None, wob=0.0, turned=-9.0, inked=-9.0, gains=None)


def fresh():
    """Has a new picture of what is behind come in that is not on the glass yet? Then it is time to draw, whatever the pace:
    waiting for one's turn is what makes glass lag behind."""
    mem, seen = _live['mem'], _liq['token']
    if mem is None or not seen or not _live['wins'] or time.monotonic() - _lens_lib['at'] < .2:
        return False
    import numpy as np
    try:
        now = np.frombuffer(mem, np.uint32, 1, seen[0][0][0] * _LIVE_SLOT)[0]
        return int(now) & ~1 != seen[0][0][1] and not int(now) & 1
    except (ValueError, IndexError, TypeError):
        return False


def flowing():
    """The liquid never rests: an island that would stop drawing when it is settled keeps going, at a calmer rate. Unless the
    compositor draws the glass: then only that goes on, see Lens._look()."""
    return not _flat['on'] and not paper() and style() == 'liquid' and _liq['src'] is not None and time.monotonic() - _lens_lib['at'] > .2


def _liquid_fill(cr):
    if _lens_lib['now'] is not None and _lens_fill(cr):
        return
    x1, y1, x2, y2 = cr.path_extents()
    w, h = max(2.0, x2 - x1), max(2.0, y2 - y1)
    dx, dy = cr.get_matrix().transform_point(x1 + w / 2, y1 + h / 2)      # from the centre: unchanged by a zoom animation
    sx, sy = dx - w / 2 + _glass['ox'], dy - h / 2 + _glass['oy']
    r = clamp(_path_radius(cr, x1, y1, x2), 1.0, min(w, h) / 2)
    _liquid_update(sx, sy, w, h, r)
    _liquid_paint(cr, x1, y1, w, h)


def _liquid_update(sx, sy, w, h, r):
    """Have the picture of a pane of this size at this place of the screen ready in _liq['surf']."""
    if _liq['decided'] != _liq['id']:
        _decide(sx, sy, w, h)
    now = time.monotonic()
    old, dt = _liq['size'], now - _liq['t']
    if old is None:                                     # just opened
        _liq.update(size=(w, h), t=now, wob=.5)
    elif dt > .5:                                       # drawing had stopped: the glass is calm
        _liq.update(size=(w, h), t=now, wob=0.0)
    elif dt > .004:
        speed = (abs(w - old[0]) + abs(h - old[1])) / dt
        e = max(_liq['wob'] * math.exp(-dt / LIQ_CALM), lerp(_liq['wob'], clamp(speed / 2400), .4))
        _liq.update(size=(w, h), t=now, wob=e if e > .012 else 0.0)
    wob = _liq['wob']
    key = (_liq['id'], round(sx, 1), round(sy, 1), round(w, 1), round(h, 1), round(r, 1))
    if key != _liq['key'] or fresh() or now - _liq['drawn'] > ((.013 if _fast else .028) if w * h < 4e5 else .028 if _fast else .045):
        _live_step(sx, sy, w, h)
        surf, glint, lum, q = _lens(sx, sy, w, h, wob, now)
        _liq.update(key=key, drawn=now, surf=surf, glint=glint, q=q, lum=lum, pane=(sx, sy, w, h))


def _liquid_paint(cr, x1, y1, w, h):
    cr.save()
    cr.clip()
    cr.save()
    cr.translate(x1, y1)
    cr.scale(1 / _liq['q'], 1 / _liq['q'])
    pat = cairo.SurfacePattern(_liq['surf'])
    pat.set_filter(cairo.FILTER_BILINEAR)
    pat.set_extend(cairo.EXTEND_PAD)
    cr.set_source(pat)
    cr.paint()
    cr.restore()
    g = _liq['glint']
    if g is None:
        cr.restore()
        cr.new_path()
        return
    cr.save()
    cr.translate(x1, y1)
    cr.scale(w / (g.get_width() - 1), h / (g.get_height() - 1))
    cr.translate(-.5, -.5)
    pat = cairo.SurfacePattern(g)
    pat.set_filter(cairo.FILTER_BILINEAR)
    pat.set_extend(cairo.EXTEND_PAD)
    cr.set_source(pat)
    cr.paint()
    cr.restore()
    cr.set_source_rgba(*two((.045, .055, .10, _smoke(_liq['lum'])), (1, 1, 1, LIQ_VEIL)))
    cr.paint()
    cr.restore()
    cr.new_path()


def surface_texture(surf):
    """A cairo surface as a texture for the graphics card."""
    surf.flush()
    return Gdk.MemoryTexture.new(surf.get_width(), surf.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                 GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())     # bytes: a memoryview goes over one by one


_pane = {'surf': None, 'texture': None, 'key': None}


# ---- glass drawn by the compositor
# niri with niri/lens.patch bends the picture behind an island itself, in the same frame in which it draws that picture:
# nothing can lag behind. All it needs is told by Lens.set() with every picture of ours.
_lens_lib = {'lib': None, 'tried': False, 'at': -9.0, 'fade': [], 'now': None, 'bare': False}
_BAR_AWAY = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / 'archipel/hidden'
_lenses = {}
_GFX_CODE = None


def make_context(part, name=None):
    """Create an isolated gfx module bound to surface `part` while sharing the process's lens.so & C caches."""
    global _GFX_CODE
    import types
    if _GFX_CODE is None:
        _GFX_CODE = compile(Path(__file__).read_text(), __file__, 'exec')
    mod = types.ModuleType('gfx_' + (name or part or 'default'))
    mod.__file__ = __file__
    exec(_GFX_CODE, mod.__dict__)
    mod._SURFACE_PART = part
    mod._lens_lib = _lens_lib
    return mod


def _lens_start():
    """The helper library, if this niri draws glass."""
    if not _lens_lib['tried']:
        _lens_lib['tried'] = True
        try:
            import ctypes as c
            lib = c.CDLL(str(Path(__file__).resolve().parent / 'lens/lens.so'))
            gtk = c.CDLL('libgtk-4.so.1')
            gtk.gdk_wayland_display_get_wl_display.argtypes, gtk.gdk_wayland_display_get_wl_display.restype = (c.c_void_p,), c.c_void_p
            v = c.POINTER(c.c_double)
            lib.lens_new.restype, lib.lens_start.argtypes, lib.lens_unset.argtypes = c.c_void_p, (c.c_void_p,), (c.c_void_p,)
            lib.lens_tune.argtypes = lib.lens_want.argtypes = (c.c_void_p, v)
            lib.lens_set.argtypes = (c.c_void_p, c.c_void_p, v, c.c_double, c.c_int, c.c_int)
            if hasattr(lib, 'lens_shape'):
                lib.lens_shape.argtypes, lib.lens_lend.argtypes = (c.c_void_p, c.c_int, c.c_int, v), (c.c_void_p, c.c_int)
            can = lib.lens_start(gtk.gdk_wayland_display_get_wl_display(hash(Gdk.Display.get_default())))
            if can:
                _lens_lib.update(lib=lib, can=can if hasattr(lib, 'lens_shape') else min(can, 4), six=c.c_double * 6, tune=c.c_double * 8, array=c.c_double * 13)
        except (OSError, AttributeError, ImportError):
            pass
    return _lens_lib['lib']


class Lens:
    """The glass of one window. redraw: called when what is written on the glass wants new colours. The flow itself goes on in
    lens/lens.c, one step with every picture on the screen."""

    def __init__(self, window, redraw=None):
        self.window, self.redraw, self.on, self.felt, self.drawn = window, redraw, False, -9.0, -9.0
        self.place, self.timer, self.inked, self.seen, self.lent = None, 0, None, None, ()
        lib = _lens_start()
        self.lens = lib and lib.lens_new()

    def set(self, x, y, w, h, r, alpha=1.0):
        """Glass here in the picture that is being drawn now. False: this compositor cannot, draw it yourself."""
        surface = self.window.get_surface() if self.lens and self.window.get_mapped() else None
        if _join['on'] and surface is not None:
            return self.lend(surface, {0: (x, y, w, h, r, _join_melt(x, y, w, h))})
        if surface is None or style() != 'liquid' or _liq['src'] is None or paper():
            return False
        now = time.monotonic()
        first = _liq['decided'] != _liq['id']
        if first:
            _decide(x + _glass['ox'], y + _glass['oy'], w, h)
        old, dt = _liq['size'], now - _liq['t']
        e = .5 if old is None else 0.0 if dt > .5 else max(_liq['wob'] * math.exp(-dt / LIQ_CALM), lerp(_liq['wob'], clamp(
            (abs(w - old[0]) + abs(h - old[1])) / max(dt, .001) / 2400), .4))
        _liq.update(size=(w, h), t=now, wob=e if e > .012 else 0.0)
        self.place, self.origin = (x, y, w, h, r, alpha), (_glass['ox'], _glass['oy'])
        want = self._want(now)
        if not _lens_lib['lib'].lens_set(self.lens, hash(surface), want, LIQ_PACE, _flow_skip(surface), first or now - self.drawn > .5 and not self.on):
            return False
        if _lens_lib['can'] > 1:
            k = _style['bend']
            _lens_lib['lib'].lens_tune(self.lens, _lens_lib['tune'](LIQ_BEND[0] * k, LIQ_BEND[1] * k, *LIQ_BAND, LIQ_FLOW, LIQ_GLINT, LIQ_VEIL, LIQ_SOFT))
        self.on, self.drawn, self.inked = True, now, self.seen
        if not self.timer:
            self.timer = GLib.timeout_add(LENS_LOOK, self._look)
        return True

    def lend(self, surface, shapes):
        """These bodies of glass, {number: (x, y, w, h, radius, how far it reaches out for others)}, become part of that of the bar."""
        lib, info = _lens_lib['lib'], _join['info']
        l, t = min(s[0] for s in shapes.values()), min(s[1] for s in shapes.values())
        r, b = max(s[0] + s[2] for s in shapes.values()), max(s[1] + s[3] for s in shapes.values())
        solid = bool(info.get('solid'))                 # black: see clay() in bar/pane.py
        what = _lens_lib['array'](l, t, r - l, b - t, 17, 1, 1.0 if info['light'] else 0.0, 1 if solid else .72, 1, 0 if solid else 1.0 if info['light'] else .55, 0, 0, 0)
        if not lib.lens_set(self.lens, hash(surface), what, 0.0, 1, 1):
            return False
        lib.lens_tune(self.lens, _lens_lib['tune'](*((0, 0, 1, 1) if solid else (17, 17, 6.5, 6.5)), 0, 0, 1.0 if solid and info['light'] else .87, .8))
        for i in {*shapes, *self.lent}:
            lib.lens_shape(self.lens, i, info['group'], _lens_lib['six'](*shapes.get(i, (0,) * 6)))
        lib.lens_lend(self.lens, 1)
        self.lent = tuple(shapes)
        self.on, self.drawn = True, time.monotonic()
        _lens_lib['at'], _join['body'] = self.drawn, True
        if not _join['went']:
            _join['went'] = True
            _tell(dict(go=_join['shared']))
        return True

    def _want(self, now):
        x, y, w, h, r, alpha = self.place
        # The picture of what is behind now only tells how bright it is there, for the text on the glass: a few looks a second do.
        sx, sy = x + self.origin[0], y + self.origin[1]
        if now - self.felt > .07:
            self.felt = now
            _lens_lib['bare'], _lens_lib['solid'] = _BAR_AWAY.exists(), _solid_bar()
            _live_step(sx, sy, w, h)
            spots, k = _liq['map'], _liq['sx'] / 8
            part = spots[int(max(0, sy) * k):int((sy + h) * k) + 1, int(max(0, sx) * k):int((sx + w) * k) + 1]
            _liq.update(lum=float(part.mean()) if part.size else _liq['lum'], pane=(sx, sy, w, h))
            self.seen = part.copy()
        dark, light = (g or 1.0 for g in _liq.get('gains') or (1.0, 1.0))
        _lens_lib['at'] = now
        return _lens_lib['array'](x, y, w, h, r, alpha, shade(), _smoke(_liq['lum']), dark, light, 0, _liq['wob'],
                                  0.0 if _lens_lib['bare'] else self._bar())

    @staticmethod
    def _bar():
        """What the compositor is to do about the bar behind the glass: see archipel-glass-v1.xml."""
        if _lens_lib['can'] > 3:                        # it shows what is really behind the bar
            return float(LIQ_BAR)
        # An older one can only guess what is there, and a guess jumps when a window moves past: better show the capsules too.
        # One line of it keeps the first one from looking beyond the top of the screen.
        return float(_lens_lib['can'] > 1) if not _lens_lib['solid'] else LIQ_BAR + 6.0 if _lens_lib['can'] < 2 else -LIQ_BAR - 6.0

    def _look(self):
        """While the glass is there: how bright is it behind it now?"""
        self.timer = 0
        if not self.on or not self.window.get_mapped():
            return False
        if _liq['src'] is None or style() != 'liquid' or paper():
            if self.redraw:
                self.redraw()                           # another style: the island draws itself again
            return False
        _lens_lib['lib'].lens_want(self.lens, self._want(time.monotonic()))
        if self.redraw and (changing() or self._elsewhere()):
            self.redraw()
        self.timer = GLib.timeout_add(16 if changing() else LENS_LOOK, self._look)
        return False

    def _elsewhere(self):
        """Has it become brighter or darker somewhere behind the words since they were drawn?"""
        a, b = self.inked, self.seen
        return a is None or b is None or a.shape != b.shape or a.size and float(abs(a - b).max()) > .04

    def off(self):
        if self.on:
            self.on = False
            for i in self.lent:
                _lens_lib['lib'].lens_shape(self.lens, i, 0, _lens_lib['six']())
            if self.lent:
                self.lent = ()
                _lens_lib['lib'].lens_lend(self.lens, 0)
            _lens_lib['lib'].lens_unset(self.lens)


# ---- islands that grow out of the bar (bar.face = "fused", see bar/fused.py)
# The bar makes room for the island and draws its glass together with its own, so that both melt; the island draws only what is
# on it. All that needs is told over a socket that stays open for as long as the island is there.
_join = dict(on=False, sock=None, name='', w=0.0, info=None, shared=False, went=False, left=False, told=False, body=False,
             rect=None, at=0.0, back_at=0.0, stir=1.0)


def join(name, w=0.0, shared=False):
    """May this island (the name of its component on the bar) grow out of the bar, this wide? What the bar says about it: x and top
    of the island, l and r of the component, high: of the bar, spots: {part: [left, right]}; None: it opens the way it always did.
    shared: from its first picture on it shows itself what stood on the bar there. Ask again when the width changes."""
    j = _join
    if j['on'] and j['name'] == name and not j['left'] and abs(j['w'] - w) < .5:
        return j['info']
    cur_style = style(force=True)
    if _flat['on'] or cur_style not in ('liquid', 'black') or paper() or not _lens_start() or _lens_lib['can'] < 5:
        return None
    info = {}
    for _try in range(2):
        try:
            if j['sock'] is None:
                j['sock'] = socket.socket(socket.AF_UNIX)
                j['sock'].settimeout(.2)
                j['sock'].connect(os.path.join(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid()), 'archipel/join.sock'))
            j['sock'].sendall((json.dumps(dict(join=name, w=w, style=cur_style)) + '\n').encode())
            said = b''
            while not said.endswith(b'\n'):
                more = j['sock'].recv(4096)
                if not more:
                    raise OSError
                said += more
            info = json.loads(said)
            break
        except (OSError, ValueError):
            info = {}
            if j['sock'] is not None:
                try:
                    j['sock'].close()
                except OSError:
                    pass
                j['sock'] = None
    if not info.get('ok'):
        _unjoin()
        return None
    if not j['on'] or j['left']:
        j.update(went=False, told=False, back_at=0.0, rect=None, stir=1.0)
    j.update(on=True, left=False, name=name, w=w, info=info, shared=shared)
    _live_stop()
    _liq.update(src=(), map=None, light=info['light'], turned=-9.0, inks={}, chosen=None)
    return info


def joined():
    """What the bar said, while this island is part of it; else None."""
    return _join['info'] if _join['on'] else None


def _tell(what):
    if _join['sock'] is not None:
        try:
            _join['sock'].sendall((json.dumps(what) + '\n').encode())
        except OSError:
            _join['sock'] = None


def leave():
    """The island begins to shrink back into the bar."""
    if _join['on'] and not _join['left']:
        _join['left'] = True
        _tell(dict(leave=1))


def back():
    """It is nearly there: what stands on the bar may show again."""
    if _join['on'] and _join['left'] and not _join['told']:
        _join['told'] = True
        _join['back_at'] = time.monotonic()
        _tell(dict(done=_join['shared']))


def _unjoin():
    j = _join
    if j['on']:
        leave()
        back()
        _liq.update(src=None, at=0.0, key=None, size=None, token=None, inks={}, decided=0, light=False)
    j['on'] = False
    if j['sock'] is not None:
        try:
            j['sock'].close()
        except OSError:
            pass
        j['sock'] = None


def _join_melt(x, y, w, h):
    """How far the glass reaches out for that beside it: far while it moves, hardly at rest, so that there stays a gap."""
    now, was = time.monotonic(), _join['rect']
    dt = clamp(now - _join['at'], .004, .1)
    speed = max(abs(a - b) for a, b in zip(was, (x, y, w, h))) / dt if was else 900.0
    _join.update(rect=(x, y, w, h), at=now, stir=max(_join['stir'] * math.exp(-dt / .16), clamp(speed / 320)))
    return 5.0 + 25.0 * _join['stir']


LENS_LOOK = 80                                          # milliseconds between two looks at how bright it is behind the glass


def _flow_skip(surface):
    """The flow is slow: on a fast screen a step with every second or third picture is just as smooth, for half the work."""
    monitor = surface.get_display().get_monitor_at_surface(surface)
    return max(1, round((monitor.get_refresh_rate() if monitor else 60000) / 1000 / 75))


def _lens_begin(area):
    """A picture of this widget begins. Only when it comes to its glass will there be some."""
    style()
    _join['body'] = False
    lib, _lens_lib['now'] = _lens_start() if area is not None else None, None
    _lens_lib['fade'].clear()
    win = lib and area.get_root()
    if not win:
        return
    lens = _lenses.get(win)
    if lens is None:
        lens = _lenses[win] = Lens(win, area.queue_draw)
    lens.off()
    _lens_lib['now'] = None if paper() else lens


def _lens_fill(cr):
    """Have the compositor put glass where the path is. Nothing of ours may be there, not even the shadow."""
    m, (x1, y1, x2, y2) = cr.get_matrix(), cr.path_extents()
    (ax, ay), (bx, by) = m.transform_point(x1, y1), m.transform_point(x2, y2)
    r = clamp(_path_radius(cr, x1, y1, x2) * m.xx, 1.0, max(1.0, min(bx - ax, by - ay) / 2))
    a = 1.0
    for f in _lens_lib['fade']:
        a *= clamp(f)
    if not _lens_lib['now'].set(ax, ay, bx - ax, by - ay, r, a):
        return False
    cr.save()
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cairo.Context.fill(cr)
    cr.restore()
    return True


def pane(x, y, w, h, r):
    """The body of an island for one that is put together on the graphics card: (texture, width, height, round already?) to be
    drawn at x, y of the window, or None for plain black. If it is not round already it has to be clipped."""
    probe = _probe
    if _cover['on']:
        rrect(probe, x, y, w, h, r)
        _cover_track(probe)
        probe.new_path()
    if style() == 'liquid' and _liq['src'] is not None and _fast and not paper():
        _liquid_update(x + _glass['ox'], y + _glass['oy'], w, h, r)
        if _pane['surf'] is not _liq['surf']:
            _pane.update(surf=_liq['surf'], texture=surface_texture(_liq['surf']))
        q = _liq['q']
        return _pane['texture'], _liq['surf'].get_width() / q, _liq['surf'].get_height() / q, False
    if style() == 'black' or _liq['src'] is None:
        return None
    key = paper() and (round(w), round(h), round(r), paper()['panel'])
    if not key or key != _pane['key']:
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(w) + 4, math.ceil(h) + 4)
        cr = cairo.Context(surf)
        ox, oy = _glass['ox'], _glass['oy']
        _glass.update(ox=ox + x - 2, oy=oy + y - 2)          # panel_fill looks from the corner of what it draws on
        rrect(cr, 2, 2, w, h, r)
        panel_fill(cr)
        _glass.update(ox=ox, oy=oy)
        _pane.update(key=key, surf=surf, texture=surface_texture(surf))
    return _pane['texture'], _pane['surf'].get_width(), _pane['surf'].get_height(), True


_probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
_asker = []


def ink_at(x, y, w, h):
    """(how dark text is at this place of the window just now: 0 white .. 1 nearly black, as on light glass; is it to be dark?)"""
    if paper():
        return (0.0, False) if paper()['dark'] else (1.0, True)
    if style() != 'liquid' or _liq['src'] is None or _liq.get('map') is None:
        return (1.0, True) if is_light() else (0.0, False)
    if not _asker:
        _asker.append(Skin(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)))
    dark = _asker[0].ink(x, y, w, h)[0]
    return _asker[0].level, bool(dark)


# ---- controls on clear glass
# The islands draw buttons and cards as faint white films, which turn to mud on clear glass. Skin is a cairo context
# that turns those films into solid dark chips and faint accent films into solid accent chips, without touching the
# islands' own drawing code; small accent marks and text on an accent chip become white.
def _ink_level(was, now):
    k = clamp((now - was[2]) / _INK)
    return lerp(was[1], 1.0 if was[0] else 0.0, k * k * (3 - 2 * k))


class Skin(cairo.Context):
    def __init__(self, *a):
        self.rgba = None
        self.chips = []
        self.inks = []           # the colour of words on each of them (Material)
        self.pads = []           # grey or white controls: what sits on them has the pane's usual colour
        self.as_is = False       # True: the colour has already been chosen by text_tone
        self.pic = False
        self.plain = False       # True: draw exactly as told (pictures, previews)
        self.level = 0.0         # how dark the ink is that ink() found last: 0 white .. 1 dark

    def set_source_rgba(self, r, g, b, a=1.0):
        self.rgba = (r, g, b, a)
        cairo.Context.set_source_rgba(self, r, g, b, a)

    def set_source_rgb(self, r, g, b):
        self.rgba = (r, g, b, 1.0)
        cairo.Context.set_source_rgb(self, r, g, b)

    def set_source(self, p):
        self.rgba = None
        cairo.Context.set_source(self, p)

    def set_source_surface(self, *a):
        self.rgba = None
        cairo.Context.set_source_surface(self, *a)

    def pop_group_to_source(self):
        self.rgba = None
        cairo.Context.pop_group_to_source(self)

    def on_colour(self, x, y):
        px, py = self.user_to_device(x, y)
        return any(a <= px <= c and b <= py <= d for a, b, c, d in self.chips)

    def words_on(self, x, y):
        """The colour of what stands on a coloured control here, or None."""
        px, py = self.user_to_device(x, y)
        for (a, b, c, d), ink in zip(reversed(self.chips), reversed(self.inks)):
            if a <= px <= c and b <= py <= d:
                return ink
        return None

    def ink(self, x, y, w, h):
        """(dark ink?, darkest, brightest) for something drawn at this place, by what shows through behind it. Its `level`
        then says how far a change from white to dark ink, or back, has come."""
        light, m = _liq['light'], _liq.get('map')
        self.level = kind = shade()
        px, py = self.user_to_device(x + w / 2, y + h / 2)
        if m is None or any(a <= px <= c and b <= py <= d for a, b, c, d in self.pads):
            return light, .9 if light else .3, .9 if light else .3
        x1, y1 = self.get_matrix().transform_point(x, y)
        x2, y2 = self.get_matrix().transform_point(x + w, y + h)
        fx, fy = _liq['sx'] / 8, _liq['sy'] / 8
        (xa, xb), (ya, yb) = (_seen(v, axis) for axis, v in enumerate(((min(x1, x2) + _glass['ox'], max(x1, x2) + _glass['ox']),
                                                                       (min(y1, y2) + _glass['oy'], max(y1, y2) + _glass['oy']))))
        i0, j0, i1, j1 = max(0, int(ya * fy)), max(0, int(xa * fx)), int(yb * fy) + 1, int(xb * fx) + 1
        part = m[i0:max(i1, i0 + 1), j0:max(j1, j0 + 1)]
        if not part.size:
            return light, .9 if light else .3, .9 if light else .3
        k, c = lerp(1 - _smoke(_liq['lum']), 1 - LIQ_VEIL, kind), LIQ_VEIL * kind
        mean, lo, hi = (float(v) * k + c for v in (part.mean(), part.min(), part.max()))
        spot, edge, now = (round(px / 6), round(py / 6)), lerp(.60, .46, kind), time.monotonic()
        was = _liq['inks'].get(spot)                     # [dark?, how dark it was when that changed, when]
        dark = mean > edge + (0 if was is None else -.07 if was[0] else .07)      # no flipping back and forth over a moving picture
        if now - _liq.get('turned', -9) < _TURN:
            dark = light                                 # the glass is changing over: the words go with it, not after it
        if len(_liq['inks']) > 800:
            _liq['inks'].clear()
        if was is None:
            was = _liq['inks'][spot] = [dark, 1.0 if dark else 0.0, -9.0]
        elif dark != was[0]:
            was[:] = [dark, _ink_level(was, now), now]
            _liq['inked'] = now
        self.level = _ink_level(was, now)
        return dark, lo, hi

    def _tone(self, stroke=False):
        c = self.rgba
        if self.plain:
            if self.pic and _liq['light'] and not stroke and c and min(c[:3]) > .84 and c[3] > .5:
                return .77, .82, .92, c[3]               # a white cup would vanish on light glass
            return None
        x1, y1, x2, y2 = self.path_extents()
        w, h = x2 - x1, y2 - y1
        if paper():
            return self._paper_tone(stroke, x1, y1, x2, y2, w, h)
        light = _liq['light']
        if c is None or c[3] < .012:
            if c is None and not stroke and 22 < w and 16 < h <= 260 and (w <= 260 or h < 70):      # not a glow over the whole pane
                self._chip(x1, y1, x2, y2)               # a gradient or picture: what sits on it stays white
            return None
        r, g, b, a = c
        vivid = max(r, g, b) - min(r, g, b) > .25
        mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        if vivid:
            if not stroke and 15 < w <= 22 and 15 < h <= 22 and a > .8:
                self._chip(x1, y1, x2, y2)               # a small badge, such as a tick on a dot
                return None
            if not stroke and w > 22 and h > 16:
                self._chip(x1, y1, x2, y2)
                return (r, g, b, clamp(a * 10, .4, 1)) if a < .5 else None
            if w < 34 and h < 34 and self.on_colour(*mid):
                return 1, 1, 1, a
            return None
        if min(r, g, b) < .6:
            return None
        if stroke or min(r, g, b) < .8 or a > .24 or w < 14 or h < 3:
            knob = not stroke and a > .9 and 9 < w < 26 and abs(w - h) < 1
            if not knob and not self.on_colour(*mid):
                self.ink(x1, y1, w, h)
                if self.level > 0:
                    return (*mix((r, g, b), INK, self.level), a)
            return None
        if h < 14:                                       # slider and progress tracks
            return two((.10, .10, .12, .50), (0, 0, 0, .16))
        if h > 330:                                      # a whole column: only a veil, still glass
            return two((.03, .04, .07, .30), (1, 1, 1, .22))
        k = clamp(a / .04, .2, 1)
        if light and self.on_colour(*mid):               # a control on a coloured row: a shade of that colour
            return 0, 0, 0, .20 * k
        if k > .4:
            self.pads.append((*self.user_to_device(x1, y1), *self.user_to_device(x2, y2)))
        v = .235 + a * .55
        return two((v, v * .985, v, .97 * k), (1, 1, 1, clamp(.62 + a * 1.6) * k))

    def _paper_tone(self, stroke, x1, y1, x2, y2, w, h):
        """What a colour of the black islands is in Material: white films become cards and tonal buttons, faint accents quiet
        containers, white marks take the colour of words."""
        c, own = paper(), self.rgba
        mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        if own is None or own[3] < .012:
            if own is None and not stroke and 22 < w and 16 < h <= 260 and (w <= 260 or h < 70):
                self._chip(x1, y1, x2, y2, (1, 1, 1))
            return None
        r, g, b, a = own
        there = self.words_on(*mid)
        if max(r, g, b) - min(r, g, b) > .25 or (r, g, b) in (c['primary'], c['error']):
            solid = tuple(round(v, 3) for v in (r, g, b))
            if stroke or w <= 14 or h <= 14 or (w <= 22 and h <= 22 and a <= .8):
                return (*there, a) if there and max(w, h) < 34 else None
            if a < .5:                                   # a faint one: a container of that hue
                ground, words, _ = M.container(solid, c['dark'])
                self._chip(x1, y1, x2, y2, words)
                return (*ground, clamp(a * 10, .4, 1))
            self._chip(x1, y1, x2, y2, M.on(solid))
            return None
        dark = (r, g, b) == c['text'] or min(r, g, b) >= .6      # white, or what has been said in our own colour of words
        if not dark:
            return None
        if stroke or a > .24 or w < 14 or h < 3:
            if not stroke and a > .9 and 9 < w < 26 and abs(w - h) < 1:                       # the knob of a switch
                return (*(there or c['outline']), a)
            return paper_ink((1, 1, 1, a), there)
        k = clamp(a / .04, .2, 1)
        if h < 14:                                       # slider and progress tracks
            return (*(there or c['track']), .35 if there else 1.0)
        if h > 330:                                      # a whole column
            return (*c['high'], .7 * k)
        if there:                                        # a control on a coloured row
            return (*there, .16 * k)
        if k > .4:
            self.pads.append((*self.user_to_device(x1, y1), *self.user_to_device(x2, y2)))
        inside = any(p[0] <= q <= p[2] and p[1] <= s <= p[3] for p in self.pads[:-1] for q, s in [self.user_to_device(*mid)]) if k > .4 else False
        if h <= 58 and w <= 230 or inside:               # a button
            return (*mix(c['button'], c['on_button'], clamp((a - .09) * 1.1, 0, .14)), k)
        return (*mix(c['card'], c['text'], clamp((a - .08) * .8, 0, .08)), k)

    def _chip(self, x1, y1, x2, y2, words=(1, 1, 1)):
        p, q = self.user_to_device(x1, y1), self.user_to_device(x2, y2)
        self.chips.append((*p, *q))
        self.inks.append(words)

    def mask_surface(self, *a):
        c = self.rgba
        if not self.plain and c and max(c[:3]) > .6 and not self.as_is:
            x, y = (a[1], a[2]) if len(a) > 2 else (0, 0)
            dx, dy = a[0].get_device_scale()
            mw, mh = a[0].get_width() / dx, a[0].get_height() / dy
            if paper():
                cairo.Context.set_source_rgba(self, *paper_ink(c, self.words_on(x + mw / 2, y + mh / 2)))
                cairo.Context.mask_surface(self, *a)
                cairo.Context.set_source_rgba(self, *c)
                return
            if not self.on_colour(x + mw / 2, y + mh / 2) and (self.ink(x, y, mw, mh), self.level)[1] > 0:
                c4 = (*c[:3], c[3] if len(c) > 3 else 1.0)
                cairo.Context.set_source_rgba(self, *(lerp(p, q, self.level) for p, q in zip(c4, dark_text(c))))
                cairo.Context.mask_surface(self, *a)
                cairo.Context.set_source_rgba(self, *c)
                return
        cairo.Context.mask_surface(self, *a)

    def _painted(self, op, stroke=False):
        t = self._tone(stroke)
        if t is None:
            return op(self)
        keep = self.rgba
        cairo.Context.set_source_rgba(self, *t)
        op(self)
        cairo.Context.set_source_rgba(self, *keep)

    def fill(self):
        self._painted(cairo.Context.fill)

    def fill_preserve(self):
        self._painted(cairo.Context.fill_preserve)

    def stroke(self):
        self._painted(cairo.Context.stroke, True)

    def stroke_preserve(self):
        self._painted(cairo.Context.stroke_preserve, True)


def skin(cr, area=None):
    """Call first thing in a draw function: the context to draw with in the current style. With the widget that is drawn, the
    compositor draws the glass if it can."""
    _lens_begin(area)
    if style() != 'liquid':
        return cr
    k = Skin(cr.get_target())
    k.set_matrix(cr.get_matrix())
    return k


def picture(fn):
    """Decorator for little drawings (a cloud, a cup): the clear style must not recolour their parts."""
    def wrap(cr, *a, **k):
        if not isinstance(cr, Skin):
            return fn(cr, *a, **k)
        old, cr.plain, cr.pic = cr.plain, True, True
        try:
            return fn(cr, *a, **k)
        finally:
            cr.plain, cr.pic = old, False
    return wrap


THEME = Theme()
