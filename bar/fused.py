"""The bar as three pieces of glass (bar.face = "fused", components/fused.py): what they are made of, and the blue drop on them.

niri draws the glass (niri/glass/fuse.patch, protocol version 5): each piece is a group of shapes that melt together where they
meet, and what other windows lend to the bar melts with it. Without such a niri, or in another style, the pieces are plain.
"""
import ctypes as c
import math
from functools import lru_cache

import cairo
from gi.repository import Pango, PangoCairo

import pane as P
import stickers as K
from draw import point, rect, rgba, rounded
from stickers import Sp, clamp, pic, rgb

GROUPS = dict(start=0, center=1, end=2)
BETWEEN = 10.0                                             # between an island that has grown out of the bar and its neighbours
INSET = dict(start=15.0, center=11.0, end=13.0)            # glass beyond the content of a piece
THICK, ROUND = 34.0, 17.0
FONT = 'Source Han Sans CN, Noto Sans CJK SC'
LOOK = dict(font=FONT, heavy=True)

# lines and fills on a field of 24 x 24; (how, path[, opacity])
SIGNS = dict(
    blue=[('s', 'M7.500 8l9 8l-4.500 4V4l4.500 4l-9 8')],
    arc2=[('s', 'M3 9.500a13 13 0 0 1 18 0')], arc1=[('s', 'M6.500 13.300a8 8 0 0 1 11 0')], arc0=[('f', 'M10.200 17.600a1.800 1.800 0 1 0 3.600 0a1.800 1.800 0 1 0-3.600 0z')],
    speaker=[('f', 'M4 9.300h3l4.200-3.700c.6-.5 1.300-.1 1.300.6v11.600c0 .7-.7 1.100-1.300.6L7 14.700H4c-.7 0-1.200-.5-1.200-1.200v-3c0-.7.5-1.200 1.200-1.200z')],
    wave1=[('s', 'M15.800 9.300a4.200 4.200 0 0 1 0 5.400')], wave2=[('s', 'M18.500 6.800a8 8 0 0 1 0 10.400')], cross=[('s', 'M16 9.600l4.800 4.800M20.800 9.600L16 14.400')],
    sun=[('f', 'M12 8.200a3.800 3.800 0 1 0 0 7.600a3.800 3.800 0 1 0 0-7.600z'),
         ('s', 'M12 3.200v1.600M12 19.200v1.600M3.200 12h1.600M19.200 12h1.600M5.800 5.800l1.100 1.100M17.100 17.100l1.100 1.100M5.800 18.200l1.100-1.100M17.100 6.900l1.100-1.100')],
    bell=[('f', 'M12 3.200c-3.500 0-5.900 2.500-5.900 5.900v2.900c0 .9-.3 1.600-.9 2.300l-.8 1c-.7.9-.1 2 1 2h13.200c1.100 0 1.700-1.100 1-2l-.8-1c-.6-.7-.9-1.400-.9-2.300V9.100c0-3.400-2.400-5.900-5.900-5.900zM9.800 19.200a2.300 2.300 0 0 0 4.400 0z')],
    slash=[('s', 'M4.500 4l15 16')], down=[('s', 'M7 10l5 5l5-5')],
    battery=[('s', 'M5.200 7.500h11.600a2.400 2.400 0 0 1 2.400 2.400v4.200a2.400 2.400 0 0 1-2.400 2.400H5.200a2.400 2.400 0 0 1-2.400-2.400V9.900a2.400 2.400 0 0 1 2.400-2.400zM22 11v2')],
    bolt=[('f', 'M12.300 7.800L8 12.800h2.900l-.9 3.600L14.300 11.300h-2.900z')])


def svg(names, color, size, dim=(), line=2.2):
    """names: signs in one picture; those in dim are only hinted at."""
    body = ''
    for n in names:
        for how, d in SIGNS[n]:
            body += '<path d="%s" fill="%s" stroke="%s" opacity="%s"/>' % (d, color if how == 'f' else 'none', 'none' if how == 'f' else color, .28 if n in dim else 1)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g stroke-width="%s" stroke-linecap="round" stroke-linejoin="round">%s</g></svg>'
            % (line, body))


def sign(names, color, size=20.0, dim=()):
    names = (names,) if isinstance(names, str) else tuple(names)
    return pic(('fused sign', names, color, size, tuple(dim)), size, size, lambda cr: K.vector(cr, svg(names, color, size, dim), size), 0)


def dress(settings):
    """Take over what the settings say about letters and corners. True if the letters are other ones now."""
    global ROUND, INSET
    ROUND = settings.number('round', 17, 0, 17)
    k = settings.number('room', 100, 40, 200) / 100
    INSET = {s: v * k for s, v in dict(start=15.0, center=11.0, end=13.0).items()}
    own = settings.bar['font'] if isinstance(settings.bar['font'], str) else ''
    want = dict(font=(own.replace(',', ' ').strip() + ', ' if own.strip() else '') + FONT, heavy=settings.bar['heavy'] is not False,
                ink=(settings.colors.get('text'), settings.colors.get('accent'), settings.colors.get('soft')))
    if want == LOOK:
        return False
    LOOK.update(want)
    advance.cache_clear()
    return True


def lay(cr, text, z, weight):
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription(LOOK['font'])
    if not LOOK['heavy']:
        weight = {900: 500, 700: 400}.get(weight, weight)
    font.set_absolute_size(z * Pango.SCALE)
    font.set_weight(Pango.Weight(weight))
    layout.set_font_description(font)
    layout.set_text(text, -1)
    return layout


@lru_cache(3000)
def advance(ch, z, weight):
    return lay(K._scrap, ch, z, weight).get_size()[0] / Pango.SCALE


def text(ch, z, weight, color):
    """A letter or a word in one piece, standing on the line that all of them share."""
    def paint(cr):
        layout = lay(cr, ch, z, weight)
        cr.set_source_rgb(*rgb(color))
        cr.move_to(-layout.get_size()[0] / Pango.SCALE / 2, z * .355 - layout.get_baseline() / Pango.SCALE)
        PangoCairo.show_layout(cr, layout)
    return pic(('fused text', ch, z, weight, color, *LOOK.values()), advance(ch, z, weight) + 2, z * 1.35, paint, 0)


def shorten(s, z, weight, limit):
    parts, total, keep = K.split(' '.join(s.split())), 0.0, []
    for ch in parts:
        total += advance(ch, z, weight)
        if total > limit:
            while keep and sum(advance(v, z, weight) for v in keep) + advance('…', z, weight) > limit:
                keep.pop()
            return ''.join(keep).rstrip() + '…'
        keep.append(ch)
    return ''.join(keep)


def word(home, z, weight, color, on='#ffffff', slide=True):
    """A text whose letters come from below and leave upwards. on: its colour on the blue drop."""
    return K.Word(home, z, color, make=lambda ch, size, col: (text(ch, size, weight, col), text(ch, size, weight, on)),
                  wide=lambda ch, size: advance(ch, size, weight), slide=slide)


def cover(image, key):
    """The picture of a song, round, 24 across."""
    def paint(cr):
        cr.arc(0, 0, 12, 0, math.tau)
        cr.clip()
        if image is None:
            g = cairo.LinearGradient(-12, -12, 12, 12)
            g.add_color_stop_rgb(0, .42, .55, .98)
            g.add_color_stop_rgb(1, .75, .45, .92)
            cr.set_source(g)
            cr.paint()
            cr.arc(0, 0, 3.4, 0, math.tau)
            cr.set_source_rgba(1, 1, 1, .9)
            cr.fill()
            return
        k = 24 / image.get_width()
        cr.scale(k, k)
        K.Gdk.cairo_set_source_pixbuf(cr, image, -image.get_width() / 2, -image.get_height() / 2)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint()
    return pic(('fused cover', key), 24, 24, paint, 0)


def face(shape, color, shut, look, shapes):
    """One of Grok Bot's faces, as on its island: two tilted bars for eyes."""
    def paint(cr):
        eyes = ''
        for i, x in enumerate((16 + 3 * look, 24 + 3 * look)):
            y, h = 21.5 - 2 * i, 2.4 if shut else 9.8
            eyes += '<rect x="%.2f" y="%.2f" width="4.2" height="%.2f" rx="2.1" transform="rotate(-28 %.2f %.2f)" fill="#16161c"/>' % (x - 2.1, y - h / 2, h, x, y)
        K.vector(cr, '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"><g fill="%s" color="%s">%s</g>%s</svg>'
                 % (color, color, shapes.get(shape) or shapes['blob'], eyes), 27)
    return pic(('fused face', shape, color, shut, look), 27, 27, paint, 0)


def grok_body(shape, color, shapes):
    """The same without eyes, 40 across; and one eye."""
    def paint(cr):
        K.vector(cr, '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"><g fill="%s" color="%s">%s</g></svg>'
                 % (color, color, shapes.get(shape) or shapes['blob']), 40)
    return pic(('grok body', shape, color), 40, 40, paint, 0)


def grok_eye(high):
    return dot(4.2, high, '#16161c')


def on_glass(picture, key, ink):
    """The icon of a program without the edge that stickers have. One that is only a dark sign (a tool, a pen) takes the colour of the
    words: it would not be seen on dark glass."""
    def paint(cr):
        test = cairo.ImageSurface(cairo.FORMAT_ARGB32, 30, 30)
        t = cairo.Context(test)
        t.translate(15, 15)
        picture.paint(t)
        test.flush()
        data, seen, bright = bytes(test.get_data()), 0, 0
        for i in range(0, len(data), 4):
            if data[i + 3] > 160:
                seen += 1
                bright += max(data[i:i + 3]) > 110
        if not seen or bright > seen * .02 or seen > 780:
            return picture.paint(cr)
        cr.push_group()
        picture.paint(cr)
        shape = cr.pop_group()
        cr.set_source_rgb(*rgb(ink))
        cr.mask(shape)
    return pic(('on glass', key, ink), 30, 30, paint, 0)


def outlined(picture, key):
    """The icon of a program with a thin white line round it, so that a blue one is seen on blue."""
    def paint(cr):
        cr.push_group()
        picture.paint(cr)
        shape = cr.pop_group()
        cr.push_group()
        for i in range(16):
            a = i * math.pi / 8
            cr.save()
            cr.translate(math.cos(a) * 1.5, math.sin(a) * 1.5)
            cr.set_source(shape)
            cr.paint()
            cr.restore()
        cr.set_operator(cairo.OPERATOR_IN)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.pop_group_to_source()
        cr.paint()
        cr.set_source(shape)
        cr.paint()
    return pic(('outlined', key), 30, 30, paint, 0)


def dot(w, h, color):
    def paint(cr):
        K.box(cr, -w / 2, -h / 2, w, h, min(w, h) / 2)
        cr.set_source_rgb(*rgb(color))
        cr.fill()
    return pic(('fused dot', w, h, color), w, h, paint, 0)


def ring(frac, color, track, spin=False, size=15.0):
    """A small progress ring for a running timer, pomodoro or stopwatch."""
    step = 0 if spin else max(1, round(clamp(frac) * 60))

    def paint(cr):
        r = size / 2 - 1.5
        cr.set_line_width(2.2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(0, 0, r, 0, math.tau)
        cr.set_source_rgba(*rgb(track), .24)
        cr.stroke()
        a0 = -math.pi / 2
        cr.arc(0, 0, r, a0, a0 + (1.7 if spin else math.tau * step / 60))
        cr.set_source_rgb(*rgb(color))
        cr.stroke()
    return pic(('fused ring', step, color, track, spin, size), size + 2, size + 2, paint, 0)


# ------------------------------------------------------------------ the blue drop
class Drop:
    """It flows to where it is wanted: the end that goes ahead is quick, the other one follows."""

    def __init__(self):
        self.l, self.r, self.t, self.b, self.a = Sp(0, 420, 30), Sp(0, 420, 30), Sp(22, 340, 31), Sp(22, 340, 31), Sp(0, 300, 34)

    @property
    def there(self):
        return self.a.x > .02

    def to(self, l, r, high=26.0, at_once=False):
        if at_once:
            for s, v in ((self.l, l), (self.r, r), (self.t, 22 - high / 2), (self.b, 22 + high / 2), (self.a, 1.0)):
                s.snap(v)
            return
        if self.a.t < .5 and self.a.x < .1:                # it wells up out of a point
            m = (l + r) / 2
            self.l.snap(m - 2)
            self.r.snap(m + 2)
            self.t.snap(20)
            self.b.snap(24)
        ahead = (l + r) / 2 > (self.l.t + self.r.t) / 2
        for s, v, quick in ((self.l, l, not ahead), (self.r, r, ahead)):
            if abs(s.t - v) > .3:
                s.t, s.k = v, 420 if quick else 150
                s.c = 2 * math.sqrt(s.k) * (.74 if quick else .80)
        self.t.t, self.b.t, self.a.t = 22 - high / 2, 22 + high / 2, 1.0

    def gone(self):
        m = (self.l.t + self.r.t) / 2
        self.l.t, self.r.t, self.t.t, self.b.t, self.a.t = m - 3, m + 3, 19, 25, 0.0

    def step(self, dt):
        return any([s.step(dt, .004 if s is self.a else .02) for s in (self.l, self.r, self.t, self.b, self.a)])

    def shape(self, dx=0.0):
        l, r, t, b = self.l.x - dx, self.r.x - dx, self.t.x, self.b.x
        w, h = max(.5, r - l), max(.5, b - t)
        return rounded(round(l, 2), round(t, 2), round(w, 2), round(h, 2), min(w, h) / 2), rect(l, t, w, h)

    def draw(self, snap, color, dx=0.0):
        clip, area = self.shape(dx)
        snap.push_rounded_clip(clip)
        snap.append_color(rgba(color, round(clamp(self.a.x), 2)), area)
        snap.pop()


# ------------------------------------------------------------------ the glass
class Guest:
    """An island that grows out of a part of the bar: while it is there it stands in the place of that part."""

    def __init__(self, component, section, w, x):
        self.component, self.section, self.w, self.x, self.on = component, section, w, x, False


class Glass:
    def __init__(self, bar):
        self.bar = bar
        self.guest, self.rows = None, []                   # rows: where everything stands without a guest: [(component, left, right)]
        self.waiting = set()                               # components whose islands show them themselves until they are gone
        self.push, self.hide = {}, {}                      # component -> Sp: how far it makes way, and how far it is gone
        self.drop, self.on = Drop(), None                  # the one that comes up below the pointer: (component, name of the spot)
        self.edges, self.tick, self.last = {}, 0, None     # (section, 0 or 1: beyond a guest) -> [left, right]
        self.lens, self.told, self.sent, self.tuned = None, None, {}, None

    # --- the pointer
    def hover(self, component, spot, l=0.0, r=0.0):
        """The drop comes up below this part of the bar (in its coordinates), or goes (component None)."""
        if component is None:
            if self.on is not None:
                self.on = None
                self.drop.gone()
                self.run()
        else:
            self.on = (component, spot)
            m = (l + r) / 2
            self.drop.to(m - 15, m + 15)
            self.run()

    def run(self):
        if not self.tick:
            self.last = None
            self.tick = self.bar.add_tick_callback(self.step)
        self.bar.queue_draw()

    def step(self, _widget, clock):
        t = clock.get_frame_time() / 1e6
        dt = min(.05, t - self.last) if self.last is not None else 1 / 60
        self.last = t
        busy = self.drop.step(dt)
        for pair in (*self.edges.values(), self.push.values(), self.hide.values()):
            for s in pair:
                busy = s.step(dt, .01) or busy
        l, r = self.drop.l.x - 30, self.drop.r.x + 30
        for c_ in self.bar.stage.members():                # what lies on it changes colour
            if c_.x < r and c_.x + c_.w > l:
                c_.kept = None
        self.bar.queue_draw()
        if busy:
            return True
        self.tick = 0
        return False

    def fresh(self):
        """The window has come back: niri knows nothing of it any more, and its clock is another one."""
        self.told, self.sent, self.tuned = None, {}, None
        if self.tick:
            self.bar.remove_tick_callback(self.tick)
            self.tick = 0
            self.run()

    def gone(self):
        if self.lens and self.told:
            for i in self.sent:                            # another glass may follow on the same window
                P.glass().lens_shape(self.lens, i, 0, (c.c_double * 6)())
            P.glass().lens_unset(self.lens)
        self.told, self.sent, self.tuned = None, {}, None

    # --- a guest: an island that takes the place of a part of the bar (services: Host.join)
    def neighbours(self, component):
        """The section it stands in, and what stands left and right of it: [(component, left, right)]."""
        section = next((k for k, v in self.bar.parts.items() if component in v), None)
        mine = [r for r in self.rows if r[0] in self.bar.parts.get(section, ()) and r[2] - r[1] > 1]
        me = next((r for r in mine if r[0] is component), None)
        if me is None:
            return section, None, [], []
        return section, me, [r for r in mine if r[2] <= me[1] + 1], [r for r in mine if r[1] >= me[2] - 1]

    def seat(self, component, w):
        """Where an island of this width goes: beside those that stand further out. (section, x), or None."""
        section, me, left, right = self.neighbours(component)
        if me is None:
            return None
        inset, wide = INSET[section], self.bar.get_width() / self.bar.k
        if section == 'start':
            x = left[-1][2] + inset + BETWEEN if left else me[1] - inset
        elif right:
            x = right[0][1] - inset - BETWEEN - w
        else:
            x = me[2] + inset - w if section == 'end' else (me[1] + me[2] - w) / 2
        return section, max(8.0, min(wide - 8 - w, x))

    def welcome(self, component, w):
        at = self.seat(component, w)
        if at is None:
            return None
        if self.guest is None or self.guest.component is not component:
            self.guest = Guest(component, at[0], w, at[1])
        else:
            self.guest.w, self.guest.x = w, at[1]
        self.run()
        return self.guest

    def go(self, shared):
        """Its first picture is there. shared: it shows itself what stood here, so that has to go in the same moment."""
        g = self.guest
        if g is None or g.on:
            return
        g.on = True
        if self.on and self.on[0] is g.component:
            self.on = None
            self.drop.gone()
            if shared:
                self.drop.a.snap(0)
        s = self.hide.setdefault(g.component, Sp(0, 420, 41))
        s.t = 1.0
        self.waiting.discard(g.component)
        self.waiting.add(g.component)
        if shared:
            s.snap(1.0)
        both = self.edges.get((g.section, 0))
        if both and (g.section, 1) not in self.edges:      # one piece becomes two, which start as one
            self.edges[g.section, 1] = [Sp(p.x, 420, 27) for p in both]
        self.run()

    def farewell(self, component=None):
        """It is on its way back into the bar."""
        if self.guest is not None and component in (None, self.guest.component):
            self.guest = None
            self.run()

    def back(self, component, at_once=False):
        """It is gone, or nearly: what it stood for is there again."""
        s = self.hide.get(component)
        self.waiting.discard(component)
        if s is not None and (self.guest is None or self.guest.component is not component):
            s.t = 0.0
            if at_once:
                s.snap(0.0)
            self.run()

    def away(self, component):
        s = self.hide.get(component)
        return clamp(s.x) if s is not None else 0.0

    def make_way(self, rows):
        """Move what stands beside a guest. rows as Bar.place() gives them."""
        self.rows = sorted(((c_, x, x + w) for c_, _s, x, w in rows), key=lambda r: r[1])
        g = self.guest if self.guest and self.guest.on else None
        shift, gone = {}, set()
        if g is not None:
            _section, me, left, right = self.neighbours(g.component)
            inset, wide = INSET[g.section], self.bar.get_width() / self.bar.k
            middle = self.edges.get(('center', 0))
            low, high = 8.0, wide - 8.0
            if middle and g.section == 'end':
                low = middle[1].t + BETWEEN
            elif middle and g.section == 'start':
                high = middle[0].t - BETWEEN
            left, right = list(left), list(right)
            while left:
                d = min(0.0, g.x - BETWEEN - inset - left[-1][2])
                if left[0][1] + d - inset >= low:
                    shift.update({r[0]: d for r in left})
                    break
                gone.add(left.pop(0)[0])                   # no room: the one furthest out goes for so long
            while right:
                d = max(0.0, g.x + g.w + BETWEEN + inset - right[0][1])
                if right[-1][2] + d + inset <= high:
                    shift.update({r[0]: d for r in right})
                    break
                gone.add(right.pop()[0])
            gone.add(g.component)
        out = []
        for c_, s, x, w in rows:
            p, h = self.push.get(c_), self.hide.get(c_)
            want = shift.get(c_, 0.0)
            if p is None and want:
                p = self.push[c_] = Sp(0, 300, 27)
            if p is not None and abs(p.t - want) > .05:
                p.t = want
                self.run()
            if c_ in gone and h is None:
                h = self.hide[c_] = Sp(0, 420, 41)
            if h is not None and c_ not in self.waiting - ({self.guest.component} if self.guest else set()) and h.t != float(c_ in gone):
                h.t = float(c_ in gone)
                self.run()
            if p is not None:
                x += p.x
                c_.x += p.x
            out.append((c_, s, x, w))
        return out

    # --- its pieces
    def pieces(self, rows, snap_to):
        """[(section, left, right)], each a little behind what stands on it, so that it swings when that changes. A guest parts
        the piece that it grows out of."""
        out, g = [], self.guest if self.guest and self.guest.on else None
        for section in GROUPS:
            mine = [(c_, x, x + w) for c_, s, x, w in rows if w > 1 and c_ in self.bar.parts.get(section, ())]
            keys, inset = [(section, 0), (section, 1)], INSET[section]
            if not mine:
                for key in keys:
                    self.edges.pop(key, None)
                continue
            if g is not None and g.section == section:
                seen = [r for r in mine if not (self.hide.get(r[0]) and self.hide[r[0]].t)]
                me = next((r[1] for r in self.rows if r[0] is g.component), g.x)
                parts = [[r for r in seen if self.home(r[0]) < me], [r for r in seen if self.home(r[0]) > me]]
                want = {key: (min(r[1] for r in part) - inset, max(r[2] for r in part) + inset) for key, part in zip(keys, parts) if part}
                if not want:
                    want = {keys[0]: (g.x + 24, g.x + g.w - 24)}
            else:
                whole = (min(r[1] for r in mine) - inset, max(r[2] for r in mine) + inset)
                want = {key: whole for key in keys if key in self.edges} or {keys[0]: whole}
            for key in keys:
                if key not in want:
                    self.edges.pop(key, None)
                    continue
                if key not in self.edges:
                    self.edges[key] = [Sp(v, 420, 27) for v in want[key]]
                for s, v in zip(self.edges[key], want[key]):
                    if abs(s.t - v) > .05:
                        s.t = v
                        self.run()
            pairs = [(key, self.edges[key]) for key in keys if key in self.edges]
            rest = [all(s.x == s.t for s in pair) for _key, pair in pairs]
            if (g is None or g.section != section) and all(rest) and pairs[-1][0] == keys[1]:       # they are one again
                self.edges[keys[0]] = self.edges.pop(keys[1])
                pairs, rest = [(keys[0], self.edges[keys[0]])], rest[-1:]
            for (key, pair), settled in zip(pairs, rest):
                l, r = (snap_to(s.x) if settled else s.x for s in pair)
                if key in want and self.bar.settings.glass in ('black', 'white'):      # words must not run ahead of the solid pill below them
                    l, r = min(l, want[key][0] + inset - 5), max(r, want[key][1] - inset + 5)
                out.append((section, l, r))
        return out

    def home(self, component):
        return next((r[1] for r in self.rows if r[0] is component), 0.0)

    def draw(self, snap, rows, height, lift, alpha, scale):
        """lift: how far the whole bar is moved just now, which niri has to be told."""
        if self.on:                                        # what the drop lies below has been moved by its neighbours
            l, r = self.on[0].middle_of(self.on[1])
            d = (l + r) / 2 - (self.drop.l.t + self.drop.r.t) / 2
            if abs(d) > .05:
                for s in (self.drop.l, self.drop.r):
                    s.x, s.t = s.x + d, s.t + d
        top = (height - THICK) / 2
        pieces = self.pieces(rows, lambda v: round(v * scale) / scale)
        settings, deck = self.bar.settings, self.bar.deck
        light, more = settings.glass in ('light', 'white'), []
        if deck is not None:                               # the middle is a stack, which says itself what glass it needs
            if len(self.bar.parts.get('center', ())) < 2:
                pieces = [p for p in pieces if p[0] != 'center']
            if not deck.out:
                more = [(x + deck.middle, y + lift, *rest) for x, y, *rest in deck.shapes(deck.boxes())]
        if settings.glass in P.MELTING and self.melt(pieces, top + lift, alpha, settings.glass, more):
            if settings.glass in ('black', 'white'):
                self.fill(snap, pieces, more, top, rgba(settings.colors['surface']))
        else:
            self.gone()
            fill = rgba(settings.colors['surface']).copy()
            if settings.glass in ('light', 'dark'):
                fill = rgba('#f7f8fc' if light else '#15161c', P.VEIL).copy()
            self.fill(snap, pieces, more, top, fill, True)
        if self.drop.there:
            self.drop.draw(snap, settings.colors['accent'])

    @staticmethod
    def fill(snap, pieces, more, top, colour, shadow=False):
        """The pieces in one plain colour."""
        for l, y, w, h, round_ in [(l, top, r - l, THICK, ROUND) for _s, l, r in pieces] + [m[:5] for m in more[::-1]]:
            shape = rounded(l, y, w, h, round_)
            if shadow:
                snap.append_outset_shadow(shape, rgba('#000000', .26), 0, 3, 0, 9)
            snap.push_rounded_clip(shape)
            snap.append_color(colour, rect(l, y, w, h))
            snap.pop()

    def melt(self, pieces, y, alpha, kind, more=()):
        native = self.bar.get_native()
        surface = native.get_surface() if native else None
        if surface is None or not surface.get_mapped() or not P.melts() or not (pieces or more):
            return False
        lib = P.glass()
        l = min([p[1] for p in pieces] + [m[0] for m in more])
        r = max([p[2] for p in pieces] + [m[0] + m[2] for m in more])
        k, off = self.bar.k, self.bar.off                  # niri counts in the window's own units
        y = y * k + off
        light, smoke, edge, tune = P.clay(kind)
        what = (l * k, y, (r - l) * k, THICK * k, ROUND * k, round(alpha, 3), light, smoke, 1.0, edge, 0.0, 0.0, 0.0)
        shapes = {i: (GROUPS[s], (a * k, y, (b - a) * k, THICK * k, ROUND * k, 30.0 * k)) for i, (s, a, b) in enumerate(pieces)}
        for i, m in enumerate(more, len(pieces)):
            if i < 12:
                shapes[i] = (1, (m[0] * k, m[1] * k + off, *(v * k for v in m[2:])))
        if what == self.told and shapes == self.sent:
            return True
        self.lens = self.lens or lib.lens_new()
        first = self.told is None
        if not lib.lens_set(self.lens, hash(surface), (c.c_double * 13)(*what), 0.0, 1, 1):
            return False
        if first or tune != self.tuned:
            lib.lens_tune(self.lens, (c.c_double * 8)(*tune))
            self.tuned = tune
        for i in range(12):
            if shapes.get(i) != self.sent.get(i) or first:
                group, v = shapes.get(i, (0, (0.0,) * 6))
                lib.lens_shape(self.lens, i, group, (c.c_double * 6)(*v))
        self.told, self.sent = what, shapes
        return True
