"""The menus that islands/menu/menu_island.py shows, and how to reach it.

A menu is dict(title, items); an item is dict(icon, text, sub, run, confirm, stay, on, color). `run` is a shell command;
`confirm` asks for a second press; `stay` keeps the menu open; `on` marks what is switched on.
"""
import json
import os
import socket
from pathlib import Path

from gi.repository import GLib

from components.base import spawn_once
from settings import HERE, table

SOCK = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'archipel/menu.sock'
POWER = [
    dict(icon='system-lock-screen-symbolic', text='锁屏', run='archipel-lock'),
    dict(icon='weather-clear-night-symbolic', text='睡眠', run='systemctl suspend'),
    dict(icon='system-log-out-symbolic', text='注销', run='niri msg action quit -s', confirm=True),
    dict(icon='system-reboot-symbolic', text='重启', run='systemctl reboot', confirm=True),
    dict(icon='system-shutdown-symbolic', text='关机', run='systemctl poweroff', confirm=True, color='#ff5c61'),
]
NAMES = dict(clock='时钟', agenda='日程', media='媒体', ruler='刻度尺', tray='托盘', bell='通知', status='状态', battery='电量', grok='Grok Bot')         # not record: it comes by itself


def tell_menu(message, tries=0):
    """Hand something to the menu island; start it if it is not there and try again while it starts."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(.3)
            s.connect(str(SOCK))
            s.sendall((json.dumps(message, ensure_ascii=False) + '\n').encode())
        return True
    except OSError:
        if 'close' in message:
            return False
        if tries == 0:
            spawn_once(['python3', HERE.parent / 'islands/menu/menu_island.py'], 2)
        if tries < 60:
            GLib.timeout_add(50, lambda: tell_menu(message, tries + 1) and False)
        return True


def build(name, host):
    if name == 'power':
        return dict(title='电源', look='row', items=POWER)
    if name == 'arrange':
        return arrange(host)
    menu = table(host.settings.custom(name)).get('menu')
    if isinstance(menu, dict) and isinstance(menu.get('items'), list):
        return dict(menu)
    if isinstance(menu, list):
        return dict(title=table(host.settings.custom(name)).get('title') or '', items=menu)
    return None


def arrange(host):
    """What is not on the bar, to be put there with a click."""
    bar = next(iter(host.bars.values()))[1]
    there = {c.name for c in bar.all()}
    items = []
    for n in [*NAMES, *host.settings.customs()]:
        if n not in there:
            title = NAMES.get(n) or table(host.settings.custom(n)).get('title') or n
            items.append(dict(icon=table(host.settings.custom(n)).get('icon') or 'list-add-symbolic', text=title, sub='放到栏上',
                              run='archipel add %s' % n, stay=True, once=True))
    sub = '拖动栏上的组件换位置，往下拖出栏外就是拿掉'
    if table(host.settings.mine.get('layout')):
        sub = '注意：config.toml 里写了 [layout]，它优先，这里的改动不会生效'
    return dict(title='排列顶栏', sub=sub, items=items, look='chips', done='archipel arrange off', grab=False)
