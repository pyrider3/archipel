import json
import time

from components.base import CanvasComponent, command_file, write_json
from settings import STATE, read_json


def fmt_clock(secs):
    secs = max(0, int(secs + .999))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return '%d:%02d:%02d' % (h, m, s) if h else '%02d:%02d' % (m, s)


class Clock(CanvasComponent):
    plugin, plugin_id, widget = 'clock-island', 'local/clock-island', 'clock-island'
    state, canvas, island = 'clock-island', 'clock_canvas.py', 'clock_island.py'
    alive_file = 'alive.json'
    calm = True                              # 30 pictures a second, together with the faces

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.sent = None
        self._tj_mt, self._tj = None, {}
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

    def format_time(self, default_fmt='%H:%M'):
        fmt = self.opts.get('format')
        if isinstance(fmt, str) and fmt.strip():
            try:
                return time.strftime(fmt.strip())
            except ValueError:
                pass
        return time.strftime(default_fmt)

    def timer_state(self):
        """Running timer, pomodoro or stopwatch as (kind, cmd, text, frac, color) or None."""
        if self.opts.get('show_timer', True) is False:
            return None
        path = STATE / 'clock-island/timers.json'
        try:
            mt = path.stat().st_mtime_ns
        except OSError:
            return None
        if mt != getattr(self, '_tj_mt', None):
            self._tj_mt, self._tj = mt, read_json(path)
        d = getattr(self, '_tj', {})
        now = time.time()
        pm, tm, sw = d.get('pm') or {}, d.get('tm') or {}, d.get('sw') or {}
        if tm.get('done'):
            return ('done', 'timer', '时间到', 1.0, '#ff6666')
        if pm.get('end'):
            phase = pm.get('phase', 'focus')
            mins = {'focus': self.num('pomo_focus', 25), 'short': self.num('pomo_short', 5),
                    'long': self.num('pomo_long', 15)}.get(phase, 25)
            left = max(0.0, float(pm['end']) - now)
            col = {'focus': '#ff6b57', 'short': '#61d180', 'long': '#6b9eff'}.get(phase, '#ff6b57')
            return ('pm', 'pomodoro', fmt_clock(left), left / max(1.0, mins * 60.0), col)
        if tm.get('end'):
            left = max(0.0, float(tm['end']) - now)
            return ('tm', 'timer', fmt_clock(left), left / max(1.0, float(tm.get('dur', 1))), None)
        if sw.get('started'):
            el = float(sw.get('acc', 0.0)) + max(0.0, now - float(sw['started']))
            return ('sw', 'stopwatch', fmt_clock(el - .999) if el >= 1 else '00:00', (el % 60) / 60.0, '#ffc74d')
        return None

    def tooltip(self):
        return ''

    def click(self, button, x, y):
        if button in (1, 3):
            command_file(self.path / 'cmd.json', dict(cmd='toggle' if button == 1 else 'today'))


COMPONENT = Clock
