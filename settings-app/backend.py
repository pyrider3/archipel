"""Adapters: our own settings.json, other JSON preference files, niri; plus snapshots for undo/rollback."""
import ast
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / 'islands/kit'))
import desk  # noqa: E402

desk.adopt()
UMBRIEL = desk.umbriel()
HYPRLAND = desk.hyprland()
if UMBRIEL:
    import umb
elif HYPRLAND:
    import hypr
HOUSE = HOME / '.config/archipel'
STATE = HOME / '.local/state/archipel'
BACKUPS = STATE / 'backups'
STORE = HOUSE / 'settings.json'
_snapped = set()


def snapshot(path):
    """Copy a file into backups/<session>/ the first time this session touches it."""
    path = Path(path)
    if path in _snapped or not path.exists():
        return
    _snapped.add(path)
    d = BACKUPS / time.strftime('%Y%m%d-%H%M%S')
    d.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(path, d / path.name)
    except OSError:
        pass


def run(cmd, timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, '', str(e)


# ------------------------------------------------------------------ settings.json
_cfg_cache = {'mt': None, 'data': {}}


def _cfg():
    """settings.json, parsed (cached by mtime). The bar reads the same file and follows within a second."""
    try:
        mt = STORE.stat().st_mtime_ns
    except OSError:
        return {}
    if mt != _cfg_cache['mt']:
        try:
            data = json.loads(STORE.read_text())
            if isinstance(data, dict):
                _cfg_cache.update(data=data, mt=mt)
        except (OSError, ValueError):
            pass
    return _cfg_cache['data']


def _split(path):
    parts, cur, q = [], '', False
    for ch in path:
        if ch == '"':
            q = not q
        elif ch == '.' and not q:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    return parts


def ncfg_get(path, default=None):
    d = _cfg()
    for k in _split(path):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def ncfg_set(path, value):
    """Set one value, given as a dotted path ("bar.default.radius", 'plugin_settings."local/x".key')."""
    snapshot(STORE)
    try:
        data = json.loads(STORE.read_text()) if STORE.exists() else {}
        if not isinstance(data, dict):
            return False
        d, (*parents, last) = data, _split(path)
        for k in parents:
            if not isinstance(d.get(k), dict):
                d[k] = {}
            d = d[k]
        d[last] = value
        STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_name('settings.json.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        os.replace(tmp, STORE)
        return True
    except (OSError, ValueError):                # a file that cannot be read is not overwritten
        return False


def plugin_get(plugin, key, default=None):
    return ncfg_get('plugin_settings."%s".%s' % (plugin, key), default)


def plugin_set(plugin, key, value):
    return ncfg_set('plugin_settings."%s".%s' % (plugin, key), value)


# ------------------------------------------------------------------ what is on the bar
PARTS = [('clock', '时钟', 'start'), ('agenda', '日程', 'start'), ('media', '媒体', 'start'), ('ruler', '窗口', 'center'),
         ('tray', '托盘', 'end'), ('bell', '通知', 'end'), ('status', '状态', 'end'), ('battery', '电量', 'end'), ('grok', 'Grok Bot', 'end'),
         ('apps', '启动器', ''), ('power', '电源菜单', ''), ('awake', '防休眠', ''), ('pick', '取色', ''), ('shot', '截图', ''), ('settings', '设置', '')]


DOCK = ['org.gnome.Nautilus.desktop', 'kitty.desktop', 'google-chrome.desktop', 'zen.desktop']       # as in dock_island.py


def customs():
    """{name: description} of the components made by the user in the settings."""
    v = ncfg_get('custom') or {}
    return {k: dict(d) for k, d in v.items() if isinstance(d, dict)}


def custom_set(name, key, value):
    if value in ('', None):
        d = customs().get(name, {})
        d.pop(key, None)
        return ncfg_set('custom."%s"' % name, d)
    return ncfg_set('custom."%s".%s' % (name, key), value)


def custom_new(title='新组件', **what):
    n = next(i for i in range(1, 1000) if 'my_%d' % i not in customs())
    ok = ncfg_set('custom."my_%d"' % n, dict(dict(title='%s %d' % (title, n), icon='✨', text='你好'), **what))
    return ok and bar_put('my_%d' % n, 'end') and 'my_%d' % n


def launcher_forget():
    """Empty the clipboard's history; how many entries there were, or None."""
    folder = str(Path(__file__).resolve().parents[1] / 'islands/launcher')
    r = run(['python3', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import clips; con = clips.base(); '
             'print(con.execute("SELECT count(*) FROM clips").fetchone()[0]); con.close(); clips.forget()', folder], 10)
    return int(r[1]) if r[0] == 0 and r[1].strip().isdigit() else None


def custom_delete(name):
    d = customs()
    d.pop(name, None)
    return bar_put(name, '') and ncfg_set('custom', d)


def all_parts():
    """[(name, title, usual side)] of everything that can stand on the bar."""
    try:
        import tomllib
        by_hand = tomllib.loads((HOUSE / 'config.toml').read_text()).get('custom') or {}
    except (OSError, ValueError, AttributeError):
        by_hand = {}
    known = {n for n, _t, _u in PARTS}
    own = {k: d for k, d in {**by_hand, **customs()}.items() if isinstance(d, dict) and k not in known}
    return PARTS + [(n, str(d.get('title') or n), '') for n, d in own.items()]


def part_names():
    return [n for n, _t, _u in all_parts()]


def bar_layout():
    out = {side: [n for n, _t, usual in PARTS if usual == side] for side in ('start', 'center', 'end')}
    out.update({k: v for k, v in (ncfg_get('layout') or {}).items() if k in out and isinstance(v, list)})
    return {k: list(v) for k, v in out.items()}


def bar_side(name):
    return next((side for side, names in bar_layout().items() if name in names), '')


def bar_put(name, side):
    """Move a component to another part of the bar ('' = off it). It lands where it usually stands among the others."""
    lay = bar_layout()
    for names in lay.values():
        while name in names:
            names.remove(name)
    if side:
        order = part_names()
        at = next((i for i, n in enumerate(lay[side]) if n in order and order.index(n) > order.index(name)), len(lay[side]))
        lay[side].insert(at, name)
    return ncfg_set('layout', lay)


# ------------------------------------------------------------------ the still wallpaper
WALLS = HOME / 'Pictures/wall'
IMAGES = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp')


def wall_get(output=None):
    if output:
        return ncfg_get('wallpaper.monitors."%s".path' % output, '')
    return ncfg_get('wallpaper.default.path', '')


def wall_set(path, output=None):
    if output:
        return ncfg_set('wallpaper.monitors."%s".path' % output, str(path))
    return ncfg_set('wallpaper.default.path', str(path))


def wall_clear_monitor(output):
    mons = dict(ncfg_get('wallpaper.monitors') or {})
    if output in mons:
        mons.pop(output, None)
        return ncfg_set('wallpaper.monitors', mons)
    return True


def wall_step(how, output=None):
    """'next', 'previous' or 'random' picture of the folder."""
    import random
    files = sorted(str(p) for p in WALLS.rglob('*') if p.suffix.lower() in IMAGES) if WALLS.exists() else []
    if not files:
        return ''
    cur = wall_get(output) or wall_get()
    if how == 'random':
        new = random.choice([f for f in files if f != cur] or files)
    else:
        at = files.index(cur) if cur in files else -1
        new = files[(at + (1 if how == 'next' else -1)) % len(files)]
    wall_set(new, output)
    return new


# --------------------------------------------------------------- JSON files
def json_get(path, key, default=None):
    try:
        return json.loads(Path(path).read_text()).get(key, default)
    except (OSError, ValueError, AttributeError):
        return default


def json_set(path, key, value):
    path = Path(path)
    snapshot(path)
    try:
        cur = json.loads(path.read_text())
        if not isinstance(cur, dict):
            cur = {}
    except (OSError, ValueError):
        cur = {}
    cur[key] = value
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(cur, ensure_ascii=False))
    os.replace(tmp, path)
    return True


# ------------------------------------------------------- Wallpaper Engine
WE_DIR = HOME / '.local/share/Steam/steamapps/workshop/content/431960'
WE_DATA = STATE / 'w-engine'
WE_FRAMES = WE_DATA / 'frames'
WE_PREFS = HOUSE / 'we.json'
WE_DEFAULTS = {'fps': 30, 'volume': 15, 'silent': False, 'scaling': 'fill'}
_WE_LOCK = threading.Lock()
_WE_SEQ = 0


def _we_bump():
    global _WE_SEQ
    with _WE_LOCK:
        _WE_SEQ += 1
        return _WE_SEQ


def _we_is_latest(seq):
    with _WE_LOCK:
        return seq == _WE_SEQ


def _ctl_wallfade(*parts):
    """Send an instant wallfade command to archipel-bar over ctl.sock (non-fatal if bar is absent)."""
    run_dir = Path(os.environ.get('XDG_RUNTIME_DIR') or ('/run/user/%d' % os.getuid()))
    sock_path = run_dir / 'archipel/ctl.sock'
    if not sock_path.exists():
        return {}
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1.2)
            s.connect(str(sock_path))
            s.sendall(('wallfade ' + ' '.join(str(p) for p in parts) + '\n').encode())
            data = s.recv(4096)
            return json.loads(data.decode(errors='ignore').strip() or '{}')
    except (OSError, ValueError):
        return {}


def _proc_is_zombie(pid_str):
    try:
        st = Path('/proc', pid_str, 'stat').read_text()
        return st.rsplit(')', 1)[1].strip().startswith('Z')
    except (OSError, IndexError):
        return True


def _we_procs(output='eDP-1'):
    """Return [(pid, wid), ...] for live linux-wallpaperengine processes on `output`."""
    found = []
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            argv = Path('/proc', d, 'cmdline').read_text().split('\0')
        except (OSError, UnicodeDecodeError):
            continue
        if not argv or not any('linux-wallpaperengine' in a for a in argv[:3]):
            continue
        if any('run-on-igpu' in a for a in argv):
            continue
        if '--bg' not in argv or '--screen-root' not in argv:
            continue
        try:
            si = argv.index('--screen-root')
            bi = argv.index('--bg')
            if argv[si + 1] != output:
                continue
            if _proc_is_zombie(d):
                continue
            found.append((int(d), Path(argv[bi + 1]).name))
        except (ValueError, IndexError):
            continue
    return found


def _we_kill_wait(output='eDP-1', timeout=0.9):
    """Terminate linux-wallpaperengine for `output` and wait until its PID & GPU flock are actually released."""
    pids = [pid for pid, _ in _we_procs(output)]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _we_procs(output):
            break
        time.sleep(0.018)
    # Also ensure the wrapper's per-output flock is free before spawning the replacement.
    run_dir = Path(os.environ.get('XDG_RUNTIME_DIR') or ('/run/user/%d' % os.getuid()))
    lock_path = run_dir / ('wallpaper-gpu-%s.lock' % output)
    if lock_path.exists():
        while time.monotonic() < deadline:
            try:
                with open(lock_path, 'a+') as f:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                    break
            except BlockingIOError:
                time.sleep(0.018)
            except OSError:
                break


def _we_frame(wid):
    """Best transition curtain image (path, soft_blur) for Wallpaper Engine item `wid`.

    Priority:
      1. Cached real full-screen GPU frame (frames/<wid>.jpg)
      2. Cached zihui full-screen capture (zihui/<wid>.png)
      3. Instant ffmpeg first-frame extraction for video wallpapers (~40ms, cached)
      4. Workshop preview / thumb (with subtle glass bloom blur when square or low-res)
    """
    cached = WE_FRAMES / ('%s.jpg' % wid)
    if cached.is_file() and cached.stat().st_size > 2048:
        return str(cached), False
    zihui_shot = STATE / 'zihui' / ('%s.png' % wid)
    if zihui_shot.is_file() and zihui_shot.stat().st_size > 2048:
        return str(zihui_shot), False
    folder = WE_DIR / wid
    try:
        meta = json.loads((folder / 'project.json').read_text())
    except (OSError, ValueError):
        meta = {}
    wtype = str(meta.get('type') or '').lower()
    fname = meta.get('file')
    if wtype == 'video' and isinstance(fname, str) and (folder / fname).is_file() and shutil.which('ffmpeg'):
        try:
            WE_FRAMES.mkdir(parents=True, exist_ok=True)
            tmp = WE_FRAMES / ('.%s.tmp.jpg' % wid)
            r = subprocess.run(
                ['ffmpeg', '-y', '-v', 'error', '-i', str(folder / fname), '-frames:v', '1', '-q:v', '2', str(tmp)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3.0,
            )
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 2048:
                os.replace(tmp, cached)
                return str(cached), False
            tmp.unlink(missing_ok=True)
        except (OSError, subprocess.SubprocessError):
            pass
    cand = None
    pv = meta.get('preview')
    if isinstance(pv, str) and (folder / pv).is_file():
        cand = folder / pv
    else:
        th = WE_DATA / 'thumbs' / ('%s.jpg' % wid)
        if th.is_file():
            cand = th
    if cand is None:
        return '', False
    soft_blur = True
    try:
        from PIL import Image
        with Image.open(cand) as im:
            w, h = im.size
            if min(w, h) >= 700 and (w / max(1, h)) >= 1.25:
                soft_blur = False
    except Exception:
        pass
    return str(cand), soft_blur


def _niri_has_we_layer(output):
    if UMBRIEL or HYPRLAND:
        return False
    try:
        rc, out, _ = run(['niri', 'msg', '--json', 'layers'], timeout=1.0)
        if rc != 0 or not out:
            return False
        layers = json.loads(out)
        return any(l.get('namespace') == 'linux-wallpaperengine' and l.get('output') == output for l in layers)
    except (ValueError, TypeError):
        return False


def we_list():
    out = []
    if not WE_DIR.exists():
        return out
    for d in sorted(WE_DIR.iterdir()):
        try:
            j = json.loads((d / 'project.json').read_text())
        except (OSError, ValueError):
            continue
        thumb = WE_DATA / 'thumbs' / (d.name + '.jpg')
        if not thumb.exists():
            pv = j.get('preview')
            thumb = d / pv if pv and (d / pv).exists() else None
        out.append({'id': d.name, 'title': str(j.get('title') or d.name), 'type': str(j.get('type') or '').lower(),
                    'thumb': str(thumb) if thumb else None})
    return out


def we_pref(key):
    return json_get(WE_PREFS, key, WE_DEFAULTS[key])


def we_pref_set(key, value):
    return json_set(WE_PREFS, key, value)


def we_current(output='eDP-1'):
    """The wallpaper id the running engine process was started with, or ''."""
    procs = _we_procs(output)
    return procs[-1][1] if procs else ''


def we_stop(output='eDP-1', next_static=None):
    """Stop Wallpaper Engine smoothly with a crossfade curtain into the static wallpaper (no black flash)."""
    seq = _we_bump()
    had_we = bool(_we_procs(output))
    target = next_static or wall_get(output) or wall_get()
    if target and not Path(target).expanduser().is_file():
        target = ''
    faded = False
    if had_we and target:
        r = _ctl_wallfade('cover', output, quote(str(Path(target).expanduser()), safe=''), '280', '0')
        if r.get('ok'):
            faded = True
            end = time.monotonic() + 0.31
            while time.monotonic() < end:
                if not _we_is_latest(seq):
                    return False
                time.sleep(0.025)
    if not _we_is_latest(seq):
        return False
    _we_kill_wait(output)
    if not _we_is_latest(seq):
        return False
    # Clear persisted current[output] so stopping Wallpaper Engine stays stopped across logins.
    try:
        p = WE_DATA / 'data.json'
        if p.exists():
            d = json.loads(p.read_text())
            if isinstance(d, dict) and isinstance(d.get('current'), dict) and output in d['current']:
                d['current'].pop(output, None)
                tmp = p.with_suffix('.tmp')
                tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False))
                os.replace(tmp, p)
    except (OSError, ValueError):
        pass
    if faded:
        _ctl_wallfade('static', output, '140')
    else:
        _ctl_wallfade('static', output, '60')
    return True


def we_apply(wid, output='eDP-1'):
    """Smoothly switch Wallpaper Engine behind a 165Hz crossfade curtain until the new GPU frame is ready."""
    if not (WE_DIR / wid / 'project.json').exists():
        return False
    seq = _we_bump()

    # Transition durations derived from user's wallpaper.transition_ms (keep snappy yet silky).
    base_ms = ncfg_get('wallpaper.transition_ms', 900)
    try:
        base_ms = max(0, min(3000, int(base_ms)))
    except (TypeError, ValueError):
        base_ms = 900
    cover_ms = 80 if base_ms == 0 else max(220, min(460, int(base_ms * 0.33)))
    reveal_ms = 120 if base_ms == 0 else max(280, min(680, int(base_ms * 0.48)))

    frame_path, soft_blur = _we_frame(wid)
    if not _we_is_latest(seq):
        return False

    # Stage 1: Fade click-through Layer.BOTTOM curtain smoothly over the still-running old wallpaper.
    curtain_ok = False
    if frame_path:
        r = _ctl_wallfade('cover', output, quote(frame_path, safe=''), str(cover_ms), '1' if soft_blur else '0')
        curtain_ok = bool(r.get('ok'))
        if curtain_ok:
            end = time.monotonic() + cover_ms / 1000.0 + 0.045
            while time.monotonic() < end:
                if not _we_is_latest(seq):
                    return False
                time.sleep(0.022)

    if not _we_is_latest(seq):
        return False

    # Stage 2: Cleanly kill old engine behind the opaque curtain & wait for PID + GPU lock release.
    _we_kill_wait(output)
    if not _we_is_latest(seq):
        return False

    # Stage 3: Launch replacement engine with --screenshot so we get an exact GPU-frame-ready signal
    # AND cache a crisp full-screen frame for future instant transitions.
    run_dir = Path(os.environ.get('XDG_RUNTIME_DIR') or ('/run/user/%d' % os.getuid()))
    tmp_shot = run_dir / 'archipel' / ('we-shot-%s-%d.jpg' % (output, seq))
    try:
        tmp_shot.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp_shot.unlink(missing_ok=True)
    except OSError:
        pass

    we_cmd = ['linux-wallpaperengine', '--screen-root', output, '--bg', wid,
              '--scaling', str(we_pref('scaling')), '--layer', 'background', '--fps', str(we_pref('fps')),
              '--screenshot', str(tmp_shot), '--screenshot-delay', '4']
    we_cmd += ['--silent'] if we_pref('silent') else ['--volume', str(we_pref('volume'))]
    if shutil.which('systemd-run'):
        env_args = [f'--setenv={k}={os.environ[k]}' for k in ('WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'NIRI_SOCKET', 'DISPLAY') if os.environ.get(k)]
        args = ['systemd-run', '--user', '--quiet', '--collect', '--slice=background.slice', *env_args, '--', *we_cmd]
    else:
        args = ['setsid', '-f', *we_cmd]
    try:
        subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=3.0)
    except (OSError, subprocess.SubprocessError):
        if curtain_ok:
            _ctl_wallfade('reveal', output, '220', '1')
        return False

    try:    # so that the same one comes back after the next login (bar/services/wallpaper.py)
        p = WE_DATA / 'data.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        d = json.loads(p.read_text()) if p.exists() else {}
        d.setdefault('current', {})[output] = wid
        tmp = p.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False))
        os.replace(tmp, p)
    except (OSError, ValueError):
        pass

    # Stage 4: Wait until the new engine has genuinely rendered real non-black GPU frames.
    t0 = time.monotonic()
    deadline = t0 + 4.8
    layer_seen_at = None
    last_shot_sz = -1
    stable_ticks = 0
    while time.monotonic() < deadline:
        if not _we_is_latest(seq):
            tmp_shot.unlink(missing_ok=True)
            return False
        now = time.monotonic()
        # Primary signal: GPU frame #8 written cleanly by linux-wallpaperengine itself.
        try:
            if tmp_shot.is_file():
                sz = tmp_shot.stat().st_size
                if sz > 2048:
                    if sz == last_shot_sz:
                        stable_ticks += 1
                        if stable_ticks >= 1:
                            break
                    else:
                        last_shot_sz = sz
                        stable_ticks = 0
        except OSError:
            pass
        # Early exit if engine died before mapping.
        if now - t0 > 0.55 and not _we_procs(output):
            break
        # Fallback if a wallpaper doesn't emit --screenshot: wait until layer maps + short settle.
        if layer_seen_at is None and now - t0 > 0.30:
            if _niri_has_we_layer(output):
                layer_seen_at = now
        elif layer_seen_at is not None and now - layer_seen_at > 1.35:
            break
        time.sleep(0.04)

    if not _we_is_latest(seq):
        tmp_shot.unlink(missing_ok=True)
        return False

    ok = we_current(output) == wid
    if curtain_ok:
        _ctl_wallfade('reveal', output, str(reveal_ms), '0' if ok else '1')

    # Compress & cache the real GPU frame asynchronously AFTER triggering reveal so we never delay the fade-out.
    def _save_cache(src=tmp_shot, target_wid=wid):
        try:
            if src.is_file() and src.stat().st_size > 2048:
                WE_FRAMES.mkdir(parents=True, exist_ok=True)
                dest = WE_FRAMES / ('%s.jpg' % target_wid)
                tmp_dst = dest.with_suffix('.tmp')
                try:
                    from PIL import Image
                    with Image.open(src) as im:
                        im = im.convert('RGB')
                        if im.width > 1920:
                            nh = max(1, round(im.height * (1920.0 / im.width)))
                            im = im.resize((1920, nh), Image.Resampling.LANCZOS)
                        im.save(tmp_dst, 'JPEG', quality=86, optimize=True)
                    os.replace(tmp_dst, dest)
                except Exception:
                    shutil.copy2(src, tmp_dst)
                    os.replace(tmp_dst, dest)
        except OSError:
            pass
        finally:
            try:
                src.unlink(missing_ok=True)
            except OSError:
                pass

    threading.Thread(target=_save_cache, daemon=True).start()
    return ok


# ------------------------------------------------------------ niri appearance
NIRI_DIR = HOME / '.config/niri'
NIRI_CFG = NIRI_DIR / 'config.kdl'
NIRI_APP = NIRI_DIR / 'desk-appearance.kdl'
NIRI_PREFS = HOUSE / ('umbriel-appearance.json' if UMBRIEL else 'hypr-appearance.json' if HYPRLAND else 'niri-appearance.json')      # what is set in one leaves the other alone
NIRI_INCLUDE = 'include optional=true "desk-appearance.kdl"'
NIRI_DEFAULTS = {'gaps': 10, 'ring': 1, 'shadow': False, 'softness': 50, 'spread': 0, 'radius_on': False, 'radius': 12,
                 'passes': 4, 'offset': 5, 'noise': 15, 'saturation': 125, 'slowdown': 100,
                 'active': 100, 'inactive': 100, 'float': 0, 'frost': 'keep', 'term_frost': 'follow', 'apps': {}, 'rules': {}, 'binds': {}}
TERM_RE = r'^(kitty|Alacritty|alacritty|foot|footclient|org\.codeberg\.dnkl\.foot|org\.wezfurlong\.wezterm|wezterm|com\.mitchellh\.ghostty|ghostty|rio|org\.gnome\.Console|kgx|konsole|org\.kde\.konsole)$'
# what is only written once it has been changed here; until then the rest of niri's configuration decides, and niri_get() says what
NIRI_FOUND = ('edge', 'edge_width', 'edge_color', 'edge_dim', 'width', 'center', 'single', 'side', 'updown', 'csd', 'follow', 'warp', 'corner', 'back')


def _kdl(path, seen=(), deep=True):
    """The nodes of a niri file and of what it includes, except ours: [(name, arguments, properties, children)]."""
    try:
        text = path.read_text()
    except OSError:
        return []
    marks = re.findall(r'''//[^\n]*|/\*.*?\*/|r(#+)"(.*?)"\1|"((?:[^"\\]|\\.)*)"|(/-)|([{};\n])|([^\s{};"=]+)|(=)''', text, re.S)
    words = [m for m in marks if any(m)]
    at = 0

    def block():
        nonlocal at
        out, node, skip = [], None, False

        def end():
            nonlocal node, skip
            if node is not None and not skip:
                out.append(tuple(node))
            node, skip = None, False
        while at < len(words):
            _h, raw, text_, off, sign, bare, eq = words[at]
            at += 1
            if sign == '{':
                inner = block()
                if node is not None:
                    node[3].extend(inner)
                end()
            elif sign == '}':
                end()
                return out
            elif sign:
                end()
            elif off:
                skip = skip or node is None
            elif eq:
                if node is not None and node[1] and at < len(words):
                    v = words[at]
                    at += 1
                    node[2][node[1].pop()] = v[1] or v[2] or v[5]
            elif node is None:
                node = [raw or text_ or bare, [], {}, []]
            else:
                node[1].append(raw or text_ or bare)
        end()
        return out
    out = []
    for n in block():
        if n[0] == 'include' and n[1] and deep:
            other = path.parent / n[1][-1]
            if other != NIRI_APP and other not in seen:
                out += _kdl(other, (*seen, path))
        else:
            out.append(n)
    return out


def niri_found():
    """What niri's own configuration says about the things in NIRI_FOUND."""
    if UMBRIEL:
        return umb.found()
    if HYPRLAND:
        return hypr.found()
    out = dict(edge='off', edge_width=40, edge_color='#7fc8ff', edge_dim='#505050', width='50', center='never', single=False, side=0, updown=0,
               csd=False, follow=False, warp=False, corner=True, back=False, active=100, inactive=100)
    on = {'focus-ring': True, 'border': False}
    size = {'focus-ring': 4.0, 'border': 4.0}
    colors = {'focus-ring': {}, 'border': {}}

    def flag(n):
        return not (n[1] and n[1][0] == 'false')
    try:
        nodes = _kdl(NIRI_CFG)
        for n in [n for node in _kdl(NIRI_CFG, deep=False) if node[0] == 'layout' for n in node[3]]:
            if n[0] == 'border':                           # in the main file its mere presence turns it on
                on['border'] = True
        for name, args, _p, inner in nodes:
            if name == 'prefer-no-csd':
                out['csd'] = flag((name, args))
            elif name == 'gestures':
                for n in inner:
                    if n[0] == 'hot-corners':
                        out['corner'] = not any(i[0] == 'off' for i in n[3])
            elif name == 'input':
                for n in inner:
                    key = {'focus-follows-mouse': 'follow', 'warp-mouse-to-focus': 'warp', 'workspace-auto-back-and-forth': 'back'}.get(n[0])
                    if key:
                        out[key] = flag(n)
            elif name == 'layout':
                for n in inner:
                    if n[0] in on:
                        for i in n[3]:
                            if i[0] in ('on', 'off'):
                                on[n[0]] = i[0] == 'on'
                            elif i[0] == 'width' and i[1]:
                                size[n[0]] = float(i[1][0])
                            elif i[0] in ('active-color', 'inactive-color') and i[1]:
                                colors[n[0]][i[0]] = i[1][0]
                    elif n[0] == 'center-focused-column' and n[1]:
                        out['center'] = n[1][0]
                    elif n[0] == 'always-center-single-column':
                        out['single'] = flag(n)
                    elif n[0] == 'default-column-width':
                        out['width'] = next((str(round(float(i[1][0]) * 100)) for i in n[3] if i[0] == 'proportion' and i[1]), 'own')
                    elif n[0] == 'struts':
                        d = {i[0]: round(float(i[1][0])) for i in n[3] if i[1]}
                        out.update(side=d.get('left', 0), updown=d.get('bottom', 0))
            elif name == 'window-rule':
                matches = [n for n in inner if n[0] == 'match']
                excludes = [n for n in inner if n[0] == 'exclude']
                op = next((round(float(n[1][0]) * 100) for n in inner if n[0] == 'opacity' and n[1]), None)
                if op is not None and not excludes:
                    if not matches:
                        out['active'] = out['inactive'] = max(30, min(100, op))
                    elif len(matches) == 1 and set(matches[0][2]) == {'is-focused'}:
                        k = 'active' if matches[0][2]['is-focused'] == 'true' else 'inactive'
                        out[k] = max(30, min(100, op))
    except (ValueError, IndexError, RecursionError):
        pass
    kind = 'border' if on['border'] else 'focus-ring'
    out['edge'] = 'border' if on['border'] else 'ring' if on['focus-ring'] else 'off'
    out['edge_width'] = round(size[kind] * 10) if out['edge'] != 'off' else 20
    out['edge_color'] = colors[kind].get('active-color', out['edge_color']).lower()
    out['edge_dim'] = colors[kind].get('inactive-color', out['edge_dim']).lower()
    return out


_found = [None, None]


def niri_get(key):
    if key in NIRI_DEFAULTS and key not in ('active', 'inactive') and not (UMBRIEL and key in umb.SAID) and not (HYPRLAND and key in hypr.SAID):
        return json_get(NIRI_PREFS, key, NIRI_DEFAULTS[key])
    v = json_get(NIRI_PREFS, key, None)
    if v is not None:
        return v
    try:
        src = [umb.CFG] if UMBRIEL else ([hypr.cfg_path(), hypr.LOOK_LUA] if HYPRLAND else sorted(NIRI_DIR.glob('*.kdl')))
        stamp = [p.stat().st_mtime_ns for p in src if p != NIRI_APP and p.exists()]
    except OSError:
        stamp = []
    if _found[0] != stamp:
        _found[:] = stamp, niri_found()
    return _found[1].get(key, NIRI_DEFAULTS.get(key))


def niri_changed():
    """Has any of the things that niri's own configuration decides been changed here?"""
    return any(json_get(NIRI_PREFS, k, None) is not None for k in NIRI_FOUND)


def niri_quote(app):
    return '"^%s$"' % re.sub(r'([\\.^$|?*+()\[\]{}])', r'\\\\\1', app).replace('"', '')


def _never_frosted():
    """Programs whose blur has been switched off one by one (focused-blur.kdl), as they are written there."""
    return [n[2]['app-id'] for name, _a, _p, inner in _kdl(NIRI_DIR / 'focused-blur.kdl') if name == 'window-rule'
            and any(e[0] == 'background-effect' and any(i[0] == 'blur' and i[1][:1] == ['false'] for i in e[3]) for e in inner)
            for n in inner if n[0] == 'match' and 'app-id' in n[2]]


def _niri_kdl():
    g = niri_get
    own = {k: json_get(NIRI_PREFS, k, None) for k in NIRI_FOUND}
    has = lambda *keys: any(own[k] is not None for k in keys)
    L = ['// Managed by desk-settings. Delete this file (or its include in config.kdl) to roll back.',
         'layout {', '    gaps %d' % g('gaps')]
    if has('edge', 'edge_width', 'edge_color', 'edge_dim'):
        for kind, name in (('ring', 'focus-ring'), ('border', 'border')):
            L += ['    %s {' % name, '        ' + ('on' if g('edge') == kind else 'off')]
            if g('edge') == kind:
                L += ['        width %.1f' % (g('edge_width') / 10), '        active-color "%s"' % g('edge_color'), '        inactive-color "%s"' % g('edge_dim')]
            L += ['    }']
    else:
        L += ['    focus-ring {', '        width %.1f' % (g('ring') / 10), '    }']
    if has('width'):
        L += ['    default-column-width {%s}' % ('' if g('width') == 'own' else ' proportion %.5f; ' % (float(g('width')) / 100))]
    if has('center'):
        L += ['    center-focused-column "%s"' % g('center')]
    if has('single'):
        L += ['    always-center-single-column %s' % str(bool(g('single'))).lower()]
    if has('side', 'updown'):
        L += ['    struts {', '        left %d' % g('side'), '        right %d' % g('side'), '        bottom %d' % g('updown'), '    }']
    if g('shadow'):
        L += ['    shadow {', '        on', '        softness %d' % g('softness'), '        spread %d' % g('spread'), '    }']
    L += ['}', 'blur {', '    passes %d' % g('passes'), '    offset %.1f' % g('offset'),
          '    noise %.3f' % (g('noise') / 1000), '    saturation %.2f' % (g('saturation') / 100), '}',
          'animations {', '    slowdown %.2f' % (g('slowdown') / 100), '}']
    if has('csd'):
        L += ['prefer-no-csd %s' % str(bool(g('csd'))).lower()]
    if has('corner'):
        L += ['gestures {', '    hot-corners {', '        ' + ('top-left' if g('corner') else 'off'), '    }', '}']
    if has('back', 'follow') or own['warp']:
        L += ['input {']
        L += ['    workspace-auto-back-and-forth %s' % str(bool(g('back'))).lower()] if has('back') else []
        L += ['    focus-follows-mouse max-scroll-amount="30%"'] if own['follow'] else ['    focus-follows-mouse outputs-only=true'] if has('follow') else []      # there is no plain "off"
        L += ['    warp-mouse-to-focus'] if own['warp'] else []
        L += ['}']
    if g('radius_on'):
        L += ['window-rule {', '    geometry-corner-radius %d' % g('radius'), '    clip-to-geometry true', '}']
    # see-through windows. What lies behind them is only frosted where that is asked for.
    prefs_raw = _read_dict(NIRI_PREFS)
    apps = {k: v for k, v in g('apps').items() if isinstance(v, (int, float))} if isinstance(g('apps'), dict) else {}
    if g('active') < 100 or g('inactive') < 100 or (0 < g('float') < 100) or any(v < 100 for v in apps.values()):
        L += ['window-rule {', '    draw-border-with-background false', '}']
    for when, key in (('true', 'active'), ('false', 'inactive')):
        v = g(key)
        if key in prefs_raw or v < 100:
            L += ['window-rule {', '    match is-focused=%s' % when, '    opacity %.2f' % (v / 100), '}']
    if g('float'):
        L += ['window-rule {', '    match is-floating=true', '    opacity %.2f' % (g('float') / 100), '}']
    if g('frost') == 'none':
        L += ['window-rule {', '    background-effect { blur false; xray false; }', '}']
    elif g('frost') == 'all':
        L += ['window-rule {', '    match is-floating=false',
              '    background-effect { blur true; xray true; }', '}']
        L += ['window-rule {', '    match is-floating=true',
              '    background-effect { blur true; xray false; }', '}']
    if g('term_frost') == 'clear':
        L += ['window-rule {', '    match app-id=r#"%s"#' % TERM_RE,
              '    background-effect { blur false; xray false; }', '}']
    elif g('term_frost') == 'blur':
        L += ['window-rule {', '    match app-id=r#"%s"#' % TERM_RE, '    match is-floating=false',
              '    background-effect { blur true; xray true; }', '}']
        L += ['window-rule {', '    match app-id=r#"%s"#' % TERM_RE, '    match is-floating=true',
              '    background-effect { blur true; xray false; }', '}']
    rules = g('rules') if isinstance(g('rules'), dict) else {}
    for app, v in apps.items():
        if app in rules and isinstance(rules[app], dict) and 'opacity' in rules[app]:
            continue
        L += ['window-rule {', '    match app-id=%s' % niri_quote(app), '    opacity %.2f' % (v / 100), '}']
    for app, r in rules.items():
        if not isinstance(r, dict) or not r:
            continue
        body = ['    match app-id=%s' % niri_quote(app)]
        if r.get('floating') in ('yes', 'no'):
            body.append('    open-floating %s' % ('true' if r['floating'] == 'yes' else 'false'))
        if r.get('maximized') is True:
            body.append('    open-maximized true')
        wval = r.get('width')
        if isinstance(wval, str) and wval.isdigit() and 15 <= int(wval) <= 100:
            body.append('    default-column-width { proportion %.5f; }' % (int(wval) / 100.0))
        if r.get('blur') in ('on', 'off'):
            body.append('    background-effect { blur true; xray true; }' if r['blur'] == 'on' else '    background-effect { blur false; xray false; }')
        if isinstance(r.get('radius'), (int, float)) and r['radius'] >= 0:
            body += ['    geometry-corner-radius %d' % int(r['radius']), '    clip-to-geometry true']
        if isinstance(r.get('opacity'), (int, float)) and 30 <= r['opacity'] <= 100:
            if r['opacity'] < 100:
                body.append('    draw-border-with-background false')
            body.append('    opacity %.2f' % (float(r['opacity']) / 100.0))
        ws = str(r.get('workspace') or '').strip().replace('"', '')
        if ws:
            body.append('    open-on-workspace "%s"' % ws)
        if r.get('block_capture') is True:
            body.append('    block-out-from "screen-capture"')
        if len(body) > 1:
            L += ['window-rule {', *body, '}']
    # Floating windows can overlap other windows; keep xray off so they show the window behind them rather than the wallpaper.
    has_rule_blur = any(isinstance(r, dict) and r.get('blur') == 'on' for r in rules.values())
    if g('frost') != 'all' or has_rule_blur:
        L += ['window-rule {', '    match is-floating=true', '    background-effect { xray false; }', '}']
    binds = g('binds') if isinstance(g('binds'), dict) else {}
    if binds:
        blines = []
        for combo, spec in binds.items():
            if not isinstance(combo, str) or not combo.strip() or not isinstance(spec, dict):
                continue
            c_clean = combo.strip()
            if not re.fullmatch(r'[A-Za-z0-9_+.-]+', c_clean):
                continue
            title = str(spec.get('title') or '').replace('"', '').strip()
            tprop = (' hotkey-overlay-title="%s"' % title) if title else ''
            act = str(spec.get('action') or '').strip()
            cmd = str(spec.get('cmd') or '').strip()
            if act and re.fullmatch(r'[a-z0-9-]+', act):
                blines.append('    %s repeat=false%s { %s; }' % (c_clean, tprop, act))
            elif cmd:
                safe_cmd = cmd.replace('\\', '\\\\').replace('"', '\\"')
                blines.append('    %s repeat=false%s { spawn-sh "%s"; }' % (c_clean, tprop, safe_cmd))
        if blines:
            L += ['binds {', *blines, '}']
    return '\n'.join(L) + '\n'


def niri_rules():
    r = niri_get('rules')
    out = {k: dict(v) for k, v in r.items() if isinstance(v, dict)} if isinstance(r, dict) else {}
    # Seamlessly fold legacy per-app opacity entries into unified window rules
    apps = niri_get('apps')
    if isinstance(apps, dict):
        for app, op in apps.items():
            if isinstance(op, (int, float)) and op <= 100:
                out.setdefault(app, {}).setdefault('opacity', int(op))
    return out


def niri_rule_set(app, key, value):
    rules = niri_rules()
    cur = dict(rules.get(app) or {})
    if value in (None, '', 'keep', False):
        cur.pop(key, None)
    else:
        cur[key] = value
    if cur:
        rules[app] = cur
    else:
        rules.pop(app, None)
    apps = dict(niri_get('apps') or {})
    if app in apps:
        apps.pop(app, None)
        return niri_set_many({'rules': rules, 'apps': apps})
    return niri_set('rules', rules)


def niri_rule_delete(app):
    rules = niri_rules()
    apps = dict(niri_get('apps') or {})
    changed = (app in rules) or (app in apps)
    if not changed:
        return True
    rules.pop(app, None)
    apps.pop(app, None)
    return niri_set_many({'rules': rules, 'apps': apps})


def niri_custom_binds():
    b = niri_get('binds')
    return dict(b) if isinstance(b, dict) else {}


def niri_bind_set(combo, cmd='', action='', title=''):
    combo = (combo or '').strip()
    if not combo or not re.fullmatch(r'[A-Za-z0-9_+.-]+', combo):
        return False
    binds = niri_custom_binds()
    binds[combo] = dict(cmd=cmd.strip(), action=action.strip(), title=title.strip())
    return niri_set('binds', binds)


def niri_bind_delete(combo):
    binds = niri_custom_binds()
    if combo not in binds:
        return True
    binds.pop(combo, None)
    return niri_set('binds', binds)


def niri_bind_rebind(old_combo, new_combo, cmd='', action='', title=''):
    """Atomically rebind a shortcut (replacing old_combo if it was custom) with niri validation."""
    new_combo = (new_combo or '').strip()
    if not new_combo or not re.fullmatch(r'[A-Za-z0-9_+.-]+', new_combo):
        return False
    binds = niri_custom_binds()
    if old_combo and old_combo != new_combo:
        binds.pop(old_combo, None)
    binds[new_combo] = dict(cmd=cmd.strip(), action=action.strip(), title=title.strip())
    return niri_set('binds', binds)


def niri_binds_all():
    """Read all keybinds from niri config.kdl + includes (plus our custom overrides)."""
    if UMBRIEL:
        seen = {k: dict(combo=k, title='', action=what, kind='action', custom=False) for k, what in umb.binds()}
    elif HYPRLAND:
        seen = {k: dict(combo=k, title='', action=what, kind='cmd', custom=False) for k, what in hypr.binds()}
    else:
        seen = {}
    for name, _args, _props, inner in _kdl(NIRI_CFG, deep=True) if not (UMBRIEL or HYPRLAND) else ():
        if name != 'binds':
            continue
        for bname, _ba, bprops, binner in inner:
            act_parts, is_cmd = [], False
            for cn, cargs, _cp, _ci in binner:
                if cn in ('spawn', 'spawn-sh') and cargs:
                    is_cmd = True
                    act_parts.append(' '.join(cargs))
                else:
                    act_parts.append(cn + (' ' + ' '.join(cargs) if cargs else ''))
            seen[bname] = dict(
                combo=bname,
                title=str(bprops.get('hotkey-overlay-title') or ''),
                action=' ; '.join(act_parts) if act_parts else '—',
                kind='cmd' if is_cmd else 'action',
                custom=False,
            )
    for combo, spec in niri_custom_binds().items():
        if isinstance(spec, dict):
            seen[combo] = dict(
                combo=combo,
                title=str(spec.get('title') or ''),
                action=spec.get('action') or spec.get('cmd') or '—',
                kind='action' if spec.get('action') else 'cmd',
                custom=True,
            )
    return list(seen.values())


def niri_app_set(app, value):
    """How opaque one program is, whatever the others are; None: like the others."""
    d = dict(niri_get('apps') or {})
    d.pop(app, None)
    if value is not None:
        d[app] = value
    return niri_set('apps', d)


def niri_forget():
    """Back to what niri's own configuration says about frames, columns and the mouse."""
    try:
        old = json.loads(NIRI_PREFS.read_text())
    except (OSError, ValueError):
        return True
    return niri_set_many({k: None for k in NIRI_FOUND if k in old})


def windows_open():
    """[(app id, its name)] of the open windows and of the programs that have a setting of their own."""
    rc, out, _ = run(['niri', 'msg', '-j', 'windows'])
    try:
        ids = [w.get('app_id') for w in json.loads(out)] if rc == 0 else []
    except (ValueError, AttributeError):
        ids = []
    ids = sorted({i for i in ids if i} | set(niri_get('apps') or {}))
    return [(i, app_name(i)) for i in ids]


def pick_window():
    """Let the user click any window on screen (niri pick-window) and return (app_id, title)."""
    if UMBRIEL or HYPRLAND:
        return None, None
    rc, out, _ = run(['niri', 'msg', '-j', 'pick-window'], timeout=60)
    if rc != 0 or not out:
        return None, None
    try:
        w = json.loads(out)
        if isinstance(w, dict) and w.get('app_id'):
            return str(w['app_id']), str(w.get('title') or '')
    except (ValueError, TypeError):
        pass
    return None, None


def app_name(app):
    from gi.repository import GioUnix
    for name in (app, app.lower(), app.split('.')[-1], app.split('.')[-1].lower()):
        try:
            return GioUnix.DesktopAppInfo.new(name + '.desktop').get_display_name()
        except (TypeError, AttributeError):
            continue
    return app


WOBBLE = STATE / 'wobble'         # read by niri itself (niri/glass/physics.patch), about once a second
WOBBLE_USUAL = {'drag': 100, 'swell': 100, 'jelly': 100, 'stretch': 100, 'bump': 100, 'train': 0}


def _wobble_read():
    """(is it switched on, how strong each physical effect of the windows is in percent)"""
    now, was = dict(WOBBLE_USUAL), {}
    try:
        lines = [line.split() for line in WOBBLE.read_text().splitlines()]
    except (OSError, ValueError):
        return True, now
    for words in lines:
        try:
            if len(words) == 1:                                # one number for everything but the last
                now.update({k: int(float(words[0])) for k in ('drag', 'swell', 'jelly', 'stretch', 'bump')})
            elif len(words) == 2 and words[0] in now:
                now[words[0]] = int(float(words[1]))
            elif len(words) == 3 and words[0] == 'was' and words[1] in now:
                was[words[1]] = int(float(words[2]))           # switched off: niri sees zeros and passes over these lines
        except (ValueError, OverflowError):
            pass
    return not was, dict(now, **was)


def _wobble_write(on, now):
    lines = ['%s %d' % (k, v if on else 0) for k, v in now.items()] + ([] if on else ['was %s %d' % item for item in now.items()])
    WOBBLE.parent.mkdir(parents=True, exist_ok=True)
    tmp = WOBBLE.with_suffix('.tmp')
    tmp.write_text('\n'.join(lines) + '\n')
    os.replace(tmp, WOBBLE)
    return True


def wobble_all():
    return _wobble_read()[1]


def wobble_set(key, value):
    on, now = _wobble_read()
    return _wobble_write(on, dict(now, **{key: int(value)}))


def wobble_on():
    return _wobble_read()[0]


def wobble_switch(on):
    return _wobble_write(bool(on), _wobble_read()[1])


def niri_set(key, value):
    return niri_set_many({key: value})


def _umbriel_set_many(values):
    prefs = _read_dict(NIRI_PREFS)
    old = json.loads(json.dumps(prefs))
    prefs = json.loads(json.dumps({k: v for k, v in dict(prefs, **values).items() if v is not None}))
    usual = dict(NIRI_DEFAULTS, **{k: v for k, v in umb.found().items() if k not in prefs})
    changes, was = [], prefs.setdefault('was', {})
    for path, v in umb.values(prefs, values, usual):       # what stood in config.toml before comes back when it is forgotten here
        name = '.'.join(path)
        if v is None:
            v = was.pop(name, None)
        else:
            was.setdefault(name, umb.value(path))
        changes.append((path, v))
    if 'binds' in values:
        changes += umb.key_changes(prefs.get('binds') or {}, old.get('binds') or {})
    snapshot(umb.CFG)
    if not umb.store(changes, umb.rules(prefs, usual)):
        return False
    NIRI_PREFS.parent.mkdir(parents=True, exist_ok=True)
    tmp = NIRI_PREFS.with_name(NIRI_PREFS.name + '.tmp')
    tmp.write_text(json.dumps(prefs, ensure_ascii=False))
    os.replace(tmp, NIRI_PREFS)
    return True


def _hypr_set_many(values):
    prefs = _read_dict(NIRI_PREFS)
    prefs = json.loads(json.dumps({k: v for k, v in dict(prefs, **values).items() if v is not None}))
    usual = dict(NIRI_DEFAULTS, **{k: v for k, v in hypr.found().items() if k not in prefs})
    if hypr.cfg_path().exists():
        snapshot(hypr.cfg_path())
    if not hypr.store(prefs, usual):
        return False
    NIRI_PREFS.parent.mkdir(parents=True, exist_ok=True)
    tmp = NIRI_PREFS.with_name(NIRI_PREFS.name + '.tmp')
    tmp.write_text(json.dumps(prefs, ensure_ascii=False))
    os.replace(tmp, NIRI_PREFS)
    return True


def niri_set_many(values):
    """Store the values (None: forget it), write desk-appearance.kdl anew, have niri check it; roll everything back on failure."""
    if UMBRIEL:
        return _umbriel_set_many(values)
    if HYPRLAND:
        return _hypr_set_many(values)
    old_prefs = NIRI_PREFS.read_bytes() if NIRI_PREFS.exists() else None
    old_kdl = NIRI_APP.read_bytes() if NIRI_APP.exists() else None
    old_cfg = NIRI_CFG.read_bytes()

    def put(path, data):
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, path)
    try:
        prefs = json.loads(old_prefs) if old_prefs else {}
        prefs = {k: v for k, v in dict(prefs, **values).items() if v is not None}
        NIRI_PREFS.parent.mkdir(parents=True, exist_ok=True)
        put(NIRI_PREFS, json.dumps(prefs, ensure_ascii=False).encode())
        if NIRI_INCLUDE not in old_cfg.decode():
            snapshot(NIRI_CFG)
            NIRI_CFG.write_text(old_cfg.decode().rstrip('\n') + '\n\n' + NIRI_INCLUDE + '\n')
        put(NIRI_APP, _niri_kdl().encode())
        rc, out, err = run(['niri', 'validate', '-c', str(NIRI_CFG)])
        if rc == 0:
            return True
    except Exception:
        pass
    if NIRI_CFG.read_bytes() != old_cfg:
        NIRI_CFG.write_bytes(old_cfg)
    for path, old in ((NIRI_APP, old_kdl), (NIRI_PREFS, old_prefs)):
        if old is None:
            path.unlink(missing_ok=True)
        else:
            put(path, old)
    return False


ANIM_LABELS = {'gentle': '柔和', 'pop-drop': '弹性', 'trial-original': '原版', 'original': '原版'}


def niri_presets():
    """Preset name -> file, from every *.kdl next to active.kdl (so users can drop in their own)."""
    if UMBRIEL or HYPRLAND:
        return {}
    d = NIRI_DIR / 'animation-presets'
    return {p.stem: p.name for p in sorted(d.glob('*.kdl')) if p.name != 'active.kdl' and 'before' not in p.stem} if d.is_dir() else {}


def niri_anim_get():
    try:
        cur = (NIRI_DIR / 'animation-presets/active.kdl').read_bytes()
    except OSError:
        return ''
    for k, f in niri_presets().items():
        try:
            if (NIRI_DIR / 'animation-presets' / f).read_bytes() == cur:
                return k
        except OSError:
            pass
    return 'custom'


def niri_anim_set(name):
    active = NIRI_DIR / 'animation-presets/active.kdl'
    src = NIRI_DIR / 'animation-presets' / niri_presets().get(name, '')
    if not src.is_file():
        return False
    old = active.read_bytes()
    tmp = active.with_suffix('.tmp')
    tmp.write_bytes(src.read_bytes())
    os.replace(tmp, active)
    rc, _, _ = run(['niri', 'validate', '-c', str(NIRI_CFG)])
    if rc != 0:
        active.write_bytes(old)
        return False
    return True


# ------------------------------------------------------------ health of the bar's background helpers
COMPONENTS = [
    dict(id='bar', name='顶栏', desc='栏本身，也负责启动其他组件', part=None, procs=['archipel/bar/bar.py']),
    dict(id='grok', name='Grok Bot', desc='栏上的小头像和 BOT 小队面板', part='grok', procs=['grok/strip_canvas.py', 'grok/grok_island.py']),
    dict(id='status', name='状态胶囊', desc='蓝牙、Wi-Fi、音量、亮度', part='status',
         procs=['status-capsule/capsule_canvas.py', 'status-capsule/status_island.py']),
    dict(id='tray', name='托盘岛', desc='▾ 托盘和中/英切换', part='tray', procs=['tray-island/tray_canvas.py', 'tray-island/tray_island.py']),
    dict(id='media', name='媒体胶囊', desc='正在播放', part='media', procs=['media-capsule/media_canvas.py', 'media-capsule/media_island.py']),
    dict(id='clock', name='时钟', desc='栏上时钟和日历岛', part='clock', procs=['clock-island/clock_canvas.py', 'clock-island/clock_island.py']),
    dict(id='notion', name='日程', desc='日程胶囊（规划系统）', part='agenda', procs=['notion-now/bar_canvas.py', 'notion-now/notion_island.py']),
    dict(id='ruler', name='中间刻度尺', desc='工作区与窗口', part='ruler', procs=['cyber-ruler/ruler.py']),
    dict(id='notifd', name='通知服务', desc='通知弹窗、通知列表和铃铛', part=None, procs=['notifd/notifd.py']),
]


def _procs():
    """[(pid, cmdline)] of this user's processes, read from /proc (pgrep -f would also match our own shells)."""
    out = []
    me = os.getpid()
    for d in os.listdir('/proc'):
        if not d.isdigit() or int(d) == me:
            continue
        try:
            raw = open('/proc/%s/cmdline' % d, 'rb').read()
        except OSError:
            continue
        if raw:
            out.append((int(d), raw.replace(b'\0', b' ').decode('utf-8', 'replace').strip()))
    return out


def _proc_pids(pattern, procs):
    # match a python interpreter running exactly that script, never a shell whose command mentions it
    return [pid for pid, cmd in procs if cmd.split(' ')[0].endswith(('python3', 'python')) and pattern in cmd]


def _drawn():
    """The helpers that are not needed because the bar draws those parts itself in the look it has now."""
    try:
        import tomllib
        own = tomllib.loads((HOUSE / 'config.toml').read_text()).get('bar') or {}
    except (OSError, ValueError, NameError):
        own = {}
    face = own.get('face') or ncfg_get('bar.default.face', 'capsules')
    if face == 'capsules':
        return ()
    return ('clock_canvas.py', 'bar_canvas.py', 'tray_canvas.py', 'bell_canvas.py', 'ruler.py', 'capsule_canvas.py', 'media_canvas.py') + (() if face == 'words' else ('strip_canvas.py',))


_HOSTED_SLOTS = {
    'grok/grok_island.py': 'grok',
    'status-capsule/status_island.py': 'status',
    'tray-island/tray_island.py': 'tray',
    'media-capsule/media_island.py': 'media',
    'clock-island/clock_island.py': 'clock',
    'notion-now/notion_island.py': 'notion',
    'notifd/notifd.py': 'notifd',
}


def _host_query(req, sock_name='host'):
    import socket
    sock = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel' / (sock_name + '.sock')
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(0.5)
            s.connect(str(sock))
            s.sendall((json.dumps(req) + '\n').encode())
            return json.loads(s.makefile().readline())
    except (OSError, ValueError):
        return None


def health():
    """{component id: (state, detail)}; state is ok / off / warn."""
    procs, drawn = _procs(), _drawn()
    lay = [n for names in bar_layout().values() for n in names]
    st = _host_query({'cmd': 'status'}) or {}
    slots = st.get('slots') if isinstance(st.get('slots'), dict) else {}
    out = {}
    for c in COMPONENTS:
        if c['part'] and c['part'] not in lay:
            out[c['id']] = ('warn', '没有放在栏上')
            continue
        missing = []
        for p in c['procs']:
            if p.split('/')[-1] in drawn:
                continue
            slot = _HOSTED_SLOTS.get(p)
            if slot and slots.get(slot):
                continue
            if not _proc_pids(p, procs):
                missing.append(p.split('/')[-1])
        out[c['id']] = ('off', '后台进程没有运行：' + '、'.join(missing)) if missing else ('ok', '正常运行')
    return out


def restart_component(cid):
    import signal
    if cid == 'bar':
        return run(['systemctl', '--user', 'restart', 'archipel.service'], 15)[0] == 0
    c = next((c for c in COMPONENTS if c['id'] == cid), None)
    if c is None:
        return False
    procs = _procs()
    restarted_host = False
    for p in c['procs']:
        for pid in _proc_pids(p, procs):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        slot = _HOSTED_SLOTS.get(p)
        if slot and not restarted_host:
            ans = _host_query({'cmd': 'restart', 'name': slot})
            if ans and ans.get('ok'):
                restarted_host = bool(ans.get('restarting_host'))
    return True                                  # the bar starts it again within a few seconds


# ------------------------------------------------------------ profiles, export/import & backups
PROFILES_DIR = HOUSE / 'profiles'
STYLE_FILE = HOME / '.local/state/desk-style/style.json'
PALETTE_FILE = HOUSE / 'palette.json'


def _read_dict(path):
    try:
        v = json.loads(Path(path).read_text())
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_dict(path, data):
    path = Path(path)
    snapshot(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.replace(tmp, path)


def bundle_capture(name=''):
    return dict(
        version=1,
        name=name,
        saved_at=time.strftime('%Y-%m-%d %H:%M:%S'),
        settings=_read_dict(STORE),
        niri=_read_dict(NIRI_PREFS),
        style=_read_dict(STYLE_FILE),
        palette=_read_dict(PALETTE_FILE),
    )


def bundle_apply(bundle):
    if not isinstance(bundle, dict) or not isinstance(bundle.get('settings'), dict):
        return False
    _write_dict(STORE, bundle['settings'])
    if isinstance(bundle.get('style'), dict) and bundle['style']:
        _write_dict(STYLE_FILE, bundle['style'])
    if isinstance(bundle.get('palette'), dict) and bundle['palette']:
        _write_dict(PALETTE_FILE, bundle['palette'])
    if isinstance(bundle.get('niri'), dict):
        # Replace niri appearance through niri validate so an invalid kdl never breaks niri
        old = _read_dict(NIRI_PREFS)
        diff = {k: None for k in old if k not in bundle['niri']}
        diff.update(bundle['niri'])
        niri_set_many(diff)
    m = bundle['settings'].get('minimize')
    if isinstance(m, dict):
        st = m.get('style') if m.get('style') in ('genie', 'scale', 'drop') else 'genie'
        ms = max(160, min(900, int(m.get('duration') or 420)))
        mf = STATE / 'archipel/minimize-style'
        try:
            mf.parent.mkdir(parents=True, exist_ok=True)
            tmp = mf.with_suffix('.tmp')
            tmp.write_text('%s\t%d\n' % (st, ms))
            os.replace(tmp, mf)
        except OSError:
            pass
    return True


def _safe_profile_id(name):
    slug = re.sub(r'[^\w\u4e00-\u9fff.-]+', '_', (name or '').strip()).strip('._')
    return slug[:48] or ('方案_' + time.strftime('%H%M%S'))


def profiles_list():
    if not PROFILES_DIR.is_dir():
        return []
    out = []
    for p in sorted(PROFILES_DIR.glob('*.json'), key=lambda f: f.stat().st_mtime, reverse=True):
        d = _read_dict(p)
        out.append(dict(
            id=p.stem,
            name=str(d.get('name') or p.stem),
            saved_at=str(d.get('saved_at') or time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))),
            face=((d.get('settings') or {}).get('bar') or {}).get('default', {}).get('face', 'capsules'),
            style=(d.get('style') or {}).get('style', 'black'),
            path=str(p),
        ))
    return out


def profile_save(name):
    pid = _safe_profile_id(name)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    p = PROFILES_DIR / (pid + '.json')
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(bundle_capture(name.strip() or pid), ensure_ascii=False, indent=2))
    os.replace(tmp, p)
    return pid


def profile_apply(pid):
    p = PROFILES_DIR / (pid + '.json')
    if not p.is_file():
        return False
    return bundle_apply(_read_dict(p))


def profile_delete(pid):
    p = PROFILES_DIR / (pid + '.json')
    try:
        p.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def profile_export(path=None):
    dst = Path(path).expanduser() if path else (HOME / ('Archipel-Config-%s.json' % time.strftime('%Y%m%d-%H%M%S')))
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(bundle_capture(dst.stem), ensure_ascii=False, indent=2))
        return str(dst)
    except OSError:
        return ''


def profile_import(path):
    p = Path(path).expanduser()
    if not p.is_file():
        return False
    return bundle_apply(_read_dict(p))


def backups_list():
    if not BACKUPS.is_dir():
        return []
    out = []
    for d in sorted((x for x in BACKUPS.iterdir() if x.is_dir()), reverse=True)[:15]:
        files = sorted(f.name for f in d.iterdir() if f.is_file())
        if files:
            out.append(dict(id=d.name, files=files, path=str(d)))
    return out


def backup_restore(stamp_id):
    d = BACKUPS / stamp_id
    if not d.is_dir():
        return False
    targets = {
        'settings.json': STORE,
        'niri-appearance.json': NIRI_PREFS,
        'palette.json': PALETTE_FILE,
        'style.json': STYLE_FILE,
        'we.json': WE_PREFS,
    }
    restored = 0
    for name, dst in targets.items():
        src = d / name
        if src.is_file():
            try:
                if name == 'niri-appearance.json':
                    data = _read_dict(src)
                    old = _read_dict(NIRI_PREFS)
                    diff = {k: None for k in old if k not in data}
                    diff.update(data)
                    if niri_set_many(diff):
                        restored += 1
                else:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    restored += 1
            except OSError:
                pass
    return restored > 0


def reset_section(kind):
    """Reset one logical settings group cleanly to Archipel defaults."""
    if kind == 'theme':
        ncfg_set('colors', {})
        ncfg_set('theme', {'shell_mode': 'dark', 'pure_black_dark': True, 'palette': 'default'})
        json_set(STYLE_FILE, 'accent', 'auto')
        return True
    if kind == 'bar':
        ncfg_set('bar.default', {'face': 'fused', 'tone': 'dark', 'size': 90, 'middle': 'deck', 'opens': 'touch'})
        ncfg_set('output', {})
        return True
    if kind in ('notifications', 'dock', 'launcher', 'lockscreen', 'osd', 'services', 'weather'):
        return ncfg_set(kind, {})
    return False


def open_path(path):
    try:
        subprocess.Popen(['xdg-open', str(Path(path).expanduser())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# ------------------------------------------------------------ recent edits (shown on Home)
RECENT_FILE = STATE / 'settings-recent.json'


def recent_list(limit=6):
    try:
        data = json.loads(RECENT_FILE.read_text())
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict) and x.get('title') and x.get('page')][:limit]
    except (OSError, ValueError):
        pass
    return []


def recent_push(title, page, page_title='', part=''):
    if not title or not page:
        return
    items = [x for x in recent_list(20) if not (x.get('title') == title and x.get('page') == page and x.get('part', '') == (part or ''))]
    items.insert(0, dict(title=str(title), page=str(page), page_title=str(page_title or ''), part=str(part or ''), at=int(time.time())))
    try:
        RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = RECENT_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(items[:8], ensure_ascii=False))
        os.replace(tmp, RECENT_FILE)
    except OSError:
        pass
