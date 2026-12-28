"""The settings pages about windows, monitors and keys, for Umbriel.

backend.py and sysb.py speak of niri's settings; here they become Umbriel's. Single values are changed in the user's
~/.config/umbriel/config.toml, line by line, because it wins over what it includes; what is a list of rules goes to
archipel-look.toml beside it. Nothing is put in place before `umbriel config validate` has agreed.
"""
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

DIR = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'umbriel'
CFG, LOOK = DIR / 'config.toml', DIR / 'archipel-look.toml'
ACTIONS = {'toggle-overview': 'overview-toggle', 'close-window': 'window-close', 'toggle-window-floating': 'window-toggle-floating',
           'maximize-column': 'window-toggle-maximize', 'fullscreen-window': 'window-toggle-fullscreen'}


# ---------------------------------------------------------------- TOML, line by line
def word(v):
    """A value as TOML writes it."""
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, float):
        return repr(round(v, 5))
    if isinstance(v, (list, tuple)):
        return '[%s]' % ', '.join(word(x) for x in v)
    if isinstance(v, dict):
        return '{ %s }' % ', '.join('%s = %s' % (name(k), word(x)) for k, x in v.items())
    return json.dumps(v, ensure_ascii=False)               # numbers, and texts: JSON's escapes are TOML's too


def name(k):
    return k if re.fullmatch(r'[A-Za-z0-9_-]+', k) else json.dumps(k, ensure_ascii=False)


def _head(line):
    m = re.match(r'\s*\[(?!\[)(.+?)\]\s*(#.*)?$', line)
    return [a or b or c for a, b, c in re.findall(r'"([^"]*)"|\'([^\']*)\'|([A-Za-z0-9_-]+)', m[1])] if m else None


def get(data, path, default=None):
    for k in path:
        if not isinstance(data, dict) or k not in data:
            return default
        data = data[k]
    return data


def put(text, path, value):
    """The text with that one value changed (None: taken out). ValueError if it is written in a way that this does not know."""
    before = tomllib.loads(text)
    if get(before, path) == value:
        return text
    lines, table, key = text.split('\n'), list(path[:-1]), path[-1]
    start = next((i for i, l in enumerate(lines) if _head(l) == table), None)
    at = None
    if start is not None:
        end = next((i for i in range(start + 1, len(lines)) if re.match(r'\s*\[', lines[i]) and _is_head(lines, start, i)), len(lines))
        want = re.compile(r'\s*(?:%s|"%s"|\'%s\')\s*=' % ((re.escape(key),) * 3))
        at = next((i for i in range(start + 1, end) if want.match(lines[i])), None)
    new = '%s = %s' % (name(key), word(value))
    if at is not None:
        last = at + 1                                      # a list may go on over several lines
        while last <= end:
            try:
                tomllib.loads('\n'.join(lines[at:last]))
                break
            except tomllib.TOMLDecodeError:
                last += 1
        lines[at:last] = [] if value is None else [new]
    elif value is not None and start is not None:
        i = end
        while i > start + 1 and (not lines[i - 1].strip() or lines[i - 1].lstrip().startswith('#')):
            i -= 1
        lines.insert(i, new)
    elif value is not None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ['', '[%s]' % '.'.join(name(k) for k in table), new, '']
    out = '\n'.join(lines)
    if get(tomllib.loads(out), path) != (round(value, 5) if isinstance(value, float) else list(value) if isinstance(value, tuple) else value):
        raise ValueError('.'.join(path))
    return out


def _is_head(lines, start, i):
    """Is line i the head of a table, or does a list of the table before begin so?"""
    try:
        tomllib.loads('\n'.join(lines[start:i]))
        return True
    except tomllib.TOMLDecodeError:
        return False


def read():
    try:
        return tomllib.loads(CFG.read_text())
    except (OSError, ValueError):
        return {}


def value(path, default=None):
    return get(read(), path, default)


def _swap(path, text):
    tmp = path.with_name('.%s.new' % path.name)
    tmp.write_text(text)
    os.replace(tmp, path)


def store(changes, look=None):
    """Put these values, [(path, value)], into config.toml, and `look` into the file of rules; only if Umbriel agrees."""
    try:
        old = CFG.read_text()
        text = old
        for path, v in changes:
            text = put(text, path, v)
        files = get(tomllib.loads(text), ('include', 'optional', 'files'), [])
        if look is not None and LOOK.name not in files:
            text = put(text, ('include', 'optional', 'files'), [*files, LOOK.name])
        trial, rules = DIR / '.archipel-try.toml', DIR / '.archipel-try-look.toml'
        try:
            trial.write_text(text.replace('"%s"' % LOOK.name, '"%s"' % rules.name) if look is not None else text)
            if look is not None:
                rules.write_text(look)
            ok = subprocess.run(['umbriel', 'config', 'validate', '-c', str(trial)], capture_output=True, timeout=6).returncode == 0
        finally:
            trial.unlink(missing_ok=True)
            rules.unlink(missing_ok=True)
        if not ok:
            return False
        if look is not None and (not LOOK.exists() or LOOK.read_text() != look):
            _swap(LOOK, look)
        if text != old:
            _swap(CFG, text)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- how windows look (backend.niri_…)
def found():
    """What the configuration says about the things in backend.NIRI_FOUND."""
    d = read()
    g = lambda path, usual: get(d, path.split('.'), usual)
    wide = g('layout.scrolling.default_extent_fraction', None)
    border = g('appearance.border_width', 2)
    return dict(edge='border' if border else 'off', edge_width=round((border or 2) * 10), edge_color=g('colors.border.focused', '#7aa3ff')[:7],
                edge_dim=g('colors.border.unfocused', '#292933')[:7], width='own' if wide is None else '%d' % round(wide * 100),
                center=g('layout.scrolling.center_focused', 'never').replace('_', '-'), single=g('layout.scrolling.center_underfull_strip', True),
                side=g('layout.struts.left', 0), updown=g('layout.struts.bottom', 0), csd=g('appearance.prefer_no_csd', True),
                follow=g('input.focus.follows_mouse', 'off') != 'off', warp=g('input.cursor.follows_focus', False),
                corner=g('hot_corners.top_left.enabled', False), back=g('workspaces.back_and_forth', False), gaps=g('layout.gap', 8), passes=g('appearance.blur.passes', 2), offset=g('appearance.blur.radius', 5),
                noise=round(g('appearance.blur.noise', .02) * 1000), saturation=round(g('appearance.blur.saturation', 1.1) * 100), shadow=g('appearance.shadow.enabled', True),
                softness=g('appearance.shadow.softness', 10), slowdown=round(g('animation.duration_ms', 250) / 2.5), radius=g('appearance.corner_radius', 10), radius_on=True)


# the things that niri_get() otherwise has a usual value of its own for
SAID = ('gaps', 'passes', 'offset', 'noise', 'saturation', 'shadow', 'softness', 'slowdown', 'radius', 'radius_on')


def values(prefs, changed, usual):
    """The single values in config.toml that belong to what has been changed."""
    g = lambda k: prefs.get(k, usual.get(k))
    out = []
    add = lambda path, v: out.append((path.split('.'), v))
    for k in changed:
        v = prefs.get(k)                                   # None: forgotten, so Umbriel's own again
        none = v is None
        if k == 'gaps':
            add('layout.gap', v)
        elif k in ('edge', 'edge_width', 'edge_color', 'edge_dim'):
            kind, none = g('edge'), all(prefs.get(n) is None for n in ('edge', 'edge_width', 'edge_color', 'edge_dim'))
            add('appearance.border_width', None if none else 0 if kind == 'off' else max(1, round(g('edge_width') / 10)))
            add('colors.border.focused', None if none else g('edge_color').upper() + 'FF')
            add('colors.border.unfocused', None if none else '#00000000' if kind == 'ring' else g('edge_dim').upper() + 'FF')
        elif k == 'width':
            add('layout.scrolling.default_extent_fraction', None if none or v == 'own' else int(v) / 100)
        elif k == 'center':
            add('layout.scrolling.center_focused', None if none else v.replace('-', '_'))
        elif k == 'single':
            add('layout.scrolling.center_underfull_strip', v)
        elif k == 'side':
            add('layout.struts.left', v)
            add('layout.struts.right', v)
        elif k == 'updown':
            add('layout.struts.bottom', v)
        elif k == 'shadow':
            add('appearance.shadow.enabled', None if none else bool(v))
        elif k == 'softness':
            add('appearance.shadow.softness', v)
        elif k in ('radius_on', 'radius'):
            add('appearance.corner_radius', None if none else g('radius') if g('radius_on') else 0)
        elif k in ('passes', 'offset'):
            add('appearance.blur.' + {'passes': 'passes', 'offset': 'radius'}[k], None if none else int(v))
        elif k == 'noise':
            add('appearance.blur.noise', None if none else v / 1000)
        elif k == 'saturation':
            add('appearance.blur.saturation', None if none else v / 100)
        elif k == 'slowdown':
            add('animation.duration_ms', None if none else round(250 * v / 100))
        elif k == 'csd':
            add('appearance.prefer_no_csd', v)
        elif k == 'follow':
            add('input.focus.follows_mouse', None if none else 'sloppy' if v else 'off')
        elif k == 'warp':
            add('input.cursor.follows_focus', v)
        elif k == 'corner':
            add('hot_corners.top_left.enabled', v)
            if v and value(('hot_corners', 'top_left', 'action')) is None:
                add('hot_corners.top_left.action', 'overview-open')
        elif k == 'back':
            add('workspaces.back_and_forth', v)
    return out


def rules(prefs, usual):
    """archipel-look.toml: see-through windows and what is said of single programs."""
    g = lambda k: prefs.get(k, usual.get(k))
    out = ['# Written by the settings of archipel (umb.py). Delete this file to undo it; the values it goes with are in config.toml.']

    def rule(match, **what):
        out.extend(['', '[[window_rule]]', *('match.%s = %s' % (k, word(v)) for k, v in match.items()), *('%s = %s' % (k, word(v)) for k, v in what.items())])
    for focused, key in ((True, 'active'), (False, 'inactive')):
        v = g(key)
        if key in prefs or v < 100:
            rule(dict(is_focused=focused), opacity=v / 100)
    if g('float'):
        rule(dict(is_floating=True), opacity=g('float') / 100)
    if g('frost') in ('all', 'none'):
        rule({}, blur=g('frost') == 'all')
    if g('term_frost') in ('blur', 'clear'):
        rule(dict(app_id=r'^(kitty|Alacritty|alacritty|foot|footclient|org\.codeberg\.dnkl\.foot|org\.wezfurlong\.wezterm|wezterm|com\.mitchellh\.ghostty|ghostty|rio|org\.gnome\.Console|kgx|konsole|org\.kde\.konsole)$'),
             blur=g('term_frost') == 'blur')
    own = {k: dict(v) for k, v in (g('rules') or {}).items() if isinstance(v, dict)}
    for app, v in (g('apps') or {}).items():
        if isinstance(v, (int, float)):
            own.setdefault(app, {}).setdefault('opacity', v)
    for app, r in own.items():
        what = {}
        if r.get('floating') in ('yes', 'no'):
            what['default_floating'] = r['floating'] == 'yes'
        if r.get('maximized') is True:
            what['default_maximize'] = True
        if str(r.get('width', '')).isdigit() and 15 <= int(r['width']) <= 100:
            what['default_scrolling_extent'] = int(r['width']) / 100
        if r.get('blur') not in (None, 'keep'):
            what['blur'] = r['blur'] in (True, 'yes', 'on', 'true')
        if str(r.get('radius', '')).isdigit():
            what['corner_radius'] = int(r['radius'])
        if isinstance(r.get('opacity'), (int, float)):
            what['opacity'] = r['opacity'] / 100
        space = str(r.get('workspace') or '').strip()
        if space:
            what['default_workspace'] = int(space) if space.isdigit() else space
        if r.get('block_capture') is True:
            what['block_capture'] = True
        if what:
            rule(dict(app_id='^%s$' % re.escape(app).replace(r'\-', '-')), **what)
    return '\n'.join(out) + '\n'


# ---------------------------------------------------------------- keys
def binds():
    """[(keys, what they do)] of config.toml."""
    out = []
    for combo, v in (value(('keybinds',)) or {}).items():
        what = v if isinstance(v, str) else v.get('action') or v.get('release') or '' if isinstance(v, dict) else ''
        out.append((combo, what.removeprefix('spawn ')))
    return out


def key_changes(new, old):
    """The changes for keys set in the settings. What was there before is kept in the entry, and comes back with its removal."""
    out, now = [], value(('keybinds',)) or {}
    for combo, spec in new.items():
        if 'was' not in spec:
            spec['was'] = old[combo].get('was') if combo in old else now.get(combo)
        what = ACTIONS.get(spec.get('action'), spec.get('action')) or 'spawn ' + spec.get('cmd', '')
        out.append((['keybinds', combo], dict(action=what, repeat=False)))
    for combo, spec in old.items():
        if combo not in new:
            out.append((['keybinds', combo], spec.get('was')))
    return out


# ---------------------------------------------------------------- monitors and input (sysb.kdl_get, kdl_set)
TURN = {'normal': 'normal'}
INPUT = {'tap': 'tap', 'natural-scroll': 'natural_scroll', 'dwt': 'disable_while_typing', 'click-method': 'click_method',
         'disabled-on-external-mouse': 'disable_on_external_mouse', 'accel-speed': 'sensitivity', 'accel-profile': 'accel_profile',
         'repeat-delay': 'repeat_delay', 'repeat-rate': 'repeat_rate', 'numlock': 'numlock_toggle', 'options': 'options'}


def _where(path, prop):
    if path[0] == 'input' and prop in INPUT:
        return ['input', path[1], INPUT[prop]]
    if path[0] == 'environment':
        return ['environment', prop]
    if path[0].startswith('output '):
        out = path[0][7:].strip('"')
        real = {'scale': 'scale', 'mode': 'mode', 'variable-refresh-rate': 'vrr', 'off': 'enabled', 'position': 'position', 'transform': 'transform'}
        return ['output', out, real[prop]] if prop in real else None
    return None


def kdl_get(path, prop):
    """As sysb.kdl_get: True for a flag that is set, a text for a value, None."""
    where = _where(path, prop)
    v = value(where) if where else None
    if v is None or v is False and prop != 'off':
        return None
    if prop == 'off':
        return None if v else True
    if prop == 'variable-refresh-rate':
        return True if v != 'disabled' else None
    return v if v is True else '"%s"' % v if isinstance(v, str) else str(v)


def kdl_set(path, prop, v):
    where = _where(path, prop)
    if where is None:
        return False
    if isinstance(v, str):
        v = v.strip('"')
    if prop == 'variable-refresh-rate':
        v = 'always' if v else 'disabled'
    elif prop == 'off':
        v = not v
    elif prop == 'position':
        v = [int(n) for n in re.findall(r'-?\d+', v)]
    elif prop in ('scale', 'accel-speed') and v is not None:
        v = float(v)
    elif prop in ('repeat-delay', 'repeat-rate') and v is not None:
        v = int(v)
    elif prop in ('tap', 'natural-scroll', 'dwt', 'disabled-on-external-mouse', 'numlock'):
        v = bool(v)
    elif v is False:
        v = None
    return store([(where, v)])


# ---------------------------------------------------------------- what starts with the session
RULES = ('archipel.toml', 'archipel-look.toml', 'archipel-shot.toml')          # in this order, the last one wins


def join(on=True):
    """Name our files in config.toml, or take them out again (install.sh, uninstall.sh). None, or what is wrong."""
    try:
        text = CFG.read_text()
        files = [f for f in get(tomllib.loads(text), ('include', 'optional', 'files'), []) if f not in RULES]
        _swap(CFG, put(text, ('include', 'optional', 'files'), files + list(RULES) * on))
    except (OSError, ValueError) as e:
        return str(e) or 'cannot be changed'
    return None


def startup(off):
    """As sysb.niri_startup; off: the ones that have been switched off here."""
    there = value(('general', 'autostart')) or []
    return [dict(line=i, args=[c], enabled=c in there, raw=c) for i, c in enumerate([*there, *(c for c in off if c not in there)])]


def startup_set(cmd, on):
    there = [c for c in value(('general', 'autostart')) or [] if c != cmd]
    return store([(['general', 'autostart'], there + [cmd] * on)])


if __name__ == '__main__':             # umb.py join | leave
    import sys
    bad = join(sys.argv[1:] != ['leave'])
    sys.exit('umbriel: %s' % bad if bad else 0)
