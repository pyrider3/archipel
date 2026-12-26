"""Pictures that are also controls: the bar with its parts, and two windows that show what the page is about."""
import math
import time

import cairo

import backend as B
import gfx
from clock_island import dl
from ds_ui import PAD, Row
from gfx import clamp, lerp, rrect

SIGNS = dict(clock='clock', agenda='calendar', media='music', ruler='window', tray='tray', bell='bell', status='wifi', battery='battery', grok='bot',
             power='power', awake='cup', pick='drop', shot='camera', settings='sliders', apps='apps')

def write(cr, lay, x, y, rgba):
    """Words that belong to a picture: dl() would choose their colour by the window."""
    if getattr(cr, 'plain', False):
        gfx.draw_layout_raw(cr, lay, x, y, rgba)
    else:
        dl(cr, lay, x, y, rgba)


def plain(cr, on):
    """The colours of a picture stay as they are when the window is a light one (gfx.skin)."""
    if hasattr(cr, 'plain'):
        cr.plain = on


SIDES = ('start', 'center', 'end')


def wallpaper(cr, x, y, w, h, r):
    """A pretend one, so that glass and see-through windows can be told from solid ones."""
    g = cairo.LinearGradient(x, y, x + w, y + h)
    g.add_color_stop_rgb(0, .20, .30, .58)
    g.add_color_stop_rgb(.55, .47, .33, .60)
    g.add_color_stop_rgb(1, .86, .55, .45)
    rrect(cr, x, y, w, h, r)
    cr.set_source(g)
    cr.fill()


class BarMap(Row):
    """The bar in small. A click on a part chooses it, dragging carries it to another place, down to the shelf takes it off."""
    kind = 'cards'
    CELL, TALL, TOP, SHELF = 54.0, 56.0, 20.0, 34.0

    def __init__(self, chosen, choose):
        super().__init__()
        self.chosen, self.choose = chosen, choose          # chosen: () -> name
        self.lay, self.titles, self.read_at = {}, {}, 0.0
        self.held, self.at, self.from_, self.moved, self.drag_y = None, 0.0, 0.0, False, 0.0
        self.box, self.lines = (0, 0, 1, 1), 1
        self.read()

    def read(self):
        """What stands where: also when it has been changed on the bar itself."""
        if self.held is None and time.monotonic() - self.read_at > .4:
            self.read_at = time.monotonic()
            self.titles = {n: t for n, t, _u in B.all_parts()}
            self.lay = {k: [n for n in v if n in self.titles or n == 'record'] for k, v in B.bar_layout().items()}
            for v in self.lay.values():
                while 'record' in v:
                    v.remove('record')

    def off(self):
        placed = [n for v in self.lay.values() for n in v]
        return [n for n in self.titles if n not in placed]

    @property
    def h(self):
        return self.TOP + self.TALL + 50 + self.lines * (self.SHELF + 8) + 14

    # --- where everything goes: name -> (x, y, w), relative to the row
    def places(self, w):
        out, pieces = {}, []
        counts = {k: len(self.lay.get(k, ())) for k in SIDES}
        cell = min(self.CELL, (w - 2 * 14 - 2 * 16 - 3 * 12) / max(1, sum(counts.values())))
        for k in SIDES:
            wide = counts[k] * cell + 12
            x = 14 if k == 'start' else w - 14 - wide if k == 'end' else max(14 + counts['start'] * cell + 28, min((w - wide) / 2, w - 14 - counts['end'] * cell - 28 - wide))
            if counts[k] or self.held:
                pieces.append((k, x if counts[k] else x - 24 * (k == 'end'), wide if counts[k] else 36))
            for i, n in enumerate(self.lay.get(k, ())):
                out[n] = (x + 6 + i * cell, self.TOP, cell)
        x, y = PAD, self.TOP + self.TALL + 50
        lines = 1
        for n in self.off():
            wide = gfx.text_size(gfx.text_layout(self.titles[n], 12.5, True))[0] + 44
            if x + wide > w - PAD and x > PAD:
                x, y, lines = PAD, y + self.SHELF + 8, lines + 1
            out[n] = (x, y, wide)
            x += wide + 8
        self.lines = lines
        return out, pieces

    def draw(self, ui, cr, x, y, w):
        self.read()
        self.box = (x, y, w, self.h)
        places, pieces = self.places(w)
        plain(cr, True)
        wallpaper(cr, x, y, w, self.TOP * 2 + self.TALL, 18)
        for i, (k, px, pw) in enumerate(pieces):
            a, b = self.spring('l' + k, px, 20, .85), self.spring('w' + k, pw, 20, .85)
            a.t, b.t = px, pw
            rrect(cr, x + a.x, y + self.TOP, b.x, self.TALL, 17)
            cr.set_source_rgba(.05, .055, .08, .84)
            cr.fill()
        plain(cr, False)
        shelf = self.off()
        write(cr, gfx.text_layout('没放上去的（点一下看设置，拖上去就放上）' if shelf else '全都在栏上了；往下拖出去就是拿掉', 11.5, False), x + PAD, y + self.TOP * 2 + self.TALL + (8 if shelf else 14), (*ui.txt, .42))
        now = self.chosen()
        for n in [n for n in places if n != self.held] + ([self.held] if self.held in places else []):
            px, py, pw = places[n]
            sx, sy, up = self.spring('x' + n, px, 22, .8), self.spring('y' + n, py, 22, .85), py == self.TOP
            sx.t, sy.t = px, py
            if n == self.held and self.moved:
                sx.snap(self.at - x - pw / 2)
                sy.snap(max(6.0, min(self.h - 40, self.drag_y - y - (self.TALL if up else self.SHELF) / 2)))
            cx, cy = x + sx.x, y + sy.x
            hot = ui.zone(self, 'slide', cx, cy, pw, self.TALL if up else self.SHELF)
            on = self.spring('s' + n, 1.0 if n == now else 0.0, 24, .85)
            on.t = 1.0 if n == now else 0.0
            k = clamp(on.x)
            high = self.TALL if up else self.SHELF
            words = (1, 1, 1) if up or k > .5 else ui.txt
            plain(cr, up or k > .5)
            if up:
                rrect(cr, cx + 2, cy + 5, pw - 4, high - 10, 13)
            else:
                rrect(cr, cx, cy, pw, high, high / 2)
            cr.set_source_rgba(*[lerp(words[i], ui.accent[i], k) for i in range(3)], lerp((.10 if hot else 0) if up else (.13 if hot else .07), 1, k))
            cr.fill()
            sign = SIGNS.get(n, 'grid')
            if up:
                if ui.icon:
                    ui.icon(cr, sign, cx + pw / 2, cy + 21, 16, (*words, .95))
                lay = gfx.make_layout(self.titles.get(n, n), 10.5, True, width=pw - 6, lines=1)
                write(cr, lay, cx + (pw - min(pw - 6, gfx.text_size(lay)[0])) / 2, cy + 33, (*words, .95 if k > .5 else .72))
            else:
                if ui.icon:
                    ui.icon(cr, sign, cx + 18, cy + high / 2, 13, (*words, .85))
                lay = gfx.text_layout(self.titles.get(n, n), 12.5, True)
                write(cr, lay, cx + 32, cy + (high - gfx.text_size(lay)[1]) / 2, (*words, .9))
        plain(cr, False)

    # --- the pointer (the app calls these for zones named 'slide', see _drag_begin)
    def slide_to(self, px):
        x, y, w, _h = self.box
        if self.held is None:
            places = self.places(w)[0]
            self.held = next((n for n, (a, b, c) in places.items() if a <= px - x <= a + c and b <= self.drag_y - y <= b + (self.TALL if b == self.TOP else self.SHELF)), None)
            self.from_, self.at, self.moved, self.down = px, px, False, self.drag_y
            return
        self.at = px
        if not self.moved and math.hypot(px - self.from_, self.drag_y - self.down) < 7:
            return
        self.moved = True
        rel = px - x
        for v in self.lay.values():
            if self.held in v:
                v.remove(self.held)
        if self.drag_y - y > self.TOP + self.TALL + 22:
            return                                         # over the shelf: off the bar
        held, self.held = self.held, None
        places = self.places(w)[0]
        self.held = held
        side = 'start' if rel < w * .34 else 'end' if rel > w * .66 else 'center'
        best = None
        for k in SIDES:                                    # over a piece it goes there, wherever that ends
            xs = [places[n] for n in self.lay[k]]
            if xs and xs[0][0] - 20 <= rel <= xs[-1][0] + xs[-1][2] + 20:
                best = k
        side = best or side
        self.lay[side].insert(sum(1 for n in self.lay[side] if places[n][0] + places[n][2] / 2 < rel), held)

    def slide_commit(self, ui):
        held, moved, self.held, self.moved = self.held, self.moved, None, False
        if held is None:
            return
        self.choose(held)
        if moved:
            new, old = {k: list(v) for k, v in self.lay.items()}, B.bar_layout()
            self.read_at = time.monotonic() + .6           # until it is written
            if new != old:
                def back(v):
                    self.lay, self.read_at = {k: list(n) for k, n in v.items()}, time.monotonic()
                ui.apply('位置', lambda v: B.ncfg_set('layout', v), new, lambda: old, back)

    def click(self, ui, kind, lx, ly):
        pass


class WinMap(Row):
    """Two windows, one of them in use, as the settings of windows would have them."""
    kind, h = 'cards', 214.0

    def __init__(self):
        super().__init__()
        self.values, self.read_at = None, 0.0

    def read(self):
        t = time.monotonic()
        if t - self.read_at > .3:
            self.read_at = t
            self.values = {k: B.niri_get(k) for k in ('gaps', 'active', 'inactive', 'frost', 'edge', 'edge_width', 'edge_color', 'edge_dim', 'shadow', 'softness', 'spread',
                                                      'radius_on', 'radius', 'side', 'updown', 'float')}
        return self.values

    def draw(self, ui, cr, x, y, w):
        v, h = self.read(), self.h - 10
        plain(cr, True)
        wallpaper(cr, x, y, w, h, 18)
        cr.save()
        rrect(cr, x, y, w, h, 18)
        cr.clip()
        rrect(cr, x + w / 2 - 60, y + 7, 120, 13, 6.5)     # the bar
        cr.set_source_rgba(.05, .055, .08, .84)
        cr.fill()
        s = .62                                            # everything a little smaller than it is

        def goal(name, value):
            sp = self.spring(name, float(value), 20, .85)
            sp.t = float(value)
            return sp.x
        gap, side, low = goal('gap', v['gaps']) * s, goal('side', v['side']) * s, goal('low', v['updown']) * s
        r = goal('r', v['radius'] if v['radius_on'] else 12) * s
        top = y + 24 + gap
        high = h - 24 - 2 * gap - low
        wide = (w - 3 * gap - 2 * side) / 2
        for i, (words, dim) in enumerate((('正在用的窗口', False), ('其他窗口', True))):
            wx = x + side + gap + i * (wide + gap)
            alpha = goal('a%d' % i, v['inactive' if dim else 'active']) / 100
            if v['shadow']:
                gfx.shadow(cr, wx, top, wide, high, r, clamp(v['softness'] / 70, .2, 1.4), 3 + v['spread'] / 4)
            frosted = goal('f', 1 if v['frost'] == 'all' else 0)
            cr.save()
            rrect(cr, wx, top, wide, high, r)
            cr.clip()
            for n in range(6):                             # what lies behind it: stripes, which blur away
                cr.set_source_rgba(1, 1, 1, .16 * (1 - clamp(frosted)))
                cr.rectangle(wx + n * wide / 5 - 14, top, 12, high)
                cr.fill()
            cr.set_source_rgba(.985, .985, .99, alpha) if not dim else cr.set_source_rgba(.93, .935, .95, alpha)
            cr.paint()
            cr.restore()
            for n, long in enumerate((.42, .74, .66, .5)):
                if top + 40 + n * 15 < top + high - 12:
                    rrect(cr, wx + 16, top + 40 + n * 15, wide * long, 6, 3)
                    cr.set_source_rgba(.1, .11, .15, .20 * alpha + .06)
                    cr.fill()
            write(cr, gfx.text_layout(words, 12.5, True), wx + 16, top + 12, (.08, .09, .12, .9))
            write(cr, gfx.text_layout('%d%%' % round(alpha * 100), 12.5, True), wx + wide - 48, top + 12, (.08, .09, .12, .55))
            if v['edge'] == 'border' or v['edge'] == 'ring' and not dim:
                t = max(1.0, goal('e', v['edge_width']) / 10 * s)
                out = t / 2
                rrect(cr, wx - out, top - out, wide + 2 * out, high + 2 * out, r + out)
                try:
                    c = v['edge_dim' if dim else 'edge_color'].lstrip('#')
                    cr.set_source_rgba(*[int(c[n:n + 2], 16) / 255 for n in (0, 2, 4)], int(c[6:8] or 'ff', 16) / 255)
                except ValueError:
                    cr.set_source_rgba(*ui.accent, 1)
                cr.set_line_width(t)
                cr.stroke()
        cr.restore()
        plain(cr, False)

    def click(self, ui, kind, lx, ly):
        pass
