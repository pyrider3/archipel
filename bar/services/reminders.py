"""Reminders made with a sentence ("九点叫我", islands/say). They are kept in a file, so they outlive a restart of the computer;
one that fell due while it was off is made up for within a day."""
import datetime as dt
import json
import os
import subprocess
import sys

from settings import HERE, STATE

FILE = STATE / 'archipel/reminders.json'
sys.path.append(str(HERE.parent / 'notifd'))


class Service:
    def __init__(self, host):
        self.stamp, self.rows = None, []

    def tick(self, now, alone):
        if not alone:
            return
        try:
            stamp = FILE.stat().st_mtime_ns
        except OSError:
            self.stamp, self.rows = None, []
            return
        if stamp != self.stamp:
            try:
                self.rows = [r for r in json.loads(FILE.read_text()) if isinstance(r.get('at'), (int, float))]
                self.stamp = stamp
            except (OSError, ValueError, AttributeError, TypeError):
                return
        wall = dt.datetime.now().timestamp()
        due = [r for r in self.rows if r['at'] <= wall]
        if not due:
            return
        self.rows = [r for r in self.rows if r['at'] > wall]
        tmp = FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.rows, ensure_ascii=False))
        os.replace(tmp, FILE)
        self.stamp = FILE.stat().st_mtime_ns
        for r in due:
            if wall - r['at'] < 86400:
                self.ring(r, wall - r['at'])

    @staticmethod
    def ring(r, late):
        import desk_sounds
        when = dt.datetime.fromtimestamp(r['at']).strftime('%H:%M')
        text = when + ' 到了' if late < 90 else '本来是 %s，电脑当时没醒着' % when
        subprocess.Popen(['notify-send', '-u', 'critical', '-a', '提醒', '-i', 'alarm-clock', '-h', 'boolean:suppress-sound:true', str(r.get('what') or '时间到了'), text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        desk_sounds.play('alarm')

    def state(self):
        return dict(waiting=len(self.rows))
