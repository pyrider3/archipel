#!/usr/bin/env python3
"""Hyprland, spoken to in the language of niri.

archipel asks niri for windows, workspaces and monitors, follows its events and gives it orders, all over $NIRI_SOCKET.
In Hyprland this program listens there instead (islands/kit/desk.py says where) and translates via Hyprland's native
.socket.sock and .socket2.sock. Supports both Hyprland 0.57+ Lua dispatchers and classic Hyprland (<0.57) dispatchers.
"""
import fcntl
import hashlib
import json
import os
import queue
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'islands/kit'))
import desk  # noqa: E402

TURNS = {0: 'Normal', 1: '90', 2: '180', 3: '270', 4: 'Flipped', 5: 'Flipped90', 6: 'Flipped180', 7: 'Flipped270'}
LAYERS = {'0': 'Background', '1': 'Bottom', '2': 'Top', '3': 'Overlay'}
MODE_RE = re.compile(r'^(\d+)x(\d+)@([0-9.]+)Hz$')


class Refused(Exception):
    pass


def lua_str(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r') + '"'


def ask_raw(command, wait=3.0):
    """Send one raw IPC command to Hyprland's .socket.sock and return the UTF-8 response."""
    sock_path = desk.hypr_socket(1)
    if not sock_path:
        raise Refused('HYPRLAND_INSTANCE_SIGNATURE is not set')
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(wait)
        s.connect(str(sock_path))
        s.sendall(command.encode('utf-8'))
        chunks = []
        while True:
            part = s.recv(65536)
            if not part:
                break
            chunks.append(part)
    return b''.join(chunks).decode('utf-8', errors='replace')


def ask_json(command, wait=3.0):
    raw = ask_raw('j/' + command, wait=wait).strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError as e:
        raise Refused('Hyprland returned non-JSON for %s: %s' % (command, raw[:120])) from e


def win_number(client):
    """Deterministic 52-bit window ID. Matches notifd/livewin/livewin.c (LIVEWIN_HEX=1) via stableId."""
    sid = str(client.get('stableId') or client.get('stable_id') or '').strip().lower()
    if sid and all(c in '0123456789abcdef' for c in sid):
        return int(sid[:13], 16)
    addr = str(client.get('address') or '').strip().lower().removeprefix('0x')
    if addr and all(c in '0123456789abcdef' for c in addr):
        return int(addr[:13], 16)
    return 0


def ws_number(ws):
    """Positive integer ID for a Hyprland workspace (supports numbered and 0.57+ idless named workspaces)."""
    wid = ws.get('id')
    if isinstance(wid, int) and wid > 0:
        return wid
    name = str(ws.get('name') or '')
    if name.isdigit():
        return int(name)
    key = str(ws.get('address') or name or '0')
    return 100000 + (int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % 900000)


def is_special_ws(ws):
    if not isinstance(ws, dict):
        return True
    if ws.get('type') == 'special':
        return True
    wid = ws.get('id')
    if isinstance(wid, int) and wid < 0:
        return True
    return str(ws.get('name') or '').startswith('special:')


def parse_modes(raw_modes, cur_w, cur_h, cur_hz):
    modes = []
    cur_idx = None
    best_diff = 1e9
    for idx, text in enumerate(raw_modes or ()):
        m = MODE_RE.match(str(text).strip())
        if not m:
            continue
        w, h, hz = int(m[1]), int(m[2]), round(float(m[3]) * 1000)
        modes.append(dict(width=w, height=h, refresh_rate=hz, is_preferred=(idx == 0)))
        if w == cur_w and h == cur_h:
            diff = abs(hz - round(cur_hz * 1000))
            if diff < best_diff:
                best_diff = diff
                cur_idx = len(modes) - 1
    if not modes and cur_w and cur_h:
        modes.append(dict(width=cur_w, height=cur_h, refresh_rate=round(cur_hz * 1000), is_preferred=True))
        cur_idx = 0
    return modes, cur_idx


class World:
    """What Hyprland said last, translated into niri's exact data structures and event stream."""

    def __init__(self):
        self.lock = threading.RLock()
        self.lua_mode = True
        self.addrs = {}                                    # niri int id -> '0x...' Hyprland address
        self.addr_to_id = {}                               # '0x...' (lower) -> niri int id
        self.ws_meta = {}                                  # niri ws id -> (output, hypr_ref, tiled_layout, name)
        self.raw = dict(monitors=[], workspaces=[], clients=[], active={})
        self.windows, self.spaces = {}, []
        self.layouts = dict(names=[], current_idx=0)
        self.main_kb = ''
        self.used = {}                                     # niri window id -> monotonic timestamp
        self.ears = []

    def detect_mode(self):
        """Detect whether Hyprland uses the 0.57+ Lua dispatcher or classic string dispatchers."""
        try:
            ver = ask_json('version') or {}
            tag = str(ver.get('tag') or ver.get('version') or '')
            m = re.search(r'(\d+)\.(\d+)', tag)
            if m and (int(m[1]), int(m[2])) < (0, 57):
                self.lua_mode = False
                return
            out = ask_raw('eval return 1', wait=1.5)
            self.lua_mode = 'only supported with the lua' not in out.lower() and 'unknown request' not in out.lower()
        except (OSError, ValueError, Refused):
            self.lua_mode = True

    def dispatch(self, lua_expr, classic_cmd):
        cmd = ('dispatch ' + lua_expr) if self.lua_mode else ('dispatch ' + classic_cmd)
        reply = ask_raw(cmd).strip()
        if reply and reply.lower() not in ('ok', 'nil'):
            # Hyprland Lua dispatch returns empty/ok on success; errors start with error text
            if any(w in reply.lower() for w in ('error', 'invalid', 'unknown', 'failed', 'attempt to')):
                raise Refused(reply[:200])

    # --- translation
    def outputs(self, raw):
        out = {}
        for o in raw or ():
            name = o.get('name') or ''
            if not name:
                continue
            on = not bool(o.get('disabled'))
            w, h = int(o.get('width') or 0), int(o.get('height') or 0)
            scale = float(o.get('scale') or 1.0) or 1.0
            hz = float(o.get('refreshRate') or 60.0)
            tr = int(o.get('transform') or 0)
            lw, lh = max(1, round(w / scale)), max(1, round(h / scale))
            if tr in (1, 3, 5, 7):
                lw, lh = lh, lw
            modes, cur_idx = parse_modes(o.get('availableModes'), w, h, hz)
            hw = o.get('hardwareDetails') if isinstance(o.get('hardwareDetails'), dict) else {}
            pw, ph = int(o.get('physicalWidth') or 0), int(o.get('physicalHeight') or 0)
            out[name] = dict(
                name=name, make=o.get('make') or '', model=o.get('model') or '', serial=o.get('serial') or None,
                physical_size=[pw, ph] if pw and ph else None,
                modes=modes, current_mode=cur_idx if on else None, is_custom_mode=False,
                vrr_supported=bool(hw.get('vrrCapable', True)), vrr_enabled=bool(o.get('vrr')),
                logical=dict(x=int(o.get('x') or 0), y=int(o.get('y') or 0), width=lw, height=lh,
                             scale=scale, transform=TURNS.get(tr, 'Normal')) if on else None)
        return out

    def _ws_key(self, ws):
        if not isinstance(ws, dict):
            return None
        if ws.get('address'):
            return ('addr', str(ws['address']).lower())
        if ws.get('id') is not None:
            return ('id', ws['id'])
        if ws.get('name'):
            return ('name', str(ws['name']))
        return None

    def look_spaces(self):
        mons = self.raw.get('monitors') or []
        focused_mon = next((m.get('name') for m in mons if m.get('focused')), None)
        active_keys = {}
        for m in mons:
            aw = m.get('activeWorkspace')
            k = self._ws_key(aw)
            if k is not None:
                active_keys[m.get('name')] = k

        rows = [w for w in (self.raw.get('workspaces') or []) if not is_special_ws(w)]
        # Sort stably per monitor by numeric id then name
        rows.sort(key=lambda w: (str(w.get('monitor') or ''), ws_number(w), str(w.get('name') or '')))
        per_mon = {}
        out = []
        self.ws_meta = {}
        for w in rows:
            wid = ws_number(w)
            mon = w.get('monitor') or ''
            per_mon[mon] = per_mon.get(mon, 0) + 1
            idx = per_mon[mon]
            raw_name = str(w.get('name') or '')
            named = None if raw_name.isdigit() else (raw_name or None)
            wk = self._ws_key(w)
            is_active = wk is not None and active_keys.get(mon) == wk
            is_focused = is_active and mon == focused_mon
            # Hyprland reference for switching: integer id if available, else name:<name>
            hypr_ref = w['id'] if isinstance(w.get('id'), int) and w['id'] > 0 else ('name:' + raw_name if raw_name else idx)
            self.ws_meta[wid] = (mon, hypr_ref, str(w.get('tiledLayout') or ''), raw_name)
            last_addr = str(w.get('lastwindow') or '').lower()
            act_win = self.addr_to_id.get(last_addr) if last_addr and last_addr != '0x0' else None
            out.append(dict(
                id=wid, idx=idx, name=named, output=mon,
                is_urgent=bool(w.get('hasUrgent') or w.get('has_urgent')),
                is_active=is_active, is_focused=is_focused, active_window_id=act_win))
        return out

    def look_windows(self):
        mons = self.raw.get('monitors') or []
        mon_by_id = {m.get('id'): m for m in mons if m.get('id') is not None}
        mon_by_name = {m.get('name'): m for m in mons if m.get('name')}
        active_addr = str((self.raw.get('active') or {}).get('address') or '').lower()

        clients = [c for c in (self.raw.get('clients') or []) if c.get('mapped', True) and not c.get('hidden')]
        # Build workspace key -> niri ws_id map
        ws_map = {}
        for w in (self.raw.get('workspaces') or []):
            if not is_special_ws(w):
                wid = ws_number(w)
                for k in (self._ws_key(w), ('id', w.get('id')) if w.get('id') is not None else None,
                          ('name', str(w.get('name') or '')) if w.get('name') else None):
                    if k is not None:
                        ws_map[k] = wid

        # Group tiled windows by workspace to synthesize column/row positions
        lanes = {}
        ws_of_client = {}
        for c in clients:
            cws = c.get('workspace') or {}
            wid = None
            if not is_special_ws(cws):
                for k in (self._ws_key(cws), ('id', cws.get('id')) if cws.get('id') is not None else None,
                          ('name', str(cws.get('name') or '')) if cws.get('name') else None):
                    if k in ws_map:
                        wid = ws_map[k]
                        break
                if wid is None and isinstance(cws.get('id'), int) and cws['id'] > 0:
                    wid = cws['id']
            ws_of_client[c.get('address')] = wid
            if not c.get('floating') and wid is not None:
                at = c.get('at') or [0, 0]
                lanes.setdefault(wid, set()).add(int(at[0]))

        now = time.monotonic()
        out = {}
        self.addrs = {}
        self.addr_to_id = {}
        for c in clients:
            i = win_number(c)
            if not i:
                continue
            addr = str(c.get('address') or '')
            addr_lo = addr.lower()
            self.addrs[i] = addr
            self.addr_to_id[addr_lo] = i

            wid = ws_of_client.get(addr)
            at = c.get('at') or [0, 0]
            sz = c.get('size') or [0, 0]
            mon = mon_by_id.get(c.get('monitor')) or mon_by_name.get(str(c.get('monitor') or '')) or {}
            mx, my = float(mon.get('x') or 0), float(mon.get('y') or 0)
            place = None
            if not c.get('floating') and wid is not None and wid in lanes:
                cols = sorted(lanes[wid])
                same_x = sorted(int((v.get('at') or [0, 0])[1]) for v in clients
                                if ws_of_client.get(v.get('address')) == wid and not v.get('floating') and int((v.get('at') or [0, 0])[0]) == int(at[0]))
                place = [cols.index(int(at[0])) + 1, same_x.index(int(at[1])) + 1]

            fh = c.get('focusHistoryID')
            focused = (addr_lo == active_addr) if active_addr and active_addr != '0x0' else (fh == 0)
            if i not in self.used:
                if focused:
                    self.used[i] = now
                elif isinstance(fh, int) and fh >= 0:
                    self.used[i] = max(1.0, now - (fh + 1) * 0.05)
            elif focused:
                self.used[i] = max(self.used[i], now)
            t = self.used.get(i)

            out[i] = dict(
                id=i, title=c.get('title') or '', app_id=c.get('class') or c.get('initialClass') or '',
                pid=c.get('pid') if isinstance(c.get('pid'), int) and c['pid'] > 0 else None,
                workspace_id=wid, is_focused=bool(focused), is_floating=bool(c.get('floating')),
                is_urgent=bool(c.get('urgent')),
                layout=dict(
                    pos_in_scrolling_layout=place,
                    tile_size=[float(sz[0]), float(sz[1])],
                    window_size=[int(sz[0]), int(sz[1])],
                    tile_pos_in_workspace_view=[float(at[0]) - mx, float(at[1]) - my] if c.get('visible', True) else None,
                    window_offset_in_tile=[0.0, 0.0]),
                focus_timestamp=dict(secs=int(t), nanos=int(t % 1 * 1e9)) if t else None)
        return out

    def look_layouts(self, news=False):
        try:
            devs = ask_json('devices') or {}
        except (OSError, ValueError, Refused):
            return
        kbs = devs.get('keyboards') or []
        kb = next((k for k in kbs if k.get('main')), kbs[0] if kbs else None)
        if not kb:
            return
        self.main_kb = str(kb.get('name') or '')
        raw_layouts = [s.strip() for s in str(kb.get('layout') or '').split(',') if s.strip()]
        idx = int(kb.get('active_layout_index') or 0)
        keymap = str(kb.get('active_keymap') or '')
        names = raw_layouts if raw_layouts else ([keymap] if keymap else [])
        if keymap and 0 <= idx < len(names):
            names[idx] = keymap
        new_l = dict(names=names, current_idx=min(idx, max(0, len(names) - 1)))
        if new_l != self.layouts:
            self.layouts = new_l
            if news:
                self.tell('KeyboardLayoutsChanged', keyboard_layouts=self.layouts)

    def sync_all(self, emit=True):
        try:
            mons = ask_json('monitors all') or []
            spaces_raw = ask_json('workspaces') or []
            clients_raw = ask_json('clients') or []
            active_raw = ask_json('activewindow') or {}
        except (OSError, ValueError, Refused):
            return
        with self.lock:
            self.raw = dict(monitors=mons, workspaces=spaces_raw, clients=clients_raw, active=active_raw)
            old_w, old_s = self.windows, self.spaces
            new_w = self.look_windows()
            self.windows = new_w
            new_s = self.look_spaces()
            self.spaces = new_s
            if not emit:
                return
            if new_s != old_s:
                self.tell('WorkspacesChanged', workspaces=new_s)
            for i in list(old_w):
                if i not in new_w:
                    self.used.pop(i, None)
                    self.tell('WindowClosed', id=i)
            moved = []
            for i, w in new_w.items():
                was = old_w.get(i)
                if was is None or any(was[k] != w[k] for k in ('title', 'app_id', 'workspace_id', 'is_floating', 'is_urgent')):
                    self.tell('WindowOpenedOrChanged', window=w)
                elif was['layout'] != w['layout']:
                    moved.append([i, w['layout']])
            if moved:
                self.tell('WindowLayoutsChanged', changes=moved)
            here, before = (next((i for i, w in d.items() if w['is_focused']), None) for d in (new_w, old_w))
            if here != before:
                if here is not None:
                    self.used[here] = time.monotonic()
                self.tell('WindowFocusChanged', id=here)

    # --- news
    def tell(self, name, **what):
        line = json.dumps({name: what}, ensure_ascii=False) + '\n'
        for ear in list(self.ears):
            ear.put(line)

    def heard(self, event, _data):
        if event == 'configreloaded':
            self.tell('ConfigLoaded', failed=False)
            self.sync_all(True)
            return
        if event == 'activelayout':
            self.look_layouts(True)
            return
        if event in (
            'openwindow', 'closewindow', 'activewindow', 'activewindowv2', 'windowtitle', 'windowtitlev2',
            'movewindow', 'movewindowv2', 'changefloatingmode', 'fullscreen', 'urgent', 'pin',
            'workspace', 'workspacev2', 'createworkspace', 'createworkspacev2', 'destroyworkspace', 'destroyworkspacev2',
            'focusedmon', 'focusedmonv2', 'moveworkspace', 'moveworkspacev2', 'renameworkspace',
            'monitoradded', 'monitoraddedv2', 'monitorremoved', 'monitorremovedv2',
        ):
            self.sync_all(True)

    def follow(self):
        """Follow Hyprland's .socket2.sock until the compositor exits."""
        sock_path = desk.hypr_socket(2)
        if not sock_path:
            return
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(sock_path))
            for line in s.makefile('r', encoding='utf-8', errors='replace'):
                line = line.rstrip('\r\n')
                if '>>' not in line:
                    continue
                ev, data = line.split('>>', 1)
                try:
                    self.heard(ev, data)
                except (ValueError, KeyError, TypeError, IndexError, OSError) as why:
                    print('hypr-bridge: %r' % why, file=sys.stderr)

    def ready(self):
        self.detect_mode()
        self.sync_all(emit=False)
        self.look_layouts(news=False)

    # --- questions
    def answer(self, q):
        name, what = (q, None) if isinstance(q, str) else next(iter(q.items()))
        if name == 'Version':
            return dict(Version='hyprland (archipel)')
        if name == 'Outputs':
            return dict(Outputs=self.outputs(ask_json('monitors all') or []))
        if name == 'FocusedOutput':
            raw = ask_json('monitors all') or []
            here = next((o['name'] for o in raw if o.get('focused')), None)
            return dict(FocusedOutput=self.outputs(raw).get(here))
        if name in ('Windows', 'Workspaces', 'FocusedWindow'):
            with self.lock:
                if name == 'Workspaces':
                    return dict(Workspaces=self.spaces)
                rows = [dict(w, focus_timestamp=self.stamp(w['id'])) for w in self.windows.values()]
            return dict(Windows=rows) if name == 'Windows' else dict(FocusedWindow=next((w for w in rows if w['is_focused']), None))
        if name == 'Layers':
            raw = ask_json('layers') or {}
            out = []
            for mon, info in raw.items():
                levels = (info or {}).get('levels') or {}
                for lv, items in levels.items():
                    for item in items or ():
                        out.append(dict(
                            namespace=item.get('namespace') or '', output=mon,
                            layer=LAYERS.get(str(lv), 'Top'), keyboard_interactivity='None'))
            return dict(Layers=out)
        if name == 'KeyboardLayouts':
            return dict(KeyboardLayouts=self.layouts)
        if name == 'OverviewState':
            return dict(OverviewState=dict(is_open=False))
        if name == 'PickColor':
            return dict(PickedColor=pick())
        if name == 'Action':
            self.act(*next(iter(what.items())))
            return 'Handled'
        raise Refused('archipel does not translate %s for Hyprland' % name)

    def stamp(self, i):
        t = self.used.get(i)
        return dict(secs=int(t), nanos=int(t % 1 * 1e9)) if t else None

    # --- orders
    def _addr(self, i):
        with self.lock:
            if i is None:
                i = next((k for k, w in self.windows.items() if w['is_focused']), None)
            if i not in self.addrs:
                raise Refused('no such window')
            return self.addrs[i]

    def _space_ref(self, ref):
        kind, v = next(iter(ref.items()))
        with self.lock:
            if kind == 'Id':
                meta = self.ws_meta.get(v)
                if not meta:
                    raise Refused('no such workspace')
                return meta[1]
            if kind == 'Name':
                return 'name:' + str(v)
            return int(v) if str(v).isdigit() else str(v)

    def _scrolling_now(self):
        with self.lock:
            fw = next((w for w in self.windows.values() if w['is_focused']), None)
            wid = fw['workspace_id'] if fw else next((s['id'] for s in self.spaces if s['is_focused']), None)
            meta = self.ws_meta.get(wid) if wid else None
            return bool(meta and meta[2] == 'scrolling')

    def _ws_lua_val(self, ref_val):
        return str(ref_val) if isinstance(ref_val, int) else lua_str(ref_val)

    def act(self, name, v):
        v = v or {}
        scroll = self._scrolling_now()
        # Directional focus & move
        if name == 'FocusColumnLeft':
            if scroll:
                self.dispatch('hl.dsp.layout("focus l")', 'layoutmsg focus l')
            else:
                self.dispatch('hl.dsp.focus({ direction = "left" })', 'movefocus l')
        elif name == 'FocusColumnRight':
            if scroll:
                self.dispatch('hl.dsp.layout("focus r")', 'layoutmsg focus r')
            else:
                self.dispatch('hl.dsp.focus({ direction = "right" })', 'movefocus r')
        elif name == 'FocusColumnFirst':
            self.dispatch('hl.dsp.layout("fit tobeg")' if scroll else 'hl.dsp.focus({ direction = "left" })',
                          'layoutmsg fit tobeg' if scroll else 'movefocus l')
        elif name == 'FocusColumnLast':
            self.dispatch('hl.dsp.layout("fit toend")' if scroll else 'hl.dsp.focus({ direction = "right" })',
                          'layoutmsg fit toend' if scroll else 'movefocus r')
        elif name == 'FocusWindowUp':
            self.dispatch('hl.dsp.focus({ direction = "up" })', 'movefocus u')
        elif name == 'FocusWindowDown':
            self.dispatch('hl.dsp.focus({ direction = "down" })', 'movefocus d')
        elif name == 'FocusWindowPrevious':
            self.dispatch('hl.dsp.focus({ urgent_or_last = true })', 'focuscurrentorlast')
        elif name == 'FocusWindow':
            addr = self._addr(v.get('id'))
            self.dispatch('hl.dsp.focus({ window = %s })' % lua_str('address:' + addr), 'focuswindow address:' + addr)
        elif name == 'CloseWindow':
            if v.get('id') is None:
                self.dispatch('hl.dsp.window.close()', 'killactive')
            else:
                addr = self._addr(v['id'])
                self.dispatch('hl.dsp.window.close({ window = %s })' % lua_str('address:' + addr), 'closewindow address:' + addr)
        elif name == 'FocusWorkspace':
            ref = self._space_ref(v['reference'])
            self.dispatch('hl.dsp.focus({ workspace = %s })' % self._ws_lua_val(ref), 'workspace %s' % ref)
        elif name == 'FocusWorkspaceDown':
            self.dispatch('hl.dsp.focus({ workspace = "r+1" })', 'workspace r+1')
        elif name == 'FocusWorkspaceUp':
            self.dispatch('hl.dsp.focus({ workspace = "r-1" })', 'workspace r-1')
        elif name == 'FocusWorkspacePrevious':
            self.dispatch('hl.dsp.focus({ workspace = "previous" })', 'workspace previous')
        elif name == 'FocusMonitor':
            mon = str(v.get('output') or '')
            self.dispatch('hl.dsp.focus({ monitor = %s })' % lua_str(mon), 'focusmonitor ' + mon)
        elif name in ('FocusMonitorLeft', 'FocusMonitorRight', 'FocusMonitorUp', 'FocusMonitorDown', 'FocusMonitorNext', 'FocusMonitorPrevious'):
            m = {'FocusMonitorLeft': 'l', 'FocusMonitorRight': 'r', 'FocusMonitorUp': 'u', 'FocusMonitorDown': 'd',
                 'FocusMonitorNext': '+1', 'FocusMonitorPrevious': '-1'}[name]
            self.dispatch('hl.dsp.focus({ monitor = %s })' % lua_str(m), 'focusmonitor ' + m)
        elif name == 'MoveColumnLeft':
            self.dispatch('hl.dsp.layout("swapcol l")' if scroll else 'hl.dsp.window.move({ direction = "left" })',
                          'layoutmsg swapcol l' if scroll else 'movewindow l')
        elif name == 'MoveColumnRight':
            self.dispatch('hl.dsp.layout("swapcol r")' if scroll else 'hl.dsp.window.move({ direction = "right" })',
                          'layoutmsg swapcol r' if scroll else 'movewindow r')
        elif name == 'MoveWindowUp':
            self.dispatch('hl.dsp.window.move({ direction = "up" })', 'movewindow u')
        elif name == 'MoveWindowDown':
            self.dispatch('hl.dsp.window.move({ direction = "down" })', 'movewindow d')
        elif name in ('MoveWindowToWorkspace', 'MoveColumnToWorkspace'):
            ref = self._space_ref(v['reference'])
            follow = bool(v.get('focus', True))
            wid = v.get('window_id')
            if wid is not None:
                addr = self._addr(wid)
                self.dispatch('hl.dsp.window.move({ workspace = %s, follow = %s, window = %s })'
                              % (self._ws_lua_val(ref), 'true' if follow else 'false', lua_str('address:' + addr)),
                              '%s %s,address:%s' % ('movetoworkspace' if follow else 'movetoworkspacesilent', ref, addr))
            else:
                self.dispatch('hl.dsp.window.move({ workspace = %s, follow = %s })'
                              % (self._ws_lua_val(ref), 'true' if follow else 'false'),
                              '%s %s' % ('movetoworkspace' if follow else 'movetoworkspacesilent', ref))
        elif name in ('MoveWindowToWorkspaceDown', 'MoveColumnToWorkspaceDown'):
            self.dispatch('hl.dsp.window.move({ workspace = "r+1", follow = true })', 'movetoworkspace r+1')
        elif name in ('MoveWindowToWorkspaceUp', 'MoveColumnToWorkspaceUp'):
            self.dispatch('hl.dsp.window.move({ workspace = "r-1", follow = true })', 'movetoworkspace r-1')
        elif name in ('ToggleWindowFloating', 'MoveWindowToFloating', 'MoveWindowToTiling'):
            act_map = {'ToggleWindowFloating': ('toggle', 'togglefloating'), 'MoveWindowToFloating': ('float', 'setfloating'),
                       'MoveWindowToTiling': ('tile', 'settiled')}[name]
            if v.get('id') is not None:
                addr = self._addr(v['id'])
                self.dispatch('hl.dsp.window.float({ action = %s, window = %s })' % (lua_str(act_map[0]), lua_str('address:' + addr)),
                              '%s address:%s' % (act_map[1], addr))
            else:
                self.dispatch('hl.dsp.window.float({ action = %s })' % lua_str(act_map[0]), act_map[1])
        elif name in ('MaximizeColumn', 'MaximizeWindowToEdges'):
            self.dispatch('hl.dsp.window.fullscreen({ mode = "maximized", action = "toggle" })', 'fullscreen 1')
        elif name in ('FullscreenWindow', 'ToggleWindowedFullscreen'):
            if v.get('id') is not None:
                addr = self._addr(v['id'])
                self.dispatch('hl.dsp.focus({ window = %s })' % lua_str('address:' + addr), 'focuswindow address:' + addr)
            self.dispatch('hl.dsp.window.fullscreen({ mode = "fullscreen", action = "toggle" })', 'fullscreen 0')
        elif name in ('CenterColumn', 'CenterWindow'):
            self.dispatch('hl.dsp.layout("center")' if scroll else 'hl.dsp.window.center()',
                          'layoutmsg center' if scroll else 'centerwindow')
        elif name == 'SwitchPresetColumnWidth':
            if scroll:
                self.dispatch('hl.dsp.layout("colresize +conf")', 'layoutmsg colresize +conf')
        elif name in ('ConsumeWindowIntoColumn', 'ConsumeOrExpelWindowLeft'):
            if scroll:
                self.dispatch('hl.dsp.layout("consume_or_expel prev")', 'layoutmsg consume_or_expel prev')
        elif name in ('ExpelWindowFromColumn', 'ConsumeOrExpelWindowRight'):
            if scroll:
                self.dispatch('hl.dsp.layout("consume_or_expel next")', 'layoutmsg consume_or_expel next')
        elif name == 'ToggleColumnTabbedDisplay':
            self.dispatch('hl.dsp.group.toggle()', 'togglegroup')
        elif name in ('SetColumnWidth', 'SetWindowWidth', 'SetWindowHeight'):
            kind, much = next(iter(v['change'].items()))
            if scroll and name != 'SetWindowHeight':
                if kind == 'SetProportion':
                    self.dispatch('hl.dsp.layout(%s)' % lua_str('colresize %.3f' % (much / 100.0)), 'layoutmsg colresize %.3f' % (much / 100.0))
                elif kind == 'AdjustProportion':
                    self.dispatch('hl.dsp.layout(%s)' % lua_str('colresize %+.3f' % (much / 100.0)), 'layoutmsg colresize %+.3f' % (much / 100.0))
            else:
                dx, dy = (int(much), 0) if name != 'SetWindowHeight' else (0, int(much))
                self.dispatch('hl.dsp.window.resize({ x = %d, y = %d, relative = true })' % (dx, dy), 'resizeactive %d %d' % (dx, dy))
        elif name == 'PowerOffMonitors':
            self.dispatch('hl.dsp.dpms("off")', 'dpms off')
        elif name == 'PowerOnMonitors':
            self.dispatch('hl.dsp.dpms("on")', 'dpms on')
        elif name == 'LoadConfigFile':
            ask_raw('reload config-only')
        elif name == 'Quit':
            self.dispatch('hl.dsp.exit()', 'exit')
        elif name == 'Spawn':
            cmd = shlex.join(v['command'])
            self.dispatch('hl.dsp.exec_cmd(%s)' % lua_str(cmd), 'exec ' + cmd)
        elif name == 'SpawnSh':
            cmd = str(v['command'])
            self.dispatch('hl.dsp.exec_cmd(%s)' % lua_str(cmd), 'exec ' + cmd)
        elif name == 'SwitchLayout':
            kb = self.main_kb or 'all'
            ask_raw('switchxkblayout %s next' % kb)
            self.look_layouts(True)
        elif name in ('Screenshot', 'ScreenshotScreen', 'ScreenshotWindow'):
            subprocess.Popen([str(desk.ROOT / 'bin/archipel-screenshot'), 'region' if name == 'Screenshot' else 'screen'], start_new_session=True)
        elif name in ('ToggleOverview', 'OpenOverview', 'CloseOverview', 'DoScreenTransition', 'ShowHotkeyOverlay'):
            pass
        else:
            raise Refused('archipel does not translate %s for Hyprland' % name)


def pick():
    """Pick a screen colour: hyprpicker if installed, else slurp + grim."""
    if shutil.which('hyprpicker'):
        try:
            r = subprocess.run(['hyprpicker', '-a', '-f', 'hex'], capture_output=True, text=True, timeout=60)
            hx = r.stdout.strip().lstrip('#')
            if r.returncode == 0 and len(hx) == 6:
                return dict(rgb=[int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])
            return None
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    try:
        at = subprocess.run(['slurp', '-p', '-b', '00000000'], capture_output=True, text=True, timeout=60)
        if at.returncode:
            return None
        raw = subprocess.run(['grim', '-g', at.stdout.strip(), '-t', 'ppm', '-'], capture_output=True, timeout=5).stdout
        r, g, b = raw[-3:] if raw[:2] == b'P6' else ()
        return dict(rgb=[r / 255.0, g / 255.0, b / 255.0])
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Refused('hyprpicker or slurp + grim are needed to pick a colour')


# ---------------------------------------------------------------- the door
def serve(conn, world):
    ear = None
    try:
        with conn, conn.makefile('r', encoding='utf-8', errors='replace') as lines:
            for line in lines:
                try:
                    q = json.loads(line)
                    if q == 'EventStream':
                        ear = queue.Queue()
                        with world.lock:
                            ear.put('{"Ok":"Handled"}\n')
                            for ename, what in (
                                ('WorkspacesChanged', dict(workspaces=world.spaces)),
                                ('WindowsChanged', dict(windows=list(world.windows.values()))),
                                ('KeyboardLayoutsChanged', dict(keyboard_layouts=world.layouts)),
                                ('OverviewOpenedOrClosed', dict(is_open=False)),
                                ('ConfigLoaded', dict(failed=False)),
                            ):
                                ear.put(json.dumps({ename: what}, ensure_ascii=False) + '\n')
                            world.ears.append(ear)
                        break
                    out = dict(Ok=world.answer(q))
                except Refused as e:
                    out = dict(Err=str(e))
                except (ValueError, KeyError, TypeError, AttributeError, StopIteration, OSError) as e:
                    out = dict(Err='%s: %s' % (type(e).__name__, e))
                conn.sendall((json.dumps(out, ensure_ascii=False) + '\n').encode('utf-8'))
            while ear is not None:
                try:
                    conn.sendall(ear.get(timeout=30).encode('utf-8'))
                except queue.Empty:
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
    if not os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):
        return 'This is not Hyprland.'
    path = desk.door()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(path.with_suffix('.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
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
