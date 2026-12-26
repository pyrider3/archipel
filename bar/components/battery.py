from pathlib import Path

from components.base import Component
from draw import point, rect, rgba, rounded

POWER = Path('/sys/class/power_supply')


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ''


class Battery(Component):
    widget = 'battery'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.next = 0.0
        self.level, self.plugged, self.state = None, True, ''

    def tick(self, now):
        if now < self.next:
            return
        self.next = now + 3
        level, plugged, state = None, False, ''
        for d in POWER.glob('*'):
            kind = read(d / 'type')
            if kind == 'Battery' and read(d / 'scope') != 'Device' and read(d / 'capacity').isdigit():
                level, state = int(read(d / 'capacity')), read(d / 'status')
            elif kind in ('Mains', 'USB') and read(d / 'online') == '1':
                plugged = True
        if (level, plugged, state) != (self.level, self.plugged, self.state):
            self.level, self.plugged, self.state = level, plugged, state
            self.bar.frame()

    def width(self):
        if self.level is None or (self.plugged and self.opts.get('hide_when_plugged') is not False):
            return 0
        return 24 + 5 + self.bar.text('%d%%' % self.level, 12)[1]

    def draw(self, snap, x, y, h):
        color = self.colors['error'] if self.level <= 10 and not self.plugged else self.colors['text']
        top = y + h / 2 - 5.5
        snap.append_border(rounded(x, top, 21, 11, 3.5), [1.2] * 4, [rgba(color, .6)] * 4)
        for box, a in (((x + 2.2, top + 2.2, 16.6 * self.level / 100, 6.6, 1.6), 1), ((x + 22, top + 3.5, 1.6, 4, .8), .6)):
            snap.push_rounded_clip(rounded(*box))
            snap.append_color(rgba(color, a), rect(*box[:4]))
            snap.pop()
        layout, _w, th = self.bar.text('%d%%' % self.level, 12)
        snap.save()
        snap.translate(point(x + 29, y + (h - th) / 2))
        snap.append_layout(layout, rgba(color))
        snap.restore()

    def tooltip(self):
        return '电量 %d%%%s' % (self.level, ' · 正在充电' if self.state == 'Charging' else '')


COMPONENT = Battery
