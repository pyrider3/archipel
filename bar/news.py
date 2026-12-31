"""What the bar that is written in words (components/words.py) has to say: sound, music, windows, input method, notifications.

One for all monitors. It is told by the sound server, the players, niri and files when something changes; only the input
method has to be asked. The canvases of the capsules are not needed for it, except the two whose islands read them.
"""
import json
import os
import socket
import sys
import threading
import time

from gi.repository import Gio, GLib

from settings import HERE, HOME, STATE, read_json

for _p in ('islands/frame', 'islands/cyber-ruler'):
    if str(HERE.parent / _p) not in sys.path:
        sys.path.append(str(HERE.parent / _p))
import facts  # noqa: E402
import desk  # noqa: E402
import privacy  # noqa: E402
from live import Bus, bluetooth, input_method, niri, on_change, vol, wifi  # noqa: E402

MPRIS, PLAYER = 'org.mpris.MediaPlayer2', 'org.mpris.MediaPlayer2.Player'
NAMELESS = 'window'                          # a window whose program does not say what it is
IME = {'keyboard-us': '英', 'pinyin': '中'}
USUAL = {'kitty': '终端', 'com.mitchellh.ghostty': '终端', 'foot': '终端', 'org.gnome.nautilus': '文件', 'google-chrome': 'Chrome'}
_names, _infos = {}, {}


def info_of(app_id):
    """What its desktop file says, or None."""
    if app_id not in _infos:
        info = None
        for name in dict.fromkeys((app_id, app_id.lower(), app_id.replace(' ', '-').lower())):
            try:
                info = info or Gio.DesktopAppInfo.new(name + '.desktop')
            except TypeError:
                pass
        low = app_id.lower()
        _infos[app_id] = info or next((a for a in Gio.AppInfo.get_all() if isinstance(a, Gio.DesktopAppInfo) and (a.get_startup_wm_class() or '').lower() == low), None)
    return _infos[app_id]


def title_of(app_id):
    """What a program is called, in Chinese if it knows its name in Chinese."""
    if not app_id:
        return ''
    if app_id not in _names:
        found = USUAL.get(app_id.lower())
        if not found:
            info = info_of(app_id)
            found = facts.name_of(info) if info else app_id.rsplit('.', 1)[-1].replace('-', ' ').strip().capitalize()
        _names[app_id] = found if len(found) <= 18 else found[:17].rstrip() + '…'
    return _names[app_id]


class News(facts.Facts):
    def __init__(self):
        self.ears = set()                          # call(what) of the components
        self.on = True
        self.songs, self.song, self.last_player, self.asked = {}, {}, None, 0
        self.spaces, self.windows, self.recent = {}, {}, {}      # recent: program -> the window of it that was used last
        self.ime = '英'
        self.unread, self.dnd = 0, False
        self.sent = {}
        self.privacy = dict(mic=[], cam=[], screen=[])
        self.wifi_on, self.wifi_strength, self.wifi_ssid = True, None, ''
        self.bt_on, self.bt_names = False, []
        self._net_asked, self._net_busy, self._net_again, self._net_bus = 0, False, False, None
        super().__init__(self.tell)
        self.notices_file = STATE / 'notifd/state.json'
        on_change(self.notices_file, self.look_at_notices, 3000)
        self.look_at_notices()
        self.weather_file = STATE / 'archipel/weather.json'
        on_change(self.weather_file, lambda: self.tell('weather'), 60000)
        threading.Thread(target=self.watch_niri, daemon=True).start()
        threading.Thread(target=self.watch_ime, daemon=True).start()
        self._privacy_watcher = privacy.Watcher(lambda st: GLib.idle_add(self._got_privacy, st))
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.signal_subscribe(None, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', '/org/mpris/MediaPlayer2', None,
                                  Gio.DBusSignalFlags.NONE, lambda *_: self.ask_songs())
        self.bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged', None, MPRIS,
                                  Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, lambda *_: self.ask_songs())
        self.ask_songs()
        self._watch_net()
        self.hub = None                            # what used to be announced on the ruler: microphone, lock keys, ...

    def tell(self, what):
        for ear in list(self.ears):
            ear(what)

    def _got_privacy(self, state):
        if state != self.privacy:
            self.privacy = state
            self.tell('privacy')
        return False

    def media_action(self, action):
        """Send PlayPause / Next / Previous directly to the active MPRIS player over the session bus."""
        bus_name = (self.song or {}).get('bus') or self.last_player
        if not bus_name or action not in ('PlayPause', 'Next', 'Previous'):
            return
        try:
            self.bus.call(bus_name, '/org/mpris/MediaPlayer2', PLAYER, action, None, None,
                          Gio.DBusCallFlags.NONE, 1000, None, None)
        except GLib.Error:
            pass

    def got_volume(self, volume, muted, quiet):
        old = (self.volume, self.muted, self.heard)
        super().got_volume(volume, muted, True)
        if old != (self.volume, self.muted, self.heard):
            self.tell('volume')
        return False

    # ------------------------------------------------------------------ music
    def ask_songs(self):
        """Several signals come at once: one question answers them all."""
        if not self.asked:
            self.asked = GLib.timeout_add(60, self.ask_songs_now)

    def ask_songs_now(self):
        self.asked = 0
        self.bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ListNames', None, None,
                      Gio.DBusCallFlags.NONE, 1500, None, self.got_names)
        return False

    def got_names(self, bus, result):
        try:
            names = [n for n in bus.call_finish(result).unpack()[0] if n.startswith(MPRIS + '.')]
        except GLib.Error:
            return
        self.songs = {n: v for n, v in self.songs.items() if n in names}
        if not names:
            self.choose()
        for n in names:
            bus.call(n, '/org/mpris/MediaPlayer2', 'org.freedesktop.DBus.Properties', 'GetAll', GLib.Variant('(s)', (PLAYER,)), None,
                     Gio.DBusCallFlags.NONE, 1500, None, self.got_song, n)

    def got_song(self, bus, result, name):
        try:
            p = bus.call_finish(result).unpack()[0]
            meta = p.get('Metadata') or {}
            title = str(meta.get('xesam:title') or '')
            artist = meta.get('xesam:artist') or []
            self.songs[name] = dict(bus=name, title=title, artist=' / '.join(map(str, artist)) if isinstance(artist, (list, tuple)) else str(artist),
                                    art=str(meta.get('mpris:artUrl') or ''),
                                    playing=p.get('PlaybackStatus') == 'Playing', there=bool(title) and p.get('PlaybackStatus') in ('Playing', 'Paused'))
        except (GLib.Error, AttributeError, TypeError):
            self.songs.pop(name, None)
        self.choose()

    def choose(self):
        there = [s for s in self.songs.values() if s['there']]
        there.sort(key=lambda s: (not s['playing'], s['bus'] != self.last_player, s['bus']))
        song = there[0] if there else {}
        self.last_player = song.get('bus') or self.last_player
        if song != self.song:
            self.song = song
            self.tell('song')

    # ------------------------------------------------------------------ windows and workspaces
    def watch_niri(self):
        while True:
            try:
                with socket.socket(socket.AF_UNIX) as c:
                    c.connect(os.environ['NIRI_SOCKET'])
                    c.sendall(b'"EventStream"\n')
                    for line in c.makefile():
                        e = json.loads(line)
                        if 'Ok' not in e:
                            GLib.idle_add(self.niri_says, e)
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(2)
            desk.adopt()                                   # Umbriel only: is the bridge gone?

    def niri_says(self, e):
        name, v = next(iter(e.items()))
        if name == 'WorkspacesChanged':
            self.spaces = {w['id']: w for w in v['workspaces']}
        elif name == 'WindowsChanged':
            self.windows = {w['id']: w for w in v['windows']}
        elif name == 'WindowOpenedOrChanged':
            self.windows[v['window']['id']] = v['window']
        elif name == 'WindowClosed':
            self.windows.pop(v['id'], None)
        elif name == 'WorkspaceActivated' and v['id'] in self.spaces:
            out = self.spaces[v['id']].get('output')
            for w in self.spaces.values():
                if w.get('output') == out:
                    w['is_active'] = w['id'] == v['id']
        elif name == 'WorkspaceActiveWindowChanged' and v['workspace_id'] in self.spaces:
            self.spaces[v['workspace_id']]['active_window_id'] = v['active_window_id']
        elif name == 'WindowLayoutsChanged':
            for i, layout in v['changes']:
                if i in self.windows:
                    self.windows[i]['layout'] = layout
        else:
            return False
        self.tell('windows')
        return False

    def on_output(self, output):
        """The workspaces of a monitor from top to bottom: [(id, is it shown, name of its program, how many windows)]."""
        rows = sorted((w for w in self.spaces.values() if w.get('output') == output), key=lambda w: w.get('idx', 0))
        out = []
        for w in rows:
            inside = [x for x in self.windows.values() if x.get('workspace_id') == w['id'] and not x.get('is_minimized')]
            front = self.windows.get(w.get('active_window_id'))
            if front and front.get('is_minimized'):
                front = None
            front = front or (inside[0] if inside else None)
            out.append((w['id'], bool(w.get('is_active')), title_of(front.get('app_id')) if front and front.get('workspace_id') == w['id'] else '', len(inside)))
        return out

    def is_fullscreen(self, output, width, height):
        """True when the active window on `output` covers the entire monitor (true fullscreen, hiding a TOP/BOTTOM bar)."""
        for w in self.spaces.values():
            if w.get('output') == output and w.get('is_active'):
                win = self.windows.get(w.get('active_window_id'))
                if not win or win.get('is_minimized'):
                    return False
                size = (win.get('layout') or {}).get('window_size') or (0, 0)
                return size[0] >= width - 2 and size[1] >= height - 2
        return False

    def programs(self, output):
        """([(program, its windows, the one used last)] on a monitor, from the first workspace to the last; the one you are in or None)."""
        found, here = {}, None
        for w in sorted((w for w in self.spaces.values() if w.get('output') == output), key=lambda w: w.get('idx', 0)):
            for v in sorted((v for v in self.windows.values() if v.get('workspace_id') == w['id']), key=lambda v: v['id']):
                app = v.get('app_id') or NAMELESS
                found.setdefault(app, []).append(v['id'])
                if w.get('is_active') and w.get('active_window_id') == v['id']:
                    here, self.recent[app] = app, v['id']
        return [(app, ids, self.recent.get(app) if self.recent.get(app) in ids else ids[0]) for app, ids in found.items()], here

    @staticmethod
    def title(app):
        return '窗口' if app == NAMELESS else title_of(app)

    @staticmethod
    def icon(app):
        import stickers
        info = info_of(app) if app != NAMELESS else None
        return stickers.program(info.get_icon() if info else app, app)

    @staticmethod
    def act(**action):
        threading.Thread(target=niri, args=(dict(Action=action),), daemon=True).start()

    # ------------------------------------------------------------------ the small things
    def watch_ime(self):
        bus = Bus()
        while True:
            if self.on:
                try:
                    got = input_method(bus)
                    word = IME.get(got, '中' if got and not got.startswith('keyboard') else '英')
                    if word != self.ime:
                        self.ime = word
                        GLib.idle_add(lambda: self.tell('ime') or False)
                except (OSError, ImportError):
                    pass
            time.sleep(.25 if self.on else 3)

    def look_at_notices(self):
        d = read_json(self.notices_file)
        now = (d.get('unread') if isinstance(d.get('unread'), int) else 0, d.get('dnd') is True)
        if now != (self.unread, self.dnd):
            self.unread, self.dnd = now
            self.tell('notices')

    def announce(self, now):
        """A line for the middle of the bar, such as 麦克风使用中, or ''."""
        if self.hub is None:
            import events_core

            class Hub(events_core.Hub):
                def __init__(self):
                    self.sensors, self.prev, self.first, self.trans = events_core.Sensors(), {}, True, None
                    self.niri = self

                def take_events(self):
                    return ()
            self.hub = Hub()
        self.hub.poll_events(now)
        t = self.hub.trans
        if t and now > t['end']:
            t = self.hub.trans = None
        return str(t.get('label') or '') if t else ''

    # ------------------------------------------------------------------ Wi-Fi & Bluetooth (live System D-Bus)
    def _watch_net(self):
        try:
            self.sys_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self.sys_bus.signal_subscribe('org.bluez', 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                                          None, None, Gio.DBusSignalFlags.NONE, lambda *_: self.ask_net())
            self.sys_bus.signal_subscribe('org.bluez', 'org.freedesktop.DBus.ObjectManager', 'InterfacesAdded',
                                          None, None, Gio.DBusSignalFlags.NONE, lambda *_: self.ask_net())
            self.sys_bus.signal_subscribe('org.bluez', 'org.freedesktop.DBus.ObjectManager', 'InterfacesRemoved',
                                          None, None, Gio.DBusSignalFlags.NONE, lambda *_: self.ask_net())
            self.sys_bus.signal_subscribe('org.freedesktop.NetworkManager', 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                                          None, None, Gio.DBusSignalFlags.NONE, lambda *_: self.ask_net())
        except GLib.Error:
            self.sys_bus = None
        self.ask_net(immediate=True)
        GLib.timeout_add_seconds(15, lambda: self.ask_net() or True)

    def ask_net(self, immediate=False):
        if immediate:
            if self._net_asked:
                GLib.source_remove(self._net_asked)
                self._net_asked = 0
            self._ask_net_now()
        elif not self._net_asked:
            self._net_asked = GLib.timeout_add(120, self._ask_net_now)

    def _ask_net_now(self):
        self._net_asked = 0
        if self._net_busy:
            self._net_again = True
            return False
        self._net_busy = True

        def work():
            w_on, w_str, w_ssid = self.wifi_on, self.wifi_strength, self.wifi_ssid
            b_on, b_names = self.bt_on, list(self.bt_names)
            try:
                if self._net_bus is None:
                    self._net_bus = Bus(system=True)
                try:
                    w_on, w_str, w_ssid = wifi(self._net_bus)
                except OSError:
                    pass
                try:
                    b_on, b_names = bluetooth(self._net_bus)
                except OSError:
                    pass
            finally:
                GLib.idle_add(self._got_net, bool(w_on), w_str, str(w_ssid or ''), bool(b_on), list(b_names))

        threading.Thread(target=work, daemon=True).start()
        return False

    def _got_net(self, w_on, w_str, w_ssid, b_on, b_names):
        self._net_busy = False
        old = (self.wifi_on, self.wifi_strength, self.wifi_ssid, self.bt_on, self.bt_names)
        self.wifi_on, self.wifi_strength, self.wifi_ssid = w_on, w_str, w_ssid
        self.bt_on, self.bt_names = b_on, b_names
        if (w_on, w_str, w_ssid, b_on, b_names) != old:
            self.tell('net')
        if self._net_again:
            self._net_again = False
            self.ask_net()
        return False

    def net(self):
        """Live Wi-Fi 0..3 bars (or None when off) and Bluetooth power state directly from System D-Bus."""
        power = self.wifi_strength
        bars = None if not self.wifi_on else 0 if not isinstance(power, (int, float)) else 3 if power > 60 else 2 if power > 32 else 1
        return bars, self.bt_on
