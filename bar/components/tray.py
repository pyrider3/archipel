from components.base import CanvasComponent, spawn


class Tray(CanvasComponent):
    plugin, plugin_id, widget = 'tray-island', 'local/tray-island', 'tray-island'
    state, canvas, island = 'tray-island', 'tray_canvas.py', 'tray_island.py'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.presses = 0
        self.input = dict(hovered=False, x=0, press='')
        self.send(text=self.colors['text'])

    def changed(self):
        super().changed()
        self.send(text=self.colors['text'])

    def move(self, x, y):
        super().move(x, y)
        self.send(hovered=True, x=x)

    def leave(self):
        super().leave()
        self.send(hovered=False)

    def cell(self, x):
        from settings import read_json
        cells = read_json(self.path / self.status_file).get('cells')
        at = x * self.width()
        for c in cells if isinstance(cells, list) else ():
            if c.get('x0', 0) <= at < c.get('x1', 0):
                return c.get('key') or ''
        return 'chev' if x < .5 else 'ime'

    def click(self, button, x, y):
        cell = self.cell(x)
        pin = cell[4:] if cell.startswith('pin:') else None
        if button != 1 and pin is None:
            return
        self.presses += 1
        self.send(press='%s%d' % (cell[:1], self.presses), press_cell=cell)
        if button == 1 and cell == 'chev':
            self.command('toggle')
        elif button == 1 and cell == 'ime':
            spawn(['fcitx5-remote', '-t'])
        elif pin is not None and button in (1, 2, 3):
            self.command({1: 'activate', 2: 'secondary', 3: 'menu'}[button], key=pin)

    def tooltip(self):
        return '托盘 · 点 ∨ 展开，点输入法切换中英 · 右键岛里的图标可固定到栏上'


COMPONENT = Tray
