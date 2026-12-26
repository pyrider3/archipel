"""Warmer colours from sunset to sunrise (显示与夜间模式 in the settings, or nightlight in settings.json).

The hours come from the weather file, so they are right for the place it is for; without it, 18:30 to 7:00.
"""
import datetime as dt
import subprocess

from settings import HERE, STATE, read_json, table


def sun(now, snap):
    """(sunrise, sunset) today as local datetimes, or None."""
    try:
        there = dt.timezone(dt.timedelta(seconds=snap['utc_offset_seconds']))
        today = now.astimezone(there).date().isoformat()
        day = next(d for d in snap['forecast_days'] if d['date_iso'] == today)
        return tuple(dt.datetime.fromisoformat(day[k]).replace(tzinfo=there) for k in ('sunrise_iso', 'sunset_iso'))
    except (KeyError, TypeError, ValueError, StopIteration):
        return None


def is_night(now, snap):
    hours = sun(now, snap)
    if hours is None:
        minutes = now.hour * 60 + now.minute
        return minutes >= 18 * 60 + 30 or minutes < 7 * 60
    return not hours[0] <= now < hours[1]


class Service:
    def __init__(self, host):
        self.host, self.proc, self.sent, self.next = host, None, None, 0.0

    def wanted(self):
        o = table(self.host.settings.store.get('nightlight'))
        o = dict(o, **table(self.host.settings.mine.get('nightlight')))
        if not o.get('enabled') and not o.get('force'):
            return 6500
        if o.get('force') or is_night(dt.datetime.now().astimezone(), table(read_json(STATE / 'archipel/weather.json').get('snapshot'))):
            t = o.get('temperature_night', 4000)
            return max(1500, min(6500, int(t))) if isinstance(t, (int, float)) else 4000
        return 6500

    def tick(self, now, alone):
        kelvin = self.wanted() if alone else 6500
        if self.proc is not None and self.proc.poll() is not None:
            self.proc = self.sent = None
            self.next = now + 30                       # the compositor may not allow it: do not try every second
        if kelvin == (self.sent or 6500) or now < self.next:
            return
        if self.proc is None:
            self.proc = subprocess.Popen(['python3', str(HERE / 'gamma.py')], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, text=True)
        try:
            self.proc.stdin.write('%d\n' % kelvin)
            self.proc.stdin.flush()
            self.sent = kelvin
        except OSError:
            pass

    def state(self):
        return dict(kelvin=self.sent or 6500)
