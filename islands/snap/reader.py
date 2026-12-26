"""Reading the chosen region of a screenshot: picking out its words, and its translation in the place of the original."""
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import cairo
from gi.repository import GLib

import gfx
import kit
from gfx import Spring, clamp

HERE = Path(__file__).resolve().parent
KEY = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'archipel/translate-key'
SERVICE, MODEL = 'https://api.deepseek.com', 'deepseek-flash'


class Reader:
    def __init__(self, snap):
        self.snap = snap
        self.job, self.asked = 0, None                     # which request counts; the translator that is running
        self.pick, self.over, self.wait, self.say = Spring(0, 16, 1.0), Spring(0, 13, 1.0), Spring(0, 14, 1.0), Spring(0, 20, .8)
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self):
        """Another picture or region: nothing is known about it."""
        self.cancel()
        self.mode = None                                   # 'words': they can be chosen; 'trans': the translation is shown
        self.region, self.paragraphs, self.words, self.done = None, None, [], None
        self.chosen, self.anchor = None, None              # (from, to) in words; None: all of them
        self.note, self.need_key = '', False
        for s in self.springs():
            s.snap(0)

    def cancel(self):
        self.job += 1
        self.wait.t = 0.0
        if self.asked is not None:
            self.asked.kill()
            self.asked = None

    def springs(self):
        return self.pick, self.over, self.wait, self.say

    @property
    def busy(self):
        return self.wait.t > 0

    def off(self):
        self.cancel()
        self.mode, self.anchor = None, None
        self.pick.t = self.over.t = 0.0
        self.tell('')

    def tell(self, text, stay=2.6):
        if text:
            self.note, self.till = text, time.monotonic() + stay
            GLib.timeout_add(int(stay * 1000) + 30, self.hush)
        self.say.t = 1.0 if text else 0.0
        self.snap.frames.wake()

    def hush(self):
        if self.say.t and time.monotonic() >= self.till:
            self.say.t = 0.0
            self.snap.frames.wake()
        return False

    # ------------------------------------------------------------------ work
    def press(self, which):
        if which == self.mode:                             # once more: back to the picture as it was
            if which == 'trans' and self.need_key:
                return self.settings()
            return self.off()
        self.cancel()
        self.mode, self.chosen, self.need_key = which, None, False
        self.pick.t = self.over.t = 0.0
        if which == 'trans' and kit.option('ai.source', 'service') != 'claude' and not KEY.exists() and kit.option('snap.url', SERVICE) == SERVICE:
            self.need_key = True
            return self.tell('还没有填翻译密钥，再点一次“翻译”去填', 6)
        x, y, w, h = (s.t for s in self.snap.box)
        if self.region == (x, y, w, h) and self.paragraphs is not None:
            return self.found(self.job, self.paragraphs)
        self.region, self.paragraphs, self.done = (x, y, w, h), None, None
        self.wait.t = 1.0
        threading.Thread(target=self.read, args=(self.job, self.snap.shot, self.snap.scale, self.region), daemon=True).start()
        self.snap.frames.wake()

    def read(self, job, shot, k, region):
        """In the background."""
        import numpy as np
        import words as W
        try:
            x, y, w, h = (round(v * k) for v in region)
            a = np.ndarray((shot.get_height(), shot.get_stride() // 4, 4), np.uint8, shot.get_data())
            out = W.read(a[y:y + h, x:min(x + w, shot.get_width()), :3].copy(), k)
            for p in out:
                for thing in [p, *p.lines]:
                    thing.box = self.on_screen(thing.box, x, y, k)
                p.high /= k
                p.size /= k
                for ln in p.lines:
                    ln.words = [(t, self.on_screen(b, x, y, k)) for t, b in ln.words]
        except W.Missing as e:
            out = str(e)
        except Exception:
            kit.report('snap')
            out = '没能识别文字'
        GLib.idle_add(self.found, job, out)

    @staticmethod
    def on_screen(b, x, y, k):
        return (b[0] + x) / k, (b[1] + y) / k, b[2] / k, b[3] / k

    def found(self, job, what):
        if job != self.job:
            return False
        if isinstance(what, str) or not what:
            self.off()
            self.region = None
            self.tell(what or '这里没有找到文字')
            return False
        self.paragraphs = what
        self.words = [(t, b, ln) for p in what for ln in p.lines for t, b in ln.words]
        if self.mode == 'words':
            self.wait.t, self.pick.t = 0.0, 1.0
            self.tell('空格复制全部，拖动可以只选一部分', 3.2)
        elif self.done is not None:
            self.shown()
        else:
            self.wait.t = 1.0
            self.snap.frames.wake()
            threading.Thread(target=self.translate, args=(job, [p.text for p in what]), daemon=True).start()
        return False

    def translate(self, job, texts):
        """In the background."""
        order = dict(texts=texts, to=kit.option('snap.to', 'auto'), url=kit.option('snap.url', SERVICE) or SERVICE,
                     model=kit.option('snap.model', MODEL) or MODEL, key=str(KEY))
        if kit.option('ai.source', 'service') == 'claude':
            order['claude'] = kit.option('ai.claude', 'haiku')
        try:
            p = subprocess.Popen([sys.executable, '-I', str(HERE / 'translate.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True)
            if job != self.job:
                p.kill()
            else:
                self.asked = p
            out = json.loads(p.communicate(json.dumps(order), timeout=75)[0])
        except (OSError, ValueError, subprocess.SubprocessError):
            out = dict(error='翻译没有完成')
        GLib.idle_add(self.translated, job, out)

    def translated(self, job, out):
        if job != self.job:
            return False
        self.asked = None
        if out.get('error') or len(out.get('texts') or ()) != len(self.paragraphs):
            self.off()
            self.tell(out.get('error') or '翻译没有完成', 4)
            return False
        self.done = [self.fit(p, t.strip()) for p, t in zip(self.paragraphs, out['texts'])]
        self.shown()
        return False

    def shown(self):
        self.wait.t, self.over.t = 0.0, 1.0
        self.over.x = min(self.over.x, .02)
        self.tell('空格复制图片，Ctrl+Shift+C 复制译文', 3.2)

    def settings(self):
        subprocess.Popen(['python3', str(kit.ROOT / 'settings-app/ds_app.py')], env=dict(os.environ, DS_PAGE='ai'), start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.snap.away()

    # ------------------------------------------------------------------ the translation, laid out
    def fit(self, p, text):
        """(paragraph, text, layout, x, y, width, height, ink): as large as the original, smaller if it needs more room."""
        x, y, w, h = p.box
        rx, _ry, rw, _rh = self.region
        room = min([q.box[0] - 6 for q in self.paragraphs if q is not p and q.box[0] >= x + w - 2 and q.box[1] < y + h and q.box[1] + q.box[3] > y] + [rx + rw - 3]) - x
        first = clamp(p.size * .96, 8.5, 90)
        size, wide = first, w * 1.03 + 2
        while True:
            lay = gfx.make_layout(text, size, p.bold, width=wide)
            lw, lh = gfx.text_size(lay)
            if lh <= h + .75 * p.size:
                break
            if size < first * .86 and wide < min(room, 1.9 * w) - 1:            # there is free space beside it
                wide, size = min(room, 1.9 * w, wide * 1.3), first
            elif size <= max(7.5, first * .62):
                break
            else:
                size *= .95
        tone = lambda c: .3 * c[0] + .59 * c[1] + .11 * c[2]
        ink = p.ink if abs(tone(p.ink) - tone(p.paper)) > .3 else ((0, 0, 0) if tone(p.paper) > .5 else (1, 1, 1))
        if len(p.lines) == 1 and lw < w and w < 9 * p.size and not any(
                q is not p and abs(q.box[0] - x) < 4 and abs(q.box[1] - y) < 2.6 * p.size for q in self.paragraphs):
            x += (w - lw) / 2                              # by itself, like on a button: in the middle
        return p, text, lay, x, y + (h - lh) / 2, max(w, lw), max(h, lh), ink

    def draw_over(self, cr, k):
        """The translation. k: 0 .. 1, it comes from the top to the bottom."""
        if not self.done or k < .004:
            return
        _rx, ry, _rw, rh = self.region
        for p, _text, lay, x, y, w, h, ink in self.done:
            a = clamp(k * 1.7 - .7 * (p.box[1] - ry) / max(1, rh))
            if a <= 0:
                continue
            top = min(y, p.box[1])
            x0 = min(x, p.box[0])
            gfx.rrect(cr, x0 - 2.5, top - 1.5, w + 5, max(h, p.box[3], y + h - top) + 3, 3)
            cr.set_source_rgba(*p.paper, a)
            cr.fill()
            gfx.draw_layout_raw(cr, lay, x, y + (1 - a) * 3, (*ink, a))

    # ------------------------------------------------------------------ choosing words
    def at(self, x, y):
        """The word nearest to a point."""
        def far(b):
            dx, dy = max(b[0] - x, 0, x - b[0] - b[2]), max(b[1] - y, 0, y - b[1] - b[3])
            return dy * 6 + dx
        return min(range(len(self.words)), key=lambda n: far(self.words[n][1]))

    def grab(self, x, y):
        self.anchor = (self.at(x, y), x, y)

    def drag(self, x, y):
        if self.anchor and math.hypot(x - self.anchor[1], y - self.anchor[2]) > 3:
            a, b = self.anchor[0], self.at(x, y)
            self.chosen = (min(a, b), max(a, b))

    def drop(self, x, y):
        if self.anchor and math.hypot(x - self.anchor[1], y - self.anchor[2]) <= 3:
            self.chosen = None                             # a click: all of them again
        self.anchor = None

    def text(self):
        """What is chosen, with the lines as they are in the picture."""
        a, b = self.chosen or (0, len(self.words) - 1)
        import words as W
        out, line = [], None
        for t, _b, ln in self.words[a:b + 1]:
            if ln is not line:
                out.append([])
                line = ln
            out[-1].append(t)
        return '\n'.join(W.join(q) for q in out)

    def translation(self):
        return '\n'.join(d[1] for d in self.done or ())

    def draw_words(self, cr):
        k = clamp(self.pick.x)
        if k < .01:
            return
        a, b = self.chosen or (0, len(self.words) - 1)
        n = 0
        while n < len(self.words):
            line, m = self.words[n][2], n
            while m + 1 < len(self.words) and self.words[m + 1][2] is line:
                m += 1
            x, y, w, h = line.box
            grow = (1 - k) * 3
            if self.chosen:
                gfx.rrect(cr, x - 3, y - 2, w + 6, h + 4, 4)
                cr.set_source_rgba(*gfx.THEME.accent, .10 * k)
                cr.fill()
            f, t = max(n, a), min(m, b)
            if f <= t:
                x1, x2 = self.words[f][1][0], self.words[t][1][0] + self.words[t][1][2]
                gfx.rrect(cr, x1 - 3 + grow, y - 2 + grow, x2 - x1 + 6 - 2 * grow, h + 4 - 2 * grow, 4)
                cr.set_source_rgba(*gfx.THEME.accent, .32 * k)
                cr.fill()
            n = m + 1

    # ------------------------------------------------------------------ while it works
    def draw_wait(self, cr):
        """A soft light goes over the region."""
        k = clamp(self.wait.x)
        if k < .01:
            return
        x, y, w, h = self.region or tuple(s.x for s in self.snap.box)
        reach = max(90.0, w * .28)
        at = x - reach + (w + 2 * reach) * ((time.monotonic() * .75) % 1)
        g = cairo.LinearGradient(at - reach, 0, at + reach, reach * .5)
        r, gr, b = gfx.THEME.accent
        for place, a in ((0, 0), (.38, .20), (.5, .34), (.62, .20), (1, 0)):
            g.add_color_stop_rgba(place, gfx.lerp(r, 1, .35), gfx.lerp(gr, 1, .35), gfx.lerp(b, 1, .35), a * k)
        cr.rectangle(x, y, w, h)
        cr.set_source(g)
        cr.fill()

    def draw_note(self, cr, x, y):
        """A line of help below the tool bar, its middle at x."""
        k = clamp(self.say.x)
        if k < .02 or not self.note:
            return
        lay = gfx.text_layout(self.note, 12.5, True)
        tw, th = gfx.text_size(lay)
        y += (1 - k) * 6
        gfx.rrect(cr, x - tw / 2 - 13, y, tw + 26, 28, 14)
        cr.set_source_rgba(.105, .105, .125, .94 * k)
        cr.fill()
        gfx.draw_layout_raw(cr, lay, x - tw / 2, y + 14 - th / 2, (1, 1, 1, k))
