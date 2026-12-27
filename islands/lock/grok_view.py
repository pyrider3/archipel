"""Grok Bot Guard Squad native lock screen view (GTK4 + Cairo + Rsvg + spring physics)."""
import json
import math
import random
import subprocess
import time
from pathlib import Path

import cairo
import gi

gi.require_version('Rsvg', '2.0')
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango, Rsvg

import common as C
from spring import Spring

ROOT = Path(__file__).resolve().parents[2]
_SHAPES_DATA = json.loads((ROOT / 'bar/grok_shapes.json').read_text())
PALETTE = _SHAPES_DATA['palette']
SHAPES = _SHAPES_DATA['shapes']

DEFAULT_SQUAD = [
    {'id': 'lead', 'name': 'Grok Bot', 'avatarShape': 'blob', 'avatarColor': 'white', 'state': 'idle', 'waiting': False, 'unread': 0},
    {'id': 'b1', 'name': 'Scout', 'avatarShape': 'star', 'avatarColor': 'blue', 'state': 'idle', 'waiting': False, 'unread': 0},
    {'id': 'b2', 'name': 'Nova', 'avatarShape': 'clover', 'avatarColor': 'violet', 'state': 'idle', 'waiting': False, 'unread': 0},
    {'id': 'b3', 'name': 'Mint', 'avatarShape': 'cloud', 'avatarColor': 'cyan', 'state': 'idle', 'waiting': False, 'unread': 0},
    {'id': 'b4', 'name': 'Sunny', 'avatarShape': 'heart', 'avatarColor': 'orange', 'state': 'idle', 'waiting': False, 'unread': 0},
]


def _bot_color_hex(raw_color, accent_hex):
    if isinstance(raw_color, str):
        if raw_color in PALETTE:
            return PALETTE[raw_color]
        if len(raw_color) == 7 and raw_color.startswith('#'):
            return raw_color
    return accent_hex


def _brighten(rgb, amt=0.18):
    return tuple(min(1.0, c + (1.0 - c) * amt) for c in rgb)


def _darken(rgb, amt=0.22):
    return tuple(max(0.0, c * (1.0 - amt)) for c in rgb)


class BodyCache:
    """Renders Grok Bot body SVGs (without eyes) once to HiDPI Cairo surfaces."""

    def __init__(self):
        self._cache = {}

    def get(self, shape, color_hex, px):
        shape = shape if shape in SHAPES else 'blob'
        px = max(24, int(round(px)))
        key = (shape, color_hex, px)
        surf = self._cache.get(key)
        if surf is not None:
            return surf
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 40 40">'
            '<g fill="%s" color="%s">%s</g></svg>'
        ) % (px, px, color_hex, color_hex, SHAPES[shape])
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, px, px)
        cr = cairo.Context(surf)
        try:
            handle = Rsvg.Handle.new_from_data(svg.encode('utf-8'))
            vp = Rsvg.Rectangle()
            vp.x = vp.y = 0.0
            vp.width = vp.height = float(px)
            handle.render_document(cr, vp)
        except Exception:
            cr.set_source_rgb(*C.hex_rgb(color_hex))
            cr.arc(px * 0.5, px * 0.5, px * 0.42, 0, math.tau)
            cr.fill()
        # Subtle glossy top sheen clipped to alpha
        cr.set_operator(cairo.OPERATOR_ATOP)
        grad = cairo.LinearGradient(0, 0, 0, px)
        grad.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.24)
        grad.add_color_stop_rgba(0.45, 1.0, 1.0, 1.0, 0.03)
        grad.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.14)
        cr.set_source(grad)
        cr.rectangle(0, 0, px, px)
        cr.fill()
        self._cache[key] = surf
        return surf


class BotActor:
    """Single animated guard-squad member with independent spring physics."""

    def __init__(self, agent, slot, total, is_lead):
        self.agent = agent
        self.slot = slot
        self.total = total
        self.is_lead = is_lead
        seed = sum(ord(ch) * (i + 7) for i, ch in enumerate(str(agent.get('id') or slot)))
        rng = random.Random(seed)
        self.phase = rng.uniform(0.0, math.tau)
        self.blink_next = time.monotonic() + rng.uniform(1.4, 5.2)
        self.blink_at = -10.0
        self.cover = Spring(0.0, omega=15.0, zeta=0.72)
        self.peek = Spring(0.0, omega=12.0, zeta=0.78)
        self.hop = Spring(0.0, omega=18.0, zeta=0.52)
        self.tilt = Spring(0.0, omega=14.0, zeta=0.64)
        self.gaze_x = Spring(0.0, omega=14.0, zeta=0.85)
        self.gaze_y = Spring(0.0, omega=14.0, zeta=0.85)
        self.scale_s = Spring(1.0, omega=18.0, zeta=0.60)
        self.delay_cover_at = 0.0
        self.rect = (0.0, 0.0, 0.0, 0.0)


class GrokLockView(Gtk.Widget):
    __gtype_name__ = 'ArchipelGrokLockView'

    def __init__(self, state, facts_obj, ls, primary=True):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.state = state
        self.facts = facts_obj
        self.ls = ls
        self.primary = primary
        self.accent = C.accent_rgb()
        self.accent_hex = '#%02x%02x%02x' % tuple(int(round(c * 255)) for c in self.accent)
        self.bodies = BodyCache()

        self.bg_tex = None
        self.bg_size = (0, 0)
        self.cover_art_path = None
        self.cover_surf = None

        self.t = 0.0
        self.last_tick = None
        self.pointer = None
        self.hover_bot = None
        self.hover_zone = None
        self.zones = {}
        self.motes = [
            (random.Random(i * 131 + 7).random(),
             random.Random(i * 257 + 19).random(),
             random.Random(i * 389 + 3).uniform(1.2, 3.4),
             random.Random(i * 521 + 11).uniform(0.008, 0.022),
             random.Random(i * 643 + 5).uniform(0.0, math.tau))
            for i in range(24)
        ]
        self.sparks = []

        # UI springs
        self.enter_s = Spring(0.0, omega=9.5, zeta=0.88)
        self.enter_s.t = 1.0
        self.focus_s = Spring(0.0, omega=10.0, zeta=0.90)
        self.shake_s = Spring(0.0, omega=42.0, zeta=0.28)
        self.wrong_flash = Spring(0.0, omega=10.0, zeta=0.90)
        self.unlock_s = Spring(0.0, omega=12.0, zeta=0.82)
        self.caps_s = Spring(1.0 if state.caps else 0.0, omega=16.0, zeta=0.78)
        self.media_s = Spring(0.0, omega=11.0, zeta=0.85)
        self.dot_springs = []
        self.last_key_seq = state.key_seq
        self.last_phase = state.phase
        self.peek_ready_at = 0.0

        # Squad
        self.snap = {'running': False, 'mood': 'idle', 'counts': {}, 'agents': []}
        self.actors = []
        self.peeker_idx = -1
        self._load_squad()

        self._setup_controllers()
        self.add_tick_callback(self._tick)
        self._poll_id = GLib.timeout_add_seconds(3, self._refresh_squad)

    def _setup_controllers(self):
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick(button=1)
        click.connect('pressed', self._on_click)
        self.add_controller(click)

        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._on_scroll)
        self.add_controller(scroll)

    def cleanup(self):
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0

    def _refresh_squad(self):
        self._load_squad()
        return True

    def _load_squad(self):
        snap = C.read_grok_snapshot()
        self.snap = snap
        agents = list(snap.get('agents') or [])
        if not agents:
            agents = list(DEFAULT_SQUAD)
        pins = C.read_grok_pins()
        max_bots = self.ls.get('grok_squad_max', 7)
        max_bots = max(1, min(9, int(max_bots))) if isinstance(max_bots, (int, float)) else 7

        lead = next((a for a in agents if a.get('name') == 'Grok Bot' and a.get('avatarShape') == 'blob'), None)
        if lead is None:
            lead = next((a for a in agents if 'grok' in str(a.get('name') or '').lower()), agents[0])
        others = [a for a in agents if a.get('id') != lead.get('id')]

        def rank(a):
            st = a.get('state', 'idle')
            pri = 0 if a.get('waiting') or st == 'waiting' else (1 if st == 'working' else (2 if st == 'unread' else (3 if pins.get(a.get('id')) else 4)))
            return (pri, -(a.get('lastActivityAt') or 0), str(a.get('name') or ''))

        others.sort(key=rank)
        chosen_others = others[:max(0, max_bots - 1)]

        # Arrange symmetrically around lead: [..., left2, left1, LEAD, right1, right2, ...]
        left, right = [], []
        for idx, a in enumerate(chosen_others):
            (left if idx % 2 == 0 else right).append(a)
        ordered = list(reversed(left)) + [lead] + right

        old_by_id = {act.agent.get('id'): act for act in self.actors}
        new_actors = []
        total = len(ordered)
        for i, a in enumerate(ordered):
            aid = a.get('id')
            if aid in old_by_id:
                act = old_by_id[aid]
                act.agent = a
                act.slot = i
                act.total = total
                act.is_lead = (aid == lead.get('id'))
                new_actors.append(act)
            else:
                new_actors.append(BotActor(a, i, total, aid == lead.get('id')))
        self.actors = new_actors
        # Pick an inner flank neighbor right beside the Leader as the cheeky peeker so it's clearly visible!
        lead_idx = next((i for i, a in enumerate(self.actors) if a.is_lead), 0)
        if lead_idx + 1 < len(self.actors):
            self.peeker_idx = lead_idx + 1
        elif lead_idx - 1 >= 0:
            self.peeker_idx = lead_idx - 1
        else:
            self.peeker_idx = 0 if self.actors else -1

    def on_state_event(self, kind):
        now = time.monotonic()
        if kind == 'char':
            self.dot_springs.append(Spring(0.15, omega=26.0, zeta=0.45))
            self.dot_springs[-1].t = 1.0
            self.peek_ready_at = now + 0.95
            for idx, act in enumerate(self.actors):
                dist = abs(idx - len(self.actors) * 0.5)
                act.delay_cover_at = now + dist * 0.045
                act.peek.t = 0.0
                act.hop.v -= 28.0
        elif kind == 'backspace':
            if self.dot_springs:
                self.dot_springs.pop()
            self.peek_ready_at = now + 0.95
        elif kind == 'clear':
            self.dot_springs.clear()
        elif kind == 'wrong':
            self.dot_springs.clear()
            self.shake_s.v = 680.0
            self.wrong_flash.snap(1.0)
            self.wrong_flash.t = 0.0
            for i, act in enumerate(self.actors):
                act.cover.t = 0.0
                act.peek.t = 0.0
                act.hop.v = -170.0 - (i % 3) * 25.0
                act.tilt.v = (260.0 if i % 2 == 0 else -260.0)
        elif kind == 'unlocked':
            self.unlock_s.t = 1.0
            for i, act in enumerate(self.actors):
                act.cover.t = 0.0
                act.peek.t = 0.0
                act.hop.v = -240.0 - abs(i - len(self.actors) * 0.5) * 28.0
                act.scale_s.v = 1.8
            # Spawn celebratory accent sparkles
            rng = random.Random(int(now * 1000))
            self.sparks = [
                [rng.uniform(-160, 160), rng.uniform(-40, 20), rng.uniform(-120, 120), rng.uniform(-220, -70),
                 rng.uniform(2.5, 5.5), 1.0, rng.choice([self.accent, (1.0, 0.85, 0.35), (0.35, 0.92, 0.65), (1.0, 0.5, 0.78)])]
                for _ in range(28)
            ]
        elif kind == 'checking':
            for act in self.actors:
                act.cover.t = 0.0
                act.peek.t = 0.0
        self.queue_draw()

    def _on_motion(self, _ctrl, x, y):
        self.pointer = (x, y)
        self.hover_bot = None
        for i, act in enumerate(self.actors):
            bx, by, bw, bh = act.rect
            if bx <= x <= bx + bw and by <= y <= by + bh:
                self.hover_bot = i
                break
        self.hover_zone = None
        for name, (zx, zy, zw, zh) in self.zones.items():
            if zx <= x <= zx + zw and zy <= y <= zy + zh:
                self.hover_zone = name
                break
        want_ptr = self.hover_bot is not None or self.hover_zone is not None
        self.set_cursor(Gdk.Cursor.new_from_name('pointer') if want_ptr else None)

    def _on_leave(self, _ctrl):
        self.pointer = None
        self.hover_bot = None
        self.hover_zone = None
        self.set_cursor(None)

    def _on_click(self, _g, _n, x, y):
        self._on_motion(None, x, y)
        if self.hover_bot is not None and self.hover_bot < len(self.actors):
            act = self.actors[self.hover_bot]
            act.hop.v = -190.0
            act.tilt.v = 180.0 if (int(self.t * 10) % 2 == 0) else -180.0
            act.scale_s.v = 1.6
            return
        z = self.hover_zone
        if z == 'eye':
            self.state.toggle_reveal()
        elif z == 'submit':
            self.state.submit()
        elif z == 'media_prev' and self.facts:
            self.facts.play('Previous')
        elif z == 'media_play' and self.facts:
            self.facts.play('PlayPause')
        elif z == 'media_next' and self.facts:
            self.facts.play('Next')
        elif z == 'suspend' and not self.state.preview:
            try:
                subprocess.Popen(['systemctl', 'suspend'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

    def _on_scroll(self, ctrl, _dx, dy):
        if self.hover_zone in ('media_card', 'media_prev', 'media_play', 'media_next') and self.facts:
            smooth = ctrl.get_unit() == Gdk.ScrollUnit.SURFACE
            self.facts.set_volume(self.facts.volume - dy * (0.0022 if smooth else 0.04))
            return True
        return False

    def _tick(self, _w, clock):
        now_frame = clock.get_frame_time() / 1e6
        dt = 1.0 / 60.0 if self.last_tick is None else min(0.05, max(0.001, now_frame - self.last_tick))
        self.last_tick = now_frame
        self.t += dt
        mono = time.monotonic()

        # Sync dot count if key came from another monitor
        want_dots = len(self.state.password)
        while len(self.dot_springs) < want_dots:
            s = Spring(0.2, omega=26.0, zeta=0.45)
            s.t = 1.0
            self.dot_springs.append(s)
        while len(self.dot_springs) > want_dots:
            self.dot_springs.pop()

        phase = self.state.phase
        self.focus_s.t = 1.0 if (want_dots > 0 or phase in ('checking', 'wrong')) else 0.0
        self.caps_s.t = 1.0 if self.state.caps else 0.0
        has_music = bool(self.facts and self.facts.music and self.ls.get('grok_show_media', True))
        self.media_s.t = 1.0 if has_music else 0.0

        for s in (self.enter_s, self.focus_s, self.shake_s, self.wrong_flash, self.unlock_s, self.caps_s, self.media_s):
            s.step(dt)
        for ds in self.dot_springs:
            ds.step(dt)

        # Update celebration sparks
        if self.sparks:
            for sp in self.sparks:
                sp[0] += sp[2] * dt
                sp[1] += sp[3] * dt
                sp[3] += 360.0 * dt
                sp[5] = max(0.0, sp[5] - dt * 2.2)
            self.sparks = [sp for sp in self.sparks if sp[5] > 0.01]

        # Update each Guard Bot
        cover_egg = self.ls.get('grok_cover_eyes', True)
        should_cover = cover_egg and phase == 'typing' and want_dots > 0 and not self.state.reveal
        w_cur = max(1.0, float(self.get_width()))
        h_cur = max(1.0, float(self.get_height()))

        for idx, act in enumerate(self.actors):
            # Blinking
            if mono >= act.blink_next:
                act.blink_at = mono
                act.blink_next = mono + 2.4 + ((idx * 1.37 + self.t * 0.7) % 4.3)

            # Cover & peek targets
            if should_cover:
                if mono >= act.delay_cover_at:
                    act.cover.t = 1.0
                if idx == self.peeker_idx and mono >= self.peek_ready_at and want_dots >= 2:
                    act.peek.t = 1.0
                else:
                    act.peek.t = 0.0
            else:
                act.cover.t = 0.0
                act.peek.t = 0.0

            # Gaze & tilt targets
            if phase == 'checking':
                act.gaze_x.t = math.sin(self.t * 6.5) * 4.2
                act.gaze_y.t = 1.2
                act.tilt.t = math.sin(self.t * 6.5) * 5.0
            elif phase == 'wrong':
                dt_wrong = mono - self.state.phase_at
                act.gaze_x.t = 0.0
                act.gaze_y.t = 0.5
                act.tilt.t = math.sin(dt_wrong * 24.0) * 14.0 * max(0.0, 1.0 - dt_wrong * 0.9)
            elif phase == 'unlocked':
                act.gaze_x.t = 0.0
                act.gaze_y.t = -1.5
                act.tilt.t = math.sin(self.t * 10.0 + idx) * 9.0
            elif self.state.reveal and want_dots > 0:
                # Stare intently down at revealed password!
                act.gaze_x.t = (len(self.actors) * 0.5 - idx) * 0.9
                act.gaze_y.t = 4.2
                act.tilt.t = (len(self.actors) * 0.5 - idx) * 2.5
            elif should_cover:
                side = -1.0 if idx < len(self.actors) * 0.5 else 1.0
                act.gaze_x.t = side * 2.5
                act.gaze_y.t = -1.5
                act.tilt.t = side * 8.0
            else:
                if self.pointer is not None:
                    bx = act.rect[0] + act.rect[2] * 0.5 if act.rect[2] > 0 else w_cur * 0.5
                    by = act.rect[1] + act.rect[3] * 0.5 if act.rect[3] > 0 else h_cur * 0.55
                    dx = C.clamp((self.pointer[0] - bx) / (w_cur * 0.28), -1.0, 1.0)
                    dy = C.clamp((self.pointer[1] - by) / (h_cur * 0.28), -1.0, 1.0)
                    act.gaze_x.t = dx * 4.4
                    act.gaze_y.t = dy * 3.4
                    act.tilt.t = dx * 7.0
                else:
                    act.gaze_x.t = math.sin(self.t * 0.8 + act.phase) * 2.6
                    act.gaze_y.t = math.cos(self.t * 0.55 + act.phase) * 1.4
                    act.tilt.t = math.sin(self.t * 0.9 + act.phase) * 4.5

            # Waiting bots gently hop on guard duty
            st = act.agent.get('state', 'idle')
            if (act.agent.get('waiting') or st == 'waiting') and phase == 'idle':
                act.hop.t = -abs(math.sin(self.t * 3.2 + act.phase)) * 6.0
            else:
                act.hop.t = 0.0

            act.scale_s.t = 1.08 if self.hover_bot == idx else 1.0
            for sp in (act.cover, act.peek, act.hop, act.tilt, act.gaze_x, act.gaze_y, act.scale_s):
                sp.step(dt)

        self.queue_draw()
        return True

    def _ensure_bg(self, w, h, scale):
        pw, ph = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        if (pw, ph) != self.bg_size:
            self.bg_size = (pw, ph)
            self.bg_tex = C.load_backdrop_texture(self.ls, min(pw, 1920), min(ph, 1200))

    def _ensure_cover(self, size):
        art = self.facts.cover() if self.facts else None
        if art != self.cover_art_path:
            self.cover_art_path = art
            self.cover_surf = C.load_cover_surface(art, size) if art else None

    def do_snapshot(self, snap):
        w, h = float(self.get_width()), float(self.get_height())
        if w < 10 or h < 10:
            return
        scale = float(self.get_scale_factor() or 1)
        self._ensure_bg(w, h, scale)

        # 1. Draw cached wallpaper texture directly on GPU (fast!)
        if self.bg_tex is not None:
            snap.append_texture(self.bg_tex, Graphene.Rect().init(0, 0, w, h))

        # 2. Draw everything interactive & crisp in Cairo
        rect = Graphene.Rect().init(0, 0, w, h)
        cr = snap.append_cairo(rect)
        try:
            self._paint(cr, w, h)
        finally:
            del cr

    def _paint(self, cr, w, h):
        u = C.clamp(min(w / 1440.0, h / 900.0), 0.72, 1.38)
        enter = C.clamp(self.enter_s.x)
        fade_out = 1.0 - C.clamp(self.unlock_s.x) * 0.92
        alpha_all = enter * fade_out
        focus = C.clamp(self.focus_s.x)
        wrong_k = C.clamp(self.wrong_flash.x)
        ar, ag, ab = self.accent
        if wrong_k > 0.01:
            ar, ag, ab = C.lerp(ar, 1.0, wrong_k), C.lerp(ag, 0.34, wrong_k), C.lerp(ab, 0.38, wrong_k)
        elif self.state.phase == 'unlocked':
            ar, ag, ab = 0.24, 0.86, 0.56

        # Solid backdrop when wallpaper disabled or unavailable
        if self.bg_tex is None:
            br, bg, bb = C.hex_rgb(self.ls.get('bg_color', '#0e0f16'), (0.055, 0.059, 0.086))
            g = cairo.RadialGradient(w * 0.5, h * 0.42, 40 * u, w * 0.5, h * 0.5, max(w, h) * 0.82)
            g.add_color_stop_rgb(0.0, C.lerp(br, ar, 0.16), C.lerp(bg, ag, 0.16), C.lerp(bb, ab, 0.16))
            g.add_color_stop_rgb(1.0, br * 0.72, bg * 0.72, bb * 0.72)
            cr.set_source(g)
            cr.rectangle(0, 0, w, h)
            cr.fill()

        # Cinematic scrim + ambient aura behind the guard squad
        scrim = cairo.LinearGradient(0, 0, 0, h)
        scrim.add_color_stop_rgba(0.0, 0.03, 0.04, 0.07, 0.28 + 0.12 * focus)
        scrim.add_color_stop_rgba(0.48, 0.03, 0.04, 0.08, 0.16 + 0.14 * focus)
        scrim.add_color_stop_rgba(1.0, 0.02, 0.03, 0.06, 0.52 + 0.12 * focus)
        cr.set_source(scrim)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        cx = w * 0.5
        pill_y = h * 0.645
        breath = 0.5 + 0.5 * math.sin(self.t * 1.4)
        aura = cairo.RadialGradient(cx, pill_y - 38 * u, 10 * u, cx, pill_y - 10 * u, 360 * u)
        aura.add_color_stop_rgba(0.0, ar, ag, ab, (0.19 + 0.06 * breath + 0.12 * wrong_k) * alpha_all)
        aura.add_color_stop_rgba(0.55, ar, ag, ab, (0.06 + 0.04 * focus) * alpha_all)
        aura.add_color_stop_rgba(1.0, ar, ag, ab, 0.0)
        cr.set_source(aura)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        # Subtle drifting ambient motes
        for mx0, my0, rad, spd, ph in self.motes:
            my = (my0 - self.t * spd) % 1.0
            mx = (mx0 + math.sin(self.t * 0.45 + ph) * 0.014) % 1.0
            tw = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(self.t * 1.6 + ph))
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.12 * tw * alpha_all)
            cr.arc(mx * w, my * h, rad * u, 0, math.tau)
            cr.fill()

        self.zones = {}

        # Top-left preview badge (only in --preview)
        if self.state.preview:
            self._paint_preview_badge(cr, 24 * u, 24 * u, u, alpha_all)

        # Top-right status chips (Battery + CapsLock)
        self._paint_top_chips(cr, w - 26 * u, 26 * u, u, alpha_all)

        # Hero Clock + Date + Weather + Next Event
        self._paint_clock_block(cr, cx, h * 0.20, u, alpha_all)

        # Guard Squad + Password Capsule + Squad Status
        self._paint_guard_and_capsule(cr, cx, pill_y, u, alpha_all, (ar, ag, ab), wrong_k)

        # Bottom-left media card (when music is playing)
        if self.media_s.x > 0.02 and self.facts and self.facts.music:
            self._paint_media_card(cr, 28 * u, h - 28 * u, u, alpha_all * C.clamp(self.media_s.x))

        # Bottom-right suspend / hint chip
        self._paint_bottom_right(cr, w - 28 * u, h - 28 * u, u, alpha_all)

    def _paint_preview_badge(self, cr, x, y, u, alpha):
        txt = '锁屏预览 · 按 Esc 退出 · 输 wrong 看摇头动画'
        lay = C.make_layout(cr, txt, 12.5 * u, Pango.Weight.MEDIUM)
        tw, th = lay.get_pixel_size()
        pw, ph = tw + 24 * u, th + 12 * u
        C.rrect(cr, x, y, pw, ph, ph * 0.5)
        cr.set_source_rgba(0.10, 0.12, 0.18, 0.62 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.22 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        C.draw_text(cr, txt, x + pw * 0.5, y + ph * 0.5, 12.5 * u, (1, 1, 1, 0.88 * alpha), shadow=0)

    def _paint_top_chips(self, cr, rx, ty, u, alpha):
        cur_x = rx
        # Battery chip
        bat = self.facts.battery() if self.facts else None
        if bat is not None:
            pct, chg = bat
            txt = ('⚡ %d%%' if chg else '%d%%') % pct
            lay = C.make_layout(cr, txt, 13 * u, Pango.Weight.SEMIBOLD)
            tw, th = lay.get_pixel_size()
            bw, bh = tw + 34 * u, 30 * u
            bx = cur_x - bw
            C.rrect(cr, bx, ty, bw, bh, bh * 0.5)
            cr.set_source_rgba(0.08, 0.09, 0.14, 0.45 * alpha)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.18 * alpha)
            cr.set_line_width(1.0)
            cr.stroke()
            # Mini battery glyph
            ix, iy = bx + 11 * u, ty + bh * 0.5 - 5 * u
            C.rrect(cr, ix, iy, 15 * u, 10 * u, 2.2 * u)
            cr.set_source_rgba(1, 1, 1, 0.72 * alpha)
            cr.set_line_width(1.2)
            cr.stroke()
            fill_w = max(1.5 * u, 11.4 * u * C.clamp(pct / 100.0))
            col = (0.30, 0.90, 0.55) if chg else ((1.0, 0.38, 0.40) if pct <= 18 else (1.0, 1.0, 1.0))
            C.rrect(cr, ix + 1.8 * u, iy + 1.8 * u, fill_w, 6.4 * u, 1.2 * u)
            cr.set_source_rgba(*col, 0.90 * alpha)
            cr.fill()
            C.draw_text(cr, txt, bx + bw - 10 * u, ty + bh * 0.5, 12.5 * u, (1, 1, 1, 0.88 * alpha),
                        weight=Pango.Weight.SEMIBOLD, align='right', shadow=0)
            cur_x = bx - 10 * u

        # Caps Lock pill
        ck = C.clamp(self.caps_s.x)
        if ck > 0.02:
            txt = 'CAPS 大写锁定'
            lay = C.make_layout(cr, txt, 12.5 * u, Pango.Weight.SEMIBOLD)
            tw, _ = lay.get_pixel_size()
            cw, ch = tw + 24 * u, 30 * u
            cx = cur_x - cw
            C.rrect(cr, cx, ty, cw, ch, ch * 0.5)
            cr.set_source_rgba(1.0, 0.68, 0.22, 0.24 * ck * alpha)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 0.74, 0.28, 0.65 * ck * alpha)
            cr.set_line_width(1.2)
            cr.stroke()
            C.draw_text(cr, txt, cx + cw * 0.5, ty + ch * 0.5, 12.5 * u, (1.0, 0.88, 0.58, 0.96 * ck * alpha),
                        weight=Pango.Weight.SEMIBOLD, shadow=0)

    def _paint_clock_block(self, cr, cx, cy, u, alpha):
        lift = (1.0 - C.clamp(self.enter_s.x)) * -18.0 * u
        fmt = str(self.ls.get('clock_format') or '%H:%M')
        csize = self.ls.get('clock_size', 96)
        csize = max(48, min(160, int(csize))) if isinstance(csize, (int, float)) else 96
        time_str = C.format_clock(fmt)
        _, th = C.draw_text(cr, time_str, cx, cy + lift, csize * u, (1, 1, 1, 0.95 * alpha),
                            weight=Pango.Weight.ULTRABOLD, shadow=0.38)

        sub_y = cy + lift + th * 0.54 + 14 * u
        parts = []
        if self.ls.get('show_date', True):
            parts.append(C.format_date())
        if self.ls.get('grok_show_weather', True) and self.facts:
            w_str = self.facts.weather()
            if w_str:
                parts.append(w_str)
        if parts:
            C.draw_text(cr, '  ·  '.join(parts), cx, sub_y, 19 * u, (1, 1, 1, 0.84 * alpha),
                        weight=Pango.Weight.MEDIUM, shadow=0.32)
            sub_y += 34 * u

        # Upcoming schedule pill
        if self.ls.get('grok_show_schedule', True) and self.facts and self.facts.events:
            now_t = time.localtime()
            now_m = now_t.tm_hour * 60 + now_t.tm_min
            nxt = next((e for e in self.facts.events if e.get('minute', -1) >= now_m and not e.get('done')), None)
            if nxt:
                em = int(nxt['minute'])
                etxt = '%02d:%02d  %s' % (em // 60, em % 60, str(nxt.get('title') or '日程')[:18])
                lay = C.make_layout(cr, etxt, 13.5 * u, Pango.Weight.MEDIUM)
                tw, _ = lay.get_pixel_size()
                pw, ph = tw + 34 * u, 30 * u
                px, py = cx - pw * 0.5, sub_y - ph * 0.5 + 4 * u
                C.rrect(cr, px, py, pw, ph, ph * 0.5)
                cr.set_source_rgba(0.10, 0.12, 0.18, 0.42 * alpha)
                cr.fill_preserve()
                cr.set_source_rgba(1, 1, 1, 0.16 * alpha)
                cr.set_line_width(1.0)
                cr.stroke()
                er, eg, eb = C.hex_rgb(nxt.get('color', '#7fe9ff'))
                cr.set_source_rgba(er, eg, eb, 0.95 * alpha)
                cr.arc(px + 14 * u, py + ph * 0.5, 4.0 * u, 0, math.tau)
                cr.fill()
                C.draw_text(cr, etxt, px + 24 * u, py + ph * 0.5, 13.5 * u, (1, 1, 1, 0.88 * alpha),
                            align='left', shadow=0)

    def _paint_guard_and_capsule(self, cr, cx, pill_y, u, alpha, accent, wrong_k):
        shake_x = self.shake_s.x * u * 0.055
        slide = (1.0 - C.clamp(self.enter_s.x)) * 26.0 * u
        base_x = cx + shake_x
        pw, ph = 356 * u, 54 * u
        px, py = base_x - pw * 0.5, pill_y + slide

        # 1. Draw Guard Squad perched along the top rim of the password capsule!
        self._paint_squad(cr, base_x, py, u, alpha, accent)

        # 2. Draw celebration sparkles on unlock
        if self.sparks:
            for sx, sy, _vx, _vy, sr, sa, scol in self.sparks:
                cr.set_source_rgba(*scol, sa * alpha)
                cr.arc(base_x + sx * u, py - 24 * u + sy * u, sr * u, 0, math.tau)
                cr.fill()

        # 3. Frosted-glass password capsule
        cr.save()
        # Soft drop shadow
        C.rrect(cr, px - 2 * u, py + 6 * u, pw + 4 * u, ph + 2 * u, ph * 0.5)
        cr.set_source_rgba(0, 0, 0, 0.32 * alpha)
        cr.fill()

        # Main glass body
        C.rrect(cr, px, py, pw, ph, ph * 0.5)
        cr.set_source_rgba(0.08, 0.09, 0.14, (0.56 + 0.10 * C.clamp(self.focus_s.x)) * alpha)
        cr.fill_preserve()

        # Specular glass sheen
        sheen = cairo.LinearGradient(px, py, px, py + ph)
        sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.15 * alpha)
        sheen.add_color_stop_rgba(0.48, 1.0, 1.0, 1.0, 0.02 * alpha)
        sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.05 * alpha)
        cr.set_source(sheen)
        cr.fill_preserve()

        # Border glow
        ar, ag, ab = accent
        active_k = max(C.clamp(self.focus_s.x), wrong_k, 1.0 if self.state.phase == 'unlocked' else 0.0)
        br = C.lerp(1.0, ar, active_k)
        bg = C.lerp(1.0, ag, active_k)
        bb = C.lerp(1.0, ab, active_k)
        cr.set_source_rgba(br, bg, bb, C.lerp(0.26, 0.78, active_k) * alpha)
        cr.set_line_width((1.2 + 0.7 * active_k) * u)
        cr.stroke()
        cr.restore()

        # Checking orbital shimmer along the pill rim
        if self.state.phase == 'checking':
            cr.save()
            C.rrect(cr, px, py, pw, ph, ph * 0.5)
            cr.clip()
            scan_x = px + ((self.t * 1.4) % 1.4 - 0.2) * pw
            lg = cairo.LinearGradient(scan_x - 65 * u, py, scan_x + 65 * u, py)
            lg.add_color_stop_rgba(0.0, ar, ag, ab, 0.0)
            lg.add_color_stop_rgba(0.5, ar, ag, ab, 0.34 * alpha)
            lg.add_color_stop_rgba(1.0, ar, ag, ab, 0.0)
            cr.set_source(lg)
            cr.rectangle(px, py, pw, ph)
            cr.fill()
            cr.restore()

        # 4. Inside capsule: password dots / reveal text / placeholder
        n = len(self.state.password)
        inner_left = px + 22 * u
        inner_right = px + pw - 78 * u
        inner_cx = (inner_left + inner_right) * 0.5
        mid_y = py + ph * 0.5

        if self.state.phase == 'checking':
            C.draw_text(cr, '正在验证…', base_x, mid_y, 15 * u, (1, 1, 1, 0.88 * alpha), shadow=0)
        elif self.state.phase == 'unlocked':
            C.draw_text(cr, '已解锁', base_x, mid_y, 15.5 * u, (0.72, 1.0, 0.84, 0.96 * alpha),
                        weight=Pango.Weight.SEMIBOLD, shadow=0)
        elif n == 0:
            ph_txt = str(self.ls.get('placeholder') or '输入密码')
            C.draw_text(cr, ph_txt, base_x, mid_y, 15 * u, (1, 1, 1, 0.44 * alpha), shadow=0)
        elif self.state.reveal:
            shown = self.state.password[-22:]
            C.draw_text(cr, shown, inner_cx, mid_y, 15.5 * u, (1, 1, 1, 0.94 * alpha),
                        shadow=0, max_w=inner_right - inner_left)
        else:
            vis = min(n, 20)
            step = 13.5 * u
            total_w = (vis - 1) * step
            start_x = base_x - total_w * 0.5
            # Shift slightly left if overlapping right action buttons
            if start_x + total_w > inner_right - 4 * u:
                start_x = inner_right - 4 * u - total_w
            start_x = max(inner_left + 4 * u, start_x)
            for i in range(vis):
                sp_idx = n - vis + i
                sc = self.dot_springs[sp_idx].x if sp_idx < len(self.dot_springs) else 1.0
                r = 4.4 * u * max(0.15, sc)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.94 * alpha)
                cr.arc(start_x + i * step, mid_y, r, 0, math.tau)
                cr.fill()

        # 5. Eye toggle & Submit circle buttons on right of capsule
        if n > 0 and self.state.phase not in ('checking', 'unlocked'):
            # Eye button
            ex, ey, er = px + pw - 62 * u, mid_y, 14 * u
            self.zones['eye'] = (ex - er, ey - er, er * 2, er * 2)
            if self.hover_zone == 'eye':
                cr.set_source_rgba(1, 1, 1, 0.14 * alpha)
                cr.arc(ex, ey, er, 0, math.tau)
                cr.fill()
            self._draw_eye_icon(cr, ex, ey, 7.5 * u, self.state.reveal, alpha)

            # Submit arrow button
            sx, sy, sr = px + pw - 27 * u, mid_y, 16 * u
            self.zones['submit'] = (sx - sr, sy - sr, sr * 2, sr * 2)
            cr.set_source_rgba(ar, ag, ab, (0.95 if self.hover_zone == 'submit' else 0.78) * alpha)
            cr.arc(sx, sy, sr, 0, math.tau)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.96 * alpha)
            cr.set_line_width(2.0 * u)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.move_to(sx - 4.5 * u, sy)
            cr.line_to(sx + 4.5 * u, sy)
            cr.move_to(sx + 1.0 * u, sy - 4.2 * u)
            cr.line_to(sx + 5.0 * u, sy)
            cr.line_to(sx + 1.0 * u, sy + 4.2 * u)
            cr.stroke()

        # 6. Resting paws gripping the top rim of the capsule (drawn OVER the top border!)
        self._paint_squad_paws_front(cr, base_x, py, u, alpha)

        # 7. Status / greeting / hover bot name below capsule
        info_y = py + ph + 28 * u
        if self.state.phase == 'wrong':
            C.draw_text(cr, '守门小队摇了摇头 · ' + self.state.error_msg, base_x, info_y, 14 * u,
                        (1.0, 0.56, 0.58, 0.96 * alpha), weight=Pango.Weight.SEMIBOLD, shadow=0.3)
        elif self.state.phase == 'checking':
            C.draw_text(cr, '守门小队正在核验身份…', base_x, info_y, 13.5 * u,
                        (0.86, 0.92, 1.0, 0.88 * alpha), shadow=0.25)
        elif self.state.phase == 'unlocked':
            C.draw_text(cr, '身份确认 · 欢迎回来', base_x, info_y, 14.5 * u,
                        (0.68, 1.0, 0.82, 0.96 * alpha), weight=Pango.Weight.SEMIBOLD, shadow=0.25)
        elif self.hover_bot is not None and self.hover_bot < len(self.actors):
            hb = self.actors[self.hover_bot].agent
            st_map = {'waiting': '等你处理', 'working': '工作中', 'unread': '有未读消息', 'idle': '正在值守'}
            tag = st_map.get(hb.get('state', 'idle'), '正在值守')
            C.draw_text(cr, '%s · %s' % (hb.get('name') or 'Bot', tag), base_x, info_y, 13.5 * u,
                        (1, 1, 1, 0.86 * alpha), shadow=0.28)
        else:
            greet = str(self.ls.get('greeting') or '').strip()
            summary = self._squad_summary()
            if greet:
                C.draw_text(cr, greet, base_x, info_y, 14.5 * u, (1, 1, 1, 0.88 * alpha), shadow=0.3)
                C.draw_text(cr, summary, base_x, info_y + 24 * u, 12.5 * u, (1, 1, 1, 0.58 * alpha), shadow=0.22)
            else:
                self._paint_squad_pill(cr, base_x, info_y + 2 * u, summary, u, alpha)

    def _squad_summary(self):
        s = self.snap
        c = s.get('counts') or {}
        if not s.get('running'):
            return '守门小队值守中 · 输入密码解锁'
        bits = []
        if c.get('waiting'):
            bits.append('%d 个等你处理' % c['waiting'])
        if c.get('working'):
            bits.append('%d 个工作中' % c['working'])
        if c.get('unread'):
            bits.append('%d 条未读' % c['unread'])
        if bits:
            return '守门小队在线 · ' + ' · '.join(bits)
        total = c.get('total') or len(self.actors)
        return '%d 位守门员就位 · 一切就绪' % total

    def _paint_squad_pill(self, cr, cx, cy, text, u, alpha):
        lay = C.make_layout(cr, text, 12.8 * u, Pango.Weight.MEDIUM)
        tw, _ = lay.get_pixel_size()
        pw, ph = tw + 34 * u, 28 * u
        px, py = cx - pw * 0.5, cy - ph * 0.5
        C.rrect(cr, px, py, pw, ph, ph * 0.5)
        cr.set_source_rgba(0.08, 0.09, 0.14, 0.36 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.13 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        c = self.snap.get('counts') or {}
        dot_col = (1.0, 0.68, 0.22) if c.get('waiting') else (self.accent if c.get('working') else (0.32, 0.88, 0.58))
        cr.set_source_rgba(*dot_col, 0.95 * alpha)
        cr.arc(px + 14 * u, cy, 3.8 * u, 0, math.tau)
        cr.fill()
        C.draw_text(cr, text, px + 24 * u, cy, 12.8 * u, (1, 1, 1, 0.78 * alpha), align='left', shadow=0)

    def _bot_layout(self, idx, total, base_x, pill_top, u):
        """Return (center_x, center_y, size) for bot idx in guard formation."""
        center_idx = (total - 1) * 0.5
        rel = idx - center_idx
        dist = abs(rel)
        is_lead = (dist < 0.01)
        size = (78.0 if is_lead else max(50.0, 64.0 - dist * 4.2)) * u
        spacing = 52.0 * u if total <= 5 else (44.0 * u if total <= 7 else 38.0 * u)
        bx = base_x + rel * spacing
        arc_drop = (dist * dist) * 0.85 * u
        by = pill_top - size * 0.43 + arc_drop
        return bx, by, size

    def _paint_squad(self, cr, base_x, pill_top, u, alpha, accent):
        total = len(self.actors)
        if not total:
            return
        # Draw outer bots first, leader last so leader stands heroically in front!
        order = sorted(range(total), key=lambda i: -abs(i - (total - 1) * 0.5))
        mono = time.monotonic()
        phase = self.state.phase

        for idx in order:
            act = self.actors[idx]
            bx, by, size = self._bot_layout(idx, total, base_x, pill_top, u)
            breath = math.sin(self.t * 2.2 + act.phase) * 1.6 * u
            hop_y = act.hop.x * u
            cy = by + breath + hop_y
            act.rect = (bx - size * 0.5, cy - size * 0.5, size, size)

            col_hex = _bot_color_hex(act.agent.get('avatarColor'), self.accent_hex)
            col_rgb = C.hex_rgb(col_hex)
            st = act.agent.get('state', 'idle')

            cr.save()
            cr.translate(bx, cy)
            cr.rotate(math.radians(act.tilt.x))
            sc = act.scale_s.x
            cr.scale(sc, sc)

            # Working / Waiting subtle halo behind bot
            if act.agent.get('waiting') or st == 'waiting':
                pulse = 0.5 + 0.5 * math.sin(self.t * 4.5 + act.phase)
                cr.set_source_rgba(1.0, 0.72, 0.22, (0.20 + 0.16 * pulse) * alpha)
                cr.arc(0, 0, size * 0.54, 0, math.tau)
                cr.fill()
            elif st == 'working':
                pulse = 0.5 + 0.5 * math.sin(self.t * 3.0 + act.phase)
                cr.set_source_rgba(*accent, (0.16 + 0.14 * pulse) * alpha)
                cr.arc(0, 0, size * 0.52, 0, math.tau)
                cr.fill()

            # Soft drop shadow under body
            cr.set_source_rgba(0, 0, 0, 0.28 * alpha)
            cr.save()
            cr.translate(0, size * 0.08)
            cr.scale(1.0, 0.85)
            cr.arc(0, 0, size * 0.42, 0, math.tau)
            cr.fill()
            cr.restore()

            # Cached crisp body silhouette
            surf = self.bodies.get(act.agent.get('avatarShape'), col_hex, size * 2.0)
            cr.save()
            cr.scale(0.5, 0.5)
            cr.set_source_surface(surf, -surf.get_width() * 0.5, -surf.get_height() * 0.5)
            cr.paint_with_alpha(alpha)
            cr.restore()

            # Eyes (live Cairo!)
            self._draw_bot_eyes(cr, act, size, mono, phase, alpha)

            # Raised paws when covering eyes (drawn in front of eyes!)
            cov = C.clamp(act.cover.x)
            pk = C.clamp(act.peek.x)
            if cov > 0.05:
                self._draw_raised_paws(cr, size, col_rgb, cov, pk, alpha)

            # Sweat drop on Leader when password is wrong
            if phase == 'wrong' and act.is_lead:
                dt_w = mono - self.state.phase_at
                if dt_w < 1.8:
                    drop_y = -size * 0.22 + min(1.0, dt_w * 1.4) * size * 0.24
                    drop_a = alpha * min(1.0, dt_w * 6.0) * max(0.0, 1.0 - max(0.0, dt_w - 1.1) * 1.5)
                    cr.set_source_rgba(0.50, 0.86, 1.0, 0.92 * drop_a)
                    dx = size * 0.30
                    cr.move_to(dx, drop_y - 6.5 * u)
                    cr.curve_to(dx + 4.5 * u, drop_y, dx + 4.5 * u, drop_y + 6 * u, dx, drop_y + 6 * u)
                    cr.curve_to(dx - 4.5 * u, drop_y + 6 * u, dx - 4.5 * u, drop_y, dx, drop_y - 6.5 * u)
                    cr.fill()

            # Waiting amber dot badge on top-right
            if act.agent.get('waiting') or st == 'waiting':
                cr.set_source_rgba(1.0, 0.68, 0.18, 0.96 * alpha)
                cr.arc(size * 0.30, -size * 0.30, 5.2 * u, 0, math.tau)
                cr.fill()
                cr.set_source_rgba(0.10, 0.10, 0.14, 0.9 * alpha)
                cr.set_line_width(1.4 * u)
                cr.arc(size * 0.30, -size * 0.30, 5.2 * u, 0, math.tau)
                cr.stroke()

            cr.restore()

    def _draw_bot_eyes(self, cr, act, size, mono, phase, alpha):
        k = size / 40.0
        gx = act.gaze_x.x * k * 0.85
        gy = act.gaze_y.x * k * 0.85
        eye_sep = 4.5 * k
        eye_y = -1.0 * k + gy

        # Blink factor
        blink_d = mono - act.blink_at
        blink = 1.0
        if 0.0 <= blink_d < 0.16:
            blink = 0.12 + 0.88 * abs(blink_d - 0.08) / 0.08

        cov = C.clamp(act.cover.x)
        pk = C.clamp(act.peek.x)

        if phase == 'unlocked':
            # Happy curved smile arcs (^ ^) + rosy cheeks!
            cr.set_source_rgba(1.0, 0.48, 0.64, 0.42 * alpha)
            cr.arc(-eye_sep - 3.0 * k, eye_y + 3.6 * k, 3.0 * k, 0, math.tau)
            cr.arc(eye_sep + 3.0 * k, eye_y + 3.6 * k, 3.0 * k, 0, math.tau)
            cr.fill()
            cr.set_source_rgba(0.09, 0.09, 0.12, 0.96 * alpha)
            cr.set_line_width(2.4 * k)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            for sgn in (-1.0, 1.0):
                ex = sgn * eye_sep + gx * 0.4
                cr.arc(ex, eye_y + 1.5 * k, 3.3 * k, math.pi * 1.15, math.pi * 1.85)
                cr.stroke()
            return

        if phase == 'wrong':
            dt_w = mono - self.state.phase_at
            cr.set_source_rgba(0.09, 0.09, 0.12, 0.96 * alpha)
            if dt_w < 0.48:
                # Shocked > < / X X
                cr.set_line_width(2.2 * k)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                r = 2.6 * k
                for sgn in (-1.0, 1.0):
                    ex = sgn * eye_sep
                    cr.move_to(ex - r, eye_y - r)
                    cr.line_to(ex + r, eye_y + r)
                    cr.move_to(ex + r, eye_y - r)
                    cr.line_to(ex - r, eye_y + r)
                    cr.stroke()
            else:
                # Wide surprised O O with white catchlight
                for sgn in (-1.0, 1.0):
                    ex = sgn * eye_sep
                    cr.set_source_rgba(0.09, 0.09, 0.12, 0.96 * alpha)
                    cr.arc(ex, eye_y, 3.3 * k, 0, math.tau)
                    cr.fill()
                    cr.set_source_rgba(1, 1, 1, 0.85 * alpha)
                    cr.arc(ex - 1.0 * k, eye_y - 1.0 * k, 1.1 * k, 0, math.tau)
                    cr.fill()
            return

        # Normal / shy / peeking eyes
        for idx_eye, sgn in enumerate((-1.0, 1.0)):
            ex = sgn * eye_sep + gx
            ey = eye_y + (0.6 * k if sgn < 0 else -0.6 * k)
            # If right eye is peeking, keep it wide open!
            eye_closed = cov > 0.65 and not (idx_eye == 1 and pk > 0.35)
            if eye_closed:
                cr.set_source_rgba(0.09, 0.09, 0.12, 0.92 * alpha)
                cr.set_line_width(2.0 * k)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.move_to(ex - 2.3 * k, ey)
                cr.line_to(ex + 2.3 * k, ey)
                cr.stroke()
            else:
                st = act.agent.get('state', 'idle')
                openness = 0.78 if st == 'working' else (1.16 if (act.agent.get('waiting') or st == 'waiting') else 1.0)
                if idx_eye == 1 and pk > 0.35:
                    openness = 1.12
                eh = max(2.2 * k, 9.2 * k * openness * blink)
                ew = 4.2 * k
                cr.save()
                cr.translate(ex, ey)
                cr.rotate(math.radians(-16.0 if act.agent.get('avatarShape') == 'blob' else -8.0))
                C.rrect(cr, -ew * 0.5, -eh * 0.5, ew, eh, ew * 0.5)
                cr.set_source_rgba(0.09, 0.09, 0.12, 0.96 * alpha)
                cr.fill()
                # Subtle catchlight sparkle
                if eh > 4.2 * k:
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.78 * alpha)
                    cr.arc(-0.6 * k, -eh * 0.22, 0.95 * k, 0, math.tau)
                    cr.fill()
                cr.restore()

    def _draw_raised_paws(self, cr, size, col_rgb, cov, pk, alpha):
        """Cute round paws lifting up over the eyes (right paw lowers slightly when peeking!)."""
        k = size / 40.0
        luma = 0.2126 * col_rgb[0] + 0.7152 * col_rgb[1] + 0.0722 * col_rgb[2]
        # Give bright/white bodies a soft cool-tinted paw so paws clearly read against the face
        paw_col = (col_rgb[0] * 0.88, col_rgb[1] * 0.90, min(1.0, col_rgb[2] * 0.95)) if luma > 0.75 else _brighten(col_rgb, 0.16)
        rim_col = _darken(col_rgb, 0.34)
        for idx_p, sgn in enumerate((-1.0, 1.0)):
            # Right paw drops down partway when this bot is secretly peeking!
            eff = cov * (1.0 - 0.58 * pk if idx_p == 1 else 1.0)
            px = sgn * C.lerp(11.5 * k, 5.2 * k, eff)
            py = C.lerp(15.5 * k, -0.4 * k, eff)
            pw, ph = 9.4 * k, 7.6 * k
            cr.save()
            cr.translate(px, py)
            cr.rotate(math.radians(sgn * C.lerp(24.0, -22.0, eff)))
            # Soft shadow behind paw onto face
            cr.save()
            cr.scale(1.0, ph / pw)
            cr.set_source_rgba(0, 0, 0, 0.28 * eff * alpha)
            cr.arc(0, 1.8 * k, pw * 0.54, 0, math.tau)
            cr.fill()
            # Main paw mitten
            cr.set_source_rgba(*paw_col, alpha)
            cr.arc(0, 0, pw * 0.52, 0, math.tau)
            cr.fill_preserve()
            cr.set_source_rgba(*rim_col, 0.52 * alpha)
            cr.set_line_width(1.1 * k)
            cr.stroke()
            cr.restore()
            # Tiny cute finger-notch creases along top of mitten
            cr.set_source_rgba(*rim_col, 0.42 * eff * alpha)
            cr.set_line_width(0.95 * k)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            for fx in (-1.5 * k, 1.5 * k):
                cr.move_to(fx, -ph * 0.44)
                cr.line_to(fx * 0.85, -ph * 0.18)
                cr.stroke()
            cr.restore()

    def _paint_squad_paws_front(self, cr, base_x, pill_top, u, alpha):
        """When bots aren't covering their eyes, their little paws rest right on top of the glass rim!"""
        total = len(self.actors)
        if not total:
            return
        for idx, act in enumerate(self.actors):
            cov = C.clamp(act.cover.x)
            rest = 1.0 - C.clamp(cov * 1.4)
            if rest <= 0.04:
                continue
            bx, _by, size = self._bot_layout(idx, total, base_x, pill_top, u)
            # Only draw resting paws on bots horizontally overlapping the capsule
            if abs(bx - base_x) > 158 * u:
                continue
            k = size / 40.0
            col_rgb = C.hex_rgb(_bot_color_hex(act.agent.get('avatarColor'), self.accent_hex))
            paw_col = _brighten(col_rgb, 0.22)
            rim_col = _darken(col_rgb, 0.30)
            hop_lift = min(0.0, act.hop.x * u * 0.35)
            for sgn in (-1.0, 1.0):
                px = bx + sgn * 9.5 * k
                py = pill_top + 1.5 * u + hop_lift
                cr.save()
                cr.translate(px, py)
                cr.scale(1.0, 0.68)
                cr.set_source_rgba(*paw_col, rest * alpha)
                cr.arc(0, 0, 4.4 * k, 0, math.tau)
                cr.fill_preserve()
                cr.set_source_rgba(*rim_col, 0.45 * rest * alpha)
                cr.set_line_width(1.0 * k)
                cr.stroke()
                cr.restore()

    def _draw_eye_icon(self, cr, x, y, r, open_eye, alpha):
        cr.save()
        cr.set_source_rgba(1, 1, 1, (0.85 if open_eye else 0.55) * alpha)
        cr.set_line_width(1.5)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(x - r, y)
        cr.curve_to(x - r * 0.45, y - r * 0.68, x + r * 0.45, y - r * 0.68, x + r, y)
        cr.curve_to(x + r * 0.45, y + r * 0.68, x - r * 0.45, y + r * 0.68, x - r, y)
        cr.stroke()
        cr.arc(x, y, r * 0.28, 0, math.tau)
        cr.fill()
        if not open_eye:
            cr.move_to(x - r * 0.85, y + r * 0.72)
            cr.line_to(x + r * 0.85, y - r * 0.72)
            cr.stroke()
        cr.restore()

    def _paint_media_card(self, cr, x, bottom_y, u, alpha):
        m = self.facts.music
        if not m:
            return
        cw, ch = 316 * u, 74 * u
        y = bottom_y - ch
        self.zones['media_card'] = (x, y, cw, ch)

        C.rrect(cr, x, y, cw, ch, 20 * u)
        cr.set_source_rgba(0.08, 0.09, 0.14, 0.54 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.17 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()

        # Album art
        art_s = 50 * u
        ax, ay = x + 12 * u, y + (ch - art_s) * 0.5
        self._ensure_cover(art_s * 2)
        cr.save()
        C.rrect(cr, ax, ay, art_s, art_s, 11 * u)
        cr.clip()
        if self.cover_surf is not None:
            cr.translate(ax, ay)
            cr.scale(art_s / self.cover_surf.get_width(), art_s / self.cover_surf.get_height())
            cr.set_source_surface(self.cover_surf, 0, 0)
            cr.paint_with_alpha(alpha)
        else:
            ar, ag, ab = self.accent
            g = cairo.LinearGradient(ax, ay, ax + art_s, ay + art_s)
            g.add_color_stop_rgba(0.0, ar, ag, ab, 0.85 * alpha)
            g.add_color_stop_rgba(1.0, 0.45, 0.25, 0.85, 0.85 * alpha)
            cr.set_source(g)
            cr.rectangle(ax, ay, art_s, art_s)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.85 * alpha)
            cr.arc(ax + art_s * 0.5, ay + art_s * 0.5, 6 * u, 0, math.tau)
            cr.fill()
        cr.restore()

        # Title + artist
        tx = ax + art_s + 12 * u
        max_tw = cw - (art_s + 122 * u)
        C.draw_text(cr, str(m.get('title') or ''), tx, y + 24 * u, 13.5 * u, (1, 1, 1, 0.94 * alpha),
                    weight=Pango.Weight.SEMIBOLD, align='left', shadow=0, max_w=max_tw)
        C.draw_text(cr, str(m.get('artist') or ''), tx, y + 43 * u, 11.5 * u, (1, 1, 1, 0.62 * alpha),
                    align='left', shadow=0, max_w=max_tw)

        # Progress bar
        bar_w = max_tw
        bar_y = y + 57 * u
        C.rrect(cr, tx, bar_y, bar_w, 3 * u, 1.5 * u)
        cr.set_source_rgba(1, 1, 1, 0.16 * alpha)
        cr.fill()
        length = float(m.get('length') or 0)
        if length > 0:
            prog = C.clamp(self.facts.position() / length)
            C.rrect(cr, tx, bar_y, max(3 * u, bar_w * prog), 3 * u, 1.5 * u)
            cr.set_source_rgba(*self.accent, 0.92 * alpha)
            cr.fill()

        # Controls: prev / play-pause / next
        cy = y + ch * 0.5
        btns = [('media_prev', x + cw - 78 * u), ('media_play', x + cw - 48 * u), ('media_next', x + cw - 18 * u)]
        for name, bx in btns:
            r = 13 * u
            self.zones[name] = (bx - r, cy - r, r * 2, r * 2)
            if self.hover_zone == name:
                cr.set_source_rgba(1, 1, 1, 0.15 * alpha)
                cr.arc(bx, cy, r, 0, math.tau)
                cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.88 * alpha)
            if name == 'media_play':
                if m.get('playing'):
                    C.rrect(cr, bx - 4.2 * u, cy - 5.5 * u, 3.0 * u, 11 * u, 1.2 * u)
                    cr.fill()
                    C.rrect(cr, bx + 1.2 * u, cy - 5.5 * u, 3.0 * u, 11 * u, 1.2 * u)
                    cr.fill()
                else:
                    cr.move_to(bx - 3.5 * u, cy - 6 * u)
                    cr.line_to(bx + 6 * u, cy)
                    cr.line_to(bx - 3.5 * u, cy + 6 * u)
                    cr.close_path()
                    cr.fill()
            elif name == 'media_prev':
                cr.move_to(bx + 4 * u, cy - 5 * u)
                cr.line_to(bx - 3 * u, cy)
                cr.line_to(bx + 4 * u, cy + 5 * u)
                cr.close_path()
                cr.fill()
                cr.rectangle(bx - 5.2 * u, cy - 5 * u, 1.8 * u, 10 * u)
                cr.fill()
            else:
                cr.move_to(bx - 4 * u, cy - 5 * u)
                cr.line_to(bx + 3 * u, cy)
                cr.line_to(bx - 4 * u, cy + 5 * u)
                cr.close_path()
                cr.fill()
                cr.rectangle(bx + 3.4 * u, cy - 5 * u, 1.8 * u, 10 * u)
                cr.fill()

    def _paint_bottom_right(self, cr, rx, bottom_y, u, alpha):
        # Subtle Suspend button (sleep moon icon)
        bw, bh = 74 * u, 32 * u
        bx, by = rx - bw, bottom_y - bh
        self.zones['suspend'] = (bx, by, bw, bh)
        hot = self.hover_zone == 'suspend'
        C.rrect(cr, bx, by, bw, bh, bh * 0.5)
        cr.set_source_rgba(0.08, 0.09, 0.14, (0.58 if hot else 0.36) * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, (0.30 if hot else 0.14) * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        C.draw_text(cr, '休眠', bx + bw * 0.5, by + bh * 0.5, 12.5 * u, (1, 1, 1, (0.94 if hot else 0.70) * alpha), shadow=0)
