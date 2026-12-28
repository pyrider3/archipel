"""Which compositor is this? archipel speaks niri's language; in Umbriel or Hyprland a bridge answers in it.

adopt() is called wherever one of our programs begins (live.py, kit.py, bin/archipel). It changes nothing in niri.
"""
import hashlib
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_CFG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
CONF = _CFG / 'umbriel'
HYPR_CONF = _CFG / 'hypr'

FROST = 'ext_background_effect_manager_v1'


def umbriel():
    """Do we run in Umbriel?"""
    niri = os.environ.get('NIRI_SOCKET') or ''
    if not os.environ.get('UMBRIEL_SOCKET'):
        return False
    # both are there: one runs inside the other, or an ended session has left its name behind
    return not niri or 'archipel/niri-' in niri or 'umbriel' in os.environ.get('XDG_CURRENT_DESKTOP', '').lower()


def hyprland():
    """Do we run in Hyprland?"""
    if not os.environ.get('HYPRLAND_INSTANCE_SIGNATURE') or umbriel():
        return False
    niri = os.environ.get('NIRI_SOCKET') or ''
    return not niri or 'archipel/niri-' in niri or 'hyprland' in os.environ.get('XDG_CURRENT_DESKTOP', '').lower()


def foreign():
    """Any compositor spoken to through one of archipel's bridges."""
    return umbriel() or hyprland()


def kind():
    return 'umbriel' if umbriel() else 'hyprland' if hyprland() else 'niri'


def hypr_socket(which=1):
    """Hyprland's command socket (1) or event socket (2), or None."""
    sig = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE') or ''
    if not sig:
        return None
    name = '.socket.sock' if which == 1 else '.socket2.sock'
    run = Path(os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid()) / 'hypr' / sig / name
    if run.exists():
        return run
    alt = Path('/tmp/hypr') / sig / name
    return alt if alt.exists() else run


def door():
    """Where the bridge listens. Another session has another place: so what is left of an old one can be told."""
    run = Path(os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid()) / 'archipel'
    if hyprland():
        sig = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE') or '0'
        tag = hashlib.sha1(sig.encode()).hexdigest()[:12]
        return run / ('niri-hypr-%s.sock' % tag)
    try:
        return run / ('niri-%d.sock' % os.stat(os.environ['UMBRIEL_SOCKET']).st_ino)
    except (KeyError, OSError):
        return run / 'niri-0.sock'


def answers(path):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(str(path))
        return True
    except OSError:
        return False


def adopt():
    is_umb, is_hypr = umbriel(), hyprland()
    if not (is_umb or is_hypr):
        return
    path = door()
    os.environ['NIRI_SOCKET'] = str(path)
    if is_umb:
        off = os.environ.get('GDK_WAYLAND_DISABLE', '')        # GTK tells Umbriel by itself that nothing be frosted, against our rules
        if FROST not in off:
            os.environ['GDK_WAYLAND_DISABLE'] = (off + ',' + FROST).strip(',')
    bin_dir = ROOT / ('umbriel/bin' if is_umb else 'hyprland/bin')
    bridge = ROOT / ('umbriel/bridge.py' if is_umb else 'hyprland/bridge.py')
    if not shutil.which('niri'):                           # `niri msg …` in commands goes to the bridge as well
        os.environ['PATH'] = '%s:%s' % (os.environ.get('PATH', '/usr/bin'), bin_dir)
    if not answers(path):
        subprocess.Popen(['python3', str(bridge)], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        till = time.monotonic() + 1.5
        while time.monotonic() < till and not answers(path):
            time.sleep(.02)


def along():
    """What systemd-run needs to be told, so that `niri msg` works in what it starts: the session itself knows nothing of the bridge."""
    return ['--setenv=NIRI_SOCKET', '--setenv=PATH'] if foreign() else []


def ruled():
    """Do our rules hold, so that the islands stay out of pictures of the screen?"""
    if umbriel():
        try:
            return (CONF / 'archipel.toml').exists() and '"archipel.toml"' in (CONF / 'config.toml').read_text()
        except OSError:
            return False
    if hyprland():
        try:
            if (HYPR_CONF / 'archipel.lua').exists() and (HYPR_CONF / 'hyprland.lua').exists():
                return 'archipel' in (HYPR_CONF / 'hyprland.lua').read_text()
            if (HYPR_CONF / 'archipel.conf').exists() and (HYPR_CONF / 'hyprland.conf').exists():
                return 'archipel.conf' in (HYPR_CONF / 'hyprland.conf').read_text()
        except OSError:
            return False
    return False
