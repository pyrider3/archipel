"""A small cairo UI toolkit for the settings island: rows with springs, groups, scrolling, page transitions.

Everything is drawn live from declarative rows; clickable areas are collected as 'zones' while drawing.
"""
import math
import time

from pathlib import Path

import cairo

import gfx
import material
from clock_island import dl, ease_back
from gfx import Spring, clamp, lerp, rrect

if gfx.desk.umbriel():                                     # the pages speak of niri; here it is another
    def _here(make):
        def made(text, *a, **k):
            return make(str(text).replace('niri/desk-appearance.kdl', 'umbriel/archipel-look.toml').replace('desk-appearance.kdl', 'umbriel/config.toml').replace(
                'config.kdl', 'config.toml').replace('niri validate', 'umbriel config validate').replace('spawn-at-startup', 'autostart').replace('niri', 'Umbriel'), *a, **k)
        return made
    gfx.text_layout, gfx.make_layout = _here(gfx.text_layout), _here(gfx.make_layout)
elif gfx.desk.hyprland():
    def _here(make):
        def made(text, *a, **k):
            return make(str(text).replace('niri/desk-appearance.kdl', 'hypr/archipel-look.lua').replace('desk-appearance.kdl', 'hypr/archipel-look.lua').replace(
                'config.kdl', 'hyprland.lua').replace('niri validate', 'Hyprland --verify-config').replace('spawn-at-startup', 'hyprland.start').replace('niri', 'Hyprland'), *a, **k)
        return made
    gfx.text_layout, gfx.make_layout = _here(gfx.text_layout), _here(gfx.make_layout)

ROW_H = 60.0
PAD = 20.0


def tx(txt, a):
    return (*txt, a)


class Row:
    h = ROW_H
    kind = 'row'

    test = None               # is it to be seen just now? see when()

    def __init__(self):
        self.sp = {}          # named springs

    def when(self, test):
        """Only there while test() is true: what has no effect in the chosen look is not offered."""
        self.test = test
        return self

    def spring(self, name, value, omega=24, zeta=.6):
        s = self.sp.get(name)
        if s is None:
            s = self.sp[name] = Spring(value, omega=omega, zeta=zeta)
        return s

    def moving(self):
        return any(not s.settled for s in self.sp.values())

    def step(self, dt):
        for s in self.sp.values():
            s.step(dt)

    # to override
    def sync(self):
        pass

    def draw(self, ui, cr, x, y, w):
        pass

    def title_block(self, ui, cr, x, y, title, sub, w=None):
        dl(cr, gfx.make_layout(title, 15, True, width=w, lines=1) if w else gfx.text_layout(title, 15, True), x, y + (10 if sub else 20), (*ui.txt, 1))
        if sub:
            dl(cr, gfx.make_layout(sub, 12, False, width=w or 420, lines=1), x, y + 32, (*ui.txt, .5))


class Text(Row):
    """A one-line text field: shows the value, click it to type (the app floats a real entry over it), Enter applies."""

    def __init__(self, title, sub, get, set_, placeholder='点击输入', secret=False, instant=False):
        super().__init__()
        self.title, self.sub, self.get, self.set_, self.ph = title, sub, get, set_, placeholder
        self.secret, self.instant = secret, instant
        self.value = str(get() or '')
        self.h = 64.0 if sub else 54.0

    def sync(self):
        try:
            self.value = str(self.get() or '')
        except Exception:
            pass

    def draw(self, ui, cr, x, y, w):
        fw, fh = 210.0, 34.0
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - fw - 60)
        fx, fy = x + w - PAD - fw, y + (self.h - fh) / 2
        hot = ui.zone(self, 'edit', fx, fy, fw, fh)
        if getattr(ui, 'pending_edit', None) is self and ui.edit_cb:     # open the field right away (e.g. a password)
            ui.pending_edit = None
            ui.last_zone = (fx, fy, fw, fh)
            from gi.repository import GLib
            GLib.idle_add(lambda r=ui.last_zone: ui.edit_cb(self, r) and False)   # not during drawing
        rrect(cr, fx, fy, fw, fh, 12)
        cr.set_source_rgba(*ui.txt, .14 if hot else .08)
        cr.fill()
        shown = ('•' * min(len(self.value), 16) if self.secret else self.value) or self.ph
        lay = gfx.make_layout(shown, 14, False, width=fw - 24, lines=1)
        dl(cr, lay, fx + 12, fy + (fh - gfx.text_size(lay)[1]) / 2, (*ui.txt, .95 if self.value else .35))

    def click(self, ui, kind, lx, ly):
        if ui.edit_cb and ui.last_zone:
            ui.edit_cb(self, ui.last_zone)


class Section(Row):
    h = 46.0

    def __init__(self, title, desc=''):
        super().__init__()
        self.title, self.desc = title, desc
        if desc:
            self.h = 58.0

    def draw(self, ui, cr, x, y, w):
        dl(cr, gfx.text_layout(self.title, 13, True), x + 4, y + 18, (*ui.accent, 1))
        if self.desc:
            dl(cr, gfx.make_layout(self.desc, 12, False, width=w, lines=1), x + 4, y + 38, (*ui.txt, .45))


class Switch(Row):
    def __init__(self, title, sub, get, set_, default=False):
        super().__init__()
        self.title, self.sub, self.get, self.set_, self.default = title, sub, get, set_, default
        self.h = 64.0 if sub else 54.0
        v = get()
        self.value = bool(self.default if v is None else v)
        self.spring('k', 1.0 if self.value else 0.0, omega=26, zeta=.6)

    def draw(self, ui, cr, x, y, w):
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - 120)
        k = clamp(self.sp['k'].x)
        self.sp['k'].t = 1.0 if self.value else 0.0
        tx_, ty = x + w - PAD - 46, y + self.h / 2 - 12
        hot = ui.zone(self, 'switch', x, y, w, self.h)
        if gfx.paper():
            gfx.paper_switch(cr, tx_, ty, 46, 24, k, .8 if hot else 0)
        else:
            rrect(cr, tx_, ty, 46, 24, 12)
            cr.set_source_rgba(*[lerp(ui.txt[i] * .3, ui.accent[i], k) for i in range(3)], 1)
            cr.fill()
            cr.arc(tx_ + 12 + 22 * self.sp['k'].x, ty + 12, 9.2 + (.8 if hot else 0), 0, math.tau)
            cr.set_source_rgba(1, 1, 1, 1)
            cr.fill()

    def click(self, ui, kind, lx, ly):
        old = self.value
        self.value = not old
        ui.apply(self.title, self.set_, self.value, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = bool(v)

    def sync(self):
        try:
            v = self.get()
            self.value = bool(self.default if v is None else v)
        except Exception:
            pass


class Seg(Row):
    def __init__(self, title, sub, options, get, set_, default=None):
        super().__init__()
        self.title, self.sub, self.options, self.get, self.set_ = title, sub, options, get, set_
        self.values = [v for v, _ in options]
        cur = get()
        self.value = cur if cur in self.values else (default if default in self.values else self.values[0])
        self.spring('i', float(self.values.index(self.value)), omega=22, zeta=.75)
        self._lay = [gfx.text_layout(l, 13, True) for _, l in options]
        self.seg_w = [gfx.text_size(l)[0] + 28 for l in self._lay]
        self.below = sum(self.seg_w) > 330
        self.h = (100.0 if sub else 92.0) if self.below else (64.0 if sub else 54.0)

    def _fit(self, room):
        """In a narrow window the choices move closer together, so that the last ones are not cut off."""
        words = [gfx.text_size(l)[0] for l in self._lay]
        air = max(8.0, min(28.0, (room - sum(words)) / len(words)))
        self.seg_w = [v + air for v in words]

    def draw(self, ui, cr, x, y, w):
        if self.below:
            self._fit(w - 2 * PAD)
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, (w - 40) if self.below else (w - sum(self.seg_w) - 60))
        total = sum(self.seg_w)
        if self.below:
            sx, sy = x + PAD, y + self.h - 44
            total = min(total, w - 2 * PAD)
        else:
            sx, sy = x + w - PAD - total, y + (self.h - 32) / 2
        sh = 32.0
        rrect(cr, sx, sy, total, sh, 16)
        cr.set_source_rgba(*ui.txt, .08)
        cr.fill()
        i = self.values.index(self.value)
        self.sp['i'].t = float(i)
        # highlight: interpolate x/width between segment boundaries
        xs = [0.0]
        for wd in self.seg_w:
            xs.append(xs[-1] + wd)
        f = clamp(self.sp['i'].x, 0, len(self.values) - 1)
        i0 = int(math.floor(f))
        i1 = min(i0 + 1, len(self.values) - 1)
        t = f - i0
        hx = lerp(xs[i0], xs[i1], t)
        hw = lerp(self.seg_w[i0], self.seg_w[i1], t)
        rrect(cr, sx + hx + 2, sy + 2, hw - 4, sh - 4, 14)
        cr.set_source_rgba(*ui.accent, .9)
        cr.fill()
        for j, v in enumerate(self.values):
            hot = ui.zone(self, 'seg:%d' % j, sx + xs[j], sy, self.seg_w[j], sh)
            lab = self._lay[j]
            lw, lh = gfx.text_size(lab)
            dl(cr, lab, sx + xs[j] + (self.seg_w[j] - lw) / 2, sy + (sh - lh) / 2,
               (1, 1, 1, 1) if j == i else (*ui.txt, .85 if hot else .6))

    def click(self, ui, kind, lx, ly):
        j = int(kind.split(':')[1])
        new = self.values[j]
        if new != self.value:
            old = self.value
            self.value = new
            ui.apply(self.title, self.set_, new, lambda: old, self.set_back)

    def set_back(self, v):
        if v in self.values:
            self.value = v

    def sync(self):
        try:
            cur = self.get()
            if cur in self.values:
                self.value = cur
        except Exception:
            pass


class Step(Row):
    def __init__(self, title, sub, lo, hi, get, set_, default=0, step=1, suffix='', fmt=None):
        super().__init__()
        self.fmt = fmt
        self.title, self.sub, self.lo, self.hi, self.get, self.set_, self.step, self.suffix = title, sub, lo, hi, get, set_, step, suffix
        v = get()
        self.value = int(default if v is None else v)
        self.h = 64.0 if sub else 54.0
        self.spring('v', float(self.value), omega=24, zeta=.8)
        # wide ranges are a slider (drag or click anywhere on it); a few values keep the - / + buttons
        self.slider = (hi - lo) / step >= 8
        self.dragging = False
        self.live_apply = False       # apply while dragging (volume, brightness) instead of on release
        self._drag_old = None
        self._last_live = 0.0
        self._track = (0.0, 1.0)

    def draw(self, ui, cr, x, y, w):
        if self.slider:
            return self.draw_slider(ui, cr, x, y, w)
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - 220)
        cy = y + self.h / 2
        self.sp['v'].t = float(self.value)
        for key, bx, sign in (('step:-', x + w - PAD - 140, -1), ('step:+', x + w - PAD - 14, 1)):
            hot = ui.zone(self, key, bx - 18, cy - 18, 36, 36)
            enabled = (sign < 0 and self.value > self.lo) or (sign > 0 and self.value < self.hi)
            s = ui.press_scale(self, key)
            cr.save()
            cr.translate(bx, cy)
            cr.scale(s, s)
            cr.arc(0, 0, 14, 0, math.tau)
            cr.set_source_rgba(*ui.txt, (.16 if hot else .08) if enabled else .04)
            cr.fill()
            cr.set_source_rgba(*ui.txt, .95 if enabled else .25)
            cr.set_line_width(1.8)
            cr.set_line_cap(1)
            cr.move_to(-4.5, 0)
            cr.line_to(4.5, 0)
            if sign > 0:
                cr.move_to(0, -4.5)
                cr.line_to(0, 4.5)
            cr.stroke()
            cr.restore()
        v = self.sp['v'].x
        label = self.fmt(round(v)) if self.fmt else '%d%s' % (round(v), self.suffix)
        lay = gfx.text_layout(label, 15, True)
        lw, lh = gfx.text_size(lay)
        dl(cr, lay, x + w - PAD - 77 - lw / 2, cy - lh / 2, (*ui.txt, 1))

    def label(self, v):
        return self.fmt(round(v)) if self.fmt else '%d%s' % (round(v), self.suffix)

    def draw_slider(self, ui, cr, x, y, w):
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - 360)
        cy = y + self.h / 2
        tx0, tx1 = x + w - PAD - 300, x + w - PAD - 78
        self._track = (tx0, tx1)
        sp = self.sp['v']
        sp.t = float(self.value)
        if self.dragging:
            sp.snap(float(self.value))
        hot = ui.zone(self, 'slide', tx0 - 14, y, tx1 - tx0 + 28, self.h)
        f = clamp((sp.x - self.lo) / max(1e-9, self.hi - self.lo))
        if gfx.paper():
            gfx.paper_slider(cr, tx0, tx1, cy, f, 1.0 if self.dragging else 0.0)
            lay = gfx.text_layout(self.label(sp.x), 14, True)
            lw, lh = gfx.text_size(lay)
            dl(cr, lay, x + w - PAD - lw, cy - lh / 2, (*ui.txt, 1))
            return
        rrect(cr, tx0, cy - 3, tx1 - tx0, 6, 3)
        cr.set_source_rgba(*ui.txt, .13)
        cr.fill()
        if f > 0:
            rrect(cr, tx0, cy - 3, max(6, (tx1 - tx0) * f), 6, 3)
            cr.set_source_rgba(*ui.accent, 1)
            cr.fill()
        kx = tx0 + (tx1 - tx0) * f
        r = 9.5 + (1.5 if (hot or self.dragging) else 0)
        cr.arc(kx, cy, r + 1, 0, math.tau)
        cr.set_source_rgba(0, 0, 0, .25)
        cr.fill()
        cr.arc(kx, cy, r, 0, math.tau)
        cr.set_source_rgba(1, 1, 1, 1)
        cr.fill()
        lay = gfx.text_layout(self.label(sp.x), 14, True)
        lw, lh = gfx.text_size(lay)
        dl(cr, lay, x + w - PAD - lw, cy - lh / 2, (*ui.txt, 1))

    def slide_to(self, px):
        tx0, tx1 = self._track
        f = clamp((px - tx0) / max(1.0, tx1 - tx0))
        v = self.lo + round(f * (self.hi - self.lo) / self.step) * self.step
        v = int(max(self.lo, min(self.hi, v)))
        if self._drag_old is None:
            self._drag_old = self.value
        self.dragging = True
        if v != self.value:
            self.value = v
            if self.live_apply and time.monotonic() - self._last_live > .08:
                self._last_live = time.monotonic()
                import threading
                threading.Thread(target=self.set_, args=(v,), daemon=True).start()

    def slide_commit(self, ui):
        old, self._drag_old = self._drag_old, None
        self.dragging = False
        if old is not None and old != self.value:
            ui.apply(self.title, self.set_, self.value, lambda: old, self.set_back)

    def click(self, ui, kind, lx, ly):
        if kind == 'slide':
            return              # handled by the drag gesture (a plain click is a drag of length 0)
        d = self.step if kind.endswith('+') else -self.step
        new = max(self.lo, min(self.hi, self.value + d))
        if new != self.value:
            old = self.value
            self.value = new
            ui.press(self, kind)
            ui.apply(self.title, self.set_, new, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = int(v)

    def sync(self):
        if self.dragging:
            return
        try:
            v = self.get()
            if v is not None:
                self.value = int(max(self.lo, min(self.hi, v)))
        except Exception:
            pass


class Button(Row):
    def __init__(self, title, sub, label, action):
        super().__init__()
        self.title, self.sub, self.label, self.action = title, sub, label, action
        self.h = 64.0 if sub else 54.0

    def draw(self, ui, cr, x, y, w):
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - 220)
        lay = gfx.text_layout(self.label, 13, True)
        lw, lh = gfx.text_size(lay)
        bw = lw + 32
        bx, by = x + w - PAD - bw, y + self.h / 2 - 16
        hot = ui.zone(self, 'btn', bx, by, bw, 32)
        s = ui.press_scale(self, 'btn')
        cr.save()
        cr.translate(bx + bw / 2, by + 16)
        cr.scale(s, s)
        rrect(cr, -bw / 2, -16, bw, 32, 16)
        cr.set_source_rgba(*ui.accent, .9 if hot else .75)
        cr.fill()
        cr.restore()
        dl(cr, lay, bx + 16, by + 16 - lh / 2, (1, 1, 1, 1))

    def click(self, ui, kind, lx, ly):
        ui.press(self, 'btn')
        self.action()


class Info(Row):
    def __init__(self, text, h=44.0):
        super().__init__()
        self.text, self.h = text, h

    def draw(self, ui, cr, x, y, w):
        t = self.text() if callable(self.text) else self.text
        dl(cr, gfx.make_layout(t, 13, False, width=w - 2 * PAD, lines=3), x + PAD, y + 12, (*ui.txt, .6))


class Cards(Row):
    """Image thumbnails in a grid (wallpapers). items: [(key, label, surface_getter)]."""

    def __init__(self, items, columns, on_pick, current, labels=False):
        super().__init__()
        self.labels = labels
        self.items, self.columns, self.on_pick, self.current = items, columns, on_pick, current
        self.cw, self.ch, self.gap = 0.0, 0.0, 12.0
        self.h = 100.0

    def layout(self, w):
        self.cw = (w - self.gap * (self.columns - 1)) / self.columns
        self.ch = self.cw * .6
        rows = max(1, math.ceil(len(self.items) / self.columns))
        self.h = rows * (self.ch + self.gap)

    def draw(self, ui, cr, x, y, w):
        self.layout(w)
        for i, (key, label, getter) in enumerate(self.items):
            r, c = divmod(i, self.columns)
            cx, cy = x + c * (self.cw + self.gap), y + r * (self.ch + self.gap)
            if cy + self.ch < ui.view_top or cy > ui.view_bottom:
                continue
            hot = ui.zone(self, 'card:%d' % i, cx, cy, self.cw, self.ch)
            cur = key == self.current()
            sp = self.spring('h%d' % i, 0.0, omega=22, zeta=.7)
            sp.t = 1.0 if hot else 0.0
            sc = 1 + .025 * sp.x
            cr.save()
            cr.translate(cx + self.cw / 2, cy + self.ch / 2)
            cr.scale(sc, sc)
            cr.translate(-self.cw / 2, -self.ch / 2)
            rrect(cr, 0, 0, self.cw, self.ch, 14)
            cr.save()
            cr.clip()
            surf = getter()
            if surf is not None:
                s = max(self.cw / surf.get_width(), self.ch / surf.get_height())
                cr.translate(self.cw / 2, self.ch / 2)
                cr.scale(s, s)
                cr.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
                cr.paint()
            else:
                cr.set_source_rgba(*ui.txt, .08)
                cr.paint()
            if self.labels and label:
                g = cairo.LinearGradient(0, self.ch * .55, 0, self.ch)
                g.add_color_stop_rgba(0, 0, 0, 0, 0)
                g.add_color_stop_rgba(1, 0, 0, 0, .78)
                cr.set_source(g)
                cr.paint()
                dl(cr, gfx.make_layout(label, 12, True, width=self.cw - 20, lines=1), 10, self.ch - 24, (1, 1, 1, .95))
            cr.restore()
            if cur:
                rrect(cr, 1.5, 1.5, self.cw - 3, self.ch - 3, 13)
                cr.set_source_rgba(*ui.accent, 1)
                cr.set_line_width(3)
                cr.stroke()
            cr.restore()

    def click(self, ui, kind, lx, ly):
        i = int(kind.split(':')[1])
        self.on_pick(self.items[i][0])


class Some:
    """A list of which only those are seen whose test() is true; asked again a few times a second."""

    def __init__(self, items):
        self.all, self.seen, self.asked = list(items), [], 0.0

    def now(self):
        t = time.monotonic()
        if t - self.asked > .12:
            self.asked, self.seen = t, [v for v in self.all if v.test is None or v.test()]
        return self.seen


class Group:
    """Rows drawn inside one rounded card, separated by hairlines."""
    test = None
    when = Row.when

    def __init__(self, *rows, card=True):
        self.rows = rows
        self.card = card

    @property
    def rows(self):
        return self.some.now()

    @rows.setter
    def rows(self, rows):
        self.some = Some(rows)

    @property
    def h(self):
        return sum(r.h for r in self.rows)


class FoldGroup(Group):
    """A collapsible rounded card: header shows title, summary badges or color dots, optional actions and chevron."""

    def __init__(self, title, *rows, sub='', badges=None, dots=None, actions=(), open=False):
        super().__init__(*rows, card=True)
        self.title, self.sub = title, sub
        self.badges, self.dots = badges, dots
        self.actions = list(actions)
        self.open = bool(open)
        self.sp = {'o': Spring(1.0 if self.open else 0.0, omega=24, zeta=.85)}

    @property
    def header_h(self):
        has_second = bool(self.sub) or bool(self._badges())
        return 64.0 if has_second else 54.0

    def _badges(self):
        v = self.badges() if callable(self.badges) else self.badges
        return [str(x) for x in (v or ()) if x]

    def _dots(self):
        v = self.dots() if callable(self.dots) else self.dots
        return [str(x) for x in (v or ()) if isinstance(x, str) and x.startswith('#') and len(x) == 7]

    @property
    def h(self):
        o = clamp(self.sp['o'].x, 0, 1)
        return self.header_h + o * sum(r.h for r in self.rows)

    def sync(self):
        pass

    def draw_header(self, ui, cr, x, y, w):
        hh = self.header_h
        cy = y + hh / 2
        self.sp['o'].t = 1.0 if self.open else 0.0
        o = clamp(self.sp['o'].x, 0, 1)
        # chevron at far right
        rx = x + w - PAD - 24
        # action pills to the left of chevron
        spans = []
        bx = rx - 10
        for i, (label, fn, strong) in reversed(list(enumerate(self.actions))):
            lay = gfx.text_layout(label, 12.5, True)
            lw, lh = gfx.text_size(lay)
            bw = lw + 24
            bx -= bw
            spans.append((i, bx, bw, lay, lh, strong, fn))
            bx -= 8
        dots = self._dots()
        dots_w = len(dots) * 18 + 8 if dots else 0
        # whole header left of actions toggles collapse
        hot = ui.zone(self, 'fold:toggle', x, y, w, hh)
        if hot:
            rrect(cr, x + 4, y + 3, w - 8, hh - 6, 14)
            cr.set_source_rgba(*ui.txt, .045)
            cr.fill()
        title_w = max(80, bx - dots_w - (x + PAD) - 10)
        badges = self._badges()
        if badges or self.sub:
            dl(cr, gfx.make_layout(self.title, 15, True, width=title_w, lines=1), x + PAD, y + 10, (*ui.txt, 1))
            tx_ = x + PAD
            if badges:
                by_ = y + 34
                for b in badges[:5]:
                    blay = gfx.text_layout(b, 11.5, True)
                    blw, blh = gfx.text_size(blay)
                    bw_ = blw + 14
                    if tx_ + bw_ > bx - dots_w - 6:
                        break
                    rrect(cr, tx_, by_, bw_, 20, 10)
                    cr.set_source_rgba(*ui.accent, .18)
                    cr.fill()
                    dl(cr, blay, tx_ + 7, by_ + (20 - blh) / 2, (*ui.accent, 1))
                    tx_ += bw_ + 6
            if self.sub and tx_ < bx - dots_w - 60:
                dl(cr, gfx.make_layout(self.sub, 12, False, width=max(40, bx - dots_w - tx_ - 10), lines=1),
                   tx_ + (4 if badges else 0), y + 35, (*ui.txt, .48))
        else:
            dl(cr, gfx.make_layout(self.title, 15, True, width=title_w, lines=1), x + PAD, y + 18, (*ui.txt, 1))
        # optional live color preview dots (collapsed or always)
        if dots:
            dx0 = bx - dots_w + 10
            for j, hx in enumerate(dots[:6]):
                try:
                    rgb = tuple(int(hx[k:k + 2], 16) / 255.0 for k in (1, 3, 5))
                except ValueError:
                    continue
                cr.arc(dx0 + j * 18, cy, 6.5, 0, math.tau)
                cr.set_source_rgb(*rgb)
                cr.fill_preserve()
                cr.set_source_rgba(*ui.txt, .25)
                cr.set_line_width(1)
                cr.stroke()
        # action buttons registered AFTER toggle so they take hit priority
        for i, bx_, bw, lay, lh, strong, fn in spans:
            by = cy - 14
            ahot = fn is not None and ui.zone(self, 'fold:act:%d' % i, bx_, by, bw, 28)
            rrect(cr, bx_, by, bw, 28, 14)
            if strong:
                cr.set_source_rgba(*ui.accent, .9 if ahot else .75)
            else:
                cr.set_source_rgba(*ui.txt, .16 if ahot else .08)
            cr.fill()
            dl(cr, lay, bx_ + 12, cy - lh / 2, (1, 1, 1, 1) if strong else (*ui.txt, .9))
        # rotating chevron
        cr.save()
        cr.translate(rx + 10, cy)
        cr.rotate(math.pi * o)
        cr.set_source_rgba(*ui.txt, .75 if hot else .5)
        cr.set_line_width(1.8)
        cr.set_line_cap(1)
        cr.move_to(-4.5, -2.5)
        cr.line_to(0, 2.5)
        cr.line_to(4.5, -2.5)
        cr.stroke()
        cr.restore()

    def click(self, ui, kind, lx, ly):
        if kind == 'fold:toggle':
            self.open = not self.open
        elif kind.startswith('fold:act:'):
            i = int(kind.split(':')[2])
            fn = self.actions[i][1]
            if fn:
                fn()


class Page:
    def __init__(self, title, *items, on_sync=None, pinned=None):
        self.title = title
        self.items = items             # Section | Group | FoldGroup
        self.on_sync = on_sync
        self.pinned = list(pinned) if isinstance(pinned, (list, tuple)) else ([pinned] if pinned is not None else [])
        self.scroll = Spring(0, omega=18, zeta=.95)
        self.target = 0.0

    def sync(self):
        if callable(self.on_sync):
            try:
                self.on_sync()
            except Exception:
                pass
        for r in self.rows():
            try:
                r.sync()
            except Exception:
                pass

    @property
    def items(self):
        return self.some.now()

    @items.setter
    def items(self, items):
        self.some = Some(items)

    def chapters(self):
        """[(name or None, its items, call to open it)]: a page with several faces has more to be searched than what is on it now."""
        return [(None, self.items, None)]

    def pinned_height(self):
        if not self.pinned:
            return 0.0
        return sum(r.h for r in self.pinned) + 10.0

    def height(self):
        h = 0.0
        for it in self.items:
            h += it.h + (14 if isinstance(it, Group) else 0)
        return h + 30

    def rows(self):
        for r in self.pinned:
            yield r
        for it in self.items:
            if isinstance(it, FoldGroup):
                yield it
                yield from it.rows
            elif isinstance(it, Group):
                yield from it.rows
            else:
                yield it


class Ui:
    """Holds the drawing state shared by rows: theme colours, zones, press feedback."""

    def __init__(self, apply_cb):
        self.txt = (.95, .95, .96)
        self.accent = (.21, .52, .89)
        self.zones = []
        self.pointer = None
        self.apply_cb = apply_cb
        self.edit_cb = None
        self.capture_cb = None
        self.last_zone = None
        self.pressed = {}
        self.view_top = 0.0
        self.view_bottom = 0.0
        self.clip_top = -1e9
        self.clip_bot = 1e9
        self.flash = None          # (row, until): a row reached from search glows briefly
        self.icon = None           # draw_icon(cr, name, cx, cy, size, rgba), set by the app
        self.pending_edit = None
        self.cursor = 'default'
        self.open_choices = []     # tracked each draw for wheel scrolling inside bounded dropdowns

    def zone(self, row, kind, x, y, w, h):
        y0, y1 = max(y, self.clip_top), min(y + h, self.clip_bot)
        if y1 <= y0:
            return False
        self.zones.append((row, kind, x, y0, w, y1 - y0))
        p = self.pointer
        hot = p is not None and x <= p[0] <= x + w and y0 <= p[1] <= y1
        if hot:
            if kind in ('edit', 'filter'):
                self.cursor = 'text'
            elif kind == 'slide':
                self.cursor = 'grab'
            else:
                self.cursor = 'pointer'
        return hot

    def apply(self, title, set_, value, old_get, set_back):
        self.apply_cb(title, set_, value, old_get, set_back)

    def press(self, row, key):
        sp = row.spring('p:' + key, 0.0, omega=26, zeta=.35)
        sp.x, sp.v, sp.t = -.15, 0.0, 0.0

    def press_scale(self, row, key):
        sp = row.sp.get('p:' + key)
        return 1.0 + (sp.x if sp else 0.0)

    def _draw_row(self, cr, r, x, ry, w, view_h, draw_sep, card):
        if ry + r.h >= -20 and ry <= view_h + 20:
            hot = self.pointer is not None and x <= self.pointer[0] <= x + w and ry <= self.pointer[1] <= ry + r.h
            if hot and r.kind == 'row' and not isinstance(r, (Cards,)):
                rrect(cr, x + 4, ry + 3, w - 8, r.h - 6, 14)
                cr.set_source_rgba(*self.txt, .045)
                cr.fill()
            if self.flash and self.flash[0] is r and time.monotonic() < self.flash[1]:
                rrect(cr, x + 4, ry + 3, w - 8, r.h - 6, 14)
                cr.set_source_rgba(*self.accent, .22)
                cr.fill()
            r.draw(self, cr, x, ry, w)
        if draw_sep and card:
            cr.set_source_rgba(*self.txt, .07)
            cr.set_line_width(1)
            cr.move_to(x + PAD, round(ry + r.h) + .5)
            cr.line_to(x + w - PAD, round(ry + r.h) + .5)
            cr.stroke()

    def draw_page(self, cr, page, x, y, w, view_h):
        """Draw a page's groups; returns nothing. Coordinates: (x, y) top-left of the content area, y already scrolled."""
        yy = y
        for it in page.items:
            if isinstance(it, Section):
                it.draw(self, cr, x, yy, w)
                yy += it.h
                continue
            gh = it.h
            if it.card:
                rrect(cr, x, yy, w, gh, 18)
                cr.set_source_rgba(*self.txt, .055)
                cr.fill()
            if isinstance(it, FoldGroup):
                hh = it.header_h
                if yy + hh >= -20 and yy <= view_h + 20:
                    it.draw_header(self, cr, x, yy, w)
                o = clamp(it.sp['o'].x, 0, 1)
                if o > .01 and it.rows:
                    cr.save()
                    cr.rectangle(x, yy + hh, w, max(0.0, gh - hh))
                    cr.clip()
                    cr.set_source_rgba(*self.txt, .09)
                    cr.set_line_width(1)
                    cr.move_to(x + PAD, round(yy + hh) + .5)
                    cr.line_to(x + w - PAD, round(yy + hh) + .5)
                    cr.stroke()
                    ry = yy + hh
                    saved_zones = self.zones
                    if not it.open:
                        self.zones = []
                    for i, r in enumerate(it.rows):
                        self._draw_row(cr, r, x, ry, w, view_h, i < len(it.rows) - 1, True)
                        ry += r.h
                    if not it.open:
                        self.zones = saved_zones
                    cr.restore()
                yy += gh + 14
                continue
            ry = yy
            for i, r in enumerate(it.rows):
                self._draw_row(cr, r, x, ry, w, view_h, i < len(it.rows) - 1, it.card)
                ry += r.h
            yy += gh + 14
        return yy


# ============================================================ rows added in the December overhaul
class StyleCards(Row):
    """Big preview cards, one per style: click one to pick it."""
    kind = 'cards'
    tall = 120                                         # the picture on a card

    def __init__(self, options, get, set_, default):
        super().__init__()
        self.options, self.get, self.set_, self.default = options, get, set_, default
        self.title = '整体风格'
        cur = get()
        self.value = cur if cur in [k for k, _l, _s in options] else default
        self.h = 94.0 + self.tall

    def sync(self):
        try:
            cur = self.get()
            if cur in [k for k, _l, _s in self.options]:
                self.value = cur
        except Exception:
            pass

    @staticmethod
    def seed():
        return material.from_hex(material.look()[2] or gfx._source() or '#3584e4')

    def _mini_island(self, cr, x, y, w, h, kind, txt, acc):
        # a pretend wallpaper behind the island, so the difference is visible
        g = cairo.LinearGradient(x, y, x + w, y + h)
        g.add_color_stop_rgb(0, .23, .32, .62)
        g.add_color_stop_rgb(.55, .62, .33, .52)
        g.add_color_stop_rgb(1, .95, .62, .38)
        rrect(cr, x, y, w, h, 14)
        cr.set_source(g)
        cr.fill()
        for i, (cx, cy, r) in enumerate(((.22, .3, .2), (.78, .75, .26), (.55, .15, .12))):
            cr.arc(x + w * cx, y + h * cy, h * r, 0, math.tau)
            cr.set_source_rgba(1, 1, 1, .16 if i != 1 else .1)
            cr.fill()
        ix, iy, iw, ih = x + w * .14, y + h * .2, w * .72, h * .6
        if kind == 'material':
            c = material.roles(self.seed(), material.look()[1])
            self.paper = c
            cr.set_source_rgb(*c['primary_container'])
            rrect(cr, x, y, w, h, 14)
            cr.fill()
            for px, py, pr, col in ((.16, .20, .34, c['button']), (.86, .82, .40, c['primary']), (.72, .12, .16, c['card'])):       # round shapes, one hue
                cr.save()
                rrect(cr, x, y, w, h, 14)
                cr.clip()
                cr.arc(x + w * px, y + h * py, h * pr, 0, math.tau)
                cr.set_source_rgb(*col)
                cr.fill()
                cr.restore()
            rrect(cr, ix, iy, iw, ih, 22)
            cr.set_source_rgb(*c['panel'])
            cr.fill()
        elif kind == 'liquid':
            # no outline: the wallpaper comes back mirrored and squeezed along the edge, with thin coloured fringes
            rrect(cr, ix, iy, iw, ih, 18)
            cr.save()
            cr.clip()
            cr.set_source_rgba(.05, .06, .09, .26)
            cr.paint()
            for off, col in ((-2.2, (1, .30, .25)), (2.2, (.25, .50, 1)), (0, (.93, .90, .97))):
                for ex, ey, ew, eh in ((ix + iw * .80, iy + 1, iw * .17, 9), (ix + iw * .15, iy + ih - 1, iw * .15, 10), (ix + iw, iy + ih * .62, 9, ih * .25)):
                    cr.save()
                    cr.translate(ex + off, ey + off * .5)
                    cr.scale(ew, eh)
                    cr.new_path()
                    cr.arc(0, 0, 1, 0, math.tau)
                    cr.restore()
                    cr.set_source_rgba(*col, .22)
                    cr.fill()
            cr.restore()
            for px0, pw0 in ((ix + 10, 28), (ix + iw - 56, 46)):
                rrect(cr, px0, iy + ih / 2 - 14, pw0, 28, 14)
                cr.set_source_rgba(.20, .20, .22, .92)
                cr.fill()
        else:
            gfx.shadow(cr, ix, iy, iw, ih, 18, 1.0, 5)
            rrect(cr, ix, iy, iw, ih, 18)
            cr.set_source_rgb(.016, .016, .022)
            cr.fill()
        # content inside the island: a dot, two text bars, a toggle
        words, knob = (1, 1, 1), (1, 1, 1)
        if kind == 'material':
            acc, words, knob = self.paper['primary'], self.paper['text'], self.paper['on_primary']
        cr.arc(ix + 24, iy + ih / 2, 9, 0, math.tau)
        cr.set_source_rgba(*acc, 1)
        cr.fill()
        for k, (bw, a) in enumerate((((iw - 106) * .95, .9), ((iw - 106) * .6, .45))):
            rrect(cr, ix + 42, iy + ih / 2 - 9 + k * 12, bw, 6, 3)
            cr.set_source_rgba(*words, a)
            cr.fill()
        rrect(cr, ix + iw - 50, iy + ih / 2 - 9, 34, 18, 9)
        cr.set_source_rgba(*acc, .95)
        cr.fill()
        cr.arc(ix + iw - 25, iy + ih / 2, 6.5, 0, math.tau)
        cr.set_source_rgb(*knob)
        cr.fill()

    def draw(self, ui, cr, x, y, w):
        n = len(self.options)
        gap = 16.0
        cw = (w - gap * (n - 1)) / n
        for i, (key, label, sub) in enumerate(self.options):
            cx = x + i * (cw + gap)
            hot = ui.zone(self, 'pick:%d' % i, cx, y, cw, self.h - 8)
            sel = key == self.value
            sp = self.spring('h%d' % i, 0.0, omega=22, zeta=.7)
            sp.t = 1.0 if hot else 0.0
            sel_sp = self.spring('s%d' % i, 1.0 if sel else 0.0, omega=24, zeta=.7)
            sel_sp.t = 1.0 if sel else 0.0
            rrect(cr, cx, y, cw, self.h - 8, 20)
            cr.set_source_rgba(*ui.txt, .055 + .03 * sp.x)
            cr.fill()
            if hasattr(cr, 'plain'):
                cr.plain = True
            self._mini_island(cr, cx + 14, y + 14, cw - 28, self.tall, key, ui.txt, ui.accent)
            if hasattr(cr, 'plain'):
                cr.plain = False
            dl(cr, gfx.text_layout(label, 15, True), cx + 18, y + self.tall + 26, (*ui.txt, 1))
            dl(cr, gfx.make_layout(sub, 12, False, width=cw - 32, lines=2), cx + 18, y + self.tall + 50, (*ui.txt, .5))
            if sel_sp.x > .01:
                rrect(cr, cx + 1.5, y + 1.5, cw - 3, self.h - 11, 19)
                cr.set_source_rgba(*ui.accent, clamp(sel_sp.x))
                cr.set_line_width(2.5)
                cr.stroke()
                # check badge
                bx, by = cx + cw - 26, y + self.tall + 28
                cr.arc(bx, by + 8, 10 * clamp(sel_sp.x, 0, 1.2), 0, math.tau)
                cr.set_source_rgba(*ui.accent, 1)
                cr.fill()
                cr.set_source_rgb(1, 1, 1)
                cr.set_line_width(2)
                cr.set_line_cap(1)
                cr.move_to(bx - 4.5, by + 8)
                cr.line_to(bx - 1, by + 11.5)
                cr.line_to(bx + 5, by + 4.5)
                cr.stroke()

    def click(self, ui, kind, lx, ly):
        new = self.options[int(kind.split(':')[1])][0]
        if new != self.value:
            old = self.value
            self.value = new
            ui.apply(self.title, self.set_, new, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = v

    def sync(self):
        try:
            cur = self.get()
            if cur in [k for k, *_ in self.options]:
                self.value = cur
        except Exception:
            pass


class BarCards(StyleCards):
    """The looks of the bar, each with a piece of it (faces/NAME.png, twice as large as it is shown)."""
    tall = 46
    _seen = {}

    def __init__(self, *args):
        super().__init__(*args)
        self.title = '顶栏的样子'

    def _mini_island(self, cr, x, y, w, h, kind, txt, acc):
        if kind not in self._seen:
            try:
                self._seen[kind] = cairo.ImageSurface.create_from_png(str(Path(__file__).resolve().parent / 'faces' / (kind + '.png')))
            except (OSError, cairo.Error):
                self._seen[kind] = None
        image = self._seen[kind]
        cr.save()
        rrect(cr, x, y, w, h, 12)
        cr.clip()
        cr.set_source_rgb(.13, .12, .28)
        cr.paint()
        if image is not None:
            k = h / image.get_height()
            cr.translate(x, y)
            cr.scale(k, k)
            cr.set_source_surface(image, 0, 0)
            cr.paint()
        cr.restore()


class Swatches(Row):
    """A row of colour dots; the first option is 'follow the theme'."""

    def __init__(self, title, sub, options, get, set_, default):
        super().__init__()
        self.title, self.sub, self.options, self.get, self.set_ = title, sub, options, get, set_
        cur = get()
        self.value = cur if cur in [k for k, _c in options] else default
        self.h = 64.0 if sub else 54.0

    def draw(self, ui, cr, x, y, w):
        n = len(self.options)
        step = 34.0
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - n * step - 60)
        cy = y + self.h / 2
        x0 = x + w - PAD - n * step + step / 2
        for i, (key, col) in enumerate(self.options):
            cx = x0 + i * step
            hot = ui.zone(self, 'sw:%d' % i, cx - 15, cy - 15, 30, 30)
            sel = key == self.value
            r = 11 + (1.5 if hot else 0)
            if col is None:          # follow theme: half theme colour, half grey
                cr.save()
                cr.arc(cx, cy, r, 0, math.tau)
                cr.clip()
                cr.set_source_rgba(*ui.txt, .25)
                cr.paint()
                cr.move_to(cx - r, cy + r)
                cr.line_to(cx + r, cy - r)
                cr.line_to(cx + r, cy + r)
                cr.close_path()
                cr.set_source_rgba(*ui.accent, 1)
                cr.fill()
                cr.restore()
            else:
                cr.arc(cx, cy, r, 0, math.tau)
                cr.set_source_rgb(*col)
                cr.fill_preserve()
                cr.set_source_rgba(*ui.txt, .22)           # white on white, black on black
                cr.set_line_width(1)
                cr.stroke()
            if sel:
                cr.arc(cx, cy, r + 4, 0, math.tau)
                cr.set_source_rgba(*ui.txt, .9)
                cr.set_line_width(2)
                cr.stroke()

    def click(self, ui, kind, lx, ly):
        new = self.options[int(kind.split(':')[1])][0]
        if new != self.value:
            old = self.value
            self.value = new
            ui.apply(self.title, self.set_, new, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = v

    def sync(self):
        try:
            cur = self.get()
            if cur in [k for k, *_ in self.options]:
                self.value = cur
        except Exception:
            pass


class AppRow(Row):
    """A tray app: icon, name, pinned switch, and move-up for pinned ones."""

    def __init__(self, key, title, icon_get, pinned, on_toggle, on_up, first):
        super().__init__()
        self.key, self.title, self.icon_get, self.on_toggle, self.on_up, self.first = key, title, icon_get, on_toggle, on_up, first
        self.sub = None
        self.value = pinned
        self.h = 56.0
        self.spring('k', 1.0 if pinned else 0.0, omega=26, zeta=.6)

    def draw(self, ui, cr, x, y, w):
        surf = self.icon_get()
        cx, cy = x + PAD + 14, y + self.h / 2
        if surf is not None:
            k = 26 / max(surf.get_width(), surf.get_height())
            cr.save()
            cr.translate(cx, cy)
            cr.scale(k, k)
            cr.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
            cr.paint()
            cr.restore()
        else:
            cr.arc(cx, cy, 13, 0, math.tau)
            cr.set_source_rgba(*ui.txt, .12)
            cr.fill()
        dl(cr, gfx.make_layout(self.title, 15, True, width=w - 260, lines=1), x + PAD + 40, y + 12, (*ui.txt, 1))
        dl(cr, gfx.text_layout('在栏上' if self.value else '在托盘里', 12), x + PAD + 40, y + 32, (*ui.txt, .45))
        if self.value and not self.first:
            hot = ui.zone(self, 'up', x + w - PAD - 110, cy - 16, 40, 32)
            cr.arc(x + w - PAD - 90, cy, 14, 0, math.tau)
            cr.set_source_rgba(*ui.txt, .16 if hot else .07)
            cr.fill()
            cr.set_source_rgba(*ui.txt, .85)
            cr.set_line_width(1.8)
            cr.set_line_cap(1)
            cr.move_to(x + w - PAD - 95, cy + 2.5)
            cr.line_to(x + w - PAD - 90, cy - 3)
            cr.line_to(x + w - PAD - 85, cy + 2.5)
            cr.stroke()
        k = clamp(self.sp['k'].x)
        self.sp['k'].t = 1.0 if self.value else 0.0
        tx_, ty = x + w - PAD - 46, cy - 12
        hot = ui.zone(self, 'switch', x + w - PAD - 56, y, 56 + PAD, self.h)
        if gfx.paper():
            gfx.paper_switch(cr, tx_, ty, 46, 24, k, .8 if hot else 0)
        else:
            rrect(cr, tx_, ty, 46, 24, 12)
            cr.set_source_rgba(*[lerp(ui.txt[i] * .3, ui.accent[i], k) for i in range(3)], 1)
            cr.fill()
            cr.arc(tx_ + 12 + 22 * self.sp['k'].x, ty + 12, 9.2 + (.8 if hot else 0), 0, math.tau)
            cr.set_source_rgba(1, 1, 1, 1)
            cr.fill()

    def click(self, ui, kind, lx, ly):
        if kind == 'up':
            self.on_up(self.key)
        else:
            self.value = not self.value
            self.on_toggle(self.key, self.value)


class Health(Row):
    """One background component: status dot, name, what is wrong, restart button."""

    def __init__(self, comp, restart):
        super().__init__()
        self.comp, self.restart = comp, restart
        self.title = comp['name']
        self.sub = comp.get('desc', '')
        self.state, self.detail = 'checking', '检查中…'
        self.busy = False
        self.h = 64.0

    def draw(self, ui, cr, x, y, w):
        col = {'ok': (.3, .82, .48), 'off': (1.0, .42, .38), 'warn': (1.0, .72, .3)}.get(self.state, (.6, .6, .62))
        cy = y + self.h / 2
        cr.arc(x + PAD + 6, cy, 5, 0, math.tau)
        cr.set_source_rgb(*col)
        cr.fill()
        dl(cr, gfx.make_layout(self.title, 15, True, width=w - 260, lines=1), x + PAD + 22, y + 12, (*ui.txt, 1))
        dl(cr, gfx.make_layout(self.detail, 12, False, width=w - 260, lines=1), x + PAD + 22, y + 34,
           (*(col if self.state in ('off', 'warn') else ui.txt), .8 if self.state in ('off', 'warn') else .5))
        label = '重启中…' if self.busy else '重启'
        lay = gfx.text_layout(label, 13, True)
        lw, lh = gfx.text_size(lay)
        bw = lw + 32
        bx, by = x + w - PAD - bw, cy - 16
        hot = (not self.busy) and ui.zone(self, 'btn', bx, by, bw, 32)
        rrect(cr, bx, by, bw, 32, 16)
        strong = self.state in ('off', 'warn')
        cr.set_source_rgba(*(ui.accent if strong else ui.txt), (.9 if hot else .75) if strong else (.16 if hot else .08))
        cr.fill()
        dl(cr, lay, bx + 16, by + 16 - lh / 2, (1, 1, 1, .5 if self.busy else 1))

    def click(self, ui, kind, lx, ly):
        if not self.busy:
            self.restart(self)


class Result(Row):
    """A search hit: the setting's title and where it lives; clicking jumps there."""

    def __init__(self, title, where, go, selected=False):
        super().__init__()
        self.title, self.where, self.go = title, where, go
        self.selected = selected
        self.sub = where
        self.h = 58.0

    def draw(self, ui, cr, x, y, w):
        hot = ui.zone(self, 'go', x, y, w, self.h)
        if self.selected:
            rrect(cr, x + 4, y + 3, w - 8, self.h - 6, 14)
            cr.set_source_rgba(*ui.accent, .18)
            cr.fill()
        dl(cr, gfx.make_layout(self.title, 15, True, width=w - 80, lines=1), x + PAD, y + 10, (*(ui.accent if self.selected else ui.txt), 1))
        dl(cr, gfx.make_layout(self.where, 12, False, width=w - 80, lines=1), x + PAD, y + 32, (*ui.txt, .55 if self.selected else .5))
        cr.set_source_rgba(*(ui.accent if self.selected else ui.txt), .9 if (hot or self.selected) else .4)
        cr.set_line_width(1.8)
        cr.set_line_cap(1)
        cr.move_to(x + w - PAD - 8, y + self.h / 2 - 6)
        cr.line_to(x + w - PAD - 2, y + self.h / 2)
        cr.line_to(x + w - PAD - 8, y + self.h / 2 + 6)
        cr.stroke()

    def click(self, ui, kind, lx, ly):
        self.go()


# ============================================================ rows added for the system pages
def _glyph(cr, mark, cx, cy, ui):
    """Small status marks drawn at the left of an Item row."""
    kind = mark[0]
    if kind == 'signal':                       # Wi-Fi strength: 0..4 arcs
        n = mark[1]
        for i in range(3):
            r = 4 + i * 4.2
            cr.set_source_rgba(*ui.txt, .9 if n >= i + 2 else .2)
            cr.set_line_width(1.8)
            cr.arc(cx, cy + 6, r, math.pi * 1.25, math.pi * 1.75)
            cr.stroke()
        cr.set_source_rgba(*ui.txt, .9 if n >= 1 else .2)
        cr.arc(cx, cy + 6, 1.8, 0, math.tau)
        cr.fill()
        if len(mark) > 2 and mark[2]:          # lock
            rrect(cr, cx + 6, cy + 2, 7, 6, 1.5)
            cr.fill()
            cr.set_line_width(1.3)
            cr.arc(cx + 9.5, cy + 2, 2.3, math.pi, 0)
            cr.stroke()
    elif kind == 'dot':
        cr.arc(cx, cy, 5, 0, math.tau)
        cr.set_source_rgb(*mark[1])
        cr.fill()
    elif kind == 'check':
        if mark[1]:
            cr.set_source_rgba(*ui.accent, 1)
            cr.set_line_width(2.2)
            cr.set_line_cap(1)
            cr.set_line_join(1)
            cr.move_to(cx - 6, cy)
            cr.line_to(cx - 1.5, cy + 4.5)
            cr.line_to(cx + 6.5, cy - 4.5)
            cr.stroke()
    elif kind == 'battery':                    # tiny battery with a fill level
        lvl = mark[1]
        cr.set_source_rgba(*ui.txt, .7)
        cr.set_line_width(1.4)
        rrect(cr, cx - 9, cy - 5, 16, 10, 2.5)
        cr.stroke()
        cr.rectangle(cx + 7.5, cy - 2, 2, 4)
        cr.fill()
        col = (.3, .82, .48) if lvl > 30 else (1.0, .62, .3) if lvl > 15 else (1.0, .42, .38)
        cr.set_source_rgb(*col)
        rrect(cr, cx - 7.5, cy - 3.5, 13 * clamp(lvl / 100), 7, 1.5)
        cr.fill()


class Item(Row):
    """A list entry (network, device, app...): optional status mark, title, subtitle, and up to three buttons.
    actions: [(label, fn, strong)] — fn() runs on click; strong buttons use the accent colour."""

    def __init__(self, title, sub=None, mark=None, actions=(), on_click=None, dim=False):
        super().__init__()
        self.title, self.sub, self.mark, self.actions, self.on_click, self.dim = title, sub, mark, list(actions), on_click, dim
        self.busy = None
        self.h = 58.0 if sub else 50.0

    def draw(self, ui, cr, x, y, w):
        cy = y + self.h / 2
        tx_ = x + PAD
        if self.mark:
            _glyph(cr, self.mark, x + PAD + 10, cy, ui)
            tx_ = x + PAD + 32
        # buttons from the right
        bx = x + w - PAD
        labels = [(self.busy, None, False)] if self.busy else self.actions
        spans = []
        for i, (label, fn, strong) in reversed(list(enumerate(labels))):
            lay = gfx.text_layout(label, 13, True)
            lw, lh = gfx.text_size(lay)
            bw = lw + 28
            bx -= bw
            spans.append((i, bx, bw, lay, lh, strong, fn))
            bx -= 8
        if self.on_click and not self.busy:
            ui.zone(self, 'row', x, y, bx - x, self.h)
        a = .45 if self.dim else 1
        dl(cr, gfx.make_layout(self.title, 15, True, width=max(60, bx - tx_ - 10), lines=1), tx_, y + (9 if self.sub else 15), (*ui.txt, a))
        if self.sub:
            dl(cr, gfx.make_layout(self.sub, 12, False, width=max(60, bx - tx_ - 10), lines=1), tx_, y + 31, (*ui.txt, .5 * a))
        for i, bx_, bw, lay, lh, strong, fn in spans:
            by = cy - 15
            hot = fn is not None and ui.zone(self, 'act:%d' % i, bx_, by, bw, 30)
            s = ui.press_scale(self, 'act:%d' % i)
            cr.save()
            cr.translate(bx_ + bw / 2, cy)
            cr.scale(s, s)
            rrect(cr, -bw / 2, -15, bw, 30, 15)
            if strong:
                cr.set_source_rgba(*ui.accent, .9 if hot else .75)
            else:
                cr.set_source_rgba(*ui.txt, .16 if hot else .08)
            cr.fill()
            cr.restore()
            dl(cr, lay, bx_ + 14, cy - lh / 2, (1, 1, 1, .5 if fn is None else 1) if strong else (*ui.txt, .5 if fn is None else .9))

    def click(self, ui, kind, lx, ly):
        if self.busy:
            return
        if kind == 'row':
            self.on_click()
        elif kind.startswith('act:'):
            i = int(kind[4:])
            ui.press(self, kind)
            self.actions[i][1]()


class Choice(Row):
    """A setting with many options: the current one shows as a pill; clicking opens a bounded scrollable list inline.
    options: [(value, label)] or a callable returning that (re-read each time the list opens)."""
    OPT_H = 38.0
    MAX_VISIBLE = 7

    def __init__(self, title, sub, options, get, set_, default=None, empty='未设置'):
        super().__init__()
        self.title, self.sub, self.get, self.set_, self.empty = title, sub, get, set_, empty
        self._opts = options
        self.options = options() if callable(options) else list(options)
        cur = get()
        self.value = cur if cur is not None else default
        self.open = False
        self.base = 64.0 if sub else 54.0
        self.scroll_y = 0.0
        self.drop_box = (0.0, 0.0, 0.0, 0.0)
        self.spring('o', 0.0, omega=24, zeta=.85)

    def _drop_h(self):
        if not self.options:
            return 0.0
        return min(len(self.options), self.MAX_VISIBLE) * self.OPT_H + 8

    def _max_scroll(self):
        return max(0.0, len(self.options) * self.OPT_H - min(len(self.options), self.MAX_VISIBLE) * self.OPT_H)

    def handle_scroll(self, dy):
        mx = self._max_scroll()
        if mx <= 1.0:
            return False
        self.scroll_y = max(0.0, min(mx, self.scroll_y + dy * 48.0))
        return True

    @property
    def h(self):
        return self.base + clamp(self.sp['o'].x, 0, 1) * self._drop_h()

    def label(self):
        return next((l for v, l in self.options if v == self.value), None) or (str(self.value) if self.value else self.empty)

    def draw(self, ui, cr, x, y, w):
        self.sp['o'].t = 1.0 if self.open else 0.0
        lab = gfx.make_layout(self.label(), 13, True, width=260, lines=1)
        lw, lh = gfx.text_size(lab)
        pw = lw + 46
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - pw - 60)
        px, py = x + w - PAD - pw, y + self.base / 2 - 16
        hot = ui.zone(self, 'open', x, y, w, self.base)
        rrect(cr, px, py, pw, 32, 16)
        cr.set_source_rgba(*ui.txt, .16 if (hot or self.open) else .08)
        cr.fill()
        dl(cr, lab, px + 16, py + 16 - lh / 2, (*ui.txt, .95))
        # chevron rotates when open
        o = clamp(self.sp['o'].x, 0, 1)
        cr.save()
        cr.translate(px + pw - 18, py + 16)
        cr.rotate(math.pi * o)
        cr.set_source_rgba(*ui.txt, .7)
        cr.set_line_width(1.7)
        cr.set_line_cap(1)
        cr.move_to(-4, -2)
        cr.line_to(0, 2)
        cr.line_to(4, -2)
        cr.stroke()
        cr.restore()
        if o < .01:
            return
        dh = max(0.0, self.h - self.base)
        self.drop_box = (x, y + self.base, w, dh)
        if self.open and self._max_scroll() > 1.0:
            ui.open_choices.append(self)
        self.scroll_y = max(0.0, min(self._max_scroll(), self.scroll_y))
        cr.save()
        cr.rectangle(x, y + self.base, w, dh)
        cr.clip()
        oy = y + self.base - self.scroll_y
        vis_top = max(ui.view_top, y + self.base - self.OPT_H)
        vis_bot = min(ui.view_bottom, y + self.base + dh + self.OPT_H)
        for i, (v, l) in enumerate(self.options):
            ry = oy + i * self.OPT_H
            if ry > vis_bot or ry + self.OPT_H < vis_top:
                continue
            hot = self.open and ui.zone(self, 'opt:%d' % i, x + 8, max(ry, y + self.base), w - 20, min(self.OPT_H, y + self.base + dh - max(ry, y + self.base)))
            if hot:
                rrect(cr, x + 10, ry + 2, w - 24, self.OPT_H - 4, 10)
                cr.set_source_rgba(*ui.txt, .08)
                cr.fill()
            sel = v == self.value
            dl(cr, gfx.make_layout(l, 13.5, sel, width=w - 120, lines=1), x + PAD + 26, ry + 10, (*(ui.accent if sel else ui.txt), o * (1 if sel else .88)))
            if sel:
                _glyph(cr, ('check', True), x + PAD + 8, ry + self.OPT_H / 2, ui)
        # internal mini scrollbar when list overflows
        mx = self._max_scroll()
        if mx > 1.0 and dh > 24:
            total = len(self.options) * self.OPT_H
            th = max(24.0, (dh - 10) * (dh / total))
            ty = y + self.base + 4 + (dh - 10 - th) * (self.scroll_y / mx)
            rrect(cr, x + w - 10, ty, 3.5, th, 1.75)
            cr.set_source_rgba(*ui.txt, .26 * o)
            cr.fill()
        cr.restore()

    def click(self, ui, kind, lx, ly):
        if kind == 'open':
            self.open = not self.open
            if self.open:
                if callable(self._opts):
                    self.options = self._opts()
                # auto-scroll to current selection
                idx = next((i for i, (v, _l) in enumerate(self.options) if v == self.value), 0)
                self.scroll_y = max(0.0, min(self._max_scroll(), (idx - 2) * self.OPT_H))
            return
        i = int(kind.split(':')[1])
        new = self.options[i][0]
        self.open = False
        if new != self.value:
            old = self.value
            self.value = new
            ui.apply(self.title, self.set_, new, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = v

    def sync(self):
        if self.open:
            return
        try:
            cur = self.get()
            if cur is not None:
                self.value = cur
        except Exception:
            pass


class Tiles(Row):
    """Quick controls: a grid of big toggle tiles. items: dicts with title, icon, on, sub, set(new) and optional go().
    Clicking a tile flips it at once and runs set() in the background; the small arrow opens its settings page."""
    kind = 'cards'
    COLS, TH, GAP = 3, 78.0, 12.0

    def __init__(self, items):
        super().__init__()
        self.items = items
        rows = math.ceil(len(items) / self.COLS)
        self.h = rows * (self.TH + self.GAP)

    def draw(self, ui, cr, x, y, w):
        tw = (w - self.GAP * (self.COLS - 1)) / self.COLS
        for i, it in enumerate(self.items):
            r_, c_ = divmod(i, self.COLS)
            tx_, ty = x + c_ * (tw + self.GAP), y + r_ * (self.TH + self.GAP)
            on = bool(it.get('on'))
            k = self.spring('k%d' % i, 1.0 if on else 0.0, omega=22, zeta=.75)
            k.t = 1.0 if on else 0.0
            hot = ui.zone(self, 'tile:%d' % i, tx_, ty, tw, self.TH)
            s = ui.press_scale(self, 'tile:%d' % i)
            cr.save()
            cr.translate(tx_ + tw / 2, ty + self.TH / 2)
            cr.scale(s, s)
            cr.translate(-tw / 2, -self.TH / 2)
            rrect(cr, 0, 0, tw, self.TH, 18)
            kk = clamp(k.x)
            cr.set_source_rgba(*[lerp(ui.txt[j] * .5, ui.accent[j], kk) for j in range(3)], lerp(.11 if hot else .07, .92, kk))
            cr.fill()
            col = (1, 1, 1, 1) if kk > .5 else (*ui.txt, .9)
            cr.arc(28, self.TH / 2, 17, 0, math.tau)
            cr.set_source_rgba(1, 1, 1, .2 if kk > .5 else .08)
            cr.fill()
            if ui.icon:
                ui.icon(cr, it['icon'], 28, self.TH / 2, 17, col)
            dl(cr, gfx.make_layout(it['title'], 14.5, True, width=tw - 90, lines=1), 56, 17, col)
            dl(cr, gfx.make_layout(it.get('sub') or ('开' if on else '关'), 12, False, width=tw - 90, lines=1), 56, 40,
               (col[0], col[1], col[2], .75 if kk > .5 else .5))
            cr.restore()
            if it.get('go'):
                gx, gy = tx_ + tw - 30, ty + self.TH / 2
                ghot = ui.zone(self, 'go:%d' % i, gx - 16, ty + 8, 32, self.TH - 16)
                cr.arc(gx, gy, 13, 0, math.tau)
                cr.set_source_rgba(1, 1, 1, (.22 if ghot else .1) if kk > .5 else (.12 if ghot else 0))
                cr.fill()
                cr.set_source_rgba(*col[:3], .8)
                cr.set_line_width(1.7)
                cr.set_line_cap(1)
                cr.move_to(gx - 2.5, gy - 5)
                cr.line_to(gx + 2.5, gy)
                cr.line_to(gx - 2.5, gy + 5)
                cr.stroke()

    def click(self, ui, kind, lx, ly):
        what, i = kind.split(':')
        it = self.items[int(i)]
        if what == 'go':
            it['go']()
            return
        ui.press(self, kind)
        it['on'] = not it.get('on')
        it['touched'] = time.monotonic()
        if it.get('set'):
            import threading
            threading.Thread(target=it['set'], args=(it['on'],), daemon=True).start()


class Links(Row):
    """Shortcut cards to other pages: [(key, title, sub, icon)]; go(key) opens the page."""
    kind = 'cards'
    COLS, CH, GAP = 3, 64.0, 12.0

    def __init__(self, items, go):
        super().__init__()
        self.items, self.go = items, go
        self.h = math.ceil(len(items) / self.COLS) * (self.CH + self.GAP)

    def draw(self, ui, cr, x, y, w):
        cw = (w - self.GAP * (self.COLS - 1)) / self.COLS
        for i, (key, title, sub, icon) in enumerate(self.items):
            r_, c_ = divmod(i, self.COLS)
            cx, cy = x + c_ * (cw + self.GAP), y + r_ * (self.CH + self.GAP)
            hot = ui.zone(self, 'link:%d' % i, cx, cy, cw, self.CH)
            rrect(cr, cx, cy, cw, self.CH, 16)
            cr.set_source_rgba(*ui.txt, .1 if hot else .055)
            cr.fill()
            if ui.icon:
                ui.icon(cr, icon, cx + 26, cy + self.CH / 2, 17, (*ui.accent, 1))
            dl(cr, gfx.make_layout(title, 14, True, width=cw - 60, lines=1), cx + 50, cy + 13, (*ui.txt, 1))
            dl(cr, gfx.make_layout(sub, 11.5, False, width=cw - 60, lines=1), cx + 50, cy + 35, (*ui.txt, .45))

    def click(self, ui, kind, lx, ly):
        self.go(self.items[int(kind.split(':')[1])][0])


class ColorPick(Row):
    """A HEX color editor with live preview dot, inline text entry, screen eyedropper, and optional reset."""

    def __init__(self, title, sub, get, set_, preview=None, reset=None, pick=None):
        super().__init__()
        self.title, self.sub, self.get, self.set_ = title, sub, get, set_
        self.preview, self.reset, self.pick = preview, reset, pick
        self.ph = '#3584e4'
        self.secret = False
        self.is_hex = True
        self.value = str(get() or '')
        self.h = 64.0 if sub else 54.0

    def _rgb(self, hx):
        try:
            if isinstance(hx, str) and hx.startswith('#') and len(hx) == 7:
                return tuple(int(hx[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        except ValueError:
            pass
        return None

    def draw(self, ui, cr, x, y, w):
        cy = y + self.h / 2
        shown_hex = self.value or (self.preview() if callable(self.preview) else '') or '#3584e4'
        self.ph = shown_hex.upper()
        has_custom = bool(self.value) and self.reset is not None
        # layout right-to-left: [默认?] [吸管?] [● #RRGGBB]
        rx = x + w - PAD
        rst_w = 52.0 if has_custom else 0.0
        pick_w = 54.0 if self.pick is not None else 0.0
        hex_w = 122.0
        total_r = hex_w + (pick_w + 8 if pick_w else 0) + (rst_w + 8 if rst_w else 0)
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - total_r - 48)
        if has_custom:
            rx -= rst_w
            rhot = ui.zone(self, 'reset', rx, cy - 15, rst_w, 30)
            rrect(cr, rx, cy - 15, rst_w, 30, 15)
            cr.set_source_rgba(*ui.txt, .16 if rhot else .08)
            cr.fill()
            lay = gfx.text_layout('默认', 12.5, True)
            lw, lh = gfx.text_size(lay)
            dl(cr, lay, rx + (rst_w - lw) / 2, cy - lh / 2, (*ui.txt, .85))
            rx -= 8
        if self.pick is not None:
            rx -= pick_w
            phot = ui.zone(self, 'pick', rx, cy - 15, pick_w, 30)
            rrect(cr, rx, cy - 15, pick_w, 30, 15)
            cr.set_source_rgba(*ui.txt, .16 if phot else .08)
            cr.fill()
            lay = gfx.text_layout('吸管', 12.5, True)
            lw, lh = gfx.text_size(lay)
            dl(cr, lay, rx + (pick_w - lw) / 2, cy - lh / 2, (*ui.txt, .9))
            rx -= 8
        rx -= hex_w
        hhot = ui.zone(self, 'edit', rx, cy - 16, hex_w, 32)
        rrect(cr, rx, cy - 16, hex_w, 32, 16)
        cr.set_source_rgba(*ui.txt, .15 if hhot else .08)
        cr.fill()
        rgb = self._rgb(shown_hex)
        cr.arc(rx + 17, cy, 9, 0, math.tau)
        if rgb is not None:
            cr.set_source_rgb(*rgb)
            cr.fill_preserve()
            cr.set_source_rgba(*ui.txt, .3)
            cr.set_line_width(1)
            cr.stroke()
        else:
            cr.set_source_rgba(*ui.txt, .25)
            cr.fill()
        lay = gfx.make_layout(shown_hex.upper(), 12.5, bool(self.value), width=hex_w - 36, lines=1)
        lw, lh = gfx.text_size(lay)
        dl(cr, lay, rx + 32, cy - lh / 2, (*ui.txt, .95 if self.value else .55))

    def click(self, ui, kind, lx, ly):
        if kind == 'edit' and ui.edit_cb and ui.last_zone:
            ui.edit_cb(self, ui.last_zone)
        elif kind == 'reset' and self.reset is not None:
            old = self.value
            self.value = ''
            ui.apply(self.title, lambda _v: self.reset(), '', lambda: old, self.set_back)
        elif kind == 'pick' and self.pick is not None:
            import threading
            from gi.repository import GLib

            def work():
                hx = self.pick()
                if not hx:
                    return
                old = self.value

                def done():
                    self.value = hx
                    ui.apply(self.title, self.set_, hx, lambda: old, self.set_back)
                    return False
                GLib.idle_add(done)
            threading.Thread(target=work, daemon=True).start()

    def set_back(self, v):
        self.value = str(v or '')

    def sync(self):
        try:
            self.value = str(self.get() or '')
        except Exception:
            pass


class PaletteCards(Row):
    """2-column visual palette cards showing bg/surface/accent/text preview swatches."""
    kind = 'cards'
    COLS, CH, GAP = 2, 76.0, 12.0

    def __init__(self, palettes, get, set_, on_pick=None):
        super().__init__()
        self.palettes, self.get, self.set_, self.on_pick = palettes, get, set_, on_pick
        self.value = get()
        self.h = math.ceil(len(palettes) / self.COLS) * (self.CH + self.GAP)

    @staticmethod
    def _rgb(hx):
        try:
            return tuple(int(hx[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        except (TypeError, ValueError, IndexError):
            return (.2, .2, .24)

    def draw(self, ui, cr, x, y, w):
        cw = (w - self.GAP * (self.COLS - 1)) / self.COLS
        for i, p in enumerate(self.palettes):
            r_, c_ = divmod(i, self.COLS)
            cx, cy = x + c_ * (cw + self.GAP), y + r_ * (self.CH + self.GAP)
            sel = p['id'] == self.value
            hot = ui.zone(self, 'pal:%d' % i, cx, cy, cw, self.CH)
            s = ui.press_scale(self, 'pal:%d' % i)
            cr.save()
            cr.translate(cx + cw / 2, cy + self.CH / 2)
            cr.scale(s, s)
            cr.translate(-cw / 2, -self.CH / 2)
            rrect(cr, 0, 0, cw, self.CH, 16)
            cr.set_source_rgba(*ui.txt, .11 if hot else .06)
            cr.fill_preserve()
            if sel:
                cr.set_source_rgba(*ui.accent, .95)
                cr.set_line_width(2)
                cr.stroke()
            else:
                cr.set_source_rgba(*ui.txt, .09)
                cr.set_line_width(1)
                cr.stroke()
            # Mini preview block on the left: dark half + accent pill + text line
            dk, lt = p['dark'], p['light']
            px, py, pw, ph = 12.0, 14.0, 56.0, self.CH - 28.0
            rrect(cr, px, py, pw, ph, 10)
            cr.set_source_rgb(*self._rgb(dk['surface']))
            cr.fill_preserve()
            cr.set_source_rgba(*ui.txt, .18)
            cr.set_line_width(1)
            cr.stroke()
            # mini bar strip + accent chip inside preview
            rrect(cr, px + 5, py + 6, pw - 10, 9, 4.5)
            cr.set_source_rgb(*self._rgb(dk['surface_container']))
            cr.fill()
            rrect(cr, px + 7, py + 8, 16, 5, 2.5)
            cr.set_source_rgb(*self._rgb(dk['primary']))
            cr.fill()
            # mini light preview strip at bottom-right of preview
            rrect(cr, px + 5, py + 21, pw - 10, ph - 26, 5)
            cr.set_source_rgb(*self._rgb(lt['surface']))
            cr.fill()
            rrect(cr, px + 8, py + 26, 18, 5, 2.5)
            cr.set_source_rgb(*self._rgb(lt['primary']))
            cr.fill()
            # Title & subtitle
            tx = px + pw + 14
            dl(cr, gfx.make_layout(p['name'], 14.5, True, width=cw - tx - 72, lines=1), tx, 14, (*ui.txt, 1))
            dl(cr, gfx.make_layout(p['sub'], 11.5, False, width=cw - tx - 72, lines=1), tx, 36, (*ui.txt, .5))
            # 3 live swatch dots on the right
            for j, col_hex in enumerate((dk['primary'], dk['secondary'], dk['error'])):
                dx = cw - 16 - (2 - j) * 18
                cr.arc(dx, self.CH / 2, 6, 0, math.tau)
                cr.set_source_rgb(*self._rgb(col_hex))
                cr.fill()
            cr.restore()

    def click(self, ui, kind, lx, ly):
        i = int(kind.split(':')[1])
        pid = self.palettes[i]['id']
        ui.press(self, kind)
        old = self.value
        self.value = pid
        if self.on_pick:
            self.on_pick(pid)
        ui.apply('配色方案', self.set_, pid, lambda: old, self.set_back)

    def set_back(self, v):
        self.value = v

    def sync(self):
        try:
            self.value = self.get()
        except Exception:
            pass


class KeyBind(Row):
    """Shortcut combo field: click the pill to edit text, or click '录制按键' to press a real combo."""

    def __init__(self, title, sub, get, set_, placeholder='点击录制或输入'):
        super().__init__()
        self.title, self.sub, self.get, self.set_, self.ph = title, sub, get, set_, placeholder
        self.secret = False
        self.instant = True
        self.recording = False
        self.value = str(get() or '')
        self.h = 64.0 if sub else 54.0

    def sync(self):
        if not self.recording:
            try:
                self.value = str(self.get() or '')
            except Exception:
                pass

    def draw(self, ui, cr, x, y, w):
        cy = y + self.h / 2
        rec_label = '按下按键…' if self.recording else '录制按键'
        rec_w = 82.0
        box_w = 176.0
        self.title_block(ui, cr, x + PAD, y, self.title, self.sub, w - rec_w - box_w - 64)
        rx = x + w - PAD - rec_w
        rhot = ui.zone(self, 'record', rx, cy - 16, rec_w, 32)
        rrect(cr, rx, cy - 16, rec_w, 32, 16)
        if self.recording:
            cr.set_source_rgba(*ui.accent, .92)
        else:
            cr.set_source_rgba(*ui.txt, .16 if rhot else .08)
        cr.fill()
        rlay = gfx.text_layout(rec_label, 12.5, True)
        rlw, rlh = gfx.text_size(rlay)
        dl(cr, rlay, rx + (rec_w - rlw) / 2, cy - rlh / 2, (1, 1, 1, 1) if self.recording else (*ui.txt, .9))

        bx = rx - 8 - box_w
        bhot = ui.zone(self, 'edit', bx, cy - 16, box_w, 32)
        rrect(cr, bx, cy - 16, box_w, 32, 12)
        cr.set_source_rgba(*ui.txt, .14 if bhot else .08)
        cr.fill()
        shown = '请按下组合键 (Esc 取消)' if self.recording else (self.value or self.ph)
        lay = gfx.make_layout(shown, 13, bool(self.value and not self.recording), width=box_w - 20, lines=1)
        dl(cr, lay, bx + 10, cy - gfx.text_size(lay)[1] / 2, (*ui.accent, 1) if self.recording else (*ui.txt, .95 if self.value else .38))

    def click(self, ui, kind, lx, ly):
        if kind == 'record' and ui.capture_cb:
            ui.capture_cb(None if self.recording else self)
        elif kind == 'edit' and ui.edit_cb and ui.last_zone:
            if self.recording and ui.capture_cb:
                ui.capture_cb(None)
            ui.edit_cb(self, ui.last_zone)


class FilterRow(Row):
    """Full-width inline live filter box inside a page (shortcuts, wallpaper gallery, etc.)."""
    kind = 'cards'

    def __init__(self, placeholder, get, on_change):
        super().__init__()
        self.title = ''
        self.ph = placeholder
        self.get = get
        self.on_change = on_change
        self.live_filter = True
        self.secret = False
        self.instant = True
        self.value = str(get() or '')
        self.h = 44.0

    def set_(self, v):
        self.value = v
        self.on_change(v)

    def sync(self):
        self.value = str(self.get() or '')

    def draw(self, ui, cr, x, y, w):
        bh = 38.0
        by = y + (self.h - bh) / 2
        hot = ui.zone(self, 'filter', x, by, w - (36 if self.value else 0), bh)
        rrect(cr, x, by, w, bh, 14)
        cr.set_source_rgba(*ui.txt, .11 if hot else .07)
        cr.fill()
        if ui.icon:
            ui.icon(cr, 'search', x + 22, by + bh / 2, 15, (*ui.txt, .55))
        shown = self.value or self.ph
        lay = gfx.make_layout(shown, 13.5, False, width=w - 86, lines=1)
        dl(cr, lay, x + 40, by + (bh - gfx.text_size(lay)[1]) / 2, (*ui.txt, .95 if self.value else .4))
        if self.value:
            cx, cy = x + w - 20, by + bh / 2
            chot = ui.zone(self, 'clear', cx - 14, cy - 14, 28, 28)
            cr.arc(cx, cy, 10, 0, math.tau)
            cr.set_source_rgba(*ui.txt, .18 if chot else .1)
            cr.fill()
            cr.set_source_rgba(*ui.txt, .85)
            cr.set_line_width(1.5)
            cr.set_line_cap(1)
            for a_, b_ in ((-3.5, -3.5), (-3.5, 3.5)):
                cr.move_to(cx + a_, cy + b_)
                cr.line_to(cx - a_, cy - b_)
            cr.stroke()

    def click(self, ui, kind, lx, ly):
        if kind == 'clear':
            self.value = ''
            self.on_change('')
        elif kind == 'filter' and ui.edit_cb and ui.last_zone:
            zx, zy, zw, zh = ui.last_zone
            ui.edit_cb(self, (zx + 34, zy, zw - 38, zh))


class BindRow(Row):
    """Inline keybind row: click the key combo pill directly to record a new combo right in place."""

    def __init__(self, combo, title, action, custom, on_record, on_edit, on_reset=None):
        super().__init__()
        self.value = combo
        self.title = title or action
        self.sub = action if title else ''
        self.custom = bool(custom)
        self.on_record = on_record
        self.on_edit = on_edit
        self.on_reset = on_reset
        self.recording = False
        self.self_toast = True
        self.h = 58.0

    def set_(self, combo):
        self.on_record(combo)

    def draw(self, ui, cr, x, y, w):
        cy = y + self.h / 2
        rx = x + w - PAD
        # optional Reset button (for custom overrides)
        rst_w = 0.0
        if self.custom and self.on_reset:
            rlay = gfx.text_layout('还原', 12.5, True)
            rlw, rlh = gfx.text_size(rlay)
            rst_w = rlw + 22
            rx -= rst_w
            rhot = ui.zone(self, 'reset', rx, cy - 14, rst_w, 28)
            rrect(cr, rx, cy - 14, rst_w, 28, 14)
            cr.set_source_rgba(*ui.txt, .16 if rhot else .08)
            cr.fill()
            dl(cr, rlay, rx + 11, cy - rlh / 2, (*ui.txt, .88))
            rx -= 6
        # Edit button
        elay = gfx.text_layout('编辑', 12.5, True)
        elw, elh = gfx.text_size(elay)
        ed_w = elw + 22
        rx -= ed_w
        ehot = ui.zone(self, 'edit', rx, cy - 14, ed_w, 28)
        rrect(cr, rx, cy - 14, ed_w, 28, 14)
        cr.set_source_rgba(*ui.txt, .16 if ehot else .08)
        cr.fill()
        dl(cr, elay, rx + 11, cy - elh / 2, (*ui.txt, .88))
        rx -= 8
        # Clickable key combo pill (triggers live capture!)
        pill_text = '按下组合键…' if self.recording else self.value
        play = gfx.make_layout(pill_text, 12.5, True, width=180, lines=1)
        plw, plh = gfx.text_size(play)
        pw = max(84.0, min(192.0, plw + 24))
        rx -= pw
        phot = ui.zone(self, 'record', rx, cy - 15, pw, 30)
        rrect(cr, rx, cy - 15, pw, 30, 10)
        if self.recording:
            cr.set_source_rgba(*ui.accent, .92)
        elif self.custom:
            cr.set_source_rgba(*ui.accent, .24 if phot else .16)
        else:
            cr.set_source_rgba(*ui.txt, .16 if phot else .09)
        cr.fill()
        pcol = (1, 1, 1, 1) if self.recording else ((*ui.accent, 1) if self.custom else (*ui.txt, .95))
        dl(cr, play, rx + (pw - plw) / 2, cy - plh / 2, pcol)
        # Left title & subtitle
        tw = max(80.0, rx - (x + PAD) - 12)
        head = self.title + ('  ·  已自定义' if self.custom else '')
        dl(cr, gfx.make_layout(head, 14.5, True, width=tw, lines=1), x + PAD, y + (10 if self.sub else 18), (*ui.txt, 1))
        if self.sub:
            dl(cr, gfx.make_layout(self.sub, 12, False, width=tw, lines=1), x + PAD, y + 32, (*ui.txt, .48))

    def click(self, ui, kind, lx, ly):
        if kind == 'record' and ui.capture_cb:
            ui.capture_cb(None if self.recording else self)
        elif kind == 'edit' and self.on_edit:
            self.on_edit()
        elif kind == 'reset' and self.on_reset:
            self.on_reset()


class WallpaperHero(Row):
    """Live preview banner of whichever wallpaper (static or Wallpaper Engine) is currently active on desktop."""
    kind = 'cards'
    h = 148.0

    def __init__(self, get_info):
        """get_info() -> dict(title, sub, badge, is_we, surf, actions=[(label, fn, strong)])"""
        super().__init__()
        self.get_info = get_info
        self._actions = []

    def draw(self, ui, cr, x, y, w):
        info = self.get_info() or {}
        self._actions = list(info.get('actions') or ())
        ch = self.h - 10
        rrect(cr, x, y, w, ch, 18)
        cr.set_source_rgba(*ui.txt, .06)
        cr.fill()
        # Left thumbnail
        tx, ty, tw, th = x + 12, y + 12, 198.0, ch - 24
        cr.save()
        rrect(cr, tx, ty, tw, th, 12)
        cr.clip()
        surf = info.get('surf')
        if surf is not None:
            s = max(tw / surf.get_width(), th / surf.get_height())
            cr.translate(tx + tw / 2, ty + th / 2)
            cr.scale(s, s)
            cr.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
            cr.paint()
        else:
            g = cairo.LinearGradient(tx, ty, tx + tw, ty + th)
            g.add_color_stop_rgb(0, .18, .26, .48)
            g.add_color_stop_rgb(1, .45, .28, .48)
            cr.set_source(g)
            cr.paint()
        # Badge pill at top-left of thumb
        badge = info.get('badge') or ''
        if badge:
            blay = gfx.text_layout(badge, 11, True)
            blw, blh = gfx.text_size(blay)
            rrect(cr, tx + 8, ty + 8, blw + 16, 20, 10)
            if info.get('is_we'):
                cr.set_source_rgba(*ui.accent, .92)
            else:
                cr.set_source_rgba(.05, .06, .09, .78)
            cr.fill()
            dl(cr, blay, tx + 16, ty + 8 + (20 - blh) / 2, (1, 1, 1, .96))
        cr.restore()
        # Right text & quick action buttons
        ix = tx + tw + 18
        iw = max(100.0, x + w - ix - 16)
        dl(cr, gfx.make_layout(info.get('title') or '未设置壁纸', 16, True, width=iw, lines=1), ix, y + 16, (*ui.txt, 1))
        dl(cr, gfx.make_layout(info.get('sub') or '', 12.5, False, width=iw, lines=2), ix, y + 42, (*ui.txt, .55))
        bx, by = ix, y + ch - 44
        for i, (label, fn, strong) in enumerate(self._actions):
            lay = gfx.text_layout(label, 12.5, True)
            lw, lh = gfx.text_size(lay)
            bw = lw + 26
            if bx + bw > x + w - 12:
                break
            hot = ui.zone(self, 'act:%d' % i, bx, by, bw, 32)
            rrect(cr, bx, by, bw, 32, 16)
            if strong:
                cr.set_source_rgba(*ui.accent, .92 if hot else .8)
            else:
                cr.set_source_rgba(*ui.txt, .16 if hot else .09)
            cr.fill()
            dl(cr, lay, bx + 13, by + 16 - lh / 2, (1, 1, 1, 1) if strong else (*ui.txt, .92))
            bx += bw + 8

    def click(self, ui, kind, lx, ly):
        if kind.startswith('act:'):
            i = int(kind[4:])
            if i < len(self._actions) and self._actions[i][1]:
                self._actions[i][1]()
