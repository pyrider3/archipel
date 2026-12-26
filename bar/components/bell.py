from gi.repository import Gio, GLib

from components.base import CanvasComponent, write_json
from settings import STATE, read_json

THEME = STATE / 'notifd/theme.json'


class Bell(CanvasComponent):
    plugin, plugin_id, widget = 'notifd-bell', 'local/notifd-bell', 'notifd-bell'
    state, canvas = 'notifd-bell', 'bell_canvas.py'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.sync()

    def changed(self):
        super().changed()
        self.sync()

    def sync(self):
        """The notification style is chosen in the settings; notifd reads it from its own file."""
        style, effect = self.opts.get('style'), self.opts.get('sound_effect')
        if not isinstance(style, str):
            return
        want = dict(style=style, sound=self.opts.get('sound') not in (False, 'false'),
                    effect=effect if isinstance(effect, str) else 'message')
        cur = read_json(THEME)
        if any(cur.get(k) != v for k, v in want.items()):
            write_json(THEME, dict(cur, **want))

    def call(self, method, args=None):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call('dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', method, args, None, Gio.DBusCallFlags.NONE, 2000, None, None)
        except GLib.Error:
            pass

    def move(self, x, y):
        if not self.hovered:
            self.call('BellHover', GLib.Variant('(b)', (True,)))
        super().move(x, y)

    def leave(self):
        super().leave()
        self.call('BellHover', GLib.Variant('(b)', (False,)))

    def click(self, button, x, y):
        if button in (1, 3):
            self.call('BellClick' if button == 1 else 'ToggleDND')

    def tooltip(self):
        s = read_json(STATE / 'notifd/state.json')
        tip = '通知 %s 条' % s.get('count', 0)
        if self.number(s.get('unread')) > 0:
            tip += '，未读 %s' % s['unread']
        return tip + (' · 勿扰中' if s.get('dnd') else '') + '\n左键：通知中心 · 右键：勿扰'


COMPONENT = Bell
