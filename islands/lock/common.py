"""Shared lock screen state, config reader, wallpaper loader, and Cairo helpers."""
import json
import math
import os
import re
import time
from pathlib import Path

import cairo
from gi.repository import Gdk, GLib, Pango, PangoCairo

STATE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
ARCHIPEL_STATE = STATE / 'archipel'
SETTINGS_PATH = Path.home() / '.config/archipel/settings.json'
GROK_RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'grok-bot-strip'
GROK_DATA = ARCHIPEL_STATE / 'grok'
FONT = 'Noto Sans CJK SC'

WEEKDAYS = '一二三四五六日'


def read_json(path):
    try:
        d = json.loads(Path(path).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def lock_config():
    """Return normalized lockscreen settings dict from settings.json."""
    raw = read_json(SETTINGS_PATH).get('lockscreen')
    ls = raw if isinstance(raw, dict) else {}
    return ls


def accent_rgb():
    """Return (r, g, b) in 0..1 for the current Archipel accent color."""
    try:
        s = read_json(SETTINGS_PATH).get('colors')
        hx = s.get('accent') if isinstance(s, dict) else None
        if isinstance(hx, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', hx):
            return hex_rgb(hx)
    except Exception:
        pass
    try:
        hx = (ARCHIPEL_STATE / 'accent').read_text().strip().lstrip('#')
        if re.fullmatch(r'[0-9a-fA-F]{6}', hx):
            return hex_rgb('#' + hx)
    except OSError:
        pass
    return hex_rgb('#3584e4')


def hex_rgb(hx, fallback=(0.21, 0.52, 0.89)):
    s = str(hx or '').strip().lstrip('#')
    if len(s) == 6 and re.fullmatch(r'[0-9a-fA-F]{6}', s):
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    return fallback


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def lerp(a, b, k):
    return a + (b - a) * k


def rrect(cr, x, y, w, h, r):
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
    cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


def make_layout(cr, text, size, weight=Pango.Weight.MEDIUM, family=FONT):
    lay = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription(family)
    fd.set_absolute_size(size * Pango.SCALE)
    fd.set_weight(weight)
    lay.set_font_description(fd)
    lay.set_text(text, -1)
    return lay


def draw_text(cr, text, x, y, size, color, weight=Pango.Weight.MEDIUM, align='center', shadow=0.35, max_w=0, family=FONT):
    lay = make_layout(cr, text, size, weight, family)
    if max_w > 0:
        lay.set_width(int(max_w * Pango.SCALE))
        lay.set_ellipsize(Pango.EllipsizeMode.END)
    tw, th = lay.get_pixel_size()
    ox = x - tw * 0.5 if align == 'center' else (x - tw if align == 'right' else x)
    oy = y - th * 0.5
    if shadow > 0:
        cr.save()
        cr.set_source_rgba(0, 0, 0, shadow * (color[3] if len(color) > 3 else 1.0))
        cr.move_to(ox, oy + 2.0)
        PangoCairo.show_layout(cr, lay)
        cr.restore()
    cr.save()
    if len(color) == 4:
        cr.set_source_rgba(*color)
    else:
        cr.set_source_rgb(*color)
    cr.move_to(ox, oy)
    PangoCairo.show_layout(cr, lay)
    cr.restore()
    return tw, th


def format_clock(fmt='%H:%M'):
    t = time.localtime()
    try:
        out = time.strftime(fmt or '%H:%M', t)
        return out if out.strip() else time.strftime('%H:%M', t)
    except ValueError:
        return time.strftime('%H:%M', t)


def format_date():
    t = time.localtime()
    return '%d月%d日 星期%s' % (t.tm_mon, t.tm_mday, WEEKDAYS[t.tm_wday])


def load_backdrop_texture(ls, width, height):
    """Load and fit the blurred lockscreen wallpaper into a Gdk.MemoryTexture, or None for solid."""
    if ls.get('bg_source', 'wallpaper') == 'solid':
        return None
    candidates = [ARCHIPEL_STATE / 'lock.png']
    wcfg = read_json(SETTINGS_PATH).get('wallpaper') or {}
    if isinstance(wcfg, dict):
        dp = (wcfg.get('default') or {}).get('path')
        if isinstance(dp, str) and dp:
            candidates.append(Path(dp).expanduser())
    zdir = ARCHIPEL_STATE / 'zihui'
    if zdir.is_dir():
        try:
            pngs = sorted(zdir.glob('*.png'), key=lambda p: p.stat().st_mtime, reverse=True)
            candidates.extend(pngs[:2])
        except OSError:
            pass
    for path in candidates:
        if not path.is_file():
            continue
        try:
            from PIL import Image, ImageEnhance, ImageFilter, ImageOps
            with Image.open(path) as im:
                im.seek(0)
                w, h = max(320, int(width)), max(200, int(height))
                # If using lock.png, it is already blurred & brightness-adjusted by session.py.
                if path.name == 'lock.png':
                    out = ImageOps.fit(im.convert('RGBA'), (w, h), Image.Resampling.LANCZOS)
                else:
                    blur = ls.get('blur', 14)
                    bright = ls.get('brightness', 72)
                    blur = max(0, min(36, int(blur))) if isinstance(blur, (int, float)) else 14
                    bright = max(15, min(100, int(bright))) if isinstance(bright, (int, float)) else 72
                    small = ImageOps.fit(im.convert('RGB'), (min(w, 960), min(h, 600)), Image.Resampling.LANCZOS)
                    if blur > 0:
                        small = small.filter(ImageFilter.GaussianBlur(blur))
                    small = ImageEnhance.Brightness(small).enhance(bright / 100.0)
                    out = small.resize((w, h), Image.Resampling.BICUBIC).convert('RGBA')
                raw = out.tobytes()
                return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(raw), w * 4)
        except Exception:
            continue
    return None


def load_cover_surface(path, size):
    """Load an album cover image into a square Cairo ImageSurface."""
    if not path or not Path(path).is_file():
        return None
    try:
        from PIL import Image, ImageOps
        s = max(16, int(size))
        with Image.open(path) as im:
            im.seek(0)
            rgb = ImageOps.fit(im.convert('RGBA'), (s, s), Image.Resampling.LANCZOS)
            # PIL RGBA -> Cairo ARGB32 (BGRA premultiplied on little-endian)
            r, g, b, a = rgb.split()
            bgra = Image.merge('RGBA', (b, g, r, a))
            buf = bytearray(bgra.tobytes())
            return cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, s, s, s * 4)
    except Exception:
        return None


def read_grok_snapshot():
    """Read live Grok Bot snapshot from grok-bot-strip or fall back to persistence."""
    snap = read_json(GROK_RUN / 'snapshot.json')
    agents = snap.get('agents')
    if isinstance(agents, list) and agents:
        fresh = time.time() * 1000 - float(snap.get('updated') or 0) < 30000
        return {
            'running': bool(snap.get('running')) and fresh,
            'mood': str(snap.get('mood') or 'idle'),
            'counts': snap.get('counts') if isinstance(snap.get('counts'), dict) else {},
            'agents': [a for a in agents if isinstance(a, dict) and isinstance(a.get('id'), str)],
        }
    return {'running': False, 'mood': 'idle', 'counts': {}, 'agents': []}


def read_grok_pins():
    d = read_json(GROK_DATA / 'bar-pins.json')
    return {k: True for k, v in d.items() if v}


def caps_lock_on():
    try:
        disp = Gdk.Display.get_default()
        seat = disp.get_default_seat() if disp else None
        kb = seat.get_keyboard() if seat else None
        return bool(kb and kb.get_caps_lock_state())
    except Exception:
        return False


class LockState:
    """Shared authentication & input state synchronized across all monitors."""

    def __init__(self, on_change, on_unlock, preview=False):
        self.on_change = on_change
        self.on_unlock = on_unlock
        self.preview = preview
        self.password = ''
        self.phase = 'idle'          # idle | typing | checking | wrong | unlocked
        self.attempts = 0
        self.error_msg = ''
        self.caps = caps_lock_on()
        self.reveal = False
        self.input_open = False      # used by zihui poster-first mode
        self.last_key_at = 0.0
        self.key_seq = 0
        self.phase_at = time.monotonic()
        self.wrong_timer = 0
        self.on_key_event = None     # optional hook(kind) for ripples/squad bounce

    def _notify(self, kind='state'):
        if self.on_key_event:
            try:
                self.on_key_event(kind)
            except Exception:
                pass
        self.on_change()

    def set_caps(self, value):
        v = bool(value)
        if v != self.caps:
            self.caps = v
            self._notify('caps')

    def toggle_reveal(self):
        if self.phase in ('checking', 'unlocked'):
            return
        self.reveal = not self.reveal
        self._notify('reveal')

    def open_input(self):
        if not self.input_open:
            self.input_open = True
            self._notify('open_input')

    def clear(self, hide_input=False):
        if self.phase in ('checking', 'unlocked'):
            return
        self.password = ''
        self.error_msg = ''
        self.reveal = False
        self.phase = 'idle'
        self.phase_at = time.monotonic()
        if hide_input:
            self.input_open = False
        self._notify('clear')

    def append(self, ch):
        if self.phase in ('checking', 'unlocked') or len(self.password) >= 128:
            return
        if self.wrong_timer:
            GLib.source_remove(self.wrong_timer)
            self.wrong_timer = 0
        self.password += ch
        self.input_open = True
        self.error_msg = ''
        self.phase = 'typing'
        self.last_key_at = time.monotonic()
        self.phase_at = self.last_key_at
        self.key_seq += 1
        self._notify('char')

    def backspace(self, whole=False):
        if self.phase in ('checking', 'unlocked'):
            return
        if not self.password:
            return
        self.password = '' if whole else self.password[:-1]
        self.last_key_at = time.monotonic()
        self.key_seq += 1
        if not self.password:
            self.phase = 'idle'
            self.phase_at = self.last_key_at
        self._notify('backspace')

    def submit(self):
        if self.phase in ('checking', 'unlocked'):
            return
        if not self.password:
            if not self.input_open:
                self.open_input()
            return
        pw = self.password
        self.phase = 'checking'
        self.phase_at = time.monotonic()
        self.error_msg = ''
        self._notify('checking')

        if self.preview:
            def _preview_done():
                if pw == 'wrong':
                    self._auth_result(False, '预览演示：密码不对')
                else:
                    self._auth_result(True, '')
                return False
            GLib.timeout_add(480, _preview_done)
            return

        import pam_auth
        pam_auth.verify_async(pw, lambda ok, msg: GLib.idle_add(self._auth_result, ok, msg))

    def _auth_result(self, ok, _msg):
        self.password = ''
        self.reveal = False
        if ok:
            self.phase = 'unlocked'
            self.phase_at = time.monotonic()
            self.error_msg = ''
            self._notify('unlocked')
            GLib.timeout_add(360, self._finish_unlock)
        else:
            self.attempts += 1
            self.phase = 'wrong'
            self.phase_at = time.monotonic()
            self.error_msg = '密码不对（第 %d 次）' % self.attempts
            self._notify('wrong')
            if self.wrong_timer:
                GLib.source_remove(self.wrong_timer)
            self.wrong_timer = GLib.timeout_add(2200, self._calm_wrong)
        return False

    def _calm_wrong(self):
        self.wrong_timer = 0
        if self.phase == 'wrong':
            self.phase = 'idle'
            self.phase_at = time.monotonic()
            self._notify('calm')
        return False

    def _finish_unlock(self):
        self.on_unlock()
        return False

    def handle_key(self, val, state):
        """Process a GTK key-pressed event. Returns True if handled."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        self.set_caps(caps_lock_on() or bool(state & Gdk.ModifierType.LOCK_MASK))

        if val == Gdk.KEY_Caps_Lock:
            GLib.idle_add(lambda: self.set_caps(caps_lock_on()) or False)
            return True
        if val == Gdk.KEY_Escape:
            if self.preview:
                if self.password:
                    self.clear(hide_input=True)
                else:
                    self.on_unlock()
                return True
            self.clear(hide_input=True)
            return True
        if val in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.submit()
            return True
        if val == Gdk.KEY_BackSpace:
            self.backspace(whole=ctrl)
            return True
        if ctrl and val in (Gdk.KEY_u, Gdk.KEY_U):
            self.clear(hide_input=False)
            return True
        if ctrl or alt:
            return False
        uni = Gdk.keyval_to_unicode(val)
        if uni >= 32 and uni != 127:
            self.append(chr(uni))
            return True
        return False
