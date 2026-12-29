"""archipel float: every window floats, or all are tiled again; new windows open the same way.

While they float our own dock is there too; afterwards the dock is as it was. "restore" (at login) only applies what was
chosen last. niri's rule is in ~/.config/niri/global-window-mode.kdl, which config.kdl includes.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

NIRI = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'niri'
RULE = NIRI / 'global-window-mode.kdl'
ORDER = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / 'archipel-order-before-float'
BEFORE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'archipel/dock-before-float'
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'settings-app'), str(ROOT / 'islands/kit')]
import desk  # noqa: E402
HYPR_RULE = desk.HYPR_CONF / 'archipel-float.lua'


def niri(*args):
    return subprocess.run(['niri', *args], check=True, capture_output=True, text=True, timeout=10).stdout


def windows():
    return json.loads(niri('msg', '-j', 'windows'))


def rule(floating):
    if desk.hyprland():
        old = HYPR_RULE.read_text() if HYPR_RULE.exists() else None
        new = '-- Written by "archipel float".\nhl.window_rule({ name = "archipel-global-float", match = { class = ".*" }, float = true })\n' if floating else ''
        if new == old:
            return
        if new:
            HYPR_RULE.parent.mkdir(parents=True, exist_ok=True)
            tmp = HYPR_RULE.with_suffix('.lua.tmp')
            tmp.write_text(new)
            os.replace(tmp, HYPR_RULE)
        else:
            HYPR_RULE.unlink(missing_ok=True)
        niri('msg', 'action', 'load-config-file')
        return
    old = RULE.read_text() if RULE.exists() else None
    if floating:
        new = ('// Written by "archipel float".\n'
               'window-rule {\n    open-floating true\n    background-effect { xray false; }\n}\n')
    else:
        # Floating windows can stack over other windows, so keep xray off for them even in tiling mode.
        new = ('// Written by "archipel float".\n'
               'window-rule {\n    open-floating false\n}\n'
               'window-rule {\n    match is-floating=true\n    background-effect { xray false; }\n}\n'
               'window-rule {\n    match is-floating=false\n    background-effect { xray true; }\n}\n')
    if new == old:
        return
    tmp = RULE.with_suffix('.kdl.tmp')
    tmp.write_text(new)
    os.replace(tmp, RULE)
    try:
        niri('validate', '--config', str(NIRI / 'config.kdl'))
        niri('msg', 'action', 'load-config-file')
    except (OSError, subprocess.SubprocessError):
        if old is not None:
            RULE.write_text(old)
        raise


def move(floating):
    for _ in range(2):                                    # again for windows that opened meanwhile
        for w in windows():
            if w['is_floating'] == floating:
                continue
            try:
                niri('msg', 'action', 'move-window-to-floating' if floating else 'move-window-to-tiling', '--id', str(w['id']))
            except subprocess.CalledProcessError:
                if any(x['id'] == w['id'] for x in windows()):          # it is not just closed
                    raise
        time.sleep(.1)


def columns():
    """The first window of every column of the focused workspace, from left to right, and the focused window."""
    all_, focused = windows(), json.loads(niri('msg', '-j', 'focused-window'))
    if not focused:
        return [], None
    here = [w for w in all_ if w['workspace_id'] == focused['workspace_id'] and w['layout'].get('pos_in_scrolling_layout')]
    here = [w for w in here if w['layout']['pos_in_scrolling_layout'][1] == 1]
    return [w['id'] for w in sorted(here, key=lambda w: w['layout']['pos_in_scrolling_layout'][0])], focused['id']


def reorder():
    """Tiling puts the windows next to the focused one: bring the columns in front of us back into their old order."""
    try:
        old = json.loads(ORDER.read_text())
        ORDER.unlink()
    except (OSError, ValueError):
        return
    now, focused = columns()
    want = [i for i in old if i in now] + [i for i in now if i not in old]
    for n, i in enumerate(want):
        if now[n] != i:
            niri('msg', 'action', 'focus-window', '--id', str(i))
            niri('msg', 'action', 'move-column-to-index', str(n + 1))
            now.remove(i)
            now.insert(n, i)
    if focused:
        niri('msg', 'action', 'focus-window', '--id', str(focused))


def dock(floating):
    import backend
    if floating:
        if not BEFORE.exists():
            BEFORE.parent.mkdir(parents=True, exist_ok=True)
            BEFORE.write_text(json.dumps(bool(backend.ncfg_get('dock.enabled', False))))
            backend.ncfg_set('dock.enabled', True)
            # Ask the unified Cairo host first for instant startup; fall back to standalone only if host isn't running.
            ans = backend._host_query({'cmd': 'ensure', 'name': 'dock'})
            if not (ans and ans.get('ok')):
                subprocess.Popen(['python3', str(ROOT / 'islands/kit/run.py'), str(ROOT / 'islands/dock/dock_island.py')], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif BEFORE.exists():
        backend.ncfg_set('dock.enabled', json.loads(BEFORE.read_text()) is True)
        BEFORE.unlink()


def main(want=''):
    if want not in ('', 'on', 'off', 'state', 'restore'):
        print('archipel float [on | off | state]')
        return 2
    with open(Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / ('niri-global-mode-%d.lock' % os.getuid()), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = (HYPR_RULE.exists() and 'float = true' in HYPR_RULE.read_text()) if desk.hyprland() else (RULE.exists() and 'open-floating true' in RULE.read_text())
        if want != 'state':
            now = {'on': True, 'off': False, 'restore': now}.get(want, not now)
            try:
                if now and want != 'restore':
                    ORDER.write_text(json.dumps(columns()[0]))
                rule(now)
                dock(now)
                move(now)
                if not now:
                    reorder()
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                print('没有切换成功：%s' % e, file=sys.stderr)
                return 1
        print('浮动' if now else '平铺')
    return 0
