"""System backend for desk settings: Wi-Fi, Bluetooth, sound, display, input, power, default apps, startup, time.

Everything goes through the tools the system already has (nmcli, bluetoothctl, pactl, niri, powerprofilesctl,
xdg-mime, systemctl, timedatectl) or through settings.json. Functions return plain data or True/False and
never raise, so the pages can call them from worker threads.
"""
import configparser
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / 'islands/kit'))
import desk  # noqa: E402

desk.adopt()
UMBRIEL = desk.umbriel()
HYPRLAND = desk.hyprland()
if UMBRIEL:
    import umb
elif HYPRLAND:
    import hypr
HOME = Path.home()
UID = os.getuid()


def run(cmd, timeout=8, input=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, '', str(e)


def ok(cmd, timeout=8):
    return run(cmd, timeout)[0] == 0


def spawn(cmd):
    """Start a program detached from the settings window (through systemd-run so it outlives it)."""
    try:
        subprocess.Popen(['systemd-run', '--user', '--quiet', '--collect', *desk.along(), '--'] + list(cmd),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            return False


def _nm_split(line):
    """nmcli -t output: ':' separated, '\\:' escapes a literal colon."""
    out, cur, esc = [], '', False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == '\\':
            esc = True
        elif ch == ':':
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return out


# ================================================================== Wi-Fi & network
def wifi_device():
    rc, out, _ = run(['nmcli', '-t', '-f', 'DEVICE,TYPE', 'dev'])
    for line in out.splitlines():
        p = _nm_split(line)
        if len(p) >= 2 and p[1] == 'wifi':
            return p[0]
    return None


def wifi_enabled():
    return run(['nmcli', 'radio', 'wifi'])[1].strip() == 'enabled'


def wifi_set_enabled(on):
    return ok(['nmcli', 'radio', 'wifi', 'on' if on else 'off'])


def wifi_scan(rescan=False):
    """[{ssid, signal, secure, active, saved}] strongest first, one entry per SSID."""
    saved = {c['name'] for c in connections() if c['type'] == 'wifi'} | set(_saved_ssids())
    rc, out, _ = run(['nmcli', '-t', '-f', 'IN-USE,SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list', '--rescan',
                      'yes' if rescan else 'auto'], timeout=15)
    best = {}
    for line in out.splitlines():
        p = _nm_split(line)
        if len(p) < 4 or not p[1]:
            continue
        try:
            sig = int(p[2])
        except ValueError:
            sig = 0
        e = {'ssid': p[1], 'signal': sig, 'secure': p[3] not in ('', '--'), 'active': p[0] == '*', 'saved': p[1] in saved}
        old = best.get(e['ssid'])
        if old is None or e['active'] or (not old['active'] and sig > old['signal']):
            best[e['ssid']] = e
    return sorted(best.values(), key=lambda e: (not e['active'], not e['saved'], -e['signal']))


def _saved_ssids():
    rc, out, _ = run(['nmcli', '-t', '-f', 'NAME,TYPE', 'con', 'show'])
    names = [_nm_split(l)[0] for l in out.splitlines() if l.endswith(':802-11-wireless')]
    ssids = []
    for n in names:
        rc, s, _ = run(['nmcli', '-g', '802-11-wireless.ssid', 'con', 'show', n])
        if s:
            ssids.append(s)
    return ssids


def connections():
    """Saved connections: [{name, type ('wifi'|'vpn'|'ethernet'|...), active}]."""
    rc, out, _ = run(['nmcli', '-t', '-f', 'NAME,TYPE,ACTIVE', 'con', 'show'])
    kinds = {'802-11-wireless': 'wifi', '802-3-ethernet': 'ethernet', 'vpn': 'vpn', 'wireguard': 'vpn'}
    res = []
    for line in out.splitlines():
        p = _nm_split(line)
        if len(p) >= 3:
            res.append({'name': p[0], 'type': kinds.get(p[1], p[1]), 'active': p[2] == 'yes'})
    return res


def wifi_connect(ssid, password=None):
    """Connect to a network; a saved one reconnects with its stored secret. Returns (ok, message)."""
    saved = [c['name'] for c in connections() if c['type'] == 'wifi']
    if password is None and ssid in saved:
        rc, out, err = run(['nmcli', 'con', 'up', 'id', ssid], timeout=40)
    else:
        cmd = ['nmcli', 'dev', 'wifi', 'connect', ssid]
        if password:
            cmd += ['password', password]
        rc, out, err = run(cmd, timeout=40)
    if rc == 0:
        return True, '已连接到 %s' % ssid
    msg = err or out
    if 'Secrets were required' in msg or 'password' in msg.lower() or '802-11-wireless-security' in msg:
        return False, '密码不对，或者需要密码'
    if 'No network with SSID' in msg:
        return False, '找不到这个网络，可能已经离开范围'
    return False, '连接失败：%s' % (msg.splitlines()[-1][:60] if msg else '未知原因')


def wifi_disconnect():
    dev = wifi_device()
    return bool(dev) and ok(['nmcli', 'dev', 'disconnect', dev])


def wifi_forget(ssid):
    names = [c['name'] for c in connections() if c['type'] == 'wifi' and c['name'] == ssid]
    if not names:          # the connection may be named differently from the SSID
        rc, out, _ = run(['nmcli', '-t', '-f', 'NAME,TYPE', 'con', 'show'])
        for l in out.splitlines():
            n = _nm_split(l)[0]
            if l.endswith(':802-11-wireless') and run(['nmcli', '-g', '802-11-wireless.ssid', 'con', 'show', n])[1] == ssid:
                names.append(n)
    return bool(names) and all(ok(['nmcli', 'con', 'delete', 'id', n]) for n in names)


def net_details():
    """Active connection summary for the top of the Wi-Fi page."""
    dev = wifi_device()
    info = {'device': dev, 'ip': '', 'gateway': '', 'dns': '', 'ssid': '', 'signal': 0, 'wired': False}
    rc, out, _ = run(['nmcli', '-t', '-f', 'DEVICE,TYPE,STATE,CONNECTION', 'dev'])
    for line in out.splitlines():
        p = _nm_split(line)
        if len(p) >= 4 and p[2] == 'connected' and p[1] == 'ethernet':
            info['wired'] = True
    if dev:
        rc, out, _ = run(['nmcli', '-t', '-f', 'IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,GENERAL.CONNECTION', 'dev', 'show', dev])
        for line in out.splitlines():
            k, _, v = line.partition(':')
            if k.startswith('IP4.ADDRESS') and not info['ip']:
                info['ip'] = v.split('/')[0]
            elif k == 'IP4.GATEWAY':
                info['gateway'] = v
            elif k.startswith('IP4.DNS') and not info['dns']:
                info['dns'] = v
            elif k == 'GENERAL.CONNECTION':
                info['ssid'] = v
    return info


def hotspot_active():
    return any(c['name'] == 'Hotspot' and c['active'] for c in connections())


def hotspot_set(on, ssid='', password=''):
    if not on:
        return ok(['nmcli', 'con', 'down', 'id', 'Hotspot'])
    cmd = ['nmcli', 'dev', 'wifi', 'hotspot', 'con-name', 'Hotspot', 'ssid', ssid or (os.uname().nodename + ' 热点')]
    if password:
        cmd += ['password', password]
    return ok(cmd, timeout=30)


def hotspot_info():
    rc, out, _ = run(['nmcli', '-s', '-g', '802-11-wireless.ssid,802-11-wireless-security.psk', 'con', 'show', 'Hotspot'])
    lines = out.splitlines()
    return (lines[0] if lines else ''), (lines[1] if len(lines) > 1 else '')


def vpn_set(name, on):
    return ok(['nmcli', 'con', 'up' if on else 'down', 'id', name], timeout=40)


def airplane():
    rc, out, _ = run(['rfkill', '-J'])
    try:
        devs = json.loads(out).get('', []) or next(iter(json.loads(out).values()))
        return bool(devs) and all(d.get('soft') == 'blocked' for d in devs)
    except (ValueError, StopIteration, AttributeError):
        return False


def airplane_set(on):
    return ok(['rfkill', 'block' if on else 'unblock', 'all'])


# ================================================================== Bluetooth
def bt_powered():
    return 'Powered: yes' in run(['bluetoothctl', 'show'])[1]


def bt_set_powered(on):
    return ok(['bluetoothctl', 'power', 'on' if on else 'off'])


def bt_discoverable():
    return 'Discoverable: yes' in run(['bluetoothctl', 'show'])[1]


def bt_set_discoverable(on):
    return ok(['bluetoothctl', 'discoverable', 'on' if on else 'off'])


def bt_name():
    m = re.search(r'Alias: (.+)', run(['bluetoothctl', 'show'])[1])
    return m.group(1).strip() if m else ''


def _bt_list(which):
    rc, out, _ = run(['bluetoothctl', 'devices'] + ([which] if which else []))
    res = []
    for line in out.splitlines():
        p = line.split(' ', 2)
        if len(p) == 3 and p[0] == 'Device':
            res.append((p[1], p[2]))
    return res


def bt_info(mac):
    rc, out, _ = run(['bluetoothctl', 'info', mac])
    d = {'mac': mac, 'name': mac, 'connected': False, 'paired': False, 'trusted': False, 'battery': None, 'icon': ''}
    for line in out.splitlines():
        line = line.strip()
        k, _, v = line.partition(': ')
        if k == 'Alias':
            d['name'] = v
        elif k == 'Connected':
            d['connected'] = v == 'yes'
        elif k == 'Paired':
            d['paired'] = v == 'yes'
        elif k == 'Trusted':
            d['trusted'] = v == 'yes'
        elif k == 'Icon':
            d['icon'] = v
        elif k.startswith('Battery Percentage'):
            m = re.search(r'\((\d+)\)', v)
            if m:
                d['battery'] = int(m.group(1))
    return d


def bt_devices():
    """(paired, nearby): paired devices with details; unpaired devices seen in the last scan."""
    paired_macs = {m for m, _ in _bt_list('Paired')}
    paired = [bt_info(m) for m in sorted(paired_macs)]
    paired.sort(key=lambda d: (not d['connected'], d['name'].lower()))
    nearby = [{'mac': m, 'name': n} for m, n in _bt_list(None) if m not in paired_macs and not re.fullmatch(r'([0-9A-F]{2}-){5}[0-9A-F]{2}', n)]
    return paired, nearby


def bt_scan(seconds=8):
    run(['bluetoothctl', '--timeout', str(seconds), 'scan', 'on'], timeout=seconds + 5)


def bt_connect(mac):
    return ok(['bluetoothctl', 'connect', mac], timeout=25)


def bt_disconnect(mac):
    return ok(['bluetoothctl', 'disconnect', mac], timeout=15)


def bt_pair(mac):
    """Pair, trust and connect a nearby device (works for headphones, mice, keyboards without a PIN prompt)."""
    if not ok(['bluetoothctl', '--timeout', '25', 'pair', mac], timeout=30):
        # some devices pair only while a scan runs
        if not ok(['bluetoothctl', '--timeout', '25', 'pair', mac], timeout=30):
            return False
    run(['bluetoothctl', 'trust', mac])
    return bt_connect(mac)


def bt_remove(mac):
    return ok(['bluetoothctl', 'remove', mac])


BT_KIND = {'audio-headset': '耳机', 'audio-headphones': '耳机', 'audio-card': '音箱', 'input-mouse': '鼠标',
           'input-keyboard': '键盘', 'input-gaming': '手柄', 'phone': '手机', 'computer': '电脑', 'input-tablet': '数位板'}


# ================================================================== Sound
def _pa(kind):
    rc, out, _ = run(['pactl', '-f', 'json', 'list', kind])
    try:
        return json.loads(out)
    except ValueError:
        return []


def _vol(entry):
    try:
        ch = list(entry['volume'].values())
        return round(sum(int(c['value_percent'].rstrip('%')) for c in ch) / len(ch))
    except (KeyError, ValueError, ZeroDivisionError):
        return 0


def _hidden_dev(e):
    n = e.get('name', '')
    return n.startswith('wbox_') or n.endswith('.monitor') or 'easyeffects' in n


_audio_cache = {}


def audio_devices(kind):
    """kind 'sinks' (outputs) or 'sources' (inputs): [{name, label, volume, muted, default}] (cached 0.4 s)."""
    hit = _audio_cache.get(kind)
    if hit and time.monotonic() - hit[0] < .4:
        return hit[1]
    res = _audio_devices(kind)
    _audio_cache[kind] = (time.monotonic(), res)
    return res


def _audio_devices(kind):
    default = run(['pactl', 'get-default-sink' if kind == 'sinks' else 'get-default-source'])[1]
    res = []
    for e in _pa(kind):
        if _hidden_dev(e):
            continue
        props = e.get('properties', {})
        label = e.get('description') or props.get('device.description') or e.get('name')
        port = ''
        act = e.get('active_port')
        unplugged = False
        for p in e.get('ports', []):
            if p.get('name') == act:
                port = p.get('description', '')
                unplugged = p.get('availability') == 'not available'
        if unplugged and e.get('name') != default:
            continue                      # e.g. HDMI outputs with nothing plugged in
        if 'Controller' in label and port:  # "Meteor Lake-P HD Audio Controller Speaker" -> "Speaker"
            label = {'Speaker': '内置扬声器', 'Digital Microphone': '内置麦克风', 'Headphones': '耳机插孔', 'Headset Microphone': '耳机麦克风'}.get(port, port)
        res.append({'name': e.get('name'), 'label': label, 'port': port, 'volume': _vol(e), 'muted': bool(e.get('mute')),
                    'default': e.get('name') == default})
    return res


def audio_set_default(kind, name):
    _audio_cache.clear()
    ok_ = ok(['pactl', 'set-default-sink' if kind == 'sinks' else 'set-default-source', name])
    if ok_ and kind == 'sinks':           # move what is already playing to the new output
        for s in _pa('sink-inputs'):
            run(['pactl', 'move-sink-input', str(s.get('index')), name])
    return ok_


def audio_volume(kind):
    d = next((x for x in audio_devices(kind) if x['default']), None)
    return d['volume'] if d else 0


def audio_set_volume(kind, pct):
    _audio_cache.clear()
    target = '@DEFAULT_SINK@' if kind == 'sinks' else '@DEFAULT_SOURCE@'
    return ok(['pactl', 'set-sink-volume' if kind == 'sinks' else 'set-source-volume', target, '%d%%' % pct])


def audio_muted(kind):
    d = next((x for x in audio_devices(kind) if x['default']), None)
    return bool(d and d['muted'])


def audio_set_muted(kind, on):
    _audio_cache.clear()
    target = '@DEFAULT_SINK@' if kind == 'sinks' else '@DEFAULT_SOURCE@'
    return ok(['pactl', 'set-sink-mute' if kind == 'sinks' else 'set-source-mute', target, '1' if on else '0'])


def audio_apps():
    """Playing streams: [{index, app, volume, muted}]."""
    res = []
    for s in _pa('sink-inputs'):
        p = s.get('properties', {})
        name = p.get('application.name') or p.get('media.name') or '应用'
        res.append({'index': s.get('index'), 'app': name, 'volume': _vol(s), 'muted': bool(s.get('mute'))})
    return res


def audio_app_volume(index, pct):
    return ok(['pactl', 'set-sink-input-volume', str(index), '%d%%' % pct])


# ================================================================== KDL editing (niri config.kdl, in place)
NIRI_CFG = HOME / '.config/niri/config.kdl'
UMBRIEL_OFF = HOME / '.config/archipel/umbriel-startup-off.json'
HYPR_OFF = HOME / '.config/archipel/hypr-startup-off.json'
BACKUPS = HOME / '.local/state/archipel/backups'
_backed = set()


def _backup(path):
    if path in _backed or not path.exists():
        return
    _backed.add(path)
    d = BACKUPS / time.strftime('%Y%m%d-%H%M%S')
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, d / path.name)


def _strip_comment(line):
    i = line.find('//')
    return line if i < 0 else line[:i]


def _find_block(lines, path, start=0, end=None):
    """Find a nested block by header names, e.g. ['input', 'touchpad'] or ['output "eDP-1"'].
    Returns (header_index, close_index) or None. Only uncommented headers count."""
    end = len(lines) if end is None else end
    lo, hi = start, end
    found = None
    for name in path:
        found = None
        depth = 0
        i = lo
        while i < hi:
            code = _strip_comment(lines[i]).strip()
            if depth == 0 and re.match(r'^%s\s*\{' % re.escape(name), code):
                d = 0
                for j in range(i, hi):
                    c = _strip_comment(lines[j])
                    d += c.count('{') - c.count('}')
                    if d == 0:
                        found = (i, j)
                        break
                break
            depth += code.count('{') - code.count('}')
            i += 1
        if found is None:
            return None
        lo, hi = found[0] + 1, found[1]
    return found


def kdl_get(path, prop):
    """Value of a direct child property: True for a bare flag, the argument string, or None if absent."""
    if UMBRIEL:
        return umb.kdl_get(path, prop)
    if HYPRLAND:
        return hypr.kdl_get(path, prop)
    try:
        lines = NIRI_CFG.read_text().splitlines()
    except OSError:
        return None
    b = _find_block(lines, path)
    if not b:
        return None
    depth = 0
    for i in range(b[0] + 1, b[1]):
        code = _strip_comment(lines[i]).strip()
        if depth == 0 and code and (code == prop or code.startswith(prop + ' ')):
            rest = code[len(prop):].strip()
            return True if rest == '' else rest
        depth += code.count('{') - code.count('}')
    return None


def kdl_set(path, prop, value, create_parent=None):
    """Set (value str), add a bare flag (True) or remove (None/False) a direct child property, then validate.
    The edit is rolled back if niri rejects the config. niri reloads the file on its own."""
    if UMBRIEL:
        _backup(umb.CFG)
        return umb.kdl_set(path, prop, value)
    if HYPRLAND:
        if hypr.cfg_path().exists():
            _backup(hypr.cfg_path())
        return hypr.kdl_set(path, prop, value)
    try:
        old = NIRI_CFG.read_text()
    except OSError:
        return False
    lines = old.splitlines()
    b = _find_block(lines, path)
    if not b and create_parent is not None:
        parent = _find_block(lines, path[:-1]) if len(path) > 1 else None
        if len(path) > 1 and not parent:
            return False
        ins = parent[1] if parent else len(lines)
        indent = '    ' * (len(path) - 1)
        lines[ins:ins] = [indent + path[-1] + ' {', indent + '}']
        b = _find_block(lines, path)
    if not b:
        return False
    indent = '    ' * len(path)
    depth = 0
    hit = None
    for i in range(b[0] + 1, b[1]):
        code = _strip_comment(lines[i]).strip()
        if depth == 0 and code and (code == prop or code.startswith(prop + ' ')):
            hit = i
            break
        depth += code.count('{') - code.count('}')
    new_line = None if value in (None, False) else (indent + prop if value is True else '%s%s %s' % (indent, prop, value))
    if hit is not None:
        if new_line is None:
            del lines[hit]
        else:
            lines[hit] = new_line
    elif new_line is not None:
        lines.insert(b[1], new_line)
    else:
        return True
    text = '\n'.join(lines) + '\n'
    if text == old:
        return True
    _backup(NIRI_CFG)
    tmp = NIRI_CFG.with_suffix('.desk-tmp')
    tmp.write_text(text)
    rc, out, err = run(['niri', 'validate', '-c', str(tmp)])
    if rc != 0:
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, NIRI_CFG)
    return True


# ================================================================== Display
def outputs():
    rc, out, _ = run(['niri', 'msg', '-j', 'outputs'])
    try:
        d = json.loads(out)
    except ValueError:
        return []
    res = []
    for name, o in d.items():
        modes = o.get('modes') or []
        cur = o.get('current_mode')
        m = modes[cur] if isinstance(cur, int) and cur < len(modes) else None
        res.append({'name': name, 'label': ('%s %s' % (o.get('make') or '', o.get('model') or '')).strip() or name,
                    'width': m['width'] if m else 0, 'height': m['height'] if m else 0,
                    'refresh': round(m['refresh_rate'] / 1000) if m else 0,
                    'rates': sorted({round(x['refresh_rate'] / 1000) for x in modes if m and x['width'] == m['width'] and x['height'] == m['height']}, reverse=True),
                    'mode_for': {round(x['refresh_rate'] / 1000): '%dx%d@%.3f' % (x['width'], x['height'], x['refresh_rate'] / 1000)
                                 for x in modes if m and x['width'] == m['width'] and x['height'] == m['height']},
                    'scale': (o.get('logical') or {}).get('scale', 1.0), 'vrr_supported': o.get('vrr_supported', False),
                    'vrr': o.get('vrr_enabled', False), 'on': o.get('logical') is not None, 'logical': o.get('logical') or {}})
    return res


def output_set(name, prop, value):
    """prop: scale | mode | vrr | off | position | transform. Writes the output block in config.kdl."""
    path = ['output "%s"' % name]
    if prop == 'scale':
        return kdl_set(path, 'scale', ('%.2f' % value).rstrip('0').rstrip('.') if value != int(value) else '%.1f' % value, create_parent=True)
    if prop == 'mode':
        return kdl_set(path, 'mode', '"%s"' % value, create_parent=True)
    if prop == 'vrr':
        return kdl_set(path, 'variable-refresh-rate', bool(value), create_parent=True)
    if prop == 'off':
        return kdl_set(path, 'off', bool(value), create_parent=True)
    if prop == 'position':
        return kdl_set(path, 'position', 'x=%d y=%d' % value, create_parent=True)
    if prop == 'transform':
        return kdl_set(path, 'transform', None if value == 'normal' else '"%s"' % value, create_parent=True)
    return False


# ================================================================== Input (niri + fcitx5)
def input_get(dev, prop, kind='flag', default=None):
    v = kdl_get(['input', dev], prop)
    if kind == 'flag':
        return v is True
    if v is None:
        return default
    v = v.strip('"')
    try:
        return float(v) if kind == 'float' else int(v) if kind == 'int' else v
    except ValueError:
        return default


def input_set(dev, prop, value):
    if isinstance(value, float):
        value = ('%.2f' % value)
    elif isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    elif isinstance(value, str) and value and not value[0].isdigit() and value[0] != '-':
        value = '"%s"' % value
    return kdl_set(['input', dev], prop, value, create_parent=True)


def xkb_options():
    v = kdl_get(['input', 'keyboard', 'xkb'], 'options')
    return v.strip('"').split(',') if isinstance(v, str) and v.strip('"') else []


def xkb_option_set(opt_prefix, opt):
    """Replace any option starting with opt_prefix (e.g. 'caps:' or 'ctrl:nocaps') by opt (None removes)."""
    cur = [o for o in xkb_options() if not o.startswith(opt_prefix)]
    if opt:
        cur.append(opt)
    return kdl_set(['input', 'keyboard', 'xkb'], 'options', ('"%s"' % ','.join(cur)) if cur else None)


FCITX_CFG = HOME / '.config/fcitx5/config'


def _fcitx_read():
    c = configparser.RawConfigParser(strict=False, delimiters=('=',), comment_prefixes=('#',))
    c.optionxform = str
    try:
        c.read(FCITX_CFG, encoding='utf-8')
    except (OSError, configparser.Error):
        pass
    return c


def fcitx_trigger():
    c = _fcitx_read()
    return c.get('Hotkey/TriggerKeys', '0', fallback='Control+space')


def fcitx_set_trigger(key):
    c = _fcitx_read()
    if not c.has_section('Hotkey/TriggerKeys'):
        c.add_section('Hotkey/TriggerKeys')
    for k in list(c['Hotkey/TriggerKeys']):
        c.remove_option('Hotkey/TriggerKeys', k)
    c.set('Hotkey/TriggerKeys', '0', key)
    return _fcitx_write(c)


def fcitx_get(section, key, default):
    return _fcitx_read().get(section, key, fallback=default)


def fcitx_set(section, key, value):
    c = _fcitx_read()
    if not c.has_section(section):
        c.add_section(section)
    c.set(section, key, value)
    return _fcitx_write(c)


def _fcitx_write(c):
    try:
        _backup(FCITX_CFG)
        with open(FCITX_CFG, 'w', encoding='utf-8') as f:
            c.write(f, space_around_delimiters=False)
        run(['fcitx5-remote', '-r'])
        return True
    except OSError:
        return False


def fcitx_ims():
    """Input methods in the current group: [(name, label)]."""
    c = configparser.RawConfigParser(strict=False)
    c.optionxform = str
    try:
        c.read(HOME / '.config/fcitx5/profile', encoding='utf-8')
    except (OSError, configparser.Error):
        return []
    labels = {'keyboard-us': '英文键盘', 'pinyin': '拼音', 'rime': '中州韵 Rime', 'shuangpin': '双拼', 'wbx': '五笔'}
    res = []
    for s in c.sections():
        if s.startswith('Groups/0/Items/'):
            n = c.get(s, 'Name', fallback='')
            if n:
                res.append((n, labels.get(n, n)))
    return res


def fcitx_default_im():
    c = configparser.RawConfigParser(strict=False)
    c.optionxform = str
    c.read(HOME / '.config/fcitx5/profile', encoding='utf-8')
    return c.get('Groups/0', 'DefaultIM', fallback='')


# ================================================================== Power & battery
BAT = next(iter(sorted(Path('/sys/class/power_supply').glob('BAT*'))), None)
HELPER = Path(__file__).resolve().parent / 'root_helper.sh'


def _sysread(p, default=None):
    try:
        return p.read_text().strip()
    except OSError:
        return default


def battery():
    if not BAT:
        return None
    def num(n):
        v = _sysread(BAT / n)
        return int(v) if v and v.lstrip('-').isdigit() else None
    full, design = num('charge_full') or num('energy_full'), num('charge_full_design') or num('energy_full_design')
    now_rate = num('power_now') or 0
    return {'capacity': num('capacity'), 'status': _sysread(BAT / 'status', ''), 'health': round(100 * full / design) if full and design else None,
            'cycles': num('cycle_count'), 'limit': num('charge_control_end_threshold'), 'start': num('charge_control_start_threshold'),
            'watts': round(now_rate / 1e6, 1) if now_rate else None, 'ac': _sysread(Path('/sys/class/power_supply/ADP1/online')) == '1'}


def power_profile():
    return run(['powerprofilesctl', 'get'])[1] or 'balanced'


def power_set_profile(p):
    return ok(['powerprofilesctl', 'set', p])


def charge_limit_set(end):
    """Writes the charge thresholds as root (the system asks for the password) and keeps them across reboots."""
    if not BAT:
        return False
    start = max(0, min(end - 5, end - 10 if end >= 60 else end - 5))
    return ok(['pkexec', str(HELPER), 'charge', BAT.name, str(start), str(end)], timeout=120)


def lid_action(power):
    """Current HandleLidSwitch(ExternalPower) from logind (merged config)."""
    key = 'HandleLidSwitchExternalPower' if power else 'HandleLidSwitch'
    rc, out, _ = run(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1', 'org.freedesktop.login1.Manager', key])
    m = re.search(r'"(\w+)"', out)
    return m.group(1) if m else 'suspend'


def lid_set(battery_action, ac_action):
    return ok(['pkexec', str(HELPER), 'lid', battery_action, ac_action], timeout=120)


# ================================================================== Fingerprint & PAM auth
def fprint_status():
    import fprint
    return fprint.status()


def fprint_pam_enabled(target):
    import fprint
    return fprint.pam_enabled(target)


def fprint_pam_set(target, on):
    """Toggle pam_fprintd.so in /etc/pam.d/sudo and/or /etc/pam.d/polkit-1 via pkexec."""
    if target not in ('sudo', 'polkit', 'both'):
        return False
    return ok(['pkexec', str(HELPER), 'pam-fprint', target, 'on' if on else 'off'], timeout=120)


def fprint_delete(finger):
    import fprint
    return fprint.delete_finger(finger)


# ================================================================== Default apps
DESKTOP_DIRS = [HOME / '.local/share/applications', HOME / '.local/share/flatpak/exports/share/applications',
                Path('/var/lib/flatpak/exports/share/applications'), Path('/usr/local/share/applications'), Path('/usr/share/applications')]
DEFAULT_KINDS = [
    ('browser', '网页浏览器', ['x-scheme-handler/http', 'x-scheme-handler/https', 'text/html']),
    ('files', '文件管理器', ['inode/directory']),
    ('mail', '邮件', ['x-scheme-handler/mailto']),
    ('image', '图片', ['image/png', 'image/jpeg', 'image/webp', 'image/gif']),
    ('video', '视频', ['video/mp4', 'video/x-matroska', 'video/webm', 'video/quicktime']),
    ('audio', '音乐', ['audio/mpeg', 'audio/flac', 'audio/ogg', 'audio/x-wav']),
    ('pdf', 'PDF', ['application/pdf']),
    ('text', '文本文件', ['text/plain']),
    ('archive', '压缩包', ['application/zip', 'application/x-7z-compressed', 'application/x-tar']),
]
_apps_cache = None


def desktop_apps():
    """{desktop_id: {'name', 'mimes'}} for visible applications (first match in XDG order wins)."""
    global _apps_cache
    if _apps_cache is not None:
        return _apps_cache
    res = {}
    lang = ['zh_CN', 'zh']
    for d in DESKTOP_DIRS:
        for f in glob.glob(str(d / '*.desktop')):
            did = os.path.basename(f)
            if did in res:
                continue
            c = configparser.RawConfigParser(strict=False, interpolation=None)
            c.optionxform = str
            try:
                c.read(f, encoding='utf-8')
                e = c['Desktop Entry']
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if e.get('Type') != 'Application' or e.get('Hidden') == 'true':
                res[did] = None
                continue
            name = next((e.get('Name[%s]' % l) for l in lang if e.get('Name[%s]' % l)), None) or e.get('Name', did)
            res[did] = {'name': name, 'mimes': set(filter(None, e.get('MimeType', '').split(';'))), 'nodisplay': e.get('NoDisplay') == 'true',
                        'exec': e.get('Exec', ''), 'icon': e.get('Icon', ''), 'path': f}
    _apps_cache = {k: v for k, v in res.items() if v}
    return _apps_cache


def default_app(kind):
    mimes = next(m for k, _, m in DEFAULT_KINDS if k == kind)
    return run(['xdg-mime', 'query', 'default', mimes[0]])[1]


def default_candidates(kind):
    mimes = next(m for k, _, m in DEFAULT_KINDS if k == kind)
    apps = desktop_apps()
    cands = [(did, a['name']) for did, a in apps.items() if a['mimes'] & set(mimes)]
    cur = default_app(kind)
    if cur and cur not in dict(cands) and cur in apps:
        cands.append((cur, apps[cur]['name']))
    return sorted(cands, key=lambda c: c[1].lower())


def default_set(kind, did):
    mimes = next(m for k, _, m in DEFAULT_KINDS if k == kind)
    ok_ = ok(['xdg-mime', 'default', did] + mimes)
    if kind == 'browser':
        run(['xdg-settings', 'set', 'default-web-browser', did])
    return ok_


# ================================================================== Startup apps & services
AUTOSTART = HOME / '.config/autostart'


def autostart_entries():
    """[{id, name, enabled, user_file}] from ~/.config/autostart and /etc/xdg/autostart (user files override)."""
    res = {}
    for d, is_user in ((Path('/etc/xdg/autostart'), False), (AUTOSTART, True)):
        for f in sorted(glob.glob(str(d / '*.desktop'))):
            did = os.path.basename(f)
            c = configparser.RawConfigParser(strict=False, interpolation=None)
            c.optionxform = str
            try:
                c.read(f, encoding='utf-8')
                e = c['Desktop Entry']
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            only = e.get('OnlyShowIn', '')
            if only and not any(x in only for x in ('niri', 'GNOME')):
                continue
            name = e.get('Name[zh_CN]') or e.get('Name', did)
            enabled = e.get('Hidden', 'false') != 'true' and e.get('X-GNOME-Autostart-enabled', 'true') != 'false'
            if did in res and not is_user:
                continue
            res[did] = {'id': did, 'name': name, 'enabled': enabled, 'path': f, 'user': is_user}
    return sorted(res.values(), key=lambda e: e['name'].lower())


def autostart_set(did, on):
    AUTOSTART.mkdir(parents=True, exist_ok=True)
    dst = AUTOSTART / did
    src = dst if dst.exists() else Path('/etc/xdg/autostart') / did
    try:
        text = src.read_text()
    except OSError:
        return False
    lines = [l for l in text.splitlines() if not l.startswith(('Hidden=', 'X-GNOME-Autostart-enabled='))]
    i = next((n for n, l in enumerate(lines) if l.strip() == '[Desktop Entry]'), 0)
    lines.insert(i + 1, 'Hidden=%s' % ('false' if on else 'true'))
    try:
        dst.write_text('\n'.join(lines) + '\n')
        return True
    except OSError:
        return False


def autostart_add(did):
    apps = desktop_apps()
    a = apps.get(did)
    if not a:
        return False
    AUTOSTART.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy(a['path'], AUTOSTART / did)
        return autostart_set(did, True)
    except OSError:
        return False


def niri_startup():
    """spawn-at-startup lines in config.kdl: [{line_no, cmd, enabled}] (disabled ones are /- slashdashed)."""
    if UMBRIEL:
        return umb.startup(_umbriel_off())
    if HYPRLAND:
        return hypr.startup(_hypr_off())
    try:
        lines = NIRI_CFG.read_text().splitlines()
    except OSError:
        return []
    res = []
    for i, l in enumerate(lines):
        s = l.strip()
        m = re.match(r'^(/-)?\s*spawn-(?:sh-)?at-startup\s+(.*)$', s)
        if m:
            args = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(2))
            res.append({'line': i, 'args': args, 'enabled': not m.group(1), 'raw': s})
    return res


def _umbriel_off():
    try:
        return json.loads(UMBRIEL_OFF.read_text())
    except (OSError, ValueError):
        return []


def _hypr_off():
    try:
        return json.loads(HYPR_OFF.read_text())
    except (OSError, ValueError):
        return []


def niri_startup_set(raw, on):
    if UMBRIEL:
        _backup(umb.CFG)
        if not umb.startup_set(raw, on):
            return False
        UMBRIEL_OFF.write_text(json.dumps([c for c in _umbriel_off() if c != raw] + [raw] * (not on), ensure_ascii=False))
        return True
    if HYPRLAND:
        if hypr.cfg_path().exists():
            _backup(hypr.cfg_path())
        if not hypr.startup_set(raw, on):
            return False
        HYPR_OFF.parent.mkdir(parents=True, exist_ok=True)
        HYPR_OFF.write_text(json.dumps([c for c in _hypr_off() if c != raw] + [raw] * (not on), ensure_ascii=False))
        return True
    try:
        old = NIRI_CFG.read_text()
    except OSError:
        return False
    lines = old.splitlines()
    for i, l in enumerate(lines):
        s = l.strip()
        if s == raw:
            body = s[2:].lstrip() if s.startswith('/-') else s
            indent = l[:len(l) - len(l.lstrip())]
            lines[i] = indent + (body if on else '/-' + body)
            break
    else:
        return False
    _backup(NIRI_CFG)
    tmp = NIRI_CFG.with_suffix('.desk-tmp')
    tmp.write_text('\n'.join(lines) + '\n')
    if run(['niri', 'validate', '-c', str(tmp)])[0] != 0:
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, NIRI_CFG)
    return True


SERVICE_HIDE = ('dbus', 'xdg-', 'pipewire', 'wireplumber', 'gvfs', 'at-spi', 'p11-kit', 'gpg-agent', 'ssh-agent', 'systemd-',
                'dirmngr', 'keyboxd', 'grub-', 'filter-chain', 'speech-dispatcher', 'obex', 'pulseaudio', 'gcr-')


def user_services():
    """Enabled (or enable-able) user units that start with the session: [{unit, desc, enabled, active}]."""
    rc, out, _ = run(['systemctl', '--user', 'list-unit-files', '--type=service', '--state=enabled,disabled', '--no-legend', '--plain'])
    units = []
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 2 and not p[0].endswith('@.service') and not p[0].startswith(SERVICE_HIDE):
            units.append((p[0], p[1] == 'enabled'))
    if not units:
        return []
    rc, out, _ = run(['systemctl', '--user', 'show', '--property=Id,Description,ActiveState,FragmentPath'] + [u for u, _ in units])
    info = {}
    for block in out.split('\n\n'):
        d = dict(l.split('=', 1) for l in block.splitlines() if '=' in l)
        if d.get('Id'):
            info[d['Id']] = d
    res = []
    for u, en in units:
        d = info.get(u, {})
        if not str(d.get('FragmentPath', '')).startswith(str(HOME)) and not en:
            continue                         # system-provided and off: not interesting
        res.append({'unit': u, 'desc': d.get('Description', u), 'enabled': en, 'active': d.get('ActiveState') == 'active'})
    return sorted(res, key=lambda r: (not r['enabled'], r['unit']))


def service_set(unit, on):
    return ok(['systemctl', '--user', 'enable' if on else 'disable', '--now', unit], timeout=20)


# ================================================================== Date, time & language
def time_info():
    rc, out, _ = run(['timedatectl', 'show'])
    d = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
    return {'tz': d.get('Timezone', ''), 'ntp': d.get('NTP') == 'yes', 'synced': d.get('NTPSynchronized') == 'yes'}


def timezones():
    return run(['timedatectl', 'list-timezones'])[1].splitlines()


def set_timezone(tz):
    return ok(['timedatectl', 'set-timezone', tz], timeout=120)


def set_ntp(on):
    return ok(['timedatectl', 'set-ntp', 'true' if on else 'false'], timeout=120)


def session_lang():
    v = kdl_get(['environment'], 'LANG')
    return v.strip('"') if isinstance(v, str) else os.environ.get('LANG', 'en_US.UTF-8')


def set_session_lang(lang):
    """UI language for apps started in this session (niri environment block); takes effect after logging in again."""
    short = lang.split('.')[0]
    a = kdl_set(['environment'], 'LANG', '"%s"' % lang, create_parent=True)
    b = kdl_set(['environment'], 'LANGUAGE', '"%s"' % short, create_parent=True)
    return a and b


def locales():
    out = run(['locale', '-a'])[1].splitlines()
    return [l for l in out if l.endswith(('.utf8', '.UTF-8')) and not l.startswith(('C.', 'POSIX'))]


# ================================================================== About this computer
def about():
    info = {}
    try:
        for l in open('/etc/os-release'):
            if l.startswith('PRETTY_NAME='):
                info['os'] = l.split('=', 1)[1].strip().strip('"')
    except OSError:
        pass
    info['kernel'] = os.uname().release
    info['host'] = os.uname().nodename
    try:
        cpu = next(l for l in open('/proc/cpuinfo') if l.startswith('model name')).split(':', 1)[1].strip()
        info['cpu'] = re.sub(r'\s+', ' ', cpu)
    except (OSError, StopIteration):
        info['cpu'] = ''
    info['cores'] = os.cpu_count()
    try:
        mem = int(next(l for l in open('/proc/meminfo') if l.startswith('MemTotal')).split()[1])
        info['mem'] = '%.0f GB' % (mem / 1048576)
    except (OSError, StopIteration):
        info['mem'] = ''
    st = os.statvfs(str(HOME))
    info['disk'] = '可用 %.0f GB / 共 %.0f GB' % (st.f_bavail * st.f_frsize / 1e9, st.f_blocks * st.f_frsize / 1e9)
    gpu = run(['sh', '-c', "lspci 2>/dev/null | grep -iE 'vga|3d' | sed 's/.*: //'"])[1]
    info['gpu'] = '；'.join(g.split('(')[0].strip() for g in gpu.splitlines())
    return info


# ================================================================== Brightness (built-in screen)
def _backlight():
    for name in ('intel_backlight', 'amdgpu_bl0', 'amdgpu_bl1'):
        p = Path('/sys/class/backlight') / name
        if p.exists():
            return p
    found = sorted(Path('/sys/class/backlight').glob('*'))
    return found[0] if found else None


def brightness():
    b = _backlight()
    if not b:
        return None
    try:
        return round(100 * int(_sysread(b / 'brightness')) / int(_sysread(b / 'max_brightness')))
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def brightness_set(pct):
    b = _backlight()
    if not b:
        return False
    raw = max(1, round(int(_sysread(b / 'max_brightness')) * pct / 100))
    return ok(['busctl', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1/session/auto', 'org.freedesktop.login1.Session',
               'SetBrightness', 'ssu', 'backlight', b.name, str(raw)])
