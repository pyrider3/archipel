#!/usr/bin/env python3
"""Umbriel, spoken to in the language of niri.

archipel asks niri for windows, workspaces and monitors, follows its events and gives it orders, all over $NIRI_SOCKET.
In Umbriel this program listens there instead (islands/kit/desk.py says where) and translates. It ends with the session.
Only what archipel uses is translated; other orders are answered with an error, as niri would.
"""
import fcntl
import json
import os
import queue
import shlex
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'islands/kit'))
import desk  # noqa: E402

UMBRIEL = os.environ.get('UMBRIEL_SOCKET', '')
TURNS = {'normal': 'Normal', '90': '90', '180': '180', '270': '270', 'flipped': 'Flipped', 'flipped-90': 'Flipped90',
         'flipped-180': 'Flipped180', 'flipped-270': 'Flipped270'}
# niri's order: Umbriel's, for those that need nothing else
PLAIN = {'FocusColumnLeft': 'window-focus-left', 'FocusColumnRight': 'window-focus-right', 'FocusColumnFirst': 'column-focus-first',
         'FocusColumnLast': 'column-focus-last', 'FocusWindowUp': 'window-focus-up', 'FocusWindowDown': 'window-focus-down',
         'FocusWindowPrevious': 'window-focus-last', 'FocusWorkspaceDown': 'workspace-next', 'FocusWorkspaceUp': 'workspace-previous',
         'FocusWorkspacePrevious': 'workspace-focus-last', 'MoveColumnLeft': 'column-move-left', 'MoveColumnRight': 'column-move-right',
         'MoveColumnToFirst': 'column-move-to-first', 'MoveColumnToLast': 'column-move-to-last', 'MoveWindowUp': 'window-move-up',
         'MoveWindowDown': 'window-move-down', 'MoveColumnToWorkspaceDown': 'column-move-to-workspace-next',
         'MoveColumnToWorkspaceUp': 'column-move-to-workspace-previous', 'MoveWindowToWorkspaceDown': 'window-move-to-workspace-next',
         'MoveWindowToWorkspaceUp': 'window-move-to-workspace-previous', 'MaximizeColumn': 'window-toggle-maximize',
         'MaximizeWindowToEdges': 'window-toggle-maximize-to-edges', 'CenterColumn': 'column-center', 'CenterWindow': 'window-center',
         'ConsumeWindowIntoColumn': 'window-consume-from-right', 'ExpelWindowFromColumn': 'window-consume-or-expel-right',
         'ConsumeOrExpelWindowLeft': 'window-consume-or-expel-left', 'ConsumeOrExpelWindowRight': 'window-consume-or-expel-right',
         'SwitchPresetColumnWidth': 'window-cycle-primary-extent', 'SwitchPresetWindowHeight': 'window-cycle-secondary-extent',
         'ToggleColumnTabbedDisplay': 'column-toggle-tabbed', 'ToggleWindowedFullscreen': 'window-toggle-windowed-fullscreen',
         'SwitchFocusBetweenFloatingAndTiling': 'window-focus-switch-floating', 'FocusMonitorLeft': 'output-focus-left',
         'FocusMonitorRight': 'output-focus-right', 'FocusMonitorUp': 'output-focus-up', 'FocusMonitorDown': 'output-focus-down',
         'FocusMonitorNext': 'output-focus-next', 'FocusMonitorPrevious': 'output-focus-previous', 'ToggleOverview': 'overview-toggle',
         'OpenOverview': 'overview-open', 'CloseOverview': 'overview-close', 'PowerOffMonitors': 'dpms-off', 'PowerOnMonitors': 'dpms-on',
         'LoadConfigFile': 'config-reload', 'ShowHotkeyOverlay': 'cheatsheet-toggle'}


class Refused(Exception):
    pass


def ask(what, wait=3.0):
    """Umbriel's answer to one request."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(wait)
        s.connect(UMBRIEL)
        s.sendall((json.dumps(what) + '\n').encode())
        d = json.loads(s.makefile().readline())
    if not isinstance(d, dict) or 'err' in d:
        raise Refused(str(d.get('err') if isinstance(d, dict) else d))
    return d.get('ok')


def do(action, **more):
    return ask(dict(cmd='action', action=action, **more))


# ---------------------------------------------------------------- names: theirs are words, niri's are numbers
def number(name):
    """The same number for the same window in every program, without a list (livewin.c knows this rule too)."""
    try:
        return int(name[:13], 16)
    except ValueError:
        return 0


def space_number(name):
    digits = ''.join(c for c in name if c.isdigit())
    return int(digits) if digits else 0


class World:
    """What Umbriel said last, and the same as niri would say it."""

    def __init__(self):
        self.lock = threading.RLock()
        self.names, self.places = {}, {}                   # number → their word; workspace number → (output, index)
        self.raw = dict(windows=[], workspaces=[], outputs=[])
        self.windows, self.spaces = {}, []
        self.layouts, self.overview = dict(names=[], current_idx=0), False
        self.used = {}                                     # when a window was last the one in use
        self.ears = []

    # --- translation
    def outputs(self, raw):
        out = {}
        for o in raw:
            modes = o.get('modes') or []
            now = next((i for i, m in enumerate(modes) if m.get('current')), None)
            size, at, whole = o.get('physical_size') or {}, o.get('position') or {}, o.get('logical_size') or {}
            on = bool(o.get('enabled', True)) and bool(whole)
            out[o['name']] = dict(
                name=o['name'], make=o.get('make') or '', model=o.get('model') or '', serial=o.get('serial') or None,
                physical_size=[size.get('width_mm', 0), size.get('height_mm', 0)] if size else None,
                modes=[dict(width=m['width'], height=m['height'], refresh_rate=m.get('refresh_mhz', 0), is_preferred=bool(m.get('preferred'))) for m in modes],
                current_mode=now if on else None, is_custom_mode=False,
                vrr_supported=o.get('adaptive_sync') is not None, vrr_enabled=bool(o.get('adaptive_sync')),
                logical=dict(x=at.get('x', 0), y=at.get('y', 0), width=whole['width'], height=whole['height'], scale=o.get('scale', 1.0),
                             transform=TURNS.get(str(o.get('transform', 'normal')), 'Normal')) if on else None)
        return out

    def look_windows(self):
        corner = {o['name']: o.get('position') or {} for o in self.raw['outputs']}
        kind = {w['id']: w.get('layout') for w in self.raw['workspaces']}
        lanes = {}                                         # tiled, but not in a strip: columns by where they stand
        for w in self.raw['windows']:
            if not w.get('floating') and w.get('column', -1) < 0:
                lanes.setdefault(w.get('workspace'), set()).add(w.get('x', 0))
        out = {}
        for w in self.raw['windows']:
            i, at = number(w['id']), corner.get(w.get('output'), {})
            self.names[i] = w['id']
            size, place = [w.get('w', 0), w.get('h', 0)], None
            if not w.get('floating'):
                if w.get('column', -1) >= 0:
                    place = [w['column'] + 1, max(0, w.get('row', 0)) + 1]
                else:
                    same = sorted(v.get('y', 0) for v in self.raw['windows'] if v.get('workspace') == w.get('workspace')
                                  and not v.get('floating') and v.get('x') == w.get('x'))
                    place = [sorted(lanes[w.get('workspace')]).index(w.get('x', 0)) + 1, same.index(w.get('y', 0)) + 1]
            if w.get('active') and i not in self.used:
                self.used[i] = time.monotonic()
            t = self.used.get(i)
            space = w.get('workspace') or ''
            out[i] = dict(
                id=i, title=w.get('title') or '', app_id=w.get('app_id') or '', pid=w.get('pid') if w.get('pid', -1) > 0 else None,
                workspace_id=space_number(space) if space in kind and not w.get('scratchpad') else None,
                is_focused=bool(w.get('active')), is_floating=bool(w.get('floating')), is_urgent=bool(w.get('urgent')),
                layout=dict(pos_in_scrolling_layout=place, tile_size=[float(v) for v in size], window_size=size,
                            tile_pos_in_workspace_view=[float(w.get('x', 0) - at.get('x', 0)), float(w.get('y', 0) - at.get('y', 0))] if w.get('visible') else None,
                            window_offset_in_tile=[0.0, 0.0]),
                focus_timestamp=dict(secs=int(t), nanos=int(t % 1 * 1e9)) if t else None)
        return out

    def look_spaces(self):
        out = []
        self.places = {}
        for w in self.raw['workspaces']:
            i = space_number(w['id'])
            self.places[i] = (w.get('output'), w.get('index', 1), w.get('name') if w.get('named') else None)
            out.append(dict(id=i, idx=w.get('index', 1), name=w.get('name') if w.get('named') else None, output=w.get('output'),
                            is_urgent=bool(w.get('urgent')), is_active=bool(w.get('active')), is_focused=bool(w.get('focused')),
                            active_window_id=number(w['focused_window']) if w.get('focused_window') else None))
        return out

    # --- news
    def tell(self, name, **what):
        line = json.dumps({name: what}, ensure_ascii=False) + '\n'
        for ear in list(self.ears):
            ear.put(line)

    def heard(self, kind, data):
        with self.lock:
            if kind == 'overview':
                self.overview = bool(data.get('open'))
                return self.tell('OverviewOpenedOrClosed', is_open=self.overview)
            if kind == 'keyboard_layout':
                return self.look_layouts(True)
            if kind not in self.raw or not isinstance(data, list):
                return None
            self.raw[kind] = data
            if kind == 'outputs':
                return None
            if kind == 'workspaces':
                new = self.look_spaces()
                if new != self.spaces:
                    self.spaces = new
                    self.tell('WorkspacesChanged', workspaces=new)
            new, old = self.look_windows(), self.windows
            self.windows = new
            for i in old:
                if i not in new:
                    self.used.pop(i, None)
                    self.names.pop(i, None)
                    self.tell('WindowClosed', id=i)
            moved = []
            for i, w in new.items():
                was = old.get(i)
                if was is None or any(was[k] != w[k] for k in ('title', 'app_id', 'workspace_id', 'is_floating', 'is_urgent')):
                    self.tell('WindowOpenedOrChanged', window=w)
                elif was['layout'] != w['layout']:
                    moved.append([i, w['layout']])
            if moved:
                self.tell('WindowLayoutsChanged', changes=moved)
            here, before = (next((i for i, w in d.items() if w['is_focused']), None) for d in (new, old))
            if here != before:
                if here is not None:
                    self.used[here] = time.monotonic()
                self.tell('WindowFocusChanged', id=here)

    def look_layouts(self, news=False):
        try:
            d = ask(dict(cmd='keyboard-layouts')) or {}
        except (OSError, ValueError, Refused):
            return
        self.layouts = dict(names=d.get('names') or [], current_idx=d.get('current_index', 0))
        if news:
            self.tell('KeyboardLayoutsChanged', keyboard_layouts=self.layouts)

    def follow(self):
        """Until Umbriel is gone."""
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(UMBRIEL)
            s.sendall(b'{"cmd":"subscribe","events":["outputs","workspaces","windows","overview","keyboard_layout"]}\n')
            for line in s.makefile():
                try:
                    e = json.loads(line)
                    if 'event' in e:
                        self.heard(e['event'], e.get('data'))
                except (ValueError, KeyError, TypeError, IndexError) as why:
                    print('bridge: %r' % why, file=sys.stderr)

    def ready(self):
        self.raw['outputs'] = ask(dict(cmd='outputs')) or []
        self.raw['workspaces'] = ask(dict(cmd='workspaces')) or []
        self.raw['windows'] = ask(dict(cmd='windows')) or []
        self.spaces, self.windows = self.look_spaces(), self.look_windows()
        self.look_layouts()

    # --- questions
    def answer(self, q):
        name, what = (q, None) if isinstance(q, str) else next(iter(q.items()))
        if name == 'Version':
            return dict(Version='umbriel (archipel)')
        if name == 'Outputs':
            return dict(Outputs=self.outputs(ask(dict(cmd='outputs')) or []))
        if name == 'FocusedOutput':
            raw = ask(dict(cmd='outputs')) or []
            here = next((o['name'] for o in raw if o.get('focused')), None)
            return dict(FocusedOutput=self.outputs(raw).get(here))
        if name in ('Windows', 'Workspaces', 'FocusedWindow'):
            with self.lock:
                if name == 'Workspaces':
                    return dict(Workspaces=self.spaces)
                rows = [dict(w, focus_timestamp=self.stamp(w['id'])) for w in self.windows.values()]
            return dict(Windows=rows) if name == 'Windows' else dict(FocusedWindow=next((w for w in rows if w['is_focused']), None))
        if name == 'Layers':
            levels = {'background': 'Background', 'bottom': 'Bottom', 'top': 'Top', 'overlay': 'Overlay'}
            grips = {'none': 'None', 'exclusive': 'Exclusive', 'on_demand': 'OnDemand'}
            return dict(Layers=[dict(namespace=v.get('namespace') or '', output=v.get('output') or '', layer=levels.get(v.get('layer'), 'Top'),
                                     keyboard_interactivity=grips.get(v.get('keyboard_interactivity'), 'None'))
                                for v in ask(dict(cmd='layers')) or [] if v.get('mapped', True)])
        if name == 'KeyboardLayouts':
            return dict(KeyboardLayouts=self.layouts)
        if name == 'OverviewState':
            return dict(OverviewState=dict(is_open=self.overview))
        if name == 'PickColor':
            return dict(PickedColor=pick())
        if name == 'Action':
            self.act(*next(iter(what.items())))
            return 'Handled'
        raise Refused('archipel does not translate %s for Umbriel' % name)

    def stamp(self, i):
        t = self.used.get(i)
        return dict(secs=int(t), nanos=int(t % 1 * 1e9)) if t else None

    # --- orders
    def window(self, i):
        with self.lock:
            if i is None:
                i = next((k for k, w in self.windows.items() if w['is_focused']), None)
            if i not in self.names:
                raise Refused('no such window')
            return self.names[i]

    def space(self, ref):
        kind, v = next(iter(ref.items()))
        with self.lock:
            if kind == 'Id':
                if v not in self.places:
                    raise Refused('no such workspace')
                out, index, _name = self.places[v]
                return dict(workspace=index, output=out)
            return dict(workspace=v)                       # Index, on the monitor in use, or Name

    def act(self, name, v):
        v = v or {}
        if name in PLAIN:
            do(PLAIN[name])
        elif name == 'FocusWindow':
            do('window-focus', window=self.window(v.get('id')))
        elif name == 'CloseWindow':
            do('window-close', window=self.window(v.get('id')))
        elif name == 'FocusWorkspace':
            do('workspace-switch', **self.space(v['reference']))
        elif name == 'FocusMonitor':
            place = next(((o, i) for o, i, _n in self.places.values() if o == v.get('output')), None)
            here = next((w['idx'] for w in self.spaces if w['output'] == v.get('output') and w['is_active']), None)
            if place is None:
                raise Refused('no such monitor')
            do('workspace-switch', workspace=here or place[1], output=place[0])
        elif name in ('ToggleWindowFloating', 'MoveWindowToFloating', 'MoveWindowToTiling'):
            i = v.get('id')
            word = self.window(i)
            floats = self.windows[number(word)]['is_floating']
            if name == 'ToggleWindowFloating' or floats != (name == 'MoveWindowToFloating'):
                do('window-toggle-floating', window=word)
        elif name in ('MoveWindowToWorkspace', 'MoveColumnToWorkspace'):
            # Umbriel only moves the window in use: go there, move it, come back
            where, focus = self.space(v['reference']), v.get('focus', True)
            i = v.get('window_id')
            back = next((k for k, w in self.windows.items() if w['is_focused']), None)
            if i is not None and i != back:
                do('window-focus', window=self.window(i))
            if name == 'MoveColumnToWorkspace':
                do('column-move-to-workspace', **where)
            else:
                do('window-move-to-workspace' if focus else 'window-move-to-workspace-silent', **where)
            if not focus and i is not None and back is not None and i != back:
                do('window-focus', window=self.window(back))
        elif name == 'FullscreenWindow':
            if v.get('id') is not None:
                do('window-focus', window=self.window(v['id']))
            do('window-toggle-fullscreen')
        elif name in ('SetColumnWidth', 'SetWindowWidth', 'SetWindowHeight'):
            side = 'secondary' if name == 'SetWindowHeight' else 'primary'
            kind, much = next(iter(v['change'].items()))
            if kind == 'SetProportion':
                do('window-set-%s-extent' % side, fraction=much / 100)
            elif kind == 'AdjustProportion':
                do('window-modify-%s-extent' % side, delta=much / 100)
            else:
                raise Refused('only widths in percent')
        elif name == 'Quit':
            do('session-quit', **(dict(skip_confirmation=True) if v.get('skip_confirmation') else {}))
        elif name == 'Spawn':
            do('spawn', command=shlex.join(v['command']))
        elif name == 'SpawnSh':
            do('spawn', command=v['command'])
        elif name == 'SwitchLayout':
            do('keyboard-layout-next')              # it knows no way back
        elif name in ('Screenshot', 'ScreenshotScreen', 'ScreenshotWindow'):
            subprocess.Popen([str(desk.ROOT / 'bin/archipel-screenshot'), 'region' if name == 'Screenshot' else 'screen'], start_new_session=True)
        elif name != 'DoScreenTransition':                 # that is only a fade
            raise Refused('archipel does not translate %s for Umbriel' % name)


def pick():
    """The colour of a point of the screen, or None after Escape. slurp shows the crosshair, grim takes the picture."""
    try:
        at = subprocess.run(['slurp', '-p', '-b', '00000000'], capture_output=True, text=True, timeout=60)
        if at.returncode:
            return None
        raw = subprocess.run(['grim', '-g', at.stdout.strip(), '-t', 'ppm', '-'], capture_output=True, timeout=5).stdout
        r, g, b = raw[-3:] if raw[:2] == b'P6' else ()
        return dict(rgb=[r / 255, g / 255, b / 255])
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Refused('slurp and grim are needed to pick a colour')


# ---------------------------------------------------------------- the door
def serve(conn, world):
    ear = None
    try:
        with conn, conn.makefile('r') as lines:
            for line in lines:
                try:
                    q = json.loads(line)
                    if q == 'EventStream':
                        ear = queue.Queue()
                        with world.lock:                   # first how things are, then what changes
                            ear.put('{"Ok":"Handled"}\n')
                            for name, what in (('WorkspacesChanged', dict(workspaces=world.spaces)), ('WindowsChanged', dict(windows=list(world.windows.values()))),
                                               ('KeyboardLayoutsChanged', dict(keyboard_layouts=world.layouts)), ('OverviewOpenedOrClosed', dict(is_open=world.overview)),
                                               ('ConfigLoaded', dict(failed=False))):
                                ear.put(json.dumps({name: what}, ensure_ascii=False) + '\n')
                            world.ears.append(ear)
                        break
                    out = dict(Ok=world.answer(q))
                except Refused as e:
                    out = dict(Err=str(e))
                except (ValueError, KeyError, TypeError, AttributeError, StopIteration, OSError) as e:
                    out = dict(Err='%s: %s' % (type(e).__name__, e))
                conn.sendall((json.dumps(out, ensure_ascii=False) + '\n').encode())
            while ear is not None:
                try:
                    conn.sendall(ear.get(timeout=30).encode())
                except queue.Empty:                        # quiet: is there still somebody?
                    conn.setblocking(False)
                    try:
                        if conn.recv(1) == b'':
                            break
                    except BlockingIOError:
                        pass
                    conn.setblocking(True)
    except OSError:
        pass
    finally:
        if ear in world.ears:
            world.ears.remove(ear)


def main():
    if not UMBRIEL:
        return 'This is not Umbriel.'
    path = desk.door()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(path.with_suffix('.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0                                           # there is one already
    world = World()
    world.ready()
    path.unlink(missing_ok=True)
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    os.chmod(path, 0o600)
    s.listen(32)

    def doorman():
        while True:
            conn, _ = s.accept()
            threading.Thread(target=serve, args=(conn, world), daemon=True).start()
    threading.Thread(target=doorman, daemon=True).start()
    try:
        world.follow()
    finally:
        path.unlink(missing_ok=True)
        path.with_suffix('.lock').unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
