"""Turning the screen off, locking, and the window that asks for an administrator's password, and the
lock before sleeping.

The times are the ones in 桌面设置 (电源), or in config.toml:
  [session]
  screen_off = 660      seconds without input; 0 = never
  lock = 0
  suspend = 0
swayidle does the waiting (videos and calls that keep the screen on are respected), archipel-lock the locking.
"""
import os
import shutil
import subprocess
import threading

from settings import HERE, STATE, table

OURS = ['python3', str(HERE / 'password/agent.py')]
AGENT = '/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1'
LOCK = str(HERE.parent / 'bin/archipel-lock')
PICTURE = STATE / 'archipel/lock.png'


def child(argv):
    """A helper that ends when we do: after a restart of the bar there must not be two."""
    if shutil.which('setpriv'):
        argv = ['setpriv', '--pdeathsig', 'TERM', '--'] + argv
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Service:
    def __init__(self, host):
        self.host = host
        self.running = {}                     # name -> (process, argv)
        self.failed = {}                      # name -> when it last ended by itself
        self.lost = 0                         # how often our password window has ended by itself
        self.since, self.made, self.making = None, None, False

    def times(self):
        """(screen off, lock, suspend) in seconds, 0 = never."""
        if self.host.awake:
            return [0, 0, 0]
        mine = table(self.host.settings.mine.get('session'))
        his = table(table(self.host.settings.store.get('idle')).get('behavior'))
        out = []
        for key, name, usual in (('screen_off', 'screen-off', 660), ('lock', 'lock', 0), ('suspend', 'lock-and-suspend', 0)):
            b = table(his.get(name))
            v = mine.get(key, (b.get('timeout', usual or 600) if b.get('enabled', bool(b) or bool(usual)) else 0))
            out.append(max(0, int(v)) if isinstance(v, (int, float)) else 0)
        return out

    def idle_argv(self):
        off, lock, suspend = self.times()
        argv = ['swayidle', '-w']
        if off:
            argv += ['timeout', str(off), 'niri msg action power-off-monitors', 'resume', 'niri msg action power-on-monitors']
        if lock:
            argv += ['timeout', str(lock), LOCK + ' --wait']
        if suspend:
            argv += ['timeout', str(suspend), 'systemctl suspend']
        if table(self.host.settings.store.get('lockscreen')).get('lock_before_suspend', True) or suspend:
            argv += ['before-sleep', LOCK + ' --wait']
        return argv + ['lock', LOCK + ' --wait', 'after-resume', 'niri msg action power-on-monitors']

    def tick(self, now, alone):
        self.picture()
        if not alone:
            self.since = None
            for name in list(self.running):
                self.stop(name)
            return
        self.since = now if self.since is None else self.since
        if now - self.since < 1.5:            # another shell has just gone: its registration needs a moment to go too
            return
        self.keep('idle', self.idle_argv() if shutil.which('swayidle') else None, now)
        plain = [AGENT] if os.path.exists(AGENT) else None
        self.keep('password', plain if self.lost >= 3 and plain else OURS, now)     # better a plain window than none

    def keep(self, name, argv, now):
        old = self.running.get(name)
        if old and old[0].poll() is not None:
            del self.running[name]
            self.failed[name], old = now, None
            self.lost += name == 'password'
        if old and old[1] != argv:
            self.stop(name)
            old = None
        if old is None and argv and now - self.failed.get(name, -1e9) > 10:
            self.running[name] = (child(argv), argv)

    def stop(self, name):
        proc = self.running.pop(name)[0]
        proc.terminate()
        try:
            proc.wait(1)
        except subprocess.TimeoutExpired:
            proc.kill()

    # --- the lock screen's backdrop: the wallpaper, blurred once and kept
    def picture(self):
        wallpaper = self.host.services.get('wallpaper')
        path = wallpaper.path(next(iter(self.host.bars), '')) if wallpaper else None
        ls = table(self.host.settings.store.get('lockscreen'))
        blur = max(0, min(36, int(ls.get('blur', 14)))) if isinstance(ls.get('blur', 14), (int, float)) else 14
        bright = max(15, min(100, int(ls.get('brightness', 72)))) if isinstance(ls.get('brightness', 72), (int, float)) else 72
        try:
            key = (path, os.stat(path).st_mtime_ns, blur, bright) if path else (None, 0, blur, bright)
        except OSError:
            return
        accent = self.host.settings.colors['accent'].lstrip('#')
        if self.making or (key, accent) == self.made:
            return
        self.made, self.making = (key, accent), True
        threading.Thread(target=self.make, args=(path, accent, blur, bright / 100.0), daemon=True).start()

    def make(self, path, accent, blur=14, bright=.72):
        try:
            PICTURE.parent.mkdir(parents=True, exist_ok=True)
            (PICTURE.parent / 'accent').write_text(accent)
            if path:
                from PIL import Image, ImageEnhance, ImageFilter, ImageOps
                with Image.open(path) as im:
                    im = ImageOps.fit(im.convert('RGB'), (960, 600), Image.Resampling.LANCZOS)
                if blur > 0:
                    im = im.filter(ImageFilter.GaussianBlur(blur))
                im = ImageEnhance.Brightness(im).enhance(bright)
                tmp = PICTURE.with_name('lock.tmp.png')
                im.resize((1920, 1200), Image.Resampling.BICUBIC).save(tmp)
                os.replace(tmp, PICTURE)
        except Exception as e:
            print('archipel: lock picture: %r' % e, flush=True)
        self.making = False

    def state(self):
        return dict(running=sorted(self.running), times=self.times(), have={p: bool(shutil.which(p)) for p in ('hyprlock', 'swaylock', 'swayidle')})
