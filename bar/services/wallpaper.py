"""The wallpaper: a picture on every monitor, Wallpaper Engine restore, and a 165Hz GPU crossfade curtain.

The picture is [wallpaper] path in config.toml (or [output."NAME"] wallpaper), else the one chosen in the settings.
During dynamic wallpaper switches (WE -> WE, WE <-> Static), a click-through Layer.BOTTOM curtain smoothly fades in
over the live old wallpaper while an archipel-wallpaper backing surface keeps niri's xray blur fed on Layer.BACKGROUND,
then smoothly melts away once the new Wallpaper Engine instance has rendered real GPU frames — zero black flashes.
"""
import os
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import unquote

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gi.repository import Gtk4LayerShell as LS

from components.base import spawn
from settings import HERE, HOME, STATE, read_json, table

ENGINE = STATE / 'archipel/w-engine/data.json'
BLANK = 5.0                      # seconds before the engine is started: it may just be restarting
STEAM = HOME / '.local/share/Steam/steamapps'
FITS = dict(cover=Gtk.ContentFit.COVER, contain=Gtk.ContentFit.CONTAIN, fill=Gtk.ContentFit.FILL, scale=Gtk.ContentFit.SCALE_DOWN)

_curtain_css_ready = False


def _ensure_curtain_css():
    global _curtain_css_ready
    if _curtain_css_ready:
        return
    disp = Gdk.Display.get_default()
    if disp is None:
        return
    prov = Gtk.CssProvider()
    prov.load_from_data(b'window.archipel-wall-curtain { background: transparent; background-image: none; box-shadow: none; }')
    Gtk.StyleContext.add_provider_for_display(disp, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _curtain_css_ready = True


def _ease_in_out(t):
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def _ease_out(t):
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    u = 1.0 - t
    return 1.0 - u * u * u


def _load_texture(path, width, height, scale, soft_blur=False):
    """Decode image scaled to monitor resolution into a GPU-ready Gdk.MemoryTexture (run in worker thread)."""
    if not path or not Path(path).is_file():
        return None
    if soft_blur:
        try:
            from PIL import Image, ImageFilter
            with Image.open(path) as im:
                im = im.convert('RGB')
                tw = max(1, min(1280, round(width * scale * 0.5)))
                th = max(1, min(800, round(height * scale * 0.5)))
                # Center-crop to monitor aspect ratio before gentle glass bloom blur
                src_r = im.width / max(1, im.height)
                dst_r = width / max(1, height)
                if src_r > dst_r:
                    nw = max(1, round(im.height * dst_r))
                    x0 = (im.width - nw) // 2
                    im = im.crop((x0, 0, x0 + nw, im.height))
                else:
                    nh = max(1, round(im.width / dst_r))
                    y0 = (im.height - nh) // 2
                    im = im.crop((0, y0, im.width, y0 + nh))
                im = im.resize((tw, th), Image.Resampling.BILINEAR)
                im = im.filter(ImageFilter.GaussianBlur(radius=14))
                data = im.tobytes()
                return Gdk.MemoryTexture.new(tw, th, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(data), tw * 3)
        except Exception:
            pass
    try:
        w, h = GdkPixbuf.Pixbuf.get_file_info(path)[1:3]
        if not w or not h:
            return None
        k = min(1.0, max(width * scale / max(1, w), height * scale / max(1, h)))
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(1, round(w * k)), max(1, round(h * k)), True)
        return Gdk.MemoryTexture.new(
            pixbuf.get_width(), pixbuf.get_height(),
            Gdk.MemoryFormat.R8G8B8A8 if pixbuf.get_has_alpha() else Gdk.MemoryFormat.R8G8B8,
            pixbuf.read_pixel_bytes(), pixbuf.get_rowstride())
    except GLib.Error as e:
        print('archipel: wallpaper: ' + e.message, flush=True)
        return None


def _is_zombie(pid_str):
    try:
        st = open('/proc/%s/stat' % pid_str).read()
        return st.rsplit(')', 1)[1].strip().startswith('Z')
    except (OSError, IndexError):
        return True


def engine_running(output):
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                argv = open('/proc/%s/cmdline' % d).read().split('\0')
            except OSError:
                continue
            if any('linux-wallpaperengine' in a for a in argv[:3]) and output in argv and not _is_zombie(d):
                return True
    return False


class _Curtain:
    """Click-through Layer.BOTTOM GPU crossfade curtain rendered at native monitor refresh rate."""

    def __init__(self, app, monitor, on_done, on_covered=None):
        _ensure_curtain_css()
        self.on_done = on_done
        self.on_covered = on_covered
        self._cur_tex = None
        self.win = Gtk.Window(application=app, decorated=False, title='archipel-wallpaper-fade')
        self.win.add_css_class('archipel-wall-curtain')
        LS.init_for_window(self.win)
        LS.set_namespace(self.win, 'archipel-wallpaper-fade')
        LS.set_monitor(self.win, monitor)
        LS.set_layer(self.win, LS.Layer.BOTTOM)
        LS.set_exclusive_zone(self.win, -1)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
        for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(self.win, edge, True)

        self.overlay = Gtk.Overlay(hexpand=True, vexpand=True)
        self.back = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True, hexpand=True, vexpand=True)
        self.front = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True, hexpand=True, vexpand=True)
        self.back.set_opacity(0.0)
        self.front.set_opacity(0.0)
        self.overlay.set_child(self.back)
        self.overlay.add_overlay(self.front)
        self.win.set_child(self.overlay)
        self.win.connect('map', self._click_through)

        self.alpha = 0.0         # overall curtain opacity (0 = transparent, 1 = opaque)
        self.blend = 1.0         # front-over-back crossfade when replacing an already-visible curtain
        self.mode = None         # 'cover' | 'swap' | 'reveal'
        self.t0 = 0.0
        self.dur = 0.30
        self.a0 = 0.0
        self.tick_id = 0
        self.destroyed = False

    def _click_through(self, *_):
        surf = self.win.get_surface()
        if surf is not None:
            surf.set_input_region(cairo.Region())

    def _start_tick(self):
        if self.tick_id or self.destroyed:
            return
        self.tick_id = self.win.add_tick_callback(self._tick)

    def _stop_tick(self):
        if self.tick_id:
            try:
                self.win.remove_tick_callback(self.tick_id)
            except Exception:
                pass
            self.tick_id = 0

    def cover(self, texture, ms=280):
        if self.destroyed or texture is None:
            return
        self._cur_tex = texture
        now = time.monotonic()
        dur = max(0.04, min(2.0, ms / 1000.0))
        if self.alpha > 0.08 and self.front.get_paintable() is not None:
            # Already covering: smoothly crossfade from the previous curtain image into the new one.
            self.back.set_paintable(self.front.get_paintable())
            self.back.set_opacity(self.alpha)
            self.front.set_paintable(texture)
            self.front.set_opacity(0.0)
            self.mode = 'swap'
            self.a0 = self.alpha
            self.t0 = now
            self.dur = dur
        else:
            self.back.set_paintable(None)
            self.back.set_opacity(0.0)
            self.front.set_paintable(texture)
            self.front.set_opacity(self.alpha)
            self.mode = 'cover'
            self.a0 = self.alpha
            self.t0 = now
            self.dur = dur
        self.win.present()
        self._click_through()
        self._start_tick()

    def reveal(self, ms=380):
        if self.destroyed:
            return
        if self.alpha <= 0.004:
            self.finish()
            return
        # Flatten into front only if swap was mid-way
        self.back.set_opacity(0.0)
        self.front.set_opacity(self.alpha)
        self.mode = 'reveal'
        self.a0 = self.alpha
        self.t0 = time.monotonic()
        self.dur = max(0.04, min(2.0, ms / 1000.0))
        self._start_tick()

    def _tick(self, _widget, _clock):
        if self.destroyed:
            self.tick_id = 0
            return False
        t = (time.monotonic() - self.t0) / max(0.001, self.dur)
        if self.mode == 'cover':
            e = _ease_in_out(t)
            self.alpha = self.a0 + (1.0 - self.a0) * e
            self.front.set_opacity(self.alpha)
            if t >= 1.0:
                self.alpha = 1.0
                self.front.set_opacity(1.0)
                self.tick_id = 0
                if self.on_covered and self._cur_tex is not None:
                    self.on_covered(self._cur_tex)
                return False
            return True
        if self.mode == 'swap':
            e = _ease_in_out(t)
            self.alpha = self.a0 + (1.0 - self.a0) * e
            self.back.set_opacity(self.alpha * (1.0 - e))
            self.front.set_opacity(self.alpha * e)
            if t >= 1.0:
                self.alpha = 1.0
                self.back.set_paintable(None)
                self.back.set_opacity(0.0)
                self.front.set_opacity(1.0)
                self.tick_id = 0
                if self.on_covered and self._cur_tex is not None:
                    self.on_covered(self._cur_tex)
                return False
            return True
        if self.mode == 'reveal':
            e = _ease_out(t)
            self.alpha = self.a0 * (1.0 - e)
            self.front.set_opacity(self.alpha)
            if t >= 1.0 or self.alpha <= 0.002:
                self.finish()
                return False
            return True
        self.tick_id = 0
        return False

    def finish(self):
        if self.destroyed:
            return
        self.destroyed = True
        self._stop_tick()
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.on_done:
            self.on_done()


class Service:
    def __init__(self, host):
        self.host = host
        self.windows = {}                     # output -> (window, picture, what it shows)
        self.since, self.started = None, set()
        self.loading = {}                     # output -> what is being read for it
        self.engine, self.asked = {}, {}      # output -> does Wallpaper Engine draw there, and when that was looked up
        self.curtains = {}                    # output -> _Curtain
        self.switching = {}                   # output -> monotonic deadline while WE transition is active
        self.fade_seq = {}                    # output -> monotonically increasing transition id
        self.last_slide = 0.0
        self.last_extracted = None

    def _monitors(self):
        return {m.get_connector() or 'default': m for m in self.host.monitors}

    def path(self, output):
        s = self.host.settings
        chosen = table(s.store.get('wallpaper'))
        for p in (table(table(s.mine.get('output')).get(output)).get('wallpaper'), table(s.mine.get('wallpaper')).get('path'),
                  table(table(chosen.get('monitors')).get(output)).get('path'), table(chosen.get('default')).get('path')):
            if isinstance(p, str) and Path(p).expanduser().is_file():
                return str(Path(p).expanduser())
        return None

    # --- IPC control for seamless dynamic wallpaper crossfade (via bar ctl.sock: `wallfade ...`)
    def ctl(self, args):
        if not args:
            return dict(ok=False, error='missing action')
        action = args[0]
        monitors = self._monitors()
        out = args[1] if len(args) > 1 and args[1] != '-' else next(iter(monitors), 'eDP-1')
        monitor = monitors.get(out) or (next(iter(monitors.values())) if monitors else None)
        if monitor is None:
            return dict(ok=False, error='no monitor')

        if action == 'cover':
            # wallfade cover <output> <urlquoted_path> [ms] [blur:0|1]
            img = unquote(args[2]) if len(args) > 2 else ''
            ms = max(0, min(2000, int(args[3]))) if len(args) > 3 and args[3].isdigit() else 280
            blur = len(args) > 4 and args[4] in ('1', 'true', 'blur')
            seq = self.fade_seq.get(out, 0) + 1
            self.fade_seq[out] = seq
            self.switching[out] = time.monotonic() + 12.0
            g, scale = monitor.get_geometry(), monitor.get_scale()

            def load():
                tex = _load_texture(img, g.width, g.height, scale, soft_blur=blur)
                GLib.idle_add(self._apply_cover, out, monitor, seq, tex, ms)

            threading.Thread(target=load, daemon=True).start()
            return dict(ok=True, seq=seq)

        if action == 'reveal':
            # wallfade reveal <output> [ms] [keep_static:0|1]
            ms = max(0, min(2000, int(args[2]))) if len(args) > 2 and args[2].isdigit() else 380
            keep_static = len(args) > 3 and args[3] in ('1', 'true', 'static')
            cur = self.curtains.get(out)
            self.asked[out] = 0.0
            if keep_static:
                self.engine[out] = False
                self.switching.pop(out, None)
                self.show(out, monitor)
            else:
                self.engine[out] = True
                # Keep archipel-wallpaper alive underneath until curtain completely fades out, then drop it.
                self.switching[out] = time.monotonic() + (ms / 1000.0) + 0.35
            if cur is not None:
                cur.reveal(ms)
            else:
                self._after_curtain(out)
            return dict(ok=True)

        if action == 'static':
            # wallfade static <output> [ms] — immediately bring back static wallpaper and melt curtain away
            ms = max(0, min(2000, int(args[2]))) if len(args) > 2 and args[2].isdigit() else 140
            self.engine[out] = False
            self.asked[out] = time.monotonic()
            self.switching.pop(out, None)
            self.show(out, monitor)
            cur = self.curtains.get(out)
            if cur is not None:
                GLib.timeout_add(60, lambda: (cur.reveal(ms), False)[1])
            return dict(ok=True)

        if action == 'cancel':
            self.switching.pop(out, None)
            cur = self.curtains.pop(out, None)
            if cur is not None:
                cur.finish()
            return dict(ok=True)

        return dict(ok=False, error='unknown wallfade action')

    def _apply_cover(self, out, monitor, seq, texture, ms):
        if self.fade_seq.get(out) != seq:
            return False
        if texture is None:
            return False
        # Smoothly fade in the Layer.BOTTOM click-through curtain above the live old wallpaper first;
        # once alpha reaches 1.0, on_covered populates Layer.BACKGROUND so xray blur never flashes black.
        cur = self.curtains.get(out)
        if cur is None or cur.destroyed:
            cur = _Curtain(
                self.host.app,
                monitor,
                lambda o=out: self._after_curtain(o),
                lambda tex, o=out, m=monitor: self._put_backing(o, m, tex),
            )
            self.curtains[out] = cur
        cur.cover(texture, ms)
        return False

    def _put_backing(self, name, monitor, texture):
        window, picture, _shown = self.windows.get(name, (None, None, None))
        if window is None:
            window = Gtk.Window(application=self.host.app, decorated=False, title='archipel-wallpaper')
            LS.init_for_window(window)
            LS.set_namespace(window, 'archipel-wallpaper')
            LS.set_monitor(window, monitor)
            LS.set_layer(window, LS.Layer.BACKGROUND)
            LS.set_exclusive_zone(window, -1)
            for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                LS.set_anchor(window, edge, True)
            picture = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=0)
            window.set_child(picture)
        else:
            picture.set_transition_duration(0)
        old = picture.get_visible_child()
        new = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        picture.add_child(new)
        picture.set_visible_child(new)
        if old is not None:
            GLib.idle_add(lambda o=old, p=picture: (p.remove(o) if o.get_parent() is p else None) or False)
        window.present()
        self.windows[name] = (window, picture, ('curtain', time.monotonic()))

    def _after_curtain(self, out):
        self.curtains.pop(out, None)
        self.switching.pop(out, None)
        self.asked[out] = 0.0
        # If Wallpaper Engine is running on this output, drop the temporary Layer.BACKGROUND backing window cleanly.
        if self.engine.get(out) and out in self.windows:
            self.windows.pop(out)[0].destroy()

    def tick(self, now, alone):
        if not alone:
            self.since = None
            self.started.clear()
            self.clear()
            return
        self.since = now if self.since is None else self.since
        monitors = self._monitors()
        for name in [n for n in self.windows if n not in monitors]:
            self.windows.pop(name)[0].destroy()
        for name in [n for n in self.loading if n not in monitors]:
            del self.loading[name]
        for name in [n for n in self.curtains if n not in monitors]:
            self.curtains.pop(name).finish()
        for name, monitor in monitors.items():
            if self.switching.get(name, 0.0) > now:
                continue                      # active WE transition owns the backdrop until reveal finishes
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
        texture = _load_texture(path, width, height, scale, soft_blur=False)
        GLib.idle_add(self.put, name, monitor, key, texture)

    def put(self, name, monitor, key, texture):
        if self.loading.get(name) != key:     # another one was chosen meanwhile, or none is wanted any more
            return False
        del self.loading[name]
        if self.switching.get(name, 0.0) > time.monotonic():
            return False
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
                GLib.timeout_add(dur + 300, lambda o=old, p=picture: (p.remove(o) if o.get_parent() is p else None) or False)
            window.present()
        self.windows[name] = (window, picture, key)
        return False

    def clear(self):
        self.loading.clear()
        self.switching.clear()
        for cur in list(self.curtains.values()):
            cur.finish()
        self.curtains.clear()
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

        def work():
            try:
                import sys as _sys
                sp = str(HERE.parent / 'settings-app')
                if sp not in _sys.path:
                    _sys.path.insert(0, sp)
                import backend as B
                B.we_apply(wid, output)
            except Exception:
                # Fallback if settings-app backend is unavailable: honor we.json + data.json cleanly.
                o = dict(fps=30, layer='background', scaling='fill', silent=False, volume=15)
                o.update(table(table(data.get('defaults')).get('engine')))
                o.update(table(read_json(HOME / '.config/archipel/we.json')))
                o.update(table(table(table(data.get('options')).get(wid)).get('engine')))
                import shutil as _shutil
                we_cmd = [program, '--screen-root', output, '--bg', str(folder)]
                assets = STEAM / 'common/wallpaper_engine/assets'
                we_cmd += ['--assets-dir', str(assets)] if assets.is_dir() else []
                for key in ('scaling', 'layer', 'fps'):
                    we_cmd += ['--' + key, str(o[key])] if key in o else []
                we_cmd += ['--silent'] if o.get('silent') is True else (['--volume', str(o['volume'])] if 'volume' in o else [])
                if _shutil.which('systemd-run'):
                    argv = ['systemd-run', '--user', '--quiet', '--collect', '--slice=background.slice', '--', *we_cmd]
                else:
                    argv = ['setsid', '-f', *we_cmd]
                spawn(argv)

        threading.Thread(target=work, daemon=True).start()

    def state(self):
        return dict(showing={n: k[0] for n, (_w, _p, k) in self.windows.items()}, engine=self.engine,
                    fading=list(self.curtains.keys()))
