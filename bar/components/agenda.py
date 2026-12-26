import time

from components.base import CanvasComponent, write_json
from live import vol


class Agenda(CanvasComponent):
    plugin, plugin_id, widget = 'notion-now', 'pyrider3/notion-now', 'notion-now'
    state, canvas, island = 'notion-now', 'bar_canvas.py', 'notion_island.py'
    sock, status_file = 'bar.sock', 'bar-status.json'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.input = dict(session=int(time.time() * 1000), wheel=0, hovered=False)
        self.flush()
        self.skin()

    def skin(self):
        write_json(self.path / 'bar-skin.json', dict(text=self.colors['text'], accent=self.colors['accent'], plain=self.bar.settings.look[0]))

    def changed(self):
        super().changed()
        self.skin()

    def flush(self):
        self.dirty, self.last_sent = False, time.monotonic()
        write_json(vol(self.path / 'bar-input.json'), self.input)
        self.stream.poke()
        return False

    def move(self, x, y):
        if not self.hovered:
            self.send(hovered=True)
        super().move(x, y)

    def leave(self):
        super().leave()
        self.send(hovered=False)

    def scroll(self, steps, axis, starts):
        self.send(wheel=self.input['wheel'] + steps)

    def click(self, button, x, y):
        if button in (1, 3):
            self.command('toggle' if button == 1 else 'settings')

    def tooltip(self):
        return (super().tooltip() or '正在连接规划系统') + '\n滚轮切换活动 · 点击查看时间轴 · 右键设置'


COMPONENT = Agenda
