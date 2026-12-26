import json

from components.base import CanvasComponent, command_file, write_json
from settings import STATE


class Clock(CanvasComponent):
    plugin, plugin_id, widget = 'clock-island', 'local/clock-island', 'clock-island'
    state, canvas, island = 'clock-island', 'clock_canvas.py', 'clock_island.py'
    alive_file = 'alive.json'
    calm = True                              # 30 pictures a second, together with the faces

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.sent = None
        self.push()

    def changed(self):
        super().changed()
        self.push()

    def push(self):
        n = lambda k, d: int(self.num(k, d))
        yes = lambda k: self.opts.get(k) in (True, 'true')
        cfg = dict(show_seconds=yes('show_seconds'), pomo_focus=n('pomo_focus', 25), pomo_short=n('pomo_short', 5),
                   pomo_long=n('pomo_long', 15), pomo_auto=yes('pomo_auto'))
        if json.dumps(cfg) != self.sent:
            self.sent = json.dumps(cfg)
            write_json(STATE / 'clock-island/config.json', cfg)

    def tooltip(self):
        return ''

    def click(self, button, x, y):
        if button in (1, 3):
            command_file(self.path / 'cmd.json', dict(cmd='toggle' if button == 1 else 'today'))


COMPONENT = Clock
