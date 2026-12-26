"""Which picture the letters make, and how large a letter is where: small ones where there is much to see, large ones where
it is calm. The picture is the wallpaper (a moving one of Wallpaper Engine is photographed once, unseen), the cover of the
record that plays, or simply what was on the screen."""
import json
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from live import RUN, STATE

HOUSE = STATE / 'archipel/zihui'
UNIT = 10                                # the smallest letter; all sizes here are 1.2 to a logical pixel
LIMITS = {160: .045, 80: .05, 40: .05, 20: .045}
MOST = {160: 2, 80: 12, 40: 90, 20: 900}


def engine(output):
    """The folder of the live wallpaper on that screen, or None."""
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                argv = Path('/proc', d, 'cmdline').read_text().split('\0')
            except (OSError, UnicodeDecodeError):
                continue
            if any('linux-wallpaperengine' in a for a in argv[:3]) and output in argv and '--bg' in argv:
                return argv[0], argv[argv.index('--bg') + 1]
    return None


def chosen(output):
    """The wallpaper's file from the settings."""
    try:
        w = json.loads((Path.home() / '.config/archipel/settings.json').read_text()).get('wallpaper') or {}
        for p in ((w.get('monitors') or {}).get(output, {}).get('path'), (w.get('default') or {}).get('path')):
            if isinstance(p, str) and Path(p).expanduser().is_file():
                return Path(p).expanduser()
    except (OSError, ValueError, AttributeError):
        pass
    return None


_busy = set()


def wallpaper(output, ready):
    """The file with the wallpaper as it is now. When it still has to be photographed: another one for the moment, and
    ready() is called from a thread as soon as the right one is there."""
    e = engine(output)
    if e is None:
        return chosen(output)
    program, folder = e
    shot = HOUSE / ('%s.png' % Path(folder).name)
    if shot.exists():
        return shot
    if shutil.which('cage') and folder not in _busy:
        _busy.add(folder)
        threading.Thread(target=photograph, args=(program, folder, shot, ready), daemon=True).start()
    return chosen(output)


def photograph(program, folder, shot, ready):
    """In a small compositor of its own that shows nothing. Takes some seconds, once for every wallpaper."""
    own = RUN / 'archipel/zihui'
    try:
        own.mkdir(parents=True, exist_ok=True, mode=0o700)
        HOUSE.mkdir(parents=True, exist_ok=True)
        tmp = own / 'shot.png'
        tmp.unlink(missing_ok=True)
        env = {k: v for k, v in os.environ.items() if k not in ('WAYLAND_DISPLAY', 'DISPLAY', 'NIRI_SOCKET', 'LD_PRELOAD')}
        env.update(WLR_BACKENDS='headless', WLR_LIBINPUT_NO_DEVICES='1', XDG_RUNTIME_DIR=str(own))
        p = subprocess.Popen(['setpriv', '--pdeathsig', 'TERM', '--', 'cage', '--', program, '--silent', '--fps', '10', '--window', '0x0x1920x1200',
                              '--scaling', 'fill', '--bg', folder, '--screenshot', str(tmp), '--screenshot-delay', '40'],
                             env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        till, size = time.monotonic() + 45, -1
        while time.monotonic() < till and p.poll() is None:
            time.sleep(.4)
            now = tmp.stat().st_size if tmp.exists() else 0
            if now and now == size:                        # it is written completely
                break
            size = now
        os.killpg(p.pid, 15)
        p.wait(5)
        from PIL import Image
        with Image.open(tmp) as im:
            im.convert('RGB').save(shot.with_suffix('.tmp'), 'PNG')
        os.replace(shot.with_suffix('.tmp'), shot)
        ready()
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    finally:
        _busy.discard(folder)


class Picture:
    """rgba: bytes of size; cells: a float array x, y, size, 0, number for every letter; busy: where there is much to see."""

    def __init__(self, image, wide, high, quiet=()):
        """image: a PIL picture. wide, high: the screen, 1.2 to a logical pixel. quiet: boxes in which large words will lie."""
        import numpy as np
        from PIL import ImageOps
        w, h = math.ceil(wide * 2 / 3), math.ceil(high * 2 / 3)
        im = ImageOps.fit(image.convert('RGB'), (w, h), method=1, centering=(.5, .4))        # 1: Lanczos
        a = np.asarray(im, np.float32) / 255
        lo, hi = np.percentile(a.mean(-1), (1.5, 98.5))
        a = np.clip((a - lo) / max(.25, hi - lo), 0, 1)                # what is flat gets some depth
        a = np.clip((a - .5) * 1.08 + .52, 0, 1)
        grey = a @ np.array([.3, .59, .11], np.float32)
        a = np.clip(grey[..., None] + (a - grey[..., None]) * 1.4, 0, 1)
        out = np.full((h, w, 4), 255, np.uint8)
        out[..., :3] = a * 255 + .5
        self.size, self.rgba = (w, h), out.tobytes()
        # sums over squares of 10 units, then of 20, 40 ...: how much a square varies
        rows, cols = math.ceil(high / 160) * 16, math.ceil(wide / 160) * 16
        yy = np.minimum((np.arange(rows * 5) + .5) * 2 / 1.5, h - 1).astype(int)
        xx = np.minimum((np.arange(cols * 5) + .5) * 2 / 1.5, w - 1).astype(int)
        g = grey[yy][:, xx].astype(np.float64)
        one = g.reshape(rows, 5, cols, 5).mean((1, 3))
        two = (g * g).reshape(rows, 5, cols, 5).mean((1, 3))
        calm = np.zeros((rows, cols), bool)
        for x, y, bw, bh in quiet:
            calm[max(0, int(y // 10)):int((y + bh) // 10) + 1, max(0, int(x // 10)):int((x + bw) // 10) + 1] = True
        edge = np.abs(np.diff(one, axis=1, prepend=one[:, :1])) + np.abs(np.diff(one, axis=0, prepend=one[:1]))
        self.edge = edge

        def around(r, c):
            """How much there is to see round every square: large letters belong into the distance, not into a face."""
            e = np.pad(edge.reshape(r, rows // r, c, cols // c).mean((1, 3)), 2, mode='edge')
            light = one.reshape(r, rows // r, c, cols // c).mean((1, 3))
            return sum(e[2 + a:2 + a + r, 2 + b:2 + b + c] for a in range(-2, 3) for b in range(-2, 3)) / 25 + .16 * light
        found, open_ = [], np.ones((rows // 16, cols // 16), bool)
        for n in (16, 8, 4, 2):
            r, c = rows // n, cols // n
            mean = lambda v: v.reshape(r, n, c, n).mean((1, 3))
            vary = np.sqrt(np.maximum(0, mean(two) - mean(one) ** 2))
            pale = (n > 2) & (mean(one) > .60)             # bright and calm is a face more often than not: small letters
            split = open_ & ((vary > LIMITS[n * 10]) | pale | (n > 2) & calm.reshape(r, n, c, n).any((1, 3)))
            most, stay = MOST.get(n * 10), np.nonzero((open_ & ~split).ravel())[0]
            if most and len(stay) > most:                  # a wide sky must not become a poster of a few words
                split.ravel()[stay[np.argsort(around(r, c).ravel()[stay], kind='stable')][most:]] = True
            y, x = np.nonzero(open_ & ~split)
            found.append(np.stack([x * n * 10, y * n * 10, np.full(len(x), n * 10)], 1))
            open_ = split.repeat(2, 0).repeat(2, 1)
        y, x = np.nonzero(open_)
        found.append(np.stack([x * 10, y * 10, np.full(len(x), 10)], 1))
        cells = np.concatenate(found)
        cells = cells[(cells[:, 0] < wide) & (cells[:, 1] < high)]
        cells = cells[np.lexsort((cells[:, 0], cells[:, 1], cells[:, 2]))]                    # by size, then as one reads
        self.cells = cells

    def busy(self, x, y, w, h):
        """How much there is to see in a box."""
        part = self.edge[max(0, int(y // 10)):int((y + h) // 10) + 1, max(0, int(x // 10)):int((x + w) // 10) + 1]
        return float(part.mean()) if part.size else 0.0

    def letters(self, small, large):
        """The cells with their letters. small: numbers of the letters that run through the picture; large: for the big ones."""
        import numpy as np
        n, c = len(self.cells), self.cells
        out = np.zeros((n, 5), np.float32)
        out[:, :3] = c
        run = np.resize(np.array(small or [0], np.float32), n)
        out[:, 3] = run
        big = c[:, 2] >= 80
        if large:
            out[big, 3] = np.resize(np.array(large, np.float32), int(big.sum()))
        out[:, 4] = np.arange(n) % 9973
        return n, out.tobytes()
