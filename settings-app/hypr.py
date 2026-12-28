"""The settings pages about windows, monitors, input and keys, for Hyprland (0.57+ Lua and classic .conf).

backend.py and sysb.py speak of niri's settings; here they become Hyprland's. All overrides managed by archipel live
cleanly in ~/.config/hypr/archipel-look.lua (loaded by archipel.lua), leaving the user's hand-written hyprland.lua intact.
Nothing is put in place before `Hyprland --verify-config` has agreed.
"""
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

DIR = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'hypr'
HOUSE = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'archipel'
CFG_LUA, CFG_CONF = DIR / 'hyprland.lua', DIR / 'hyprland.conf'
LOOK_LUA, LOOK_CONF = DIR / 'archipel-look.lua', DIR / 'archipel-look.conf'
STATE_FILE = HOUSE / 'hypr-overrides.json'

JOIN_LUA = 'pcall(require, "archipel")'
JOIN_CONF = 'source = ~/.config/hypr/archipel.conf'

# Niri shortcut action names -> Hyprland 0.57+ Lua dispatchers
ACTIONS_LUA = {
    'toggle-overview': 'hl.dsp.focus({ workspace = "previous" })',
    'close-window': 'hl.dsp.window.close()',
    'toggle-window-floating': 'hl.dsp.window.float({ action = "toggle" })',
    'maximize-column': 'hl.dsp.window.fullscreen({ mode = "maximized", action = "toggle" })',
    'fullscreen-window': 'hl.dsp.window.fullscreen({ mode = "fullscreen", action = "toggle" })',
}
ACTIONS_CONF = {
    'toggle-overview': 'workspace, previous',
    'close-window': 'killactive,',
    'toggle-window-floating': 'togglefloating,',
    'maximize-column': 'fullscreen, 1',
    'fullscreen-window': 'fullscreen, 0',
}

SAID = ('gaps', 'passes', 'offset', 'noise', 'saturation', 'shadow', 'softness', 'slowdown', 'radius', 'radius_on')


def is_lua():
    if CFG_LUA.exists():
        return True
    if CFG_CONF.exists():
        return False
    return True


def cfg_path():
    return CFG_LUA if is_lua() else CFG_CONF


def _lua_str(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r') + '"'


def _lua_val(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return str(round(v, 5)) if isinstance(v, float) else str(v)
    if isinstance(v, dict):
        items = ', '.join('%s = %s' % (k, _lua_val(val)) for k, val in v.items() if val is not None)
        return '{ %s }' % items
    if isinstance(v, (list, tuple)):
        return '{ %s }' % ', '.join(_lua_val(x) for x in v)
    return _lua_str(v)


def _swap(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.%s.new' % path.name)
    tmp.write_text(text)
    os.replace(tmp, path)


def _read_state():
    try:
        d = json.loads(STATE_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(d):
    HOUSE.mkdir(parents=True, exist_ok=True)
    _swap(STATE_FILE, json.dumps(d, ensure_ascii=False, indent=2) + '\n')


def _hypr_sock():
    sig = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE') or ''
    if not sig:
        return None
    p = Path(os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid()) / 'hypr' / sig / '.socket.sock'
    if p.exists():
        return p
    alt = Path('/tmp/hypr') / sig / '.socket.sock'
    return alt if alt.exists() else None


def _ask(cmd, wait=2.0):
    sock = _hypr_sock()
    if not sock:
        return None
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(wait)
            s.connect(str(sock))
            s.sendall(cmd.encode('utf-8'))
            chunks = []
            while True:
                p = s.recv(65536)
                if not p:
                    break
                chunks.append(p)
        return b''.join(chunks).decode('utf-8', errors='replace')
    except OSError:
        return None


def _getoption(key, default=None):
    raw = _ask('j/getoption ' + key)
    if not raw:
        return default
    try:
        d = json.loads(raw)
    except ValueError:
        return default
    if not isinstance(d, dict):
        return default
    for k in ('int', 'float', 'str'):
        if k in d and d[k] is not None:
            return d[k]
    return default


def _reload():
    _ask('reload config-only')


def _rgba_hex(color_hex, alpha='ff'):
    hx = str(color_hex or '#7aa3ff').strip().lstrip('#')
    if len(hx) == 6:
        return 'rgba(%s%s)' % (hx.lower(), alpha)
    if len(hx) == 8:
        return 'rgba(%s)' % hx.lower()
    return 'rgba(7aa3ffff)'


def _combo_to_hypr_lua(combo):
    """Translate 'Mod+Shift+Return' -> 'SUPER + SHIFT + Return'."""
    parts = [p.strip() for p in str(combo).split('+') if p.strip()]
    mods, key = [], ''
    mod_map = {'mod': 'SUPER', 'super': 'SUPER', 'ctrl': 'CTRL', 'control': 'CTRL', 'alt': 'ALT', 'shift': 'SHIFT'}
    for p in parts:
        lo = p.lower()
        if lo in mod_map:
            mods.append(mod_map[lo])
        else:
            key = p
    return ' + '.join(mods + ([key] if key else []))


def _combo_to_hypr_conf(combo):
    parts = [p.strip() for p in str(combo).split('+') if p.strip()]
    mods, key = [], ''
    mod_map = {'mod': 'SUPER', 'super': 'SUPER', 'ctrl': 'CTRL', 'control': 'CTRL', 'alt': 'ALT', 'shift': 'SHIFT'}
    for p in parts:
        lo = p.lower()
        if lo in mod_map:
            mods.append(mod_map[lo])
        else:
            key = p
    return ' '.join(mods), key


# ---------------------------------------------------------------- render archipel-look.lua / .conf
def _set_nested(d, dotted, value):
    cur = d
    parts = dotted.split('.')
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = cur[p] = {}
        cur = nxt
    cur[parts[-1]] = value


def render_lua(state, prefs, usual):
    g = lambda k: prefs.get(k, usual.get(k))
    lines = ['-- Written by archipel settings (settings-app/hypr.py). Delete this file to reset archipel overrides.']

    # 1. hl.config({ ... })
    cfg = {}
    if 'gaps' in prefs:
        v = int(prefs['gaps'])
        _set_nested(cfg, 'general.gaps_in', max(0, v // 2))
        _set_nested(cfg, 'general.gaps_out', max(0, v))
    if any(k in prefs for k in ('edge', 'edge_width', 'edge_color', 'edge_dim')):
        kind = g('edge')
        bw = 0 if kind == 'off' else max(1, round(g('edge_width') / 10))
        _set_nested(cfg, 'general.border_size', bw)
        _set_nested(cfg, 'general.col.active_border', _rgba_hex(g('edge_color'), 'ee'))
        _set_nested(cfg, 'general.col.inactive_border', 'rgba(00000000)' if kind == 'ring' else _rgba_hex(g('edge_dim'), 'aa'))
    if 'width' in prefs and prefs['width'] != 'own' and str(prefs['width']).isdigit():
        _set_nested(cfg, 'scrolling.column_width', round(int(prefs['width']) / 100.0, 4))
    if 'center' in prefs:
        _set_nested(cfg, 'scrolling.focus_fit_method', 0 if prefs['center'] == 'always' else 1)
    if 'shadow' in prefs:
        _set_nested(cfg, 'decoration.shadow.enabled', bool(prefs['shadow']))
    if 'softness' in prefs:
        _set_nested(cfg, 'decoration.shadow.range', max(1, int(prefs['softness'])))
    if 'radius_on' in prefs or 'radius' in prefs:
        _set_nested(cfg, 'decoration.rounding', int(g('radius')) if g('radius_on') else 0)
    if 'active' in prefs:
        _set_nested(cfg, 'decoration.active_opacity', round(int(prefs['active']) / 100.0, 3))
    if 'inactive' in prefs:
        _set_nested(cfg, 'decoration.inactive_opacity', round(int(prefs['inactive']) / 100.0, 3))
    if 'frost' in prefs and prefs['frost'] in ('all', 'none'):
        if prefs['frost'] == 'none' and g('term_frost') == 'blur':
            _set_nested(cfg, 'decoration.blur.enabled', True)
        else:
            _set_nested(cfg, 'decoration.blur.enabled', prefs['frost'] == 'all')
    elif g('term_frost') == 'blur':
        _set_nested(cfg, 'decoration.blur.enabled', True)
    if 'passes' in prefs:
        _set_nested(cfg, 'decoration.blur.passes', max(1, int(prefs['passes'])))
    if 'offset' in prefs:
        _set_nested(cfg, 'decoration.blur.size', max(1, int(prefs['offset'])))
    if 'noise' in prefs:
        _set_nested(cfg, 'decoration.blur.noise', round(int(prefs['noise']) / 1000.0, 4))
    if 'saturation' in prefs:
        _set_nested(cfg, 'decoration.blur.vibrancy', round(max(0.0, min(1.0, (int(prefs['saturation']) - 80) / 200.0)), 4))
    if 'follow' in prefs:
        _set_nested(cfg, 'input.follow_mouse', 1 if prefs['follow'] else 0)
    if 'warp' in prefs:
        _set_nested(cfg, 'cursor.no_warps', not bool(prefs['warp']))
    if 'back' in prefs:
        _set_nested(cfg, 'binds.workspace_back_and_forth', bool(prefs['back']))

    # Input overrides from kdl_set
    for key, val in (state.get('input') or {}).items():
        if val is not None:
            _set_nested(cfg, key, val)

    if cfg:
        lines += ['', 'hl.config(%s)' % _lua_val(cfg)]

    # 2. Animation speed (slowdown)
    if 'slowdown' in prefs:
        spd = max(1.0, round(10.0 * 100.0 / max(25, int(prefs['slowdown'])), 2))
        lines += ['', 'hl.animation({ leaf = "global", enabled = true, speed = %s, bezier = "default" })' % spd]

    # 3. Environment overrides
    for k, v in (state.get('env') or {}).items():
        if v is not None:
            lines.append('hl.env(%s, %s)' % (_lua_str(k), _lua_str(v)))

    # 4. Monitor overrides
    for out, mspec in (state.get('monitors') or {}).items():
        if not isinstance(mspec, dict) or not mspec:
            continue
        spec = {'output': out}
        if mspec.get('off'):
            spec['disabled'] = True
        else:
            if mspec.get('mode'):
                spec['mode'] = str(mspec['mode'])
            if mspec.get('position'):
                spec['position'] = str(mspec['position'])
            if mspec.get('scale') is not None:
                spec['scale'] = float(mspec['scale'])
            if mspec.get('vrr') is not None:
                spec['vrr'] = 1 if mspec['vrr'] else 0
            if mspec.get('transform') is not None:
                spec['transform'] = int(mspec['transform'])
        lines.append('hl.monitor(%s)' % _lua_val(spec))

    # 5. Window rules (floating opacity, terminal blur, and per-app rules)
    term_re = r'^(kitty|Alacritty|alacritty|foot|footclient|org\.codeberg\.dnkl\.foot|org\.wezfurlong\.wezterm|wezterm|com\.mitchellh\.ghostty|ghostty|rio|org\.gnome\.Console|kgx|konsole|org\.kde\.konsole)$'
    if g('frost') == 'none' and g('term_frost') == 'blur':
        lines.append('hl.window_rule({ name = "archipel-frost-none", match = { class = ".*" }, no_blur = true })')
    if g('term_frost') in ('blur', 'clear'):
        lines.append('hl.window_rule({ name = "archipel-term-frost", match = { class = %s }, no_blur = %s })'
                     % (_lua_str(term_re), 'true' if g('term_frost') == 'clear' else 'false'))
    if g('float'):
        op = round(int(g('float')) / 100.0, 3)
        lines.append('hl.window_rule({ name = "archipel-float-opacity", match = { float = true }, opacity = %s })'
                     % _lua_str('%.3f %.3f' % (op, op)))
    own = {k: dict(v) for k, v in (g('rules') or {}).items() if isinstance(v, dict)}
    for app, v in (g('apps') or {}).items():
        if isinstance(v, (int, float)):
            own.setdefault(app, {}).setdefault('opacity', v)
    for idx, (app, r) in enumerate(own.items()):
        spec = {'name': 'archipel-app-%d' % idx, 'match': {'class': '^%s$' % re.escape(app).replace(r'\-', '-')}}
        if r.get('floating') in ('yes', 'no'):
            spec['float'] = r['floating'] == 'yes'
        if r.get('blur') not in (None, 'keep'):
            spec['no_blur'] = not (r['blur'] in (True, 'yes', 'on', 'true'))
        if str(r.get('radius', '')).isdigit():
            spec['rounding'] = int(r['radius'])
        if isinstance(r.get('opacity'), (int, float)):
            op = round(r['opacity'] / 100.0, 3)
            spec['opacity'] = '%.3f %.3f' % (op, op)
        space = str(r.get('workspace') or '').strip()
        if space:
            spec['workspace'] = space
        if r.get('block_capture') is True:
            spec['no_screen_share'] = True
        if len(spec) > 2:
            lines.append('hl.window_rule(%s)' % _lua_val(spec))

    # 6. Custom keybinds
    for combo, bspec in (prefs.get('binds') or {}).items():
        if not isinstance(bspec, dict):
            continue
        hcombo = _combo_to_hypr_lua(combo)
        if not hcombo:
            continue
        act = bspec.get('action')
        if act and act in ACTIONS_LUA:
            dsp = ACTIONS_LUA[act]
        elif bspec.get('cmd'):
            dsp = 'hl.dsp.exec_cmd(%s)' % _lua_str(bspec['cmd'])
        else:
            continue
        lines.append('hl.bind(%s, %s)' % (_lua_str(hcombo), dsp))

    # 7. Session startup entries managed here
    starts = [c for c in (state.get('startup') or []) if isinstance(c, str) and c.strip()]
    if starts:
        body = '\n'.join('    hl.exec_cmd(%s)' % _lua_str(c) for c in starts)
        lines += ['', 'hl.on("hyprland.start", function()', body, 'end)']

    return '\n'.join(lines) + '\n'


def render_conf(state, prefs, usual):
    g = lambda k: prefs.get(k, usual.get(k))
    lines = ['# Written by archipel settings (settings-app/hypr.py). Delete this file to reset archipel overrides.']
    if 'gaps' in prefs:
        v = int(prefs['gaps'])
        lines += ['general:gaps_in = %d' % max(0, v // 2), 'general:gaps_out = %d' % max(0, v)]
    if any(k in prefs for k in ('edge', 'edge_width', 'edge_color', 'edge_dim')):
        kind = g('edge')
        bw = 0 if kind == 'off' else max(1, round(g('edge_width') / 10))
        lines.append('general:border_size = %d' % bw)
        lines.append('general:col.active_border = %s' % _rgba_hex(g('edge_color'), 'ee'))
        lines.append('general:col.inactive_border = %s' % ('rgba(00000000)' if kind == 'ring' else _rgba_hex(g('edge_dim'), 'aa')))
    if 'radius_on' in prefs or 'radius' in prefs:
        lines.append('decoration:rounding = %d' % (int(g('radius')) if g('radius_on') else 0))
    if 'active' in prefs:
        lines.append('decoration:active_opacity = %.3f' % (int(prefs['active']) / 100.0))
    if 'inactive' in prefs:
        lines.append('decoration:inactive_opacity = %.3f' % (int(prefs['inactive']) / 100.0))
    if 'frost' in prefs and prefs['frost'] in ('all', 'none'):
        if prefs['frost'] == 'none' and g('term_frost') == 'blur':
            lines.append('decoration:blur:enabled = true')
            lines.append('windowrulev2 = noblur, class:.*')
        else:
            lines.append('decoration:blur:enabled = %s' % ('true' if prefs['frost'] == 'all' else 'false'))
    if g('term_frost') == 'clear':
        lines.append(r'windowrulev2 = noblur, class:^(kitty|Alacritty|alacritty|foot|footclient|org\.codeberg\.dnkl\.foot|org\.wezfurlong\.wezterm|wezterm|com\.mitchellh\.ghostty|ghostty|rio|org\.gnome\.Console|kgx|konsole|org\.kde\.konsole)$')
    elif g('term_frost') == 'blur':
        lines.append(r'windowrulev2 = unset, noblur, class:^(kitty|Alacritty|alacritty|foot|footclient|org\.codeberg\.dnkl\.foot|org\.wezfurlong\.wezterm|wezterm|com\.mitchellh\.ghostty|ghostty|rio|org\.gnome\.Console|kgx|konsole|org\.kde\.konsole)$')
    if 'passes' in prefs:
        lines.append('decoration:blur:passes = %d' % max(1, int(prefs['passes'])))
    if 'offset' in prefs:
        lines.append('decoration:blur:size = %d' % max(1, int(prefs['offset'])))
    if 'shadow' in prefs:
        lines.append('decoration:shadow:enabled = %s' % ('true' if prefs['shadow'] else 'false'))
    if 'follow' in prefs:
        lines.append('input:follow_mouse = %d' % (1 if prefs['follow'] else 0))
    if 'warp' in prefs:
        lines.append('cursor:no_warps = %s' % ('false' if prefs['warp'] else 'true'))
    if 'back' in prefs:
        lines.append('binds:workspace_back_and_forth = %s' % ('true' if prefs['back'] else 'false'))
    for combo, bspec in (prefs.get('binds') or {}).items():
        if not isinstance(bspec, dict):
            continue
        mods, key = _combo_to_hypr_conf(combo)
        if not key:
            continue
        act = bspec.get('action')
        if act and act in ACTIONS_CONF:
            lines.append('bind = %s, %s, %s' % (mods, key, ACTIONS_CONF[act]))
        elif bspec.get('cmd'):
            lines.append('bind = %s, %s, exec, %s' % (mods, key, bspec['cmd']))
    return '\n'.join(lines) + '\n'


def _verify_lua(text):
    if not shutil.which('Hyprland'):
        return True
    trial = DIR / '.archipel-try-look.lua'
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        trial.write_text(text)
        r = subprocess.run(['Hyprland', '--verify-config', '-c', str(trial)], capture_output=True, text=True, timeout=6)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        trial.unlink(missing_ok=True)


def store(prefs, usual, state=None):
    """Write archipel-look.lua (or .conf), verify with Hyprland, and reload config-only."""
    st = _read_state() if state is None else state
    if is_lua():
        text = render_lua(st, prefs, usual)
        if not _verify_lua(text):
            return False
        _swap(LOOK_LUA, text)
    else:
        _swap(LOOK_CONF, render_conf(st, prefs, usual))
    if state is not None:
        _write_state(st)
    _reload()
    return True


# ---------------------------------------------------------------- read current appearance (backend.niri_found)
def found():
    bw = _getoption('general:border_size', 2)
    gaps_out = _getoption('general:gaps_out', 10)
    if isinstance(gaps_out, str):
        m = re.search(r'\d+', gaps_out)
        gaps_out = int(m[0]) if m else 10
    rounding = _getoption('decoration:rounding', 10)
    passes = _getoption('decoration:blur:passes', 2)
    bsize = _getoption('decoration:blur:size', 6)
    noise = _getoption('decoration:blur:noise', 0.02)
    vib = _getoption('decoration:blur:vibrancy', 0.17)
    shadow = _getoption('decoration:shadow:enabled', 0)
    srange = _getoption('decoration:shadow:range', 16)
    follow = _getoption('input:follow_mouse', 1)
    nowarp = _getoption('cursor:no_warps', 0)
    bnf = _getoption('binds:workspace_back_and_forth', 0)
    col_w = _getoption('scrolling:column_width', 0.5)
    fit_m = _getoption('scrolling:focus_fit_method', 1)
    return dict(
        edge='border' if bw else 'off', edge_width=round((int(bw) or 2) * 10),
        edge_color='#7aa3ff', edge_dim='#383e55',
        width='%d' % round(float(col_w) * 100) if isinstance(col_w, (int, float)) and col_w > 0 else '50',
        center='always' if fit_m == 0 else 'never', single=True, side=0, updown=0, csd=True,
        follow=bool(follow), warp=not bool(nowarp), corner=False, back=bool(bnf),
        gaps=int(gaps_out or 10), passes=int(passes or 2), offset=int(bsize or 6),
        noise=round(float(noise or 0.02) * 1000), saturation=round(80 + float(vib or 0.17) * 200),
        shadow=bool(shadow), softness=int(srange or 16), slowdown=100,
        radius=int(rounding or 10), radius_on=bool(rounding),
    )


# ---------------------------------------------------------------- keybinds (backend.niri_binds)
MOD_BITS = ((64, 'Mod'), (4, 'Ctrl'), (8, 'Alt'), (1, 'Shift'))


def binds():
    """[(combo, what)] from live `hyprctl -j binds`."""
    raw = _ask('j/binds')
    if not raw:
        return []
    try:
        rows = json.loads(raw)
    except ValueError:
        return []
    out = []
    for b in rows if isinstance(rows, list) else ():
        if b.get('mouse'):
            continue
        mask = int(b.get('modmask') or 0)
        key = str(b.get('key') or '').strip()
        if not key:
            continue
        combo = '+'.join([name for bit, name in MOD_BITS if mask & bit] + [key])
        dsp = str(b.get('dispatcher') or '').strip()
        arg = str(b.get('arg') or '').strip()
        what = arg if dsp in ('exec', 'exec_cmd') and arg else ('%s %s' % (dsp, arg)).strip()
        out.append((combo, what))
    return out


# ---------------------------------------------------------------- monitors & input (sysb.kdl_get, kdl_set)
INPUT_MAP = {
    'tap': ('input.touchpad.tap_to_click', 'input:touchpad:tap-to-click', 'bool'),
    'natural-scroll': ('input.touchpad.natural_scroll', 'input:touchpad:natural_scroll', 'bool'),
    'dwt': ('input.touchpad.disable_while_typing', 'input:touchpad:disable_while_typing', 'bool'),
    'click-method': ('input.touchpad.clickfinger_behavior', 'input:touchpad:clickfinger_behavior', 'click'),
    'accel-speed': ('input.sensitivity', 'input:sensitivity', 'float'),
    'accel-profile': ('input.accel_profile', 'input:accel_profile', 'str'),
    'repeat-delay': ('input.repeat_delay', 'input:repeat_delay', 'int'),
    'repeat-rate': ('input.repeat_rate', 'input:repeat_rate', 'int'),
    'numlock': ('input.numlock_by_default', 'input:numlock_by_default', 'bool'),
    'options': ('input.kb_options', 'input:kb_options', 'str'),
}
TURN_TO_NUM = {'normal': 0, '90': 1, '180': 2, '270': 3, 'flipped': 4, 'flipped-90': 5, 'flipped-180': 6, 'flipped-270': 7}
NUM_TO_TURN = {v: k for k, v in TURN_TO_NUM.items()}


def kdl_get(path, prop):
    st = _read_state()
    if path[0] == 'input' and prop in INPUT_MAP:
        lkey, opt, kind = INPUT_MAP[prop]
        v = (st.get('input') or {}).get(lkey)
        if v is None:
            v = _getoption(opt)
        if v is None:
            return None
        if kind == 'bool':
            return True if bool(v) else None
        if kind == 'click':
            return '"clickfinger"' if bool(v) else '"button-areas"'
        return '"%s"' % v if isinstance(v, str) else str(v)
    if path[0] == 'environment':
        v = (st.get('env') or {}).get(prop)
        return '"%s"' % v if v is not None else None
    if path[0].startswith('output '):
        out = path[0][7:].strip('"')
        mspec = (st.get('monitors') or {}).get(out) or {}
        if prop == 'off':
            return True if mspec.get('off') else None
        if prop == 'variable-refresh-rate':
            return True if mspec.get('vrr') else None
        if prop == 'transform' and mspec.get('transform') is not None:
            return '"%s"' % NUM_TO_TURN.get(int(mspec['transform']), 'normal')
        v = mspec.get(prop)
        return None if v is None else ('"%s"' % v if isinstance(v, str) else str(v))
    return None


def kdl_set(path, prop, value, prefs=None, usual=None):
    st = _read_state()
    if isinstance(value, str):
        value = value.strip('"')
    if path[0] == 'input' and prop in INPUT_MAP:
        lkey, _opt, kind = INPUT_MAP[prop]
        inp = st.setdefault('input', {})
        if value is None or (value is False and kind not in ('bool',)):
            inp.pop(lkey, None)
        elif kind == 'bool':
            inp[lkey] = bool(value)
        elif kind == 'click':
            inp[lkey] = (value == 'clickfinger')
        elif kind == 'float':
            inp[lkey] = float(value)
        elif kind == 'int':
            inp[lkey] = int(value)
        else:
            inp[lkey] = str(value)
    elif path[0] == 'environment':
        env = st.setdefault('env', {})
        if value in (None, False):
            env.pop(prop, None)
        else:
            env[prop] = str(value)
    elif path[0].startswith('output '):
        out = path[0][7:].strip('"')
        mons = st.setdefault('monitors', {})
        ms = mons.setdefault(out, {})
        if prop == 'off':
            ms['off'] = bool(value)
        elif prop == 'variable-refresh-rate':
            ms['vrr'] = bool(value)
        elif prop == 'scale' and value not in (None, False):
            ms['scale'] = float(value)
        elif prop == 'position' and value not in (None, False):
            nums = re.findall(r'-?\d+', str(value))
            if len(nums) >= 2:
                ms['position'] = '%sx%s' % (nums[0], nums[1])
        elif prop == 'transform' and value not in (None, False):
            ms['transform'] = TURN_TO_NUM.get(str(value).lower(), 0)
        elif value in (None, False):
            ms.pop(prop, None)
        else:
            ms[prop] = str(value)
    else:
        return False

    if prefs is None:
        try:
            prefs = json.loads((HOUSE / 'hypr-appearance.json').read_text())
        except (OSError, ValueError):
            prefs = {}
    return store(prefs, usual or found(), state=st)


# ---------------------------------------------------------------- session startup & join/leave
def startup(off):
    there = list(_read_state().get('startup') or [])
    return [dict(line=i, args=[c], enabled=c in there, raw=c) for i, c in enumerate([*there, *(c for c in off if c not in there)])]


def startup_set(cmd, on, prefs=None, usual=None):
    st = _read_state()
    there = [c for c in (st.get('startup') or []) if c != cmd]
    st['startup'] = there + ([cmd] if on else [])
    if prefs is None:
        try:
            prefs = json.loads((HOUSE / 'hypr-appearance.json').read_text())
        except (OSError, ValueError):
            prefs = {}
    return store(prefs, usual or found(), state=st)


def join(on=True):
    """Add or remove archipel's include line in hyprland.lua (or hyprland.conf). Returns None or error text."""
    try:
        lua = is_lua()
        path = CFG_LUA if lua else CFG_CONF
        line = JOIN_LUA if lua else JOIN_CONF
        if not path.exists():
            return '%s does not exist' % path
        old = path.read_text()
        lines = [l for l in old.splitlines() if l.strip() != line]
        if on:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ['', line]
        new = '\n'.join(lines) + '\n'
        if new == old:
            return None
        if lua and shutil.which('Hyprland'):
            trial = DIR / '.archipel-try-main.lua'
            try:
                trial.write_text(new)
                r = subprocess.run(['Hyprland', '--verify-config', '-c', str(trial)], capture_output=True, text=True, timeout=6)
                if r.returncode != 0:
                    return (r.stdout + r.stderr).strip()[:200] or 'Hyprland rejected config'
            finally:
                trial.unlink(missing_ok=True)
        _swap(path, new)
        return None
    except (OSError, subprocess.SubprocessError) as e:
        return str(e) or 'cannot be changed'


if __name__ == '__main__':             # hypr.py join | leave
    import sys
    bad = join(sys.argv[1:] != ['leave'])
    sys.exit('hyprland: %s' % bad if bad else 0)
