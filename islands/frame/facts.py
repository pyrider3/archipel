"""What the frame shows, and how it changes it: sound, brightness, music, today's events, programs, battery, weather.

Nothing here asks again and again while the frame is at rest: the sound server and files report changes by themselves, the
player is only asked while the music is to be seen.
"""
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

import desk
import kit
from gi.repository import Gio, GLib
from live import STATE, Bus, follow, niri, on_change

WORDS = {0: '晴', 1: '晴', 2: '多云', 3: '阴', 45: '雾', 48: '雾', 51: '小雨', 53: '小雨', 55: '小雨', 56: '冻雨', 57: '冻雨', 61: '小雨', 63: '中雨',
         65: '大雨', 66: '冻雨', 67: '冻雨', 71: '小雪', 73: '中雪', 75: '大雪', 77: '小雪', 80: '阵雨', 81: '阵雨', 82: '暴雨', 85: '阵雪', 86: '阵雪',
         95: '雷雨', 96: '雷雨', 99: '雷雨'}
COLORS = ('#ffc24d', '#5ff0c0', '#5aa0ff', '#ff7fb5', '#b78bff')
USUAL = ['org.gnome.Nautilus.desktop', 'kitty.desktop', 'google-chrome.desktop', 'zen.desktop']


def read(path):
    try:
        d = json.loads(Path(path).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Worker:
    """Runs things one after the other beside the main loop; of several with one name only the last."""

    def __init__(self):
        self.q, self.last = queue.Queue(), {}
        threading.Thread(target=self.run, daemon=True).start()

    def do(self, name, call, *args):
        self.last[name] = mark = object()
        self.q.put((name, mark, call, args))

    def run(self):
        while True:
            name, mark, call, args = self.q.get()
            if self.last.get(name) is mark:
                try:
                    call(*args)
                except Exception:
                    kit.report('frame')


class Facts:
    def __init__(self, changed):
        """changed(what): 'volume', 'brightness', 'music', 'events'."""
        self.changed, self.worker = changed, Worker()
        self.volume, self.muted, self.heard = 0.0, False, False
        self._vol_hold, self._vol_sync = 0.0, 0
        self.light = None
        self.music, self.players, self.watching, self.player = {}, Bus(), False, None
        self.events, self.apps, self.usage = [], [], None
        threading.Thread(target=self.listen, daemon=True).start()
        self.note = kit.RUN / 'brightness'
        self.note.touch()
        self.monitor = Gio.File.new_for_path(str(self.note)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.set_rate_limit(20)
        self.monitor.connect('changed', lambda *_: self.brightness())
        self.plan = STATE / 'notion-now/events.json'
        on_change(self.plan, self.look_at_events, 60000)
        self.look_at_events()

    # ------------------------------------------------------------------ sound and light
    def listen(self):
        while True:
            self.ask_volume(True)
            try:
                p = follow(['pactl', 'subscribe'])
                for line in p.stdout:
                    if 'on sink #' in line or 'on server' in line:
                        self.ask_volume('on server' in line)
                p.wait()
            except OSError:
                pass
            time.sleep(3)

    def ask_volume(self, quiet=False):
        try:
            out = subprocess.run(['wpctl', 'get-volume', '@DEFAULT_AUDIO_SINK@'], capture_output=True, text=True, timeout=2).stdout
            now = (float(out.split()[1]), '[MUTED]' in out)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return
        GLib.idle_add(self.got_volume, *now, quiet)

    def got_volume(self, volume, muted, quiet):
        if self.heard and time.monotonic() < self._vol_hold:
            return False
        if (volume, muted) != (self.volume, self.muted) or not self.heard:
            self.volume, self.muted = volume, muted
            if self.heard and not quiet:
                self.changed('volume')
            self.heard = True
        return False

    def _schedule_vol_sync(self):
        if self._vol_sync:
            GLib.source_remove(self._vol_sync)

        def check():
            self._vol_sync = 0
            threading.Thread(target=self.ask_volume, args=(True,), daemon=True).start()
            return False

        self._vol_sync = GLib.timeout_add(500, check)

    def set_volume(self, value):
        was_muted = self.muted
        self.volume, self.muted = max(0.0, min(1.0, value)), False
        self._vol_hold = time.monotonic() + .45
        self._schedule_vol_sync()
        self.worker.do('volume', self.tell_volume, self.volume, was_muted)

    @staticmethod
    def tell_volume(value, unmute=False):
        if unmute:
            subprocess.run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', '0'], timeout=2)
        subprocess.run(['wpctl', 'set-volume', '@DEFAULT_AUDIO_SINK@', '%.3f' % value], timeout=2)

    def mute(self):
        self.muted = not self.muted
        self._vol_hold = time.monotonic() + .45
        self._schedule_vol_sync()
        self.worker.do('mute', lambda on: subprocess.run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', on], timeout=2), '1' if self.muted else '0')

    def brightness(self):
        try:
            now, top = (int(v) for v in self.note.read_text().split())
        except (OSError, ValueError):
            return
        self.light = now / max(1, top)
        self.changed('brightness')

    # ------------------------------------------------------------------ music
    def watch(self, on):
        """Ask the player while its bulge is open."""
        if on and not self.watching:
            self.watching = True
            threading.Thread(target=self.ask_player, daemon=True).start()
        elif not on:
            self.watching = False

    def ask_player(self):
        bus, base = Bus(), 'org.mpris.MediaPlayer2'
        while self.watching:
            best = {}
            try:
                names = [str(n) for n in bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ListNames') if str(n).startswith(base + '.')]
            except OSError:
                names = []
            for name in names:
                try:
                    get = lambda p: bus.get(name, '/org/mpris/MediaPlayer2', base + '.Player', p)
                    status, meta = str(get('PlaybackStatus')), get('Metadata')
                    if status == 'Stopped' or not meta.get('xesam:title'):
                        continue
                    if best and (status != 'Playing' or best['playing']) and name != self.player:
                        continue
                    if best.get('playing') and status != 'Playing':
                        continue
                    try:
                        at = float(get('Position')) / 1e6
                    except OSError:
                        at = 0.0
                    best = dict(bus=name, title=str(meta['xesam:title']), artist=' / '.join(str(a) for a in meta.get('xesam:artist', [])),
                                playing=status == 'Playing', length=float(meta.get('mpris:length', 0)) / 1e6, at=at, stamp=time.monotonic(),
                                track=str(meta.get('mpris:trackid', '')), art=str(meta.get('mpris:artUrl', '')))
                except (OSError, ValueError, TypeError, AttributeError):
                    continue
            GLib.idle_add(self.got_music, best)
            for _ in range(5):
                if self.watching:
                    time.sleep(.1)

    def got_music(self, music):
        self.player = music.get('bus') or self.player
        self.music = music
        self.changed('music')
        return False

    def position(self):
        m = self.music
        at = m.get('at', 0) + (time.monotonic() - m['stamp'] if m.get('playing') else 0)
        return max(0.0, min(at, m.get('length') or at))

    def cover(self):
        """The file with the picture of the record, or None."""
        u = urllib.parse.urlparse(self.music.get('art', ''))
        return urllib.parse.unquote(u.path) if u.scheme == 'file' else None

    def play(self, what):
        """PlayPause, Next, Previous, or a place in seconds."""
        m = self.music
        if not m:
            return
        if what == 'PlayPause':
            m.update(at=self.position(), stamp=time.monotonic(), playing=not m['playing'])
        elif not isinstance(what, str):
            m.update(at=what, stamp=time.monotonic())
        self.worker.do('player', self.tell_player, m['bus'], m['track'], what)

    def tell_player(self, bus, track, what):
        import dbus
        face, path = 'org.mpris.MediaPlayer2.Player', '/org/mpris/MediaPlayer2'
        try:
            if isinstance(what, str):
                self.players.call(bus, path, face, what)
            elif track:
                self.players.call(bus, path, face, 'SetPosition', dbus.ObjectPath(track), dbus.Int64(int(what * 1e6)))
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------------ the day
    def look_at_events(self):
        day = time.localtime()
        start = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))
        out = []
        rows = read(self.plan).get('events')
        for e in sorted((e for e in rows if isinstance(e, dict) and isinstance(e.get('start'), (int, float))), key=lambda e: e['start']) if isinstance(rows, list) else ():
            if e.get('all_day') or not start <= e['start'] < start + 86400:
                continue
            t = time.localtime(e['start'])
            out.append(dict(id=str(e.get('id')), minute=t.tm_hour * 60 + t.tm_min, title=str(e.get('title') or '日程'), done=bool(e.get('done')),
                            until=e.get('end') or e['start'], color=COLORS[len(out) % len(COLORS)]))
        if out != self.events:
            self.events = out
            self.changed('events')

    @staticmethod
    def weather():
        try:
            now = read(STATE / 'archipel/weather.json')['snapshot']['current']
            return '%s %d°' % (WORDS.get(int(now['weather_code']), ''), round(float(now['temperature_c'])))
        except (KeyError, TypeError, ValueError):
            return ''

    @staticmethod
    def battery():
        """(percent, is it charging) or None."""
        for d in Path('/sys/class/power_supply').glob('BAT*'):
            try:
                return int((d / 'capacity').read_text()), (d / 'status').read_text().strip() == 'Charging'
            except (OSError, ValueError):
                pass
        return None

    # ------------------------------------------------------------------ programs
    def programs(self, most=7):
        """The ones you pinned to the dock; without any, the ones the launcher sees you start most."""
        pinned = kit.option('dock.pinned', [])
        if not pinned:
            use = read(STATE / 'archipel/launcher/usage.json')
            ranked = sorted((k for k in use if k.startswith('app:') and isinstance(use[k], dict)), key=lambda k: -use[k].get('n', 0))
            pinned = [k[4:] for k in ranked][:most]
            pinned += [n for n in USUAL if n not in pinned]
        if pinned == self.usage:
            return self.apps
        self.usage, self.apps = pinned, []
        for name in pinned:
            try:
                info = Gio.DesktopAppInfo.new(name)
            except TypeError:
                continue
            if info is not None and len(self.apps) < most:
                self.apps.append(info)
        return self.apps

    @staticmethod
    def window_of(info):
        """The window of that program which was used last, or None."""
        keys = {info.get_id().removesuffix('.desktop').lower(), (info.get_startup_wm_class() or '').lower()} - {''}
        mine = [w for w in niri('Windows') or () if (w.get('app_id') or '').lower() in keys]
        return max(mine, key=lambda w: (w.get('focus_timestamp') or {}).get('secs', 0)) if mine else None

    def start(self, info):
        """To its window, or start it."""
        w = self.window_of(info)
        if w is not None:
            niri(dict(Action=dict(FocusWindow=dict(id=w['id']))))
            return
        argv = ['gtk-launch', info.get_id()]
        try:                                                   # in a unit of its own: it neither ends with us nor counts as ours
            subprocess.Popen(['systemd-run', '--user', '--quiet', '--collect', '--property=ExitType=cgroup', *desk.along(), '--', *argv], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def name_of(info):
    """In Chinese if the program knows its name in Chinese, whatever language the session has."""
    return info.get_string('Name[zh_CN]') or info.get_name()


def ask_bar(line):
    """A command for the bar, which keeps running unseen and knows the islands."""
    def go():
        import socket
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1)
                s.connect(str(kit.RUN / 'ctl.sock'))
                s.sendall((line + '\n').encode())
                s.recv(200)
        except OSError:
            pass
    threading.Thread(target=go, daemon=True).start()


def tell_notices(nid, what):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call('dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', 'FrameSays' if nid else what, GLib.Variant('(us)', (nid, what)) if nid else None,
                 None, Gio.DBusCallFlags.NONE, 2000, None, None)
    except GLib.Error:
        pass
