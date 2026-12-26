import re
import time

from gi.repository import Gsk

from components.base import CanvasComponent, spawn, spawn_once, write_json
from live import vol
from draw import rect
from settings import HERE, HOME, STATE, read_json
from stream import Stream

SINGLE = ('islands', 'filmstrip', 'merged')


class Ruler(CanvasComponent):
    plugin, plugin_id, widget = 'cyber-ruler', 'local/cyber-ruler', 'cyber-ruler'
    canvas, capsule = 'ruler.py', False
    straight = True

    def __init__(self, name, bar):
        self.events = None
        super().__init__(name, bar)
        self.input = dict(session=str(int(time.time() * 1000)), serial=0, hover=-1, hover_y=0)
        self.configure()

    def state_dir(self):
        return STATE / 'archipel/ruler' / re.sub(r'[^\w-]', '_', self.bar.output)

    def canvas_argv(self):
        return ['python3', self.dir / 'ruler.py', '--state', self.path, '--output', self.bar.output]

    def changed(self):
        super().changed()
        self.configure()

    def configure(self):
        o, theme = self.opts, self.opts.get('theme') or 'classic'
        on = lambda k: o.get(k) is not False
        self.zoom = 1.0 if theme == 'classic' else self.num('size_percent', 100, 80, 160) / 100
        self.straight = theme != 'classic'
        merged = theme == 'merged'
        self.input.update(
            theme=theme, width=self.num('width', 300, 180, 520), dot_size_percent=self.num('dot_size_percent', 100, 50, 200),
            tick_width_percent=self.num('tick_width_percent', 125, 50, 250), accent=o.get('accent') or '#63f5e3',
            accent_source=o.get('accent_source') or 'default', accent_custom=o.get('accent_custom') or '#ff8fb8',
            show_windows=on('show_windows'), animate=on('animate'), show_app=on('show_app'), events=o.get('events') is True,
            event_ime=on('event_ime'), panel=o.get('panel') is True and merged, island=o.get('island') is True and merged,
            duration=self.num('duration', 320, 120, 800))
        self.send()
        # the other themes show events (volume, network, ...) in a second picture on top
        ev = self.path / 'events'
        ev.mkdir(parents=True, exist_ok=True)
        if self.input['events'] and not merged:
            if self.events is None:
                self.events = Stream(ev / 'canvas.sock', self.bar.frame)
        elif self.events is not None:
            self.events.close()
            self.events = None
        self.sent_events = None

    def streams(self):
        return (self.stream,) + ((self.events,) if self.events else ())

    def flush(self):
        self.input['heartbeat'] = time.time()
        return super().flush()

    def tick(self, now):
        due = now >= self.next_check
        super().tick(now)
        if not due:
            return
        self.send()                                   # heartbeat: without it the ruler ends itself
        if self.input['panel'] and time.time() - self.number(read_json(vol(HOME / '.local/state/cyber-ruler/panel-alive.json')).get('t')) > 4:
            spawn_once(['python3', self.dir / 'ruler_panel.py'], 6)
        ev = self.path / 'events'
        value = dict(off=True)
        if self.events:
            value = dict(width=self.width(), height=self.stream.height * self.zoom, text=self.colors['text'],
                         accent=self.colors['accent'], kbd=self.input['event_ime'])
            self.events.poll()
            if time.time() - self.number(read_json(vol(ev / 'status.json')).get('updated')) > 4:
                spawn_once(['python3', self.dir / 'events_overlay.py', '--state', ev], 6)
        if value != self.sent_events:
            self.sent_events = value
            write_json(vol(ev / 'input.json'), value)

    def draw(self, snap, x, y, h):
        super().draw(snap, x, y, h)
        if self.events and self.events.texture is not None:
            hh = self.stream.height * self.zoom
            snap.append_texture(self.events.texture, rect(x, y + (h - hh) / 2, self.width(), hh))

    def near(self, on):
        super().near(on)
        if self.input['panel']:                       # one panel for all monitors
            write_json(vol(HOME / '.local/state/cyber-ruler/near.json'), dict(on=on, t=time.time()))

    # --- pointer
    def move(self, x, y):
        super().move(x, y)
        self.send(hover=x, hover_y=y)

    def leave(self):
        super().leave()
        self.send(hover=-1)

    def act(self, kind, value):
        self.send(serial=self.input['serial'] + 1, command=dict(kind=kind, value=value, at=time.time()))

    def lower_lane(self, axis=None):
        edge = 13 / 42 if self.input['theme'] == 'aviation' else 14 / 38
        return self.input['show_windows'] and (self.input['hover_y'] >= edge or axis == 'horizontal')

    def click(self, button, x, y):
        if button == 3:
            spawn(['python3', HERE.parent / 'settings-app/ds_app.py'])
        elif button == 1:
            if self.input['theme'] in SINGLE:
                window = self.input['show_windows'] or self.input['theme'] == 'merged'
            else:
                window = self.lower_lane()
            self.act('window-click' if window else 'click', x)

    def scroll(self, steps, axis, starts):
        if not starts or not steps:
            return
        if self.input['theme'] in SINGLE:
            window = axis == 'horizontal' and self.input['show_windows']
        else:
            window = self.lower_lane(axis)
        self.act('window-step' if window else 'step', 1 if steps > 0 else -1)

    def tooltip(self):
        return (super().tooltip() or '连接 Niri 工作区…') + '\n' + (
            '点击窗口缩影切换 · 纵向滚轮切工作区 · 横向滚轮切窗口 · 右键设置' if self.input['theme'] in SINGLE
            else '上排切工作区 · 下排切窗口 · 滚轮随所在行切换 · 右键设置')


COMPONENT = Ruler
