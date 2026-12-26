"""Carries out what speech.py understood, and knows the few facts the frame does not need."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import chat
import kit
from live import STATE, Bus, wifi

sys.path.append(str(kit.ROOT / 'settings-app'))
sys.path.append(str(kit.ROOT / 'islands/launcher'))
REMINDERS = STATE / 'archipel/reminders.json'
_apps = {'sources': None}


def quiet(*argv):
    try:
        subprocess.Popen([str(a) for a in argv], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, PATH='%s:%s' % (kit.ROOT / 'bin', os.environ.get('PATH', '/usr/bin'))))
    except OSError:
        kit.report('say')


# -------------------------------------------------------------------- light
def lamp():
    for d in sorted(Path('/sys/class/backlight').glob('*'), key=lambda d: d.name != 'intel_backlight'):
        if (d / 'max_brightness').exists():
            return d
    return None


def light():
    """0..1, or None without a built-in screen."""
    d = lamp()
    try:
        return int((d / 'brightness').read_text()) / max(1, int((d / 'max_brightness').read_text()))
    except (OSError, ValueError, TypeError):
        return None


def set_light(value):
    d = lamp()
    if d is not None:
        top = int((d / 'max_brightness').read_text())
        subprocess.run(['busctl', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1/session/auto', 'org.freedesktop.login1.Session',
                        'SetBrightness', 'ssu', 'backlight', d.name, str(max(1, round(top * max(.01, min(1, value)))))],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)


def battery():
    """(percent, 'charging' | 'plugged' | 'running', hours left or None) or None."""
    for d in Path('/sys/class/power_supply').glob('BAT*'):
        def num(*names):
            for n in names:
                try:
                    return abs(int((d / n).read_text()))
                except (OSError, ValueError):
                    pass
            return None
        try:
            status, level = (d / 'status').read_text().strip(), num('capacity')
        except OSError:
            continue
        if level is None:
            continue
        left, use = num('energy_now', 'charge_now'), num('power_now', 'current_now')
        how = 'charging' if status == 'Charging' else 'running' if status == 'Discharging' else 'plugged'
        return level, how, left / use if how == 'running' and left and use else None
    return None


def network():
    try:
        return wifi(Bus(system=True))
    except OSError:
        return None


# -------------------------------------------------------------------- reminders
def reminders():
    try:
        rows = json.loads(REMINDERS.read_text())
        return sorted((r for r in rows if r['at'] > time.time()), key=lambda r: r['at'])
    except (OSError, ValueError, KeyError, TypeError):
        return []


def keep(rows):
    REMINDERS.parent.mkdir(parents=True, exist_ok=True)
    tmp = REMINDERS.with_suffix('.tmp%d' % os.getpid())
    tmp.write_text(json.dumps(rows, ensure_ascii=False))
    os.replace(tmp, REMINDERS)


# -------------------------------------------------------------------- programs
def ready():
    """The list of programs, read once beside the main loop."""
    if _apps['sources'] is None:
        from sources import Sources
        s = Sources()
        s.begin()
        _apps['sources'] = s


KEY = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'archipel/translate-key'      # the settings app writes it


def model():
    """How to reach the chat model, or None: it is switched off, or there is no key for it, or no Claude."""
    if not kit.option('say.ai', True):
        return None
    if kit.option('ai.source', 'service') == 'claude':
        path = chat.claude()
        return path and dict(kind='claude', path=path, model=kit.option('ai.claude', 'haiku'))
    url = kit.option('snap.url', '') or 'https://api.deepseek.com'
    near = url.startswith(('http://localhost', 'http://127.0.0.1', 'http://[::1]'))          # one on this computer needs none
    if not (near or KEY.exists()):
        return None
    return dict(kind='service', url=url, model=kit.option('snap.model', '') or 'deepseek-flash', key=str(KEY))


def find(text):
    """The program meant by a name, or None."""
    s = _apps['sources']
    rows = s.find_apps(text.lower().strip(), 1) if s else []
    return rows[0][1] if rows and rows[0][0] > 3 else None


# -------------------------------------------------------------------- doing
def do(deed, facts, ask_bar):
    """Returns what to answer, or None when the words say it already; 'leave' first in a tuple: the sentence makes room."""
    k, v = deed.kind, deed.value
    if k == 'music':
        m = facts.music
        if not m:
            return '现在没有播放器开着'
        if v in ('Next', 'Previous'):
            facts.play(v)
        elif m['playing'] != (v == 'play'):
            facts.play('PlayPause')
    elif k == 'volume':
        facts.set_volume(v[1] / 100 if v[0] == 'to' else facts.volume + v[1] / 100)
    elif k == 'mute':
        if facts.muted != v:
            facts.mute()
    elif k == 'light':
        now = facts.light if facts.light is not None else light()
        if now is None:
            return '这块屏幕调不了亮度'
        # "a little darker" never ends in the dark: below 8 % only when a number says so
        facts.light = max(.01, min(1, v[1] / 100)) if v[0] == 'to' else min(1, max(now + v[1] / 100, min(now, .08)))
        facts.worker.do('light', set_light, facts.light)
    elif k == 'remind':
        keep([*reminders(), dict(at=v[0].timestamp(), what=v[1])])
    elif k == 'forget':
        old = reminders()
        gone = [r for r in old if not v or v in str(r.get('what') or '') or v == time.strftime('%H:%M', time.localtime(r['at']))]
        if not gone:
            return '没有%s提醒' % ('“%s”的' % v if v else '')
        keep([r for r in old if r not in gone])
    elif k == 'dnd':
        quiet('busctl', '--user', 'call', 'dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', 'SetDND', 'b', 'true' if v else 'false')
    elif k == 'wifi':
        if not shutil.which('nmcli'):
            return '没有找到 nmcli，关不了 Wi-Fi'
        quiet('nmcli', 'radio', 'wifi', 'on' if v else 'off')
    elif k == 'bluetooth':
        quiet('bluetoothctl', 'power', 'on' if v else 'off')
    elif k in ('night', 'frame'):
        import backend
        if k == 'frame':
            backend.ncfg_set('frame.enabled', v)
            return 'leave', None
        backend.ncfg_set('nightlight.enabled', v)
        backend.ncfg_set('nightlight.force', v)              # said now, meant now, whatever the sun does
    elif k == 'record':
        quiet('archipel', 'record')
        return 'leave', None
    elif k == 'run':
        threading.Timer(.35, quiet, v.split(' ')).start()   # when the words are gone from the picture
        return 'leave', None
    elif k == 'panel':
        ask_bar('menu power' if v == 'power' else 'act ' + v)
        return 'leave', None
    elif k == 'open':
        app = find(v)
        if app is None:
            quiet('archipel', 'launch', v)
        else:
            from gi.repository import Gio
            facts.start(Gio.DesktopAppInfo.new(app.id))
        return 'leave', None
    elif k == 'search':
        quiet('archipel', 'launch', v)
        return 'leave', None
    else:
        return deed.says
    return None
