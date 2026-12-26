"""The desktop's own sounds. Every occasion has its own instrument; the settings app changes the choice in sounds.json."""
import json
import os
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = Path.home() / '.local/state/desk-style/sounds.json'
SYSTEM = '/usr/share/sounds/freedesktop/stereo/'
STYLES = [('drop', '玻璃水滴'), ('wood', '暖木琴'), ('bell', '空灵钟'), ('keys', '柔和电钢琴'), ('box', '八音盒'), ('pluck', '拨弦'),
          ('horn', '警示双音'), ('tap', '极简轻触')]
# occasion: (name, its instrument unless chosen otherwise, the system's old sound)
SCENES = {
    'notify': ('普通通知', 'drop', 'message-new-instant'),
    'urgent': ('紧急通知', 'horn', 'dialog-warning'),
    'plan': ('日程提醒', 'keys', 'message-new-instant'),
    'alarm': ('小闹钟', 'bell', 'alarm-clock-elapsed'),
    'timer': ('计时结束', 'wood', 'complete'),
    'focus': ('专注完成', 'box', 'complete'),
    'rest': ('休息结束', 'pluck', 'complete'),
}


def choice(scene):
    """A style, 'system' (the old sound) or 'off'."""
    try:
        v = json.loads(FILE.read_text()).get(scene)
    except (OSError, ValueError, AttributeError):
        v = None
    return v if v in ('system', 'off') or v in dict(STYLES) else SCENES[scene][1]


def path(scene, system=None):
    """The file to play, or None for silence. system: the old sound's name when it is not the usual one."""
    v = choice(scene)
    if v == 'off':
        return None
    own = HERE / 'sounds' / v / f'{scene}.ogg'
    old = SYSTEM + (system or SCENES[scene][2]) + '.oga'
    return str(own) if own.exists() else old if os.path.exists(old) else None


def play(scene, system=None):
    f = path(scene, system)
    if f:
        try:
            p = subprocess.Popen(['paplay', '--client-name=notifd-sound', f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            threading.Thread(target=p.wait, daemon=True).start()        # reap it, no zombies
        except OSError:
            pass
