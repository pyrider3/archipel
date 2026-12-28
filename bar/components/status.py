import time

from gi.repository import GLib

from components.base import CanvasComponent
from live import vol
from settings import read_json


class Status(CanvasComponent):
    plugin, plugin_id, widget = 'status-capsule', 'local/status-capsule', 'status-capsule'
    state, canvas, island = 'status-capsule', 'capsule_canvas.py', 'status_island.py'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.moved = -9.0
        self.last_cell = 'wifi'
        old = read_json(vol(self.path / 'input.json'))           # go on counting: a jump back would count as a scroll
        self.input = dict(hovered=False, x=0, **{k: self.number(old.get(k)) for k in ('scroll', 'mclicks', 'rclicks')})
        self.push()

    def push(self):
        c = self.bar.settings.plain                                     # this one goes on to all the islands
        self.send(accent=c['accent'], text=c['text'], bar_text=self.colors['text'], surface=c['surface'], bg=c['bg'], style=self.opts.get('icon_style', 'line'))

    def changed(self):
        super().changed()
        self.push()

    def move(self, x, y):
        super().move(x, y)
        self.moved = time.monotonic()
        self.send(hovered=True, x=x)

    def leave(self):
        super().leave()
        self.send(hovered=False)

    def scroll(self, steps, axis, starts):
        self.send(scroll=self.input['scroll'] + steps)

    def click(self, button, x, y):
        if button == 1 and time.monotonic() - self.moved < .07:        # the canvas has not said yet which sign that is
            GLib.timeout_add(70, self.choose)
        elif button == 1:
            self.choose()
        elif button in (2, 3):
            key = 'mclicks' if button == 2 else 'rclicks'
            self.send(**{key: self.input[key] + 1})

    def choose(self):
        cell = read_json(self.path / 'cell.json').get('cell')
        if isinstance(cell, str):
            self.last_cell = cell
        self.command('open', cell=self.last_cell)
        return False

    def tooltip(self):
        return super().tooltip() or '状态胶囊'


COMPONENT = Status
