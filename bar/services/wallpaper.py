"""The wallpaper: a picture on every monitor, and Wallpaper Engine started again if it was in use.

The picture is [wallpaper] path in config.toml (or [output."NAME"] wallpaper), else the one chosen in the settings.
"""
import os
import shutil
import threading
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gi.repository import Gtk4LayerShell as LS

from components.base import spawn
from settings import HERE, HOME, STATE, read_json, table

ENGINE = STATE / 'archipel/w-engine/data.json'
STEAM = HOME / '.local/share/Steam/steamapps'
BLANK = 5.0                      # seconds before the engine is started: it may just be restarting
FITS = dict(cover=Gtk.ContentFit.COVER, contain=Gtk.ContentFit.CONTAIN, fill=Gtk.ContentFit.FILL, scale=Gtk.ContentFit.SCALE_DOWN)


def engine_running(output):
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                argv = open('/proc/%s/cmdline' % d).read().split('\0')
            except OSError:
                continue
            if any('linux-wallpaperengine' in a for a in argv[:3]) and output in argv:
                return True
    return False


class Service:
    def __init__(self, host):
        self.host = host
        self.windows = {}                     # output -> (window, picture, what it shows)
        self.since, self.started = None, set()
        self.loading = {}                     # output -> what is being read for it
        self.engine, self.asked = {}, {}      # output -> does Wallpaper Engine draw there, and when that was looked up
        self.last_slide = 0.0
        self.last_extracted = None

    def path(self, output):
        s = self.host.settings
        chosen = table(s.store.get('wallpaper'))
        for p in (table(table(s.mine.get('output')).get(output)).get('wallpaper'), table(s.mine.get('wallpaper')).get('path'),
                  table(table(chosen.get('monitors')).get(output)).get('path'), table(chosen.get('default')).get('path')):
            if isinstance(p, str) and Path(p).expanduser().is_file():
                return str(Path(p).expanduser())
        return None

    def tick(self, now, alone):
        if not alone:
            self.since = None
            self.started.clear()
            self.clear()
            return
        self.since = now if self.since is None else self.since
        monitors = {m.get_connector() or 'default': m for m in self.host.monitors}
        for name in [n for n in self.windows if n not in monitors]:
            self.windows.pop(name)[0].destroy()
        for name in [n for n in self.loading if n not in monitors]:
            del self.loading[name]
        for name, monitor in monitors.items():
            if now - self.asked.get(name, -1e9) > 4:
                self.asked[name] = now
                threading.Thread(target=self.look, args=(name,), daemon=True).start()
            if name not in self.engine:       # not known yet
                continue
            if self.engine[name]:             # the picture would lie on top of it
                self.loading.pop(name, None)
                if name in self.windows:
                    self.windows.pop(name)[0].destroy()
            else:
                self.show(name, monitor)
            if now - self.since > BLANK and name not in self.started:
                self.started.add(name)        # once: a wallpaper that is stopped by hand stays stopped
                self.start_engine(name)
        self._tick_slideshow(now)

    def _tick_slideshow(self, now):
        wp = table(self.host.settings.store.get('wallpaper'))
        mins = wp.get('slideshow_min', 0)
        if not isinstance(mins, (int, float)) or mins <= 0:
            self.last_slide = now
            return
        if self.last_slide == 0.0:
            self.last_slide = now
            return
        if now - self.last_slide < max(60.0, float(mins) * 60.0):
            return
        self.last_slide = now
        how = wp.get('slideshow_order') if wp.get('slideshow_order') in ('random', 'next') else 'random'

        def step():
            try:
                import sys as _sys
                sp = str(HERE.parent / 'settings-app')
                if sp not in _sys.path:
                    _sys.path.insert(0, sp)
                import backend as B
                B.wall_step(how)
            except Exception:
                pass
        threading.Thread(target=step, daemon=True).start()

    def _maybe_extract(self, path):
        if not table(self.host.settings.store.get('theme')).get('auto_wallpaper', False):
            return
        if not path or path == self.last_extracted:
            return
        self.last_extracted = path

        def work():
            try:
                import sys as _sys
                sp = str(HERE.parent / 'settings-app')
                if sp not in _sys.path:
                    _sys.path.insert(0, sp)
                import theme_engine
                theme_engine.extract_wallpaper_palette(path)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def look(self, name):
        """In a thread: going through all processes takes longer than one picture of the bar."""
        self.engine[name] = engine_running(name)

    def show(self, name, monitor):
        path = self.path(name)
        if path is None:
            return
        wp = table(self.host.settings.store.get('wallpaper'))
        fit = wp.get('fit') if wp.get('fit') in FITS else 'cover'
        g, scale = monitor.get_geometry(), monitor.get_scale()
        key = (path, os.stat(path).st_mtime_ns, g.width, g.height, scale, fit)
        window, picture, shown = self.windows.get(name, (None, None, None))
        if key in (shown, self.loading.get(name)):
            return
        self.loading[name] = key
        self._maybe_extract(path)
        threading.Thread(target=self.read, args=(name, monitor, key), daemon=True).start()

    def read(self, name, monitor, key):
        """In a thread: a big picture takes a while, and the bar must not stand still for it."""
        path, _time, width, height, scale, _fit = key
        texture = None
        try:                                  # no bigger than the screen needs: a photo can be 100 MB unpacked
            w, h = GdkPixbuf.Pixbuf.get_file_info(path)[1:3]
            k = min(1.0, max(width * scale / max(1, w), height * scale / max(1, h)))
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(1, round(w * k)), max(1, round(h * k)), True)
            texture = Gdk.MemoryTexture.new(
                pixbuf.get_width(), pixbuf.get_height(),
                Gdk.MemoryFormat.R8G8B8A8 if pixbuf.get_has_alpha() else Gdk.MemoryFormat.R8G8B8,
                pixbuf.read_pixel_bytes(), pixbuf.get_rowstride())
        except GLib.Error as e:
            print('archipel: wallpaper: ' + e.message, flush=True)
        GLib.idle_add(self.put, name, monitor, key, texture)

    def put(self, name, monitor, key, texture):
        if self.loading.get(name) != key:     # another one was chosen meanwhile, or none is wanted any more
            return False
        del self.loading[name]
        window, picture, _shown = self.windows.get(name, (None, None, None))
        wp = table(self.host.settings.store.get('wallpaper'))
        dur = wp.get('transition_ms', 900)
        dur = max(0, min(3000, int(dur))) if isinstance(dur, (int, float)) else 900
        if window is None:
            window = Gtk.Window(application=self.host.app, decorated=False, title='archipel-wallpaper')
            LS.init_for_window(window)
            LS.set_namespace(window, 'archipel-wallpaper')
            LS.set_monitor(window, monitor)
            LS.set_layer(window, LS.Layer.BACKGROUND)
            LS.set_exclusive_zone(window, -1)
            for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                LS.set_anchor(window, edge, True)
            picture = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=dur)
            window.set_child(picture)
        else:
            picture.set_transition_duration(dur)
        if texture is not None:
            old = picture.get_visible_child()
            new = Gtk.Picture(paintable=texture, content_fit=FITS.get(key[5], Gtk.ContentFit.COVER), can_shrink=True)
            picture.add_child(new)
            picture.set_visible_child(new)               # fades over from the old one
            if old is not None:
                GLib.timeout_add(dur + 300, lambda: picture.remove(old) or False)
            window.present()
        self.windows[name] = (window, picture, key)
        return False

    def clear(self):
        self.loading.clear()
        for window, _picture, _key in self.windows.values():
            window.destroy()
        self.windows.clear()

    def start_engine(self, output):
        data = read_json(ENGINE)
        wid = table(data.get('current')).get(output)
        folder = STEAM / 'workshop/content/431960' / str(wid)
        program = shutil.which('linux-wallpaperengine') or str(HOME / '.local/bin/linux-wallpaperengine')
        if not isinstance(wid, str) or not wid.isdigit() or not folder.is_dir() or not Path(program).exists() or engine_running(output):
            return
        o = dict(fps=30, layer='background', scaling='fill')
        o.update(table(table(data.get('defaults')).get('engine')))
        o.update(table(table(table(data.get('options')).get(wid)).get('engine')))
        argv = [program, '--screen-root', output, '--bg', folder]
        assets = STEAM / 'common/wallpaper_engine/assets'
        argv += ['--assets-dir', assets] if assets.is_dir() else []
        for key in ('scaling', 'layer', 'fps', 'volume'):
            argv += ['--' + key, str(o[key])] if key in o else []
        argv += ['--silent'] if o.get('silent') is True else []
        spawn(argv)

    def state(self):
        return dict(showing={n: k[0] for n, (_w, _p, k) in self.windows.items()}, engine=self.engine)
