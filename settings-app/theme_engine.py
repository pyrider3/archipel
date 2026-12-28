"""Theme, palette, wallpaper color extraction, and system dark/light sync for archipel.

Zero-overhead, strictly opt-in: until the user switches a palette, extracts wallpaper colors, sets a custom HEX,
or toggles system dark/light mode, nothing on disk is altered.
"""
import configparser
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'islands/kit') not in sys.path:
    sys.path.insert(0, str(ROOT / 'islands/kit'))

import backend as B  # noqa: E402
import material  # noqa: E402

HOME = Path.home()
PALETTE_FILE = B.HOUSE / 'palette.json'
STYLE_FILE = HOME / '.local/state/desk-style/style.json'
HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def _p(primary, bg, surface, text, error='#ff5c61', secondary=None, outline=None):
    """Build one dark/light half of a Noctalia v2 palette."""
    rgb = material.from_hex(primary)
    on_p = material.to_hex(material.on(rgb))
    return dict(
        primary=primary,
        on_primary=on_p,
        secondary=secondary or primary,
        on_secondary=on_p,
        tertiary=primary,
        on_tertiary=on_p,
        error=error,
        on_error='#ffffff',
        surface=bg,
        on_surface=text,
        surface_container=surface,
        on_surface_variant=text,
        outline_variant=outline or surface,
        hover=primary,
        on_hover=on_p,
    )


# Curated Noctalia + DMS palette presets (each has both dark and light schemes)
PALETTES = [
    dict(
        id='default', name='Archipel 默认', sub='经典蓝 · 纯黑夜色', pure_black=True,
        dark=_p('#3584e4', '#000000', '#000000', '#ffffff', '#ff5c61', '#1b467c', '#2b2b33'),
        light=_p('#3584e4', '#fafafa', '#ffffff', '#1c1c20', '#e01b24', '#2e3436', '#d6d6d6'),
    ),
    dict(
        id='oled', name='OLED 纯黑', sub='真黑省电 · 高对比', pure_black=True,
        dark=_p('#58a6ff', '#000000', '#000000', '#f5f6fa', '#ff6b6b', '#1f6feb', '#222228'),
        light=_p('#0969da', '#ffffff', '#f6f8fa', '#1f2328', '#cf222e', '#57606a', '#d0d7de'),
    ),
    dict(
        id='catppuccin', name='Catppuccin', sub='Mocha / Latte', pure_black=False,
        dark=_p('#cba6f7', '#1e1e2e', '#181825', '#cdd6f4', '#f38ba8', '#89b4fa', '#313244'),
        light=_p('#8839ef', '#eff1f5', '#e6e9ef', '#4c4f69', '#d20f39', '#1e66f5', '#ccd0da'),
    ),
    dict(
        id='tokyonight', name='Tokyo Night', sub='Night / Day', pure_black=False,
        dark=_p('#7aa2f7', '#1a1b26', '#16161e', '#c0caf5', '#f7768e', '#bb9af7', '#292e42'),
        light=_p('#2e7de9', '#e1e2e7', '#d5d6db', '#3760bf', '#f52a65', '#9854f1', '#b4b5b9'),
    ),
    dict(
        id='gruvbox', name='Gruvbox', sub='复古暖调 · Dark / Light', pure_black=False,
        dark=_p('#fabd2f', '#1d2021', '#282828', '#ebdbb2', '#fb4934', '#83a598', '#3c3836'),
        light=_p('#d79921', '#fbf1c7', '#f2e5bc', '#3c3836', '#cc241d', '#458588', '#d5c4a1'),
    ),
    dict(
        id='nord', name='Nord', sub='北欧极地冷灰蓝', pure_black=False,
        dark=_p('#88c0d0', '#2e3440', '#242933', '#eceff4', '#bf616a', '#81a1c1', '#3b4252'),
        light=_p('#5e81ac', '#eceff4', '#e5e9f0', '#2e3440', '#bf616a', '#81a1c1', '#d8dee9'),
    ),
    dict(
        id='rosepine', name='Rosé Pine', sub='柔雾玫瑰 · Main / Dawn', pure_black=False,
        dark=_p('#ebbcba', '#191724', '#1f1d2e', '#e0def4', '#eb6f92', '#c4a7e7', '#26233a'),
        light=_p('#d7827e', '#faf4ed', '#fffaf3', '#575279', '#b4637a', '#907aa9', '#dfdad9'),
    ),
    dict(
        id='everforest', name='Everforest', sub='护眼森林绿', pure_black=False,
        dark=_p('#a7c080', '#272e33', '#2e383c', '#d3c6aa', '#e67e80', '#7fbbb3', '#3c4841'),
        light=_p('#8da101', '#fdf6e3', '#f4f0d9', '#5c6a72', '#f85552', '#35a77c', '#e6e2cc'),
    ),
    dict(
        id='dracula', name='Dracula', sub='暗夜紫韵', pure_black=False,
        dark=_p('#bd93f9', '#282a36', '#21222c', '#f8f8f2', '#ff5555', '#ff79c6', '#44475a'),
        light=_p('#644ac9', '#fffbeb', '#f5f0dc', '#1f1f1f', '#cb3a2a', '#a3144d', '#cfcfde'),
    ),
    dict(
        id='oxocarbon', name='Oxocarbon', sub='IBM Carbon 极客风', pure_black=False,
        dark=_p('#78a9ff', '#161616', '#202020', '#f2f4f8', '#ee5396', '#be95ff', '#393939'),
        light=_p('#0f62fe', '#ffffff', '#f4f4f4', '#161616', '#da1e28', '#8a3ffc', '#d0d0d0'),
    ),
]
PALETTE_BY_ID = {p['id']: p for p in PALETTES}


def normalize_hex(text):
    """Normalize '3584e4' or '#3584E4' to '#3584e4', or return None if invalid."""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if len(s) == 6 and all(c in '0123456789abcdefABCDEF' for c in s):
        s = '#' + s
    return s.lower() if HEX_RE.match(s) else None


def _write_palette_json(dark_dict, light_dict):
    B.snapshot(PALETTE_FILE)
    existing = {}
    try:
        existing = json.loads(PALETTE_FILE.read_text())
        if not isinstance(existing, dict):
            existing = {}
    except (OSError, ValueError):
        existing = {}
    out = {'version': 2, 'dark': dict(dark_dict), 'light': dict(light_dict)}
    # Preserve existing terminal palette blocks if present
    for mode in ('dark', 'light'):
        old_m = existing.get(mode)
        if isinstance(old_m, dict) and isinstance(old_m.get('terminal'), dict):
            out[mode]['terminal'] = old_m['terminal']
    PALETTE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PALETTE_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    os.replace(tmp, PALETTE_FILE)


def current_palette_id():
    return B.ncfg_get('theme.palette', 'default') or 'default'


def pure_black_get():
    return bool(B.ncfg_get('theme.pure_black_dark', True))


def pure_black_set(on):
    v = bool(on)
    ok1 = B.ncfg_set('theme.pure_black_dark', v)
    ok2 = B.ncfg_set('theme.keep_pure_black', v)
    return ok1 and ok2


def apply_palette(pid):
    """Apply a built-in Noctalia/DMS palette preset cleanly."""
    p = PALETTE_BY_ID.get(pid)
    if p is None:
        return False
    _write_palette_json(p['dark'], p['light'])
    B.ncfg_set('theme.palette', pid)
    B.ncfg_set('theme.pure_black_dark', bool(p['pure_black']))
    B.ncfg_set('theme.keep_pure_black', bool(p['pure_black']))
    # Clear per-channel manual overrides so the chosen preset takes effect immediately
    B.ncfg_set('colors', {})
    # Release pinned desk-style accent so islands follow the palette
    if B.json_get(STYLE_FILE, 'accent', 'auto') != 'auto':
        B.json_set(STYLE_FILE, 'accent', 'auto')
    if B.ncfg_get('theme.sync_niri_accent', False):
        mode = 'light' if B.ncfg_get('theme.shell_mode', 'dark') == 'light' else 'dark'
        B.niri_set('edge_color', p[mode]['primary'])
    return True


# ------------------------------------------------------------------ wallpaper color extraction
def extract_accent_from_image(path):
    """Extract a clean, vibrant dominant accent (#rrggbb) from an image using PIL + Oklab."""
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert('RGB')
        im.thumbnail((96, 96), Image.Resampling.BILINEAR)
        pixels = list(im.getdata())
    buckets = {}  # hue_bin -> [weight_sum, r_sum, g_sum, b_sum]
    fallback = [0.0, 0.0, 0.0, 0.0]
    for r, g, b in pixels:
        rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
        mx, mn = max(rf, gf, bf), min(rf, gf, bf)
        sat = (mx - mn) / mx if mx > 0.02 else 0.0
        lum = 0.2126 * rf + 0.7152 * gf + 0.0722 * bf
        fallback[0] += 1.0
        fallback[1] += rf
        fallback[2] += gf
        fallback[3] += bf
        if sat < 0.16 or lum < 0.08 or lum > 0.94:
            continue
        h, chroma = material.hue((rf, gf, bf))
        # Prefer mid-luminance saturated colors (Material You style)
        lum_w = 1.0 - abs(lum - 0.52) * 1.4
        w = (chroma ** 1.35) * max(0.15, lum_w) * (0.4 + sat)
        hb = int(((h + math.pi) / (2 * math.pi)) * 36) % 36
        acc = buckets.get(hb)
        if acc is None:
            buckets[hb] = [w, rf * w, gf * w, bf * w]
        else:
            acc[0] += w
            acc[1] += rf * w
            acc[2] += gf * w
            acc[3] += bf * w
    if buckets:
        best = max(buckets.values(), key=lambda v: v[0])
        rgb = (best[1] / best[0], best[2] / best[0], best[3] / best[0])
        h, c = material.hue(rgb)
        # Ensure pleasant readable chroma
        rgb = material.tone(h, max(0.085, min(0.145, c * 1.15)), 62)
        return material.to_hex(rgb)
    if fallback[0] > 0:
        return material.to_hex((fallback[1] / fallback[0], fallback[2] / fallback[0], fallback[3] / fallback[0]))
    return '#3584e4'


def active_wallpaper_image(path=None):
    """Return the image currently visible on desktop: explicit path, or running Wallpaper Engine preview, or static wallpaper."""
    if path and Path(path).expanduser().is_file():
        return str(Path(path).expanduser()), 'static'
    wid = B.we_current()
    if wid:
        for it in B.we_list():
            if it['id'] == wid and it.get('thumb') and Path(it['thumb']).is_file():
                return it['thumb'], 'we'
    static = B.wall_get()
    if static and Path(static).expanduser().is_file():
        return str(Path(static).expanduser()), 'static'
    return None, None


def extract_wallpaper_palette(path=None):
    """Generate and apply a Material You palette from the currently visible wallpaper (static or Wallpaper Engine preview)."""
    target, _kind = active_wallpaper_image(path)
    if not target:
        return None
    accent_hex = extract_accent_from_image(target)
    rgb = material.from_hex(accent_hex)
    d = material.roles(rgb, True)
    l = material.roles(rgb, False)
    dark_p = _p(
        material.to_hex(d['primary']),
        material.to_hex(d['surface']),
        material.to_hex(d['panel']),
        material.to_hex(d['text']),
        material.to_hex(d['error']),
        material.to_hex(d['button']),
        material.to_hex(d['outline']),
    )
    light_p = _p(
        material.to_hex(l['primary']),
        material.to_hex(l['surface']),
        material.to_hex(l['panel']),
        material.to_hex(l['text']),
        material.to_hex(l['error']),
        material.to_hex(l['button']),
        material.to_hex(l['outline']),
    )
    _write_palette_json(dark_p, light_p)
    B.ncfg_set('theme.palette', 'wallpaper')
    B.ncfg_set('theme.wallpaper_accent', accent_hex)
    if not B.ncfg_get('theme.keep_pure_black', False):
        B.ncfg_set('theme.pure_black_dark', False)
    B.ncfg_set('colors', {})
    if B.json_get(STYLE_FILE, 'accent', 'auto') != 'auto':
        B.json_set(STYLE_FILE, 'accent', 'auto')
    if B.ncfg_get('theme.sync_niri_accent', False):
        mode = 'light' if B.ncfg_get('theme.shell_mode', 'dark') == 'light' else 'dark'
        B.niri_set('edge_color', (light_p if mode == 'light' else dark_p)['primary'])
    return accent_hex


# ------------------------------------------------------------------ custom HEX color overrides
def custom_color_get(key, default=''):
    val = B.ncfg_get('colors.%s' % key, '')
    if isinstance(val, str) and HEX_RE.match(val):
        return val.lower()
    return default


def effective_color(key):
    """What color is currently active for display in ColorPick (override -> palette -> fallback)."""
    ov = custom_color_get(key, '')
    if ov:
        return ov
    mode = 'light' if B.ncfg_get('theme.shell_mode', 'dark') == 'light' else 'dark'
    try:
        data = json.loads(PALETTE_FILE.read_text())
        p = data.get(mode) or data.get('dark') or {}
    except (OSError, ValueError):
        p = {}
    mapping = {'accent': 'primary', 'text': 'on_surface', 'surface': 'surface_container', 'bg': 'surface', 'error': 'error'}
    fb = {'accent': '#3584e4', 'text': '#ffffff' if mode == 'dark' else '#1c1c20',
          'surface': '#000000' if mode == 'dark' else '#ffffff', 'bg': '#000000' if mode == 'dark' else '#fafafa',
          'error': '#ff5c61'}
    if mode == 'dark' and B.ncfg_get('theme.pure_black_dark', True) and key in ('surface', 'bg'):
        return '#000000'
    v = p.get(mapping.get(key, ''))
    return v.lower() if isinstance(v, str) and HEX_RE.match(v) else fb.get(key, '#3584e4')


def custom_color_set(key, value):
    """Set one custom HEX color in settings.json['colors'], or pass ''/'auto'/None to reset it (keeps style.json synced)."""
    cur = dict(B.ncfg_get('colors') or {})
    if not value or value == 'auto':
        cur.pop(key, None)
        ok = B.ncfg_set('colors', cur)
        if key == 'accent':
            B.json_set(STYLE_FILE, 'accent', 'auto')
        return ok
    hx = normalize_hex(value)
    if not hx:
        return False
    cur[key] = hx
    ok = B.ncfg_set('colors', cur)
    if ok and key == 'accent':
        B.json_set(STYLE_FILE, 'accent', hx)
        if B.ncfg_get('theme.sync_niri_accent', False):
            B.niri_set('edge_color', hx)
    return ok


def pick_screen_color():
    """Run niri's native color picker and return '#rrggbb' or None on cancel."""
    rc, out, _ = B.run(['niri', 'msg', '--json', 'pick-color'], timeout=60)
    if rc != 0:
        return None
    try:
        rgb = json.loads(out)['rgb']
        return '#' + ''.join('%02x' % round(max(0.0, min(1.0, float(v))) * 255) for v in rgb)
    except (ValueError, KeyError, TypeError):
        return None


# ------------------------------------------------------------------ system & app dark/light sync
def system_scheme_get():
    rc, out, _ = B.run(['gsettings', 'get', 'org.gnome.desktop.interface', 'color-scheme'])
    if rc == 0 and 'prefer-dark' in out:
        return 'dark'
    if rc == 0 and 'prefer-light' in out:
        return 'light'
    return 'dark' if B.ncfg_get('theme.shell_mode', 'dark') != 'light' else 'light'


def _sync_gtk_ini(path, dark):
    path = Path(path)
    B.snapshot(path)
    cfg = configparser.RawConfigParser(strict=False)
    cfg.optionxform = str
    if path.exists():
        try:
            cfg.read(path, encoding='utf-8')
        except configparser.Error:
            pass
    if not cfg.has_section('Settings'):
        cfg.add_section('Settings')
    cfg.set('Settings', 'gtk-application-prefer-dark-theme', '1' if dark else '0')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        cfg.write(f, space_around_delimiters=False)
    os.replace(tmp, path)


def _sync_qt_conf(path, dark):
    path = Path(path)
    if not path.exists():
        return
    B.snapshot(path)
    cfg = configparser.RawConfigParser(strict=False)
    cfg.optionxform = str
    try:
        cfg.read(path, encoding='utf-8')
    except configparser.Error:
        return
    if not cfg.has_section('Appearance'):
        cfg.add_section('Appearance')
    scheme = 'darker' if dark else 'airy'
    if not cfg.get('Appearance', 'style', fallback=''):
        cfg.set('Appearance', 'style', 'Fusion')
    cfg.set('Appearance', 'custom_palette', 'true')
    # Only touch color_scheme_path if standard qt5ct/qt6ct colors exist
    base = Path('/usr/share/qt6ct/colors' if 'qt6ct' in path.name else '/usr/share/qt5ct/colors')
    cand = base / ('%s.conf' % scheme)
    if cand.exists():
        cfg.set('Appearance', 'color_scheme_path', str(cand))
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        cfg.write(f, space_around_delimiters=False)
    os.replace(tmp, path)


def system_scheme_set(mode, sync_shell=None):
    """Unified dark/light switch ('dark' | 'light'): keeps system apps (gsettings + GTK3/4 + Qt) and Archipel shell in sync."""
    dark = mode == 'dark'
    gval = 'prefer-dark' if dark else 'prefer-light'
    sync_sys = B.ncfg_get('theme.sync_system', True)
    ok_g = True
    if sync_sys:
        ok_g = B.run(['gsettings', 'set', 'org.gnome.desktop.interface', 'color-scheme', gval])[0] == 0
        for ver in ('gtk-3.0', 'gtk-4.0'):
            try:
                _sync_gtk_ini(HOME / '.config' / ver / 'settings.ini', dark)
            except OSError:
                pass
        for qt in ('qt5ct', 'qt6ct'):
            try:
                _sync_qt_conf(HOME / '.config' / qt / ('%s.conf' % qt), dark)
            except OSError:
                pass
    do_shell = True if sync_shell is None else sync_shell
    if do_shell:
        B.ncfg_set('theme.shell_mode', 'dark' if dark else 'light')
        B.json_set(STYLE_FILE, 'mode', 'auto' if sync_sys else ('dark' if dark else 'light'))
    return ok_g or True


STYLE_PART_META = [
    ('bar', '顶栏', '连体玻璃顶栏、工作区卡片堆、纯文字浮板与标尺'),
    ('bar_islands', '顶栏展开浮岛', '时钟、日程、媒体、状态、托盘、工作区面板与 Grok'),
    ('dock', '程序坞 (Dock)', '屏幕底部程序坞与图标悬停提示'),
    ('osd', '音量与亮度弹窗', '按键调节音量/亮度时弹出的胶囊'),
    ('launcher', '启动器', '应用、窗口与文件搜索框'),
    ('switch', '窗口切换器', 'Win + Tab / Alt + Tab 切换面板与条状玻璃'),
    ('notif', '通知弹窗', '新通知气泡、铃铛堆叠与通知中心'),
    ('menu', '菜单与密码框', '电源菜单、右键菜单与管理员认证弹窗'),
]
STYLE_CHOICES = [('auto', '跟随全局'), ('black', '纯色'), ('liquid', '通透液态'), ('material', 'Material')]
STYLE_LABELS = dict(STYLE_CHOICES)


def part_style_get(part):
    parts = B.json_get(STYLE_FILE, 'parts', None)
    if isinstance(parts, dict):
        v = parts.get(part)
        if v == 'glass':
            return 'liquid'
        if v in ('black', 'liquid', 'material'):
            return v
    return 'auto'


def part_style_set(part, value):
    parts = B.json_get(STYLE_FILE, 'parts', None)
    parts = dict(parts) if isinstance(parts, dict) else {}
    if value in ('black', 'liquid', 'material'):
        parts[part] = value
    else:
        parts.pop(part, None)
    ok = B.json_set(STYLE_FILE, 'parts', parts)
    if part == 'bar' and ok:
        eff = value if value in ('black', 'liquid', 'material') else B.json_get(STYLE_FILE, 'style', 'black')
        B.ncfg_set('bar.default.capsule_opacity', .5 if eff == 'liquid' else 1.0)
    return ok


def part_style_reset_all():
    return B.json_set(STYLE_FILE, 'parts', {})


def any_liquid_style():
    if B.json_get(STYLE_FILE, 'style', 'black') in ('liquid', 'glass'):
        return True
    parts = B.json_get(STYLE_FILE, 'parts', None)
    return isinstance(parts, dict) and any(v in ('liquid', 'glass') for v in parts.values())


def part_style_badges():
    parts = B.json_get(STYLE_FILE, 'parts', None)
    if not isinstance(parts, dict):
        return ['全部跟随全局']
    names = dict((k, n) for k, n, _ in STYLE_PART_META)
    out = []
    for k, _, _ in STYLE_PART_META:
        v = parts.get(k)
        if v == 'glass':
            v = 'liquid'
        if v in ('black', 'liquid', 'material'):
            out.append('%s: %s' % (names[k].split(' (')[0], STYLE_LABELS[v]))
    return out[:3] + (['+%d 项' % (len(out) - 3)] if len(out) > 3 else []) if out else ['全部跟随全局']
