"""Stickers: how the bar's third face (bar.face = "stickers", components/stickers.py) is drawn and how it moves.

Every thing is a shape with the same shape, grown by a thick dark edge, below it. Both are drawn once with cairo, at the size
they rest in, and kept as textures: what moves is only put down elsewhere, turned and scaled. (Text that the graphics card has to
draw at ever new sizes keeps every size it ever had.) All edges lie below all fills, so letters that touch grow together.
"""
import colorsys
import math
import os
import random
import re
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path

import cairo
import gi
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango, PangoCairo

from draw import point, rect, rgba, rounded

gi.require_version('Rsvg', '2.0')
from gi.repository import Rsvg  # noqa: E402

NAVY = '#0c0a30'
CREAM, YELLOW, PINK, SKY, MINT, VIOLET, ORANGE = '#fff7e8', '#ffd23f', '#ff4a9a', '#59c9ff', '#45e6b4', '#b79dff', '#ff9238'
WHITE, GREY, RED, DIM = '#ffffff', '#cfcbea', '#ff5a5f', '#8f8bb0'
VIVID = (PINK, ORANGE, YELLOW, MINT, SKY, VIOLET)
HIGH, MID = 44.0, 22.0                                 # the strip, and the line everything stands on
MARGIN = 6.0                                           # room round a shape for its edge
HAN = re.compile(r'[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]')
JOINED = re.compile('[\u0590-\u10ff]')                 # scripts whose letters change with their neighbours stay in one piece
TAIL = re.compile('[\u0300-\u036f\u200d\ufe00-\ufe0f\U0001f3fb-\U0001f3ff\u20e3]')
_pics, _fonts = OrderedDict(), {}


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def mix(a, b, k):
    return a + (b - a) * k


def ease(k):
    return 4 * k * k * k if k < .5 else 1 - (-2 * k + 2) ** 3 / 2


def rgb(value):
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


# ------------------------------------------------------------------ pictures
class Pic:
    """A sticker: w x h around its middle, painted by paint(cairo). at(q) gives its two textures at q pixels per unit."""

    def __init__(self, w, h, paint, edge=2.6):
        self.w, self.h, self.paint, self.edge = w + 2 * MARGIN, h + 2 * MARGIN, paint, edge
        self.made = {}

    def at(self, q):
        hit = self.made.get(q)
        if hit is None:
            if len(self.made) > 5:
                self.made.clear()
            edge, fill = self.make(q)
            shape = texture(fill)
            hit = self.made[q] = shape if edge is fill else texture(edge), shape, fill.get_width(), fill.get_height()
        return hit

    def make(self, q):
        """(edge, shape) as cairo surfaces."""
        w, h = math.ceil(self.w * q), math.ceil(self.h * q)
        fill, edge = (cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h) for _ in range(2))
        cr = cairo.Context(fill)
        cr.translate(w / 2, h / 2)
        cr.scale(q, q)
        self.paint(cr)
        fill.flush()
        if not self.edge:
            return fill, fill
        cr, r = cairo.Context(edge), self.edge
        while r > 0:
            for i in range(20):
                a = i * math.pi / 10
                cr.set_source_surface(fill, math.cos(a) * r * q, math.sin(a) * r * q)
                cr.paint()
            r -= .9
        low = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)      # a little thicker below: it lies on something
        c = cairo.Context(low)
        c.set_source_surface(edge)
        c.paint()
        c.set_source_surface(edge, 0, 1.7 * q)
        c.paint()
        c.set_operator(cairo.OPERATOR_IN)
        c.set_source_rgb(*rgb(NAVY))
        c.paint()
        return low, fill


def texture(surface):
    surface.flush()
    return Gdk.MemoryTexture.new(surface.get_width(), surface.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                 GLib.Bytes.new(bytes(surface.get_data())), surface.get_stride())


def pic(key, w, h, paint, edge=2.6):
    """The same picture for the same key."""
    hit = _pics.get(key)
    if hit is None:
        hit = _pics[key] = Pic(w, h, paint, edge)
        if len(_pics) > 500:
            _pics.popitem(last=False)
    else:
        _pics.move_to_end(key)
    return hit


# ------------------------------------------------------------------ letters
def round_font():
    """Fredoka if it is installed; else the letters of Adwaita Sans get round corners from a thick pen."""
    if 'round' not in _fonts:
        have = {f.get_name() for f in PangoCairo.FontMap.get_default().list_families()}
        _fonts['round'] = 'Fredoka' if 'Fredoka' in have else None
    return _fonts['round']


def style(ch, z):
    """(font, its size, weight, how thick the pen is) for this letter at this size."""
    if HAN.match(ch) or JOINED.search(ch):
        return 'Source Han Sans CN, Noto Sans CJK SC', z * .93, 900, z * .03
    if round_font():
        return round_font(), z * 1.12, 700, 0
    if ch.isdigit():
        return 'Adwaita Sans, Inter, sans-serif', z * .98, 800, z * (.085 if z > 20 else .02)
    return 'Adwaita Sans, Inter, sans-serif', z * 1.03, 700, z * .03        # a, e and g keep their holes


def lay(cr, ch, z):
    name, size, weight, pen = style(ch, z)
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription(name)
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(Pango.Weight(weight))
    layout.set_font_description(font)
    layout.set_text(ch, -1)
    return layout, pen


_scrap = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4))
_wide = {}


def advance(ch, z):
    if ch == ' ':
        return z * .32
    hit = _wide.get((ch, z))
    if hit is None:
        if len(_wide) > 3000:
            _wide.clear()
        layout, pen = lay(_scrap, ch, z)
        hit = _wide[ch, z] = layout.get_size()[0] / Pango.SCALE + (z * .07 if HAN.match(ch) else max(z * .02, pen * .55))
    return hit


def letter(ch, z, color):
    def paint(cr):
        layout, pen = lay(cr, ch, z)
        cr.set_source_rgb(*rgb(color))
        cr.move_to(-layout.get_size()[0] / Pango.SCALE / 2, (z * .345 if HAN.match(ch) or JOINED.search(ch) else z * .36) - layout.get_baseline() / Pango.SCALE)
        if pen:
            cr.set_line_width(pen)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            PangoCairo.layout_path(cr, layout)
            cr.stroke_preserve()
            cr.new_path()
            cr.move_to(-layout.get_size()[0] / Pango.SCALE / 2, (z * .345 if HAN.match(ch) or JOINED.search(ch) else z * .36) - layout.get_baseline() / Pango.SCALE)
        PangoCairo.show_layout(cr, layout)
    return pic(('letter', ch, z, color), advance(ch, z) + 2, z * 1.3, paint, 2.6 if z > 16 else 2.1)


def split(text):
    """The letters of a text, with what belongs to a letter kept at it."""
    if JOINED.search(text):
        return [text]
    out = []
    for ch in text:
        if out and (TAIL.match(ch) or out[-1].endswith('\u200d')):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def shorten(text, z, limit, gap=0.0):
    """As much of it as fits."""
    letters = split(' '.join(text.split()))
    total, keep = 0.0, []
    for ch in letters:
        total += advance(ch, z) + gap
        if total > limit:
            while keep and sum(advance(c, z) + gap for c in keep) + advance('…', z) > limit:
                keep.pop()
            return ''.join(keep).rstrip() + '…'
        keep.append(ch)
    return ''.join(keep)


# ------------------------------------------------------------------ signs, on a field of 24 x 24
SIGNS = dict(
    bell=[('fill', 'M12 2.6c-4 0-6.700 2.900-6.700 6.800v3.200c0 1-.4 1.800-1.100 2.700l-.7.9c-.8 1.100 0 2.300 1.200 2.300h14.600c1.200 0 2-1.200 1.200-2.300l-.7-.9c-.7-.9-1.100-1.700-1.100-2.700V9.400c0-3.900-2.700-6.800-6.700-6.800z')],
    clap=[('fill', 'M9.600 20.600a2.400 2.400 0 1 0 4.800 0a2.400 2.400 0 1 0-4.800 0z')],
    speaker=[('fill', 'M3.500 9h3.200l4.600-4.300c.8-.7 1.900-.2 1.900.9v12.800c0 1.100-1.100 1.600-1.900.9L6.700 15H3.500C2.700 15 2 14.300 2 13.500v-3C2 9.700 2.700 9 3.500 9z')],
    wave1=[(2.9, 'M16.800 9.200a4.200 4.200 0 0 1 0 5.600')], wave2=[(2.9, 'M19.800 6.200a8.600 8.600 0 0 1 0 11.600')], cross=[(2.9, 'M16.800 9.800l4.400 4.400M21.200 9.800l-4.400 4.400')],
    arc2=[(3.3, 'M2.800 9.600a13.200 13.200 0 0 1 18.400 0')], arc1=[(3.3, 'M6.600 14a7.800 7.800 0 0 1 10.800 0')], arc0=[('fill', 'M9.700 18.600a2.300 2.300 0 1 0 4.600 0a2.300 2.300 0 1 0-4.600 0z')],
    slash=[(3.0, 'M4.500 3.500l15 17')],
    bulb=[('fill', 'M12 2.200a7 7 0 0 0-4.200 12.600c.8.6 1.200 1.300 1.200 2.200h6c0-.9.4-1.600 1.200-2.200A7 7 0 0 0 12 2.200z'), ('fill', 'M10.500 18.200h3a1.700 1.700 0 0 1 0 3.400h-3a1.700 1.700 0 0 1 0-3.400z')],
    blue=[(3.0, 'M6.500 7.500l11 9L12 21.300V2.700l5.500 4.800-11 9')],
    tray=[('fill', 'M5.500 9.500h13c1.300 0 1.900 1.500 1 2.400l-6.300 6.300a1.700 1.700 0 0 1-2.400 0L4.500 11.900c-.9-.9-.3-2.400 1-2.400z')],
    bolt=[('fill', 'M13.500 3.500L6.500 13h4.500l-1 7.500L17.500 11H13z')])


def sketch(cr, name, color):
    """One of SIGNS; librsvg reads the paths."""
    body = ''.join('<path d="%s" fill="%s" stroke="%s" stroke-width="%s" stroke-linecap="round" stroke-linejoin="round"/>'
                   % (d, color if how == 'fill' else 'none', 'none' if how == 'fill' else color, 0 if how == 'fill' else how) for how, d in SIGNS[name])
    vector(cr, '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">%s</svg>' % body, 24)


def vector(cr, svg, size):
    """An SVG around the middle."""
    box = Rsvg.Rectangle()
    box.x = box.y = -size / 2
    box.width = box.height = size
    Rsvg.Handle.new_from_data(svg.encode()).render_document(cr, box)


def sign(names, size, color, others=()):
    """names: one or several of SIGNS in one picture; others: [(name, colour)] that lie with them."""
    names = (names,) if isinstance(names, str) else names

    def paint(cr):
        cr.scale(size / 24, size / 24)
        for n, c in (*others, *((n, color) for n in names)):
            sketch(cr, n, c)
    return pic(('sign', names, size, color, others), size, size, paint)


def ball(r, color):
    def paint(cr):
        cr.arc(0, 0, r, 0, math.tau)
        cr.set_source_rgb(*rgb(color))
        cr.fill()
    return pic(('ball', r, color), 2 * r, 2 * r, paint)


def eyes(cr, color, shut, look=0.0):
    cr.set_source_rgb(*rgb(color))
    for e in (-2.6 + look, 3.1 + look):
        if shut:
            cr.set_line_width(1.3)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(e - 1.5, -.4)
            cr.curve_to(e - .5, .55, e + .5, .55, e + 1.5, -.4)
            cr.stroke()
        else:
            cr.save()
            cr.translate(e, -.6)
            cr.scale(1.35, 2.15)
            cr.arc(0, 0, 1, 0, math.tau)
            cr.restore()
            cr.fill()


def sun(shut, night):
    """The face in the middle of the rays."""
    def paint(cr):
        cr.arc(0, 0, 9.2, 0, math.tau)
        cr.set_source_rgb(*rgb('#ffe9a8' if night else YELLOW))
        cr.fill()
        for e in (-5.6, 5.6):
            cr.arc(e, 2.6, 1.7, 0, math.tau)
            cr.set_source_rgba(*rgb('#ff9a5c'), .53)
            cr.fill()
        cr.scale(.92, .92)
        eyes(cr, '#3a3566' if night else '#5a2c00', shut)
    return pic(('sun', shut, night), 20, 20, paint)


def rays(night):
    """Twelve of them, one step each second; at night four small stars go round instead."""
    def paint(cr):
        cr.set_source_rgb(*rgb('#cfd6ff' if night else YELLOW))
        for i in range(12):
            cr.save()
            cr.rotate(i * math.pi / 6)
            if not night:
                box(cr, -1.5, -15.4, 3, 3.6 if i % 3 else 5, 1.5)
            elif i % 3 == 0:
                cr.translate(0, -13.6)
                r = 2.7 if i % 2 else 2.1
                cr.move_to(0, -r)
                for x, y in ((r, 0), (0, r), (-r, 0), (0, -r)):
                    cr.curve_to(*cr.get_current_point(), 0, 0, x, y)
            cr.fill()
            cr.restore()
    return pic(('rays', night), 34, 34, paint)


def box(cr, x, y, w, h, *r):
    """A box with round corners: one radius, or one for each corner from the upper left clockwise."""
    a, b, c, d = r * 4 if len(r) == 1 else r
    cr.new_sub_path()
    cr.arc(x + w - b, y + b, b, -math.pi / 2, 0)
    cr.arc(x + w - c, y + h - c, c, 0, math.pi / 2)
    cr.arc(x + d, y + h - d, d, math.pi / 2, math.pi)
    cr.arc(x + a, y + a, a, math.pi, math.pi * 1.5)
    cr.close_path()


def page(day):
    """A leaf of the calendar."""
    def paint(cr):
        box(cr, -12, -12, 24, 24.5, 6)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        box(cr, -12, -12, 24, 8, 6, 6, .1, .1)
        cr.set_source_rgb(*rgb(RED))
        cr.fill()
        z = 14.0
        cr.translate(-sum(advance(c, z) for c in str(day)) / 2, 4.1)
        for c in str(day):
            layout, pen = lay(cr, c, z)
            w = advance(c, z)
            cr.save()
            cr.translate(w / 2 - layout.get_size()[0] / Pango.SCALE / 2, z * .36 - layout.get_baseline() / Pango.SCALE)
            cr.set_source_rgb(*rgb('#231d45'))
            cr.move_to(0, 0)
            PangoCairo.show_layout(cr, layout)
            cr.restore()
            cr.translate(w, 0)
    return pic(('page', day), 25, 26, paint)


def cover(url):
    """The picture of a song, if it lies on this computer."""
    try:
        parts = urllib.parse.urlparse(url)
        if parts.scheme != 'file':
            return None
        full = GdkPixbuf.Pixbuf.new_from_file_at_scale(urllib.parse.unquote(parts.path), 128, 128, True)
        n = min(full.get_width(), full.get_height())
        return full.new_subpixbuf((full.get_width() - n) // 2, (full.get_height() - n) // 2, n, n)
    except (GLib.Error, TypeError, ValueError):
        return None


def colour_of(image, name):
    """One of the vivid colours: the one its picture has most of, or always the same one for a name."""
    if image is not None:
        small = image.scale_simple(12, 12, GdkPixbuf.InterpType.BILINEAR)
        data, n, row, votes = small.get_pixels(), small.get_n_channels(), small.get_rowstride(), dict.fromkeys(VIVID, 0.0)
        hues = {c: colorsys.rgb_to_hsv(*rgb(c))[0] for c in VIVID}
        for y in range(12):
            for x in range(12):
                h, s, v = colorsys.rgb_to_hsv(*(b / 255 for b in data[y * row + x * n:y * row + x * n + 3]))
                near = min(VIVID, key=lambda c: min(abs(hues[c] - h), 1 - abs(hues[c] - h)))
                votes[near] += s * v
        best = max(votes, key=votes.get)
        if votes[best] > 4:
            return best
    return VIVID[sum(name.encode()) % len(VIVID)]


def disc(image, color, key):
    """A record with the picture of the song on it."""
    def paint(cr):
        cr.arc(0, 0, 16, 0, math.tau)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        cr.save()
        cr.arc(0, 0, 13.6, 0, math.tau)
        cr.clip()
        cr.set_source_rgb(*(v * .55 for v in rgb(color)))
        cr.paint()
        if image is not None:
            k = 27.6 / image.get_width()
            cr.scale(k, k)
            Gdk.cairo_set_source_pixbuf(cr, image, -image.get_width() / 2, -image.get_height() / 2)
            cr.paint()
            cr.scale(1 / k, 1 / k)
            cr.set_source_rgba(*rgb(color), .22)
            cr.paint()
        else:
            for i in range(3):                             # without a picture: three blades, so that one sees it turn
                cr.move_to(0, 0)
                cr.arc(0, 0, 14, i * math.tau / 3, i * math.tau / 3 + .8)
                cr.set_source_rgba(*rgb(color), .9)
                cr.fill()
        cr.restore()
        cr.set_line_width(.7)
        for r in (8.5, 11):
            cr.arc(0, 0, r, 0, math.tau)
            cr.set_source_rgba(1, 1, 1, .4)
            cr.stroke()
        for r, c in ((5, rgb(color)), (1.7, (1, 1, 1))):
            cr.arc(0, 0, r, 0, math.tau)
            cr.set_source_rgb(*c)
            cr.fill()
    return pic(('disc', key, color), 32, 32, paint)


def _user_icon(gicon):
    """Fallback scan of ~/.local/share/icons when Gtk.IconTheme has a stale cache or returns image-missing."""
    names = []
    if isinstance(gicon, str):
        names = [gicon, gicon.lower()]
    elif isinstance(gicon, Gio.ThemedIcon):
        for n in gicon.get_names() or ():
            names.extend((n, n.lower()))
    base = Path.home() / '.local/share/icons/hicolor'
    for n in dict.fromkeys(x for x in names if x and not x.endswith('-symbolic')):
        for sub in ('scalable/apps', '256x256/apps', '128x128/apps', '64x64/apps', '48x48/apps', '512x512/apps'):
            for ext in ('.svg', '.png'):
                p = base / sub / (n + ext)
                if p.is_file():
                    return str(p)
        for ext in ('.svg', '.png'):
            p = Path.home() / '.local/share/icons' / (n + ext)
            if p.is_file():
                return str(p)
    return None


def program(gicon, key):
    """The icon of a program, 30 across."""
    def paint(cr):
        image = None
        try:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            path = None
            if isinstance(gicon, str) and gicon.startswith('/'):
                path = gicon
            elif gicon is not None:
                icon = Gio.ThemedIcon.new(gicon) if isinstance(gicon, str) else gicon
                found = theme.lookup_by_gicon(icon, 64, 2, Gtk.TextDirection.NONE, 0)
                path = found.get_file().get_path() if found and found.get_file() else None
            if not path or os.path.basename(path).startswith('image-missing'):
                path = _user_icon(gicon)
            image = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 128, 128, True) if path else None
        except (GLib.Error, TypeError, AttributeError):
            pass
        if image is None:                                  # no icon: a tile with its first letter
            box(cr, -13, -13, 26, 26, 8)
            cr.set_source_rgb(*rgb(VIOLET))
            cr.fill()
            layout, _pen = lay(cr, (str(key).rsplit('.', 1)[-1] or '?')[0].upper(), 17)
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(-layout.get_size()[0] / Pango.SCALE / 2, 6.1 - layout.get_baseline() / Pango.SCALE)
            PangoCairo.show_layout(cr, layout)
            return
        k = 30 / max(image.get_width(), image.get_height())
        cr.scale(k, k)
        Gdk.cairo_set_source_pixbuf(cr, image, -image.get_width() / 2, -image.get_height() / 2)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint()
    return pic(('program', key), 30, 30, paint)


OWN = dict(                                                # the three that got a body of their own; ours: 24 across round 0, 0
    blob=[('{c}', 'M-9.500 9V-1.500a9.500 9.500 0 0 1 19 0V9l-3.200-2.400L3.200 9 0 6.600-3.200 9l-3.200-2.400z')],
    hex=[('{c}', 'M0-10l8 4.600a2.600 2.600 0 0 1 1.300 2.200v6.400a2.600 2.600 0 0 1-1.300 2.200L0 10l-8-4.600a2.600 2.600 0 0 1-1.300-2.200v-6.400A2.600 2.600 0 0 1-8-5.400z')],
    pumpkin=[('#3aa657', 'M-1.200-8.500l1.200-3c.5-1.200 2.600-.8 2.300.6l-.6 2.400z'), ('{c}', 'M-10.600.8a10.600 8.800 0 1 0 21.200 0a10.600 8.800 0 1 0-21.200 0z')])


def friend(shape, color, shut, look, shapes):
    """One of Grok Bot's faces."""
    def paint(cr):
        if shape in OWN:
            body = ''.join('<path d="%s" fill="%s"/>' % (d, c.format(c=color)) for c, d in OWN[shape])
            if shape == 'pumpkin':
                body += '<path d="M-4.500-6c-2 4-2 9.500 0 13.500M4.500-6c2 4 2 9.500 0 13.500" fill="none" stroke="#00000022" stroke-width="1.300"/>'
            vector(cr, '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="-12 -12 24 24">%s</svg>' % body, 26.9)
        else:
            vector(cr, '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"><g fill="%s" color="%s">%s</g></svg>'
                   % (color, color, shapes.get(shape) or shapes['blob']), 25.5)
        cr.scale(1.12, 1.12)
        eyes(cr, '#16161c', shut, look)
    return pic(('friend', shape, color, shut, look), 26, 27, paint)


def cell(level, color, charging):
    """The battery."""
    def paint(cr):
        box(cr, -12, -6.5, 22, 13, 4)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        box(cr, 10.4, -2.6, 2.6, 5.2, 1.2)
        cr.fill()
        box(cr, -10, -4.5, max(3.0, 18 * level / 100), 9, 2.4)
        cr.set_source_rgb(*rgb(color))
        cr.fill()
        if charging:
            cr.translate(-1, 0)
            cr.scale(.62, .62)
            sketch(cr, 'bolt', '#231d45')
    return pic(('cell', level, color, charging), 26, 14, paint)


# ------------------------------------------------------------------ motion
class Sp:
    """A spring: x runs to t with stiffness k and friction c."""
    __slots__ = ('x', 'v', 't', 'k', 'c', 'near')

    def __init__(self, x, k, c, near=.02):
        self.x = self.t = float(x)
        self.v, self.k, self.c, self.near = 0.0, k, c, near

    def step(self, dt, near=None):
        """True while it moves."""
        if near is None:
            near = self.near
        if self.x == self.t and not self.v:
            return False
        h = dt / 4
        for _ in range(4):
            self.v += ((self.t - self.x) * self.k - self.v * self.c) * h
            self.x += self.v * h
        if abs(self.x - self.t) < near and abs(self.v) < near * 25:
            self.x, self.v = self.t, 0.0
        return True

    def snap(self, x):
        self.x = self.t = float(x)
        self.v = 0.0


class Body:
    """One sticker and where it is. base: how large it rests; tilt, off: how it lies when nothing happens."""

    def __init__(self, picture, x=0.0, base=1.0, pop=False, wait=0.0, tilt=0.0, off=0.0, fine=False):
        self.fine = fine                                   # it is hardly ever upright: drawn twice as fine
        self.pic, self.base, self.wait, self.tilt, self.off = picture, base, wait, tilt, off
        self.x, self.y, self.r = Sp(x, 260, 24), Sp(0, 300, 13), Sp(0, 210, 9)
        self.s, self.q = Sp(0 if pop else base, 330, 17), Sp(0, 340, 11)
        self.s.t = base
        self.fly = None                                    # thrown away: [vx, vy, how fast it turns]
        self.hop = self.sway = self.swell = 0.0            # what the music does with it
        self.near = 0.0                                    # how close the pointer is, 0..1
        self.turned = None                                 # since when it is being turned over
        self.pale = 1.0
        self.fade, self.twin = None, None                  # a spring for its opacity; the picture of it on a coloured ground
        self.calm = False                                  # its moving alone is no reason to hurry

    def step(self, dt):
        """True while something moves."""
        if self.wait > 0:
            self.wait -= dt
            return True
        if self.fly:
            f = self.fly
            f[1] += 1500 * dt
            self.x.x += f[0] * dt
            self.y.x += f[1] * dt
            self.r.x += f[2] * dt
            return True
        if self.s.t:
            self.s.t = self.base
        a, b, c = self.x.step(dt), self.y.step(dt), self.r.step(dt, .05)
        d, e = self.s.step(dt, .002), self.q.step(dt, .002)
        if self.fade is not None:
            a = self.fade.step(dt, .004) or a
        return a or b or c or d or e or self.turned is not None

    @property
    def lost(self):
        return self.y.x > 60 if self.fly else self.s.t == 0 and self.s.x < .03 or self.fade is not None and self.fade.t == 0 and self.fade.x < .03

    def kick(self, v=130):
        self.y.v -= v
        self.q.v -= v * .035

    def toss(self, vx, vy):
        self.fly = [vx, vy, (1 if vx > 0 else -1) * random.uniform(200, 600)]

    def shrink(self, k=900, c=60):
        self.s.t, self.s.k, self.s.c = 0.0, k, c

    def turn(self, now):
        self.turned = now

    def slide(self, wait=0.0, by=15.0):
        """It comes from below, out of nothing."""
        self.wait, self.fade = wait, Sp(0, 150, 24)
        self.fade.t = 1.0
        self.y.x, self.y.k, self.y.c = by, 240, 24

    def rise(self, by=15.0):
        """It leaves upwards, into nothing."""
        self.fade = self.fade or Sp(1, 150, 24)
        self.fade.t, self.fade.k, self.fade.c, self.wait = 0.0, 260, 32, 0.0
        self.y.t, self.y.k, self.y.c = -by, 240, 31

    def put(self, snap, layer, scale, now, twin=False):
        """layer 0: the edge, 1: the shape; twin: as it looks on a coloured ground."""
        if self.wait > 0:
            return
        near, s = self.near, self.s.x
        if s <= .01:
            return
        base = max(.05, round(self.base / .05) * .05)
        p = self.twin or self.pic if twin else self.pic
        got = p.at(round(scale * base * (2 if self.tilt or self.fine else 1), 4))
        size = s / self.base * base * (1 + self.swell + near * .2)
        angle = self.tilt + self.r.x + self.sway - near * 5
        y = MID + self.off + self.y.x + self.hop - near * 2.6
        squash = self.q.x + self.swell * .4
        flip = 1.0
        if self.turned is not None:
            t = (now - self.turned) / .22
            flip = max(.05, abs(1 - 2 * t)) if t < 1 else 1.0
        shown = self.pale if self.fade is None else self.pale * clamp(self.fade.x)
        if shown < .01 and layer:
            return
        pale = layer and shown < .99
        if pale:
            snap.push_opacity(shown)
        if angle % 360 == 0 and abs(size - base) < .003 and not squash and flip == 1:
            w, h = got[2] / scale, got[3] / scale          # dot for dot
            snap.append_texture(got[layer], rect(round((self.x.x - w / 2) * scale) / scale, round((y - h / 2) * scale) / scale, w, h))
        else:
            snap.save()
            snap.translate(point(self.x.x, y))
            snap.rotate(angle)
            snap.scale(size * flip * (1 - squash * .5), size * (1 + squash * .5))
            snap.append_texture(got[layer], rect(-p.w / 2, -p.h / 2, p.w, p.h))
            snap.restore()
        if pale:
            snap.pop()


class Word:
    """A text of loose letters. set() keeps those that stay the same, throws the others away and lets new ones pop up."""

    def __init__(self, home, z, color, gap=0.0, jitter=False, soft=True, make=None, wide=None, slide=False):
        # make(letter, size, colour) gives (its picture, its picture on a coloured ground); wide(letter, size) its width
        self.make = make or (lambda ch, z, color: (letter(ch, z, color), None))
        self.wide, self.slide = wide or advance, slide
        self.home, self.z, self.color, self.gap, self.jitter, self.soft = home, z, color, gap, jitter, soft
        self.text, self.parts, self.bodies, self.x, self.base = '', [], [], 0.0, 1.0

    def width(self):
        return sum(self.wide(c, self.z) + self.gap for c in self.parts) * self.base

    def set(self, text, color=None, first=False, wait=.05, pace=.03, all_new=False):
        color = color or self.color
        old, before = self.bodies, self.parts
        self.text, self.parts, self.bodies = text, split(text), []
        for i, ch in enumerate(self.parts):
            if i < len(before) and before[i] == ch and color == self.color and not all_new:
                self.bodies.append(old[i])
                old[i] = None
                continue
            picture, twin = self.make(ch, self.z, color)
            b = Body(picture, pop=not first and not self.slide, wait=0 if first else wait + i * pace, base=self.base)
            b.twin = twin
            if self.slide and not first:
                b.slide(b.wait)
            if self.jitter:
                b.tilt, b.off = ((i * 37) % 7 - 3) * 1.1, ((i * 53) % 5 - 2) * .5
            b.fresh = True
            self.bodies.append(b)
            self.home.bodies.append(b)
        for b in old:
            if b is not None:
                self.home.drop(b, 'rise' if self.slide else None if self.soft else 'toss')
        self.color = color

    def recolour(self, color):
        if color != self.color:
            self.color = color
            for ch, b in zip(self.parts, self.bodies):
                b.pic, b.twin = self.make(ch, self.z, color)

    def swell(self, base):
        self.base = base
        for b in self.bodies:
            b.base = base

    def place(self, x):
        """Letters go to their places from x on. Returns where the word ends."""
        self.x = x
        for ch, b in zip(self.parts, self.bodies):
            w = (self.wide(ch, self.z) + self.gap) * self.base
            at = x + (w - self.gap * self.base) / 2
            if getattr(b, 'fresh', False):
                b.x.snap(at)
                b.fresh = False
            b.x.t = at
            x += w
        return x


# ------------------------------------------------------------------ what concerns the whole bar
class Stage:
    """Light behind the stickers, the friends that are on their way, and waves that run through all of them."""

    def __init__(self, bar):
        self.bar, self.lights = bar, []                    # [x, colour, half its width, how bright, since, how long]
        self.tick, self.glows = 0, {}

    def members(self):
        return [c for c in self.bar.all() if hasattr(c, 'bodies')]

    def friends(self):
        return next((c for c in self.members() if c.name == 'grok' and c.w > 0 and c.friends), None)

    def find(self, name):
        return next((c for c in self.members() if c.name == name and c.w > 0), None)

    def wave(self, x):
        """Everything hops, the nearest first."""
        for c in self.members():
            c.shiver(x)

    def glow(self, x, color, half=90.0, strength=1.0, hold=.5):
        self.lights = [v for v in self.lights if time.monotonic() - v[4] < v[5] + .7][-7:]
        self.lights.append((x, color, half, strength, time.monotonic(), hold))
        self.run()

    def run(self):
        if not self.tick:
            self.tick = self.bar.add_tick_callback(self.step)
        self.bar.queue_draw()

    def step(self, *_):
        self.bar.queue_draw()
        now = time.monotonic()
        self.lights = [v for v in self.lights if now - v[4] < v[5] + .7]
        if self.lights:
            return True
        self.tick = 0
        return False

    def fresh(self):
        """Shown again: the old clock is gone."""
        if self.tick:
            self.bar.remove_tick_callback(self.tick)
            self.tick = 0
        if self.lights:
            self.run()

    def lamp(self, snap, x, color, half, alpha):
        if alpha < .01:
            return
        t = self.glows.get(color)
        if t is None:
            s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 96, 96)
            cr, g = cairo.Context(s), cairo.RadialGradient(48, 48, 0, 48, 48, 48)
            for at, a in ((0, .93), (.4, .56), (.7, .18), (1, 0)):
                g.add_color_stop_rgba(at, *rgb(color), a)
            cr.set_source(g)
            cr.paint()
            t = self.glows[color] = texture(s)
        snap.push_opacity(clamp(alpha))
        snap.append_texture(t, rect(x - half, 24 - 34, 2 * half, 68))
        snap.pop()

    def below(self, snap):
        now = time.monotonic()
        if self.bar.settings.bar['lights']:
            for c in self.members():
                for x, color, half, a in c.lamps() if c.w > 0 else ():
                    self.lamp(snap, c.x + x, color, half, a)
        for x, color, half, strength, since, hold in self.lights:
            t = now - since
            self.lamp(snap, x, color, half, clamp(t / .12) * (1 - clamp((t - hold) / .7)) * strength)

    def above(self, snap, scale):
        """Those on their way pass in front of everything."""
        c = self.friends()
        if c is not None:
            c.show_travellers(snap, scale)
