#!/usr/bin/env python3
"""The dock: your programs at the lower edge of the screen, and the ones that are running.

It hides below the edge and comes up when the pointer touches it, or while the workspace is empty; dock.mode "always"
keeps it there, and dock.reserve decides whether it leaves room for itself. Left click: focus the window, the next one, or start the program; middle: another
window; right: a menu. Settings: dock.enabled, dock.mode, dock.reserve, dock.scope ("workspace": only what is open on
the workspace in front, besides the pinned programs), dock.size, dock.pinned (desktop file names).
"""
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
import cairo  # noqa: E402
from gi.repository import Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import barpos  # noqa: E402
import gfx  # noqa: E402
from gfx import INK, THEME, Spring, clamp, lerp, mix, rrect  # noqa: E402

PAD, GAP, GROW, REACH = 40, 10.0, .42, 2.1           # GROW: how much the icon under the pointer grows; REACH in icons
USUAL = ['org.gnome.Nautilus.desktop', 'kitty.desktop', 'google-chrome.desktop', 'zen.desktop']
MENU = kit.ROOT / 'islands/menu/menu_island.py'
DOCK_ICONS = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'archipel/dock-icons'


class Niri:
    """What is open, from niri's event stream."""

    def __init__(self, changed):
        self.windows, self.spaces, self.changed = {}, {}, changed
        self._stopped = False
        self._sock = None
        threading.Thread(target=self.listen, daemon=True).start()

    def stop(self):
        self._stopped = True
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    def listen(self):
        while not self._stopped:
            try:
                with socket.socket(socket.AF_UNIX) as c:
                    self._sock = c
                    c.connect(os.environ['NIRI_SOCKET'])
                    c.sendall(b'"EventStream"\n')
                    for line in c.makefile():
                        if self._stopped:
                            break
                        e = json.loads(line)
                        GLib.idle_add(self.event, e)
            except (OSError, ValueError, KeyError):
                pass
            self._sock = None
            if not self._stopped:
                time.sleep(2)

    def event(self, e):
        name, v = next(iter(e.items()))
        if name == 'WindowsChanged':
            self.windows = {w['id']: w for w in v['windows']}
        elif name == 'WindowOpenedOrChanged':
            self.windows[v['window']['id']] = v['window']
            if v['window'].get('is_focused'):
                self.focus(v['window']['id'])
        elif name == 'WindowClosed':
            self.windows.pop(v['id'], None)
        elif name == 'WindowFocusChanged':
            self.focus(v.get('id'))
        elif name == 'WorkspacesChanged':
            self.spaces = {w['id']: w for w in v['workspaces']}
        elif name == 'WorkspaceActivated' and v['id'] in self.spaces:
            out = self.spaces[v['id']].get('output')
            for w in self.spaces.values():
                if w.get('output') == out:
                    w['is_active'] = w['id'] == v['id']
        else:
            return False
        self.changed()
        return False

    def focus(self, i):
        for w in self.windows.values():
            w['is_focused'] = w['id'] == i

    def empty(self):
        """Is there no visible window on any visible workspace?"""
        seen = {i for i, w in self.spaces.items() if w.get('is_active')}
        return bool(seen) and not any(w.get('workspace_id') in seen and not w.get('is_minimized') for w in self.windows.values())

    def shown_on(self, output, here):
        """The windows to show: all, or those of the workspace that is in front on this monitor (plus minimized windows)."""
        at = {i for i, w in self.spaces.items() if w.get('is_active') and w.get('output') == output}
        return [w for w in self.windows.values() if not here or not at or w.get('workspace_id') in at or w.get('is_minimized')]


_info = {}


def info(app_id):
    """The desktop entry of a window's app id, or None."""
    if app_id not in _info:
        found = None
        for name in (app_id, app_id.lower(), app_id.replace(' ', '-').lower()):
            try:
                found = Gio.DesktopAppInfo.new(name + '.desktop')
            except TypeError:
                found = None
            if found:
                break
        if not found:
            for a in Gio.AppInfo.get_all():
                if (a.get_startup_wm_class() or '').lower() == app_id.lower():
                    found = a
                    break
        if not found:
            found = gfx._desktop_info(app_id, None)
        _info[app_id] = found
    return _info[app_id]


class Icon:
    def __init__(self, key):
        self.key, self.windows, self.pinned = key, [], False
        self.x, self.here = Spring(0, 18, .82), Spring(0, 17, .7)
        self.size, self.press, self.hop, self.dot, self.active = Spring(1, 26, .85), Spring(0, 30, .5), Spring(0, 12, .4), Spring(0, 18, .8), Spring(0, 18, .85)
        self.ripple = Spring(1.0, 13, .95)
        self.min_ids = None
        self.leaving = self.placed = False
        self.starting = 0.0
        try:
            self.info = Gio.DesktopAppInfo.new(key) if key.endswith('.desktop') else info(key)
        except TypeError:
            self.info = None
        self.name = self.info.get_name() if self.info else key
        self.surf = None
        self.square = False
        names = gfx._names_from_gicon(self.info.get_icon()) if self.info and self.info.get_icon() else []
        for n in [*names, key.removesuffix('.desktop')]:
            self.surf = gfx.icon_surface(n, 80)
            if self.surf:
                self.square = gfx.square(self.surf)
                break

    def springs(self):
        return self.x, self.here, self.size, self.press, self.hop, self.dot, self.active, self.ripple


class Dock:
    def __init__(self, app):
        self.app, self.icons = app, []
        self.win = kit.layer(app, 'dock-island', 'blr', 'TOP')
        self.da = Gtk.DrawingArea()
        self.da.set_draw_func(self.draw)
        self.win.set_child(self.da)
        self.up, self.wide = Spring(0, 15, .8), Spring(100, 18, .85)
        self.tip, self.tip_x, self.tip_text, self.tip_mute = Spring(0, 24, 1.0), Spring(0, 26, .9), '', 0.0
        self.pointer, self.away, self.t, self.glass, self.key = None, 0.0, 0.0, False, None
        self.frames = kit.Frames(self.da, self.step, lambda: 0 if self.moving or gfx.changing() or gfx.fresh() else .030 if self.pointer else .066)     # lying there unused: the glass flows on, calmly
        self.moving = True
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', lambda _c, x, y: self.point((x, y)))
        motion.connect('motion', lambda _c, x, y: self.point((x, y)))
        motion.connect('leave', lambda _c: self.point(None))
        self.da.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', lambda g, _n, x, y: self.press(g.get_current_button(), x))
        click.connect('released', lambda g, _n, x, y: self.release(g.get_current_button(), x))
        self.da.add_controller(click)
        self.sized, self.screen = None, barpos.screen_info()[:2]
        # the place that takes the pointer belongs to the window's surface, which is only there once it is shown
        self.win.connect('map', lambda *_: [GLib.timeout_add(t, self.again) for t in (30, 400)])
        self.place()
        self.win.present()
        self.niri = Niri(self.refresh)
        self.refresh()
        GLib.timeout_add(3000, self.look)
        GLib.timeout_add(300, self.wanted)

    # ------------------------------------------------------------------- state
    def stop(self):
        self._stopped = True
        self._clear_icons()
        if hasattr(self, 'niri'):
            self.niri.stop()
        if self.glass:
            gfx.glass_gone()
            self.glass = False

    def wanted(self):
        """Switched off: go at once; also apply dock option & live style changes promptly."""
        if getattr(self, '_stopped', False):
            return False
        if kit.option('dock.enabled', False):
            self.place()
            old_st = (THEME.bg, THEME.text, gfx.style(), bool(gfx.paper()), gfx.shade())
            THEME.refresh()
            cur_st = (THEME.bg, THEME.text, gfx.style(force=True), bool(gfx.paper()), gfx.shade())
            if cur_st != old_st:
                if self.up.t and cur_st[2] == 'liquid' and not cur_st[3]:
                    gfx.glass_prepare(force=True)
                self.da.queue_draw()
                self.frames.wake()
            return True
        self.stop()
        self.app.quit()
        return False

    def look(self):
        if getattr(self, '_stopped', False):
            return False
        if not kit.option('dock.enabled', False):
            self.stop()
            self.app.quit()
            return False
        threading.Thread(target=self.look_at_screen, daemon=True).start()
        self.place()
        self.refresh()
        self.key = None                                       # and put it there again now and then, should it get lost
        return True

    def look_at_screen(self):
        self.screen = barpos.screen_info()[:2]

    def place(self):
        """The window: as wide as the screen, high enough for the largest icon. It takes the pointer only where it is."""
        name, self.sw = self.screen
        self.base = float(max(28, min(80, kit.option('dock.size', 46))))
        self.always = kit.option('dock.mode', 'auto') == 'always'
        self.reserve = bool(kit.option('dock.reserve', True))
        self.gap = float(max(4, min(28, kit.option('dock.gap', GAP))))
        self.grow = float(max(0, min(80, kit.option('dock.grow', int(GROW * 100))))) / 100.0
        self.hide_delay = float(max(10, min(200, kit.option('dock.hide_delay', 45)))) / 100.0
        old_vis = (
            getattr(self, 'show_empty', True),
            getattr(self, 'hide_empty', False),
            getattr(self, 'peek_on_minimize', True),
        )
        self.show_empty = bool(kit.option('dock.show_empty', True))
        self.hide_empty = bool(kit.option('dock.hide_empty', False))
        self.peek_on_minimize = bool(kit.option('dock.peek_on_minimize', True))
        if (self.show_empty, self.hide_empty, self.peek_on_minimize) != old_vis:
            self.frames.wake()
        want = (self.sw, self.base, self.always, self.reserve, self.gap, self.grow)
        if want == self.sized:
            return
        self.sized = want
        self.h = gfx.pix.whole(int(self.base * (1 + max(GROW, self.grow)) + 92))
        self.sh = next((m.get_geometry().height for m in self.win.get_display().get_monitors() if m.get_connector() == name), 1000)
        self.da.set_content_width(int(self.sw))
        self.da.set_content_height(self.h)
        self.win.set_default_size(int(self.sw), self.h)
        # in "always" mode, reserve bottom space only when dock.reserve is enabled
        LS.set_exclusive_zone(self.win, int(self.base + 26) if (self.always and self.reserve) else 0)
        self.key = None
        if self.win.get_mapped():
            self.win.set_visible(False)
            self.win.set_visible(True)
        self.frames.wake()

    def again(self):
        self.key = None
        self.frames.wake()
        return False

    def refresh(self):
        pinned = [p for p in kit.option('dock.pinned', USUAL) if isinstance(p, str)]
        groups, order = {}, []
        here = kit.option('dock.scope', 'all') == 'workspace'
        for w in sorted(self.niri.shown_on(self.screen[0], here), key=lambda w: w['id']) if hasattr(self, 'niri') else []:
            app = w.get('app_id') or ''
            if not app:
                continue
            i = info(app)
            key = (i.get_id() if i else None) or app
            groups.setdefault(key, []).append(w)
            if key not in pinned and key not in order:
                order.append(key)
        old = {i.key: i for i in self.icons}
        fresh = []
        for key in [*pinned, *order]:
            i = old.pop(key, None) or Icon(key)
            if key in pinned and i.info is None and key not in groups:
                continue                                  # a program that is not installed
            i.leaving, i.pinned, i.windows = False, key in pinned, groups.get(key, [])
            if i.windows:
                i.starting = 0.0
            cur_mins = {w['id'] for w in i.windows if w.get('is_minimized')}
            if i.min_ids is not None:
                newly_min = cur_mins - i.min_ids
                cur_ids = {w['id'] for w in i.windows}
                newly_restored = (i.min_ids - cur_mins) & cur_ids
                if newly_min:
                    self._on_icon_minimized(i)
                elif newly_restored:
                    self._on_icon_restored(i)
            i.min_ids = cur_mins
            fresh.append(i)
        for i in old.values():
            i.leaving = True
            fresh.append(i)
        self.icons = fresh
        self.frames.wake()
        return False

    def _on_icon_minimized(self, i):
        """Briefly peek auto-hidden dock and play a synced catch recoil + ripple when a window lands in its icon."""
        now = time.monotonic()
        dur_ms = max(160, min(900, int(kit.option('minimize.duration', 420) or 420)))
        if kit.option('dock.peek_on_minimize', True):
            self.away = max(self.away, now + dur_ms / 1000.0 + .32)
        self.tip_mute = max(self.tip_mute, now + dur_ms / 1000.0 + .15)
        self.tip.t = 0.0

        def catch():
            if i in self.icons and not i.leaving:
                i.press.x, i.press.t = .42, 0.0
                i.hop.v = 3.8
                i.ripple.snap(0.0)
                i.ripple.t = 1.0
                self.frames.wake()
            return False

        GLib.timeout_add(max(110, int(dur_ms * .58)), catch)

    def _on_icon_restored(self, i):
        """Play a crisp launch bounce + ripple as a window springs back out of its icon."""
        now = time.monotonic()
        self.tip_mute = max(self.tip_mute, now + .55)
        self.tip.t = 0.0
        i.hop.v = 6.2
        i.ripple.snap(0.0)
        i.ripple.t = 1.0
        self.frames.wake()

    def shown(self):
        if not any(not i.leaving for i in self.icons):
            return False
        if self.pointer is not None or time.monotonic() < self.away:
            return True
        empty = self.niri.empty()
        if self.always:
            return not (self.hide_empty and empty)
        return self.show_empty and empty

    # ------------------------------------------------------------------ frames
    def step(self, dt):
        self.t += dt
        now = time.monotonic()
        self.up.t = 1.0 if self.shown() else 0.0
        if self.up.t and not self.glass:
            THEME.refresh(force=True)
            gfx.glass_prepare()
            self.glass = True
        here = [i for i in self.icons if not i.leaving]
        gap = getattr(self, 'gap', GAP)
        grow = getattr(self, 'grow', GROW)
        cell = self.base + gap
        self.wide.t = len(here) * cell + gap + 8
        for n, i in enumerate(here):
            i.x.t = (n - (len(here) - 1) / 2) * cell
            if not i.placed:
                i.x.snap(i.x.t)
                i.placed = True
        self.publish_icons(here)
        px = self.pointer[0] - self.sw / 2 if self.pointer and self.up.x > .5 else None
        spread = [math.exp(-((px - i.x.x) / (cell * REACH / 2)) ** 2) if px is not None else 0.0 for i in self.icons]
        hot = self.hit(self.pointer[0]) if px is not None else None
        for i, near in zip(self.icons, spread):
            i.here.t = 0.0 if i.leaving else 1.0
            i.size.t = 1 + grow * near
            i.dot.t = 1.0 if i.windows else 0.0
            i.active.t = 1.0 if any(w.get('is_focused') for w in i.windows) else 0.0
            if i.starting and now < i.starting and i.hop.x < .02 and abs(i.hop.v) < 1:
                i.hop.v = 9.0                              # it jumps until its window is there
        for i in list(self.icons):
            for s in i.springs():
                s.step(dt)
            if i.hop.x < 0:
                i.hop.x, i.hop.v = 0.0, abs(i.hop.v) * .35
            if i.leaving and i.here.x < .02:
                self.icons.remove(i)
        self.tip.t = 1.0 if (hot and now >= self.tip_mute) else 0.0
        if hot:
            self.tip_text = hot.name if not hot.windows or len(hot.windows) > 1 else str(hot.windows[0].get('title') or hot.name)
            at = self.sw / 2 + hot.x.x
            self.tip_x.t = at
            if self.tip.x < .05:
                self.tip_x.snap(at)
        for s in (self.up, self.wide, self.tip, self.tip_x):
            s.step(dt)
        self.moving = not all(s.settled for s in (self.up, self.wide, self.tip, self.tip_x)) or any(
            not s.settled for i in self.icons for s in i.springs()) or any(i.starting > now for i in self.icons)
        self.da.queue_draw()
        self.input()
        if self.up.t == 0 and self.up.x < .003 and self.glass:
            gfx.glass_gone()
            self.glass = False
        return self.moving or time.monotonic() < self.away or bool(self.up.t) and gfx.flowing()

    def input(self):
        here = any(not i.leaving for i in self.icons)
        w = self.wide.x
        if not here and self.up.x < .02:
            key = (0, 0, 0, 0)
        elif self.up.t:
            x = self.sw / 2 - w / 2
            key = (int(x), self.h - int(self.base + 24), int(w), int(self.base + 24))
        else:
            tw = max(w, 220.0)
            x = self.sw / 2 - tw / 2
            key = (int(x), self.h - 2, int(tw), 2)
        if key != self.key and self.win.get_mapped():
            self.key = key
            if key[2] > 0:
                kit.region(self.win, key)
            else:
                kit.region(self.win)

    # ------------------------------------------------------------------- input
    def point(self, at):
        if at is None and self.pointer is not None:
            self.away = time.monotonic() + getattr(self, 'hide_delay', .45)
        self.pointer = at
        self.frames.wake()

    def hit(self, x):
        x -= self.sw / 2
        cell = self.base + getattr(self, 'gap', GAP)
        return next((i for i in self.icons if not i.leaving and abs(x - i.x.x) <= cell / 2), None)

    def press(self, _button, x):
        i = self.hit(x)
        if i and self.up.x > .5:
            i.press.t = 1.0
            self.frames.wake()

    def release(self, button, x):
        for i in self.icons:
            if i.press.t:
                i.press.x, i.press.t = max(i.press.x, .7), 0.0
                if i is self.hit(x):
                    self.do(i, button)
        self.frames.wake()

    def _clear_icons(self):
        """Reset dock target to the bottom screen edge when the dock is turned off."""
        text = '@dock\t0.0\t%.1f\t0.0\n' % getattr(self, 'base', 46.0)
        self._published_icons = text
        try:
            DOCK_ICONS.parent.mkdir(parents=True, exist_ok=True)
            tmp = DOCK_ICONS.with_suffix('.tmp')
            tmp.write_text(text)
            os.replace(tmp, DOCK_ICONS)
        except OSError:
            pass

    def publish_icons(self, here):
        """Publish icon geometry (visible Y, icon size, minimize Y, and per-app X fraction) for niri's minimize shader."""
        sw = max(1.0, float(self.sw))
        dock_y = 20.0 + self.base / 2.0
        dock_vis = bool(here) and (self.up.t > 0.5 or self.up.x > 0.25)
        can_peek = bool(here) and getattr(self, 'peek_on_minimize', True)
        vis_y = dock_y if dock_vis else 0.0
        min_y = dock_y if (dock_vis or can_peek) else 0.0
        lines = ['@dock\t%.1f\t%.1f\t%.1f' % (vis_y, self.base, min_y)]
        for i in here:
            frac = max(0.05, min(0.95, (sw / 2.0 + i.x.t) / sw))
            names = {i.key.removesuffix('.desktop').lower()}
            if i.info is not None:
                wm = i.info.get_startup_wm_class()
                if wm:
                    names.add(wm.lower())
            for w in i.windows:
                aid = w.get('app_id')
                if aid:
                    names.add(aid.lower())
            for n in sorted(names):
                lines.append('%s\t%.4f' % (n, frac))
        text = '\n'.join(lines) + '\n'
        if text == getattr(self, '_published_icons', None):
            return
        self._published_icons = text
        try:
            DOCK_ICONS.parent.mkdir(parents=True, exist_ok=True)
            tmp = DOCK_ICONS.with_suffix('.tmp')
            tmp.write_text(text)
            os.replace(tmp, DOCK_ICONS)
        except OSError:
            pass

    def do(self, i, button):
        if button == 3:
            return self.menu(i)
        if button == 1 and i.windows:
            vis = [w for w in i.windows if not w.get('is_minimized')]
            mins = [w for w in i.windows if w.get('is_minimized')]
            # Click on a focused single-window app -> minimize straight into the dock
            if len(i.windows) == 1 and i.windows[0].get('is_focused'):
                self.tip_mute = time.monotonic() + .65
                self.tip.t = 0.0
                subprocess.Popen(['niri', 'msg', 'action', 'minimize-window', '--id', str(i.windows[0]['id'])],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            # Click on an app whose windows are all minimized -> restore the most recent one
            if not vis and mins:
                self.tip_mute = time.monotonic() + .65
                self.tip.t = 0.0
                target = max(mins, key=lambda w: (w.get('focus_timestamp') or {}).get('secs', 0))['id']
                subprocess.Popen(['niri', 'msg', 'action', 'unminimize-window', '--id', str(target)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            ids = [w['id'] for w in i.windows]
            now = next((n for n, w in enumerate(i.windows) if w.get('is_focused')), None)
            target = ids[(now + 1) % len(ids)] if now is not None else max(
                vis or i.windows, key=lambda w: (w.get('focus_timestamp') or {}).get('secs', 0))['id']
            subprocess.Popen(['niri', 'msg', 'action', 'focus-window', '--id', str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif i.info is not None:
            i.starting = time.monotonic() + 6 if not i.windows else 0.0
            i.hop.v = 9.0
            try:                                              # in its own systemd unit so launched apps never group under Archipel
                import shutil
                argv = ['gtk-launch', i.info.get_id()]
                if shutil.which('systemd-run'):
                    argv = ['systemd-run', '--user', '--quiet', '--collect', '--property=ExitType=cgroup', '--', *argv]
                subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                kit.report('dock')

    def menu(self, i):
        items = [dict(icon='go-jump-symbolic',
                      text=('[最小化] ' if w.get('is_minimized') else '') + str(w.get('title') or i.name)[:54],
                      run='niri msg action focus-window --id %d' % w['id'],
                      on=bool(w.get('is_focused'))) for w in i.windows[:8]]
        if i.info is not None:
            items.append(dict(icon='window-new-symbolic', text='新窗口' if i.windows else '打开', run="gtk-launch '%s'" % i.info.get_id().replace("'", '')))
            items.append(dict(icon='view-pin-symbolic', text='从程序坞移走' if i.pinned else '留在程序坞',
                              run="archipel dock %s '%s'" % ('unpin' if i.pinned else 'pin', i.key.replace("'", ''))))
        if i.windows:
            vis = [w for w in i.windows if not w.get('is_minimized')]
            mins = [w for w in i.windows if w.get('is_minimized')]
            if vis:
                items.append(dict(icon='window-minimize-symbolic',
                                  text='最小化' if len(vis) == 1 else '最小化全部 %d 个窗口' % len(vis),
                                  run='; '.join('niri msg action minimize-window --id %d' % w['id'] for w in vis)))
            if mins:
                items.append(dict(icon='window-restore-symbolic',
                                  text='还原窗口' if len(mins) == 1 else '还原全部 %d 个窗口' % len(mins),
                                  run='; '.join('niri msg action unminimize-window --id %d' % w['id'] for w in mins)))
            items.append(dict(icon='window-close-symbolic', text='关闭窗口' if len(i.windows) == 1 else '关闭全部 %d 个窗口' % len(i.windows),
                              run='; '.join('niri msg action close-window --id %d' % w['id'] for w in i.windows), confirm=len(i.windows) > 1))
        self.away = time.monotonic() + 1.0
        spec = dict(name='dock:' + i.key, title=i.name, items=items, x=self.sw / 2 + i.x.x, from_width=self.base, width=self.sw,
                    bottom=self.base + 30, height=self.sh)
        threading.Thread(target=kit.tell, args=('menu', dict(open=spec), MENU), daemon=True).start()

    # ----------------------------------------------------------------- drawing
    def draw(self, _a, cr, _w, _h):
        try:
            if self.up.x > .004:
                self.paint(gfx.skin(cr, _a))
        except Exception:
            kit.report('dock')

    def paint(self, cr):
        k = self.up.x
        bh = self.base + 16
        drop = (1 - k) * (bh + 24)
        w, x = self.wide.x, self.sw / 2 - self.wide.x / 2
        y = self.h - bh - 8 + drop
        gfx.glass_origin(0, self.sh - self.h)
        gfx.shadow(cr, x, y, w, bh, 24, 1.1, 6, clamp(k))
        rrect(cr, x, y, w, bh, 24)
        gfx.panel_fill(cr)
        ink = mix((1, 1, 1), INK, gfx.shade())
        foot = y + bh - 12
        for i in self.icons:
            if i.here.x < .02 or i.surf is None and not i.name:
                continue
            s = self.base * i.size.x * max(0.0, i.here.x) * (1 - .10 * i.press.x)
            cx, cy = self.sw / 2 + i.x.x, foot - s / 2 - i.hop.x * 26
            all_min = bool(i.windows) and all(w.get('is_minimized') for w in i.windows)
            icon_alpha = clamp(i.here.x) * (.76 if all_min else 1.0)
            rp = clamp(i.ripple.x)
            if .01 < rp < .98:
                cr.new_path()
                cr.arc(cx, cy, s * (.46 + .34 * rp), 0, math.tau)
                cairo.Context.set_source_rgba(cr, *THEME.accent, ((1.0 - rp) ** 1.6) * .58 * clamp(i.here.x))
                cr.set_line_width(lerp(2.4, .8, rp))
                cairo.Context.stroke(cr)
            if i.surf is not None:
                f = s / max(i.surf.get_width(), i.surf.get_height())
                cr.save()
                cr.translate(cx - i.surf.get_width() * f / 2, cy - i.surf.get_height() * f / 2)
                cr.scale(f, f)
                if i.square:                                  # a picture without a shape of its own gets round corners
                    iw, ih = i.surf.get_width(), i.surf.get_height()
                    rrect(cr, 0, 0, iw, ih, .22 * min(iw, ih))
                    cairo.Context.clip(cr)
                cr.set_source_surface(i.surf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_GOOD)
                cr.paint_with_alpha(icon_alpha)
                cr.restore()
            else:                                             # no icon anywhere: its first letter
                cr.new_path()
                cr.arc(cx, cy, s / 2, 0, math.tau)
                cairo.Context.set_source_rgba(cr, *gfx.avatar_colour(i.name), icon_alpha)
                cairo.Context.fill(cr)
                lay = gfx.text_layout(gfx.initial(i.name), 20, True)
                tw, th = gfx.text_size(lay)
                gfx.draw_layout_raw(cr, lay, cx - tw / 2, cy - th / 2, (1, 1, 1, .8 if all_min else 1))
            d = clamp(i.dot.x) * clamp(i.here.x)
            if d > .02:
                if all_min:
                    cr.new_path()
                    cr.arc(cx, foot + 6.3, 2.5 * d, 0, math.tau)
                    cairo.Context.set_source_rgba(cr, *ink, .65 * d)
                    cr.set_line_width(1.3)
                    cairo.Context.stroke(cr)
                else:
                    dw = lerp(4, 14, clamp(i.active.x)) * d
                    rrect(cr, cx - dw / 2, foot + 4.5, dw, 3.6, 1.8)
                    cairo.Context.set_source_rgba(cr, *(THEME.accent if i.active.x > .5 else ink), lerp(.55, 1, clamp(i.active.x)) * d)
                    cairo.Context.fill(cr)
        a = clamp(self.tip.x) * clamp(k)
        if a > .02 and self.tip_text:
            lay = gfx.make_layout(self.tip_text, 12.5, True, 260, 1)
            tw, th = gfx.text_size(lay)
            bx, by = self.tip_x.x - tw / 2 - 12, y - self.base * getattr(self, 'grow', GROW) - 34 + (1 - a) * 6
            rrect(cr, bx, by, tw + 24, 26, 13)
            cairo.Context.set_source_rgba(cr, *gfx.two((.17, .17, .19, .95 * a), (1, 1, 1, .92 * a)))
            cairo.Context.fill(cr)
            gfx.draw_layout_raw(cr, lay, bx + 12, by + 13 - th / 2, (*ink, a))


if __name__ == '__main__':
    gfx.by_cpu()
    kit.run_app('dock', Dock)
