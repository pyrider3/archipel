"""The words in a picture: tesseract finds them, here they are put together to lines and paragraphs.

Nothing leaves the computer for this. Languages: English and simplified Chinese, from the packages tesseract-data-eng and
tesseract-data-chi_sim or from ~/.local/share/archipel-tessdata.
"""
import os
import re
import shutil
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

PLACES = [Path('/usr/share/tessdata'), Path.home() / '.local/share/archipel-tessdata']
WANTED = ('chi_sim', 'eng')
WIDE = re.compile('[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef\u3000-\u30ff\u2018-\u201d\u2026]')


class Missing(Exception):
    """What it takes is not installed."""


def _languages():
    if not shutil.which('tesseract'):
        raise Missing('没有安装 tesseract')
    for place in PLACES:                               # one folder has to have them all: tesseract takes only one
        have = [n for n in WANTED if (place / (n + '.traineddata')).exists()]
        if len(have) == len(WANTED):
            return place, '+'.join(have)
    raise Missing('没有中英文识别数据（tesseract-data-chi_sim、tesseract-data-eng）')


def join(parts):
    """Words to text: no spaces between Chinese characters, one between everything else."""
    out = ''
    for p in parts:
        if out and p and not (WIDE.match(out[-1]) and WIDE.match(p[0])):
            out += ' '
        out += p
    return re.sub(r'\s+([,.;:!?%)\]])', r'\1', out)


def _around(boxes):
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y


class Line:
    def __init__(self, words):
        self.words = words                                # [(text, (x, y, w, h))]
        self.box = _around([b for _t, b in words])
        self.text = join([t for t, _b in words])


class Paragraph:
    def __init__(self, lines):
        self.lines, self.added = lines, getattr(lines[0], 'added', False)
        self.box = _around([ln.box for ln in lines])
        self.high = statistics.median(ln.box[3] for ln in lines)
        self.size = statistics.median(_size(ln.text, ln.box[3]) for ln in lines)       # of the letters
        self.bold = False
        self.text = join([ln.text for ln in lines])
        self.paper, self.ink = (1, 1, 1), (0, 0, 0)       # the colours it is printed in


def read(pixels, zoom=1.0):
    """[Paragraph] of a picture (rows x columns x BGR.), boxes in its pixels. zoom: enlarge it first, for screens of scale 1."""
    place, languages = _languages()
    grey = (pixels[..., 0] * .11 + pixels[..., 1] * .59 + pixels[..., 2] * .30).astype(np.uint8)
    plain, even = 255 - grey if np.median(grey) < 110 else grey, _even(grey)       # light on dark is read less well
    k = 2 if zoom < 1.5 and grey.size < 4e6 else 1

    def look(a, how='3', sure=30):
        if k > 1:
            a = np.repeat(np.repeat(a, k, 0), k, 1)
        a = np.pad(a, 12, mode='edge')                    # letters at the very edge are missed
        r = subprocess.run(['tesseract', '-', '-', '--tessdata-dir', str(place), '-l', languages, '--psm', how, '--dpi', '170', '-c', 'tessedit_create_tsv=1'],
                           input=b'P5 %d %d 255\n' % a.shape[::-1] + a.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=40, env=dict(os.environ, OMP_THREAD_LIMIT='4'))
        return _lines(r.stdout.decode(errors='replace'), k, sure)
    with ThreadPoolExecutor(2) as pool:
        lines, more = pool.map(lambda q: look(*q), [(plain,), (even, '11', 72)])
    # what the usual way did not see, such as white on a coloured button
    more = [q for q in more if len(re.findall(r'\w', q[1].text)) > 1 and not re.fullmatch(r'[一\W_lI1|]+', q[1].text)
              and not any(_touch(q[1].box, ln.box) for _k, ln in lines)]
    for _k, ln in more:
        ln.added = bool(lines)
    lines += more
    out = _in_order(_paragraphs(lines))
    for p in out:
        _colours(p, pixels)
    # letters stand out from their ground, and a lone bar or bracket is the edge of something
    out = [p for p in out if sum(abs(a - b) for a, b in zip(p.paper, p.ink)) > .25 and not re.fullmatch(r'[\W_IlLJi1|]', p.text)]
    _same_sizes(out)
    return out


def _even(grey):
    """Dark letters on white everywhere: what differs from the ground around it, whichever way. Pages have light and dark
    parts side by side, and coloured buttons; tesseract makes up its mind once for a whole block."""
    t = 12                                                # the ground: what there is most of in small tiles
    h, w = grey.shape
    g = np.pad(grey, ((0, -h % t), (0, -w % t)), mode='edge')
    rows, cols = g.shape[0] // t, g.shape[1] // t
    tiles = g.reshape(rows, t, cols, t).swapaxes(1, 2).reshape(rows * cols, t * t)
    codes = (tiles >> 3).astype(np.int32) + 32 * np.arange(rows * cols)[:, None]
    count = np.bincount(codes.ravel(), minlength=32 * rows * cols).reshape(-1, 32)
    most = count.argmax(1)
    hit = (tiles >> 3) == most[:, None]
    ground = (np.where(hit, tiles, 0).sum(1) / hit.sum(1)).reshape(rows, cols)
    sure = (count.max(1) / (t * t)).reshape(rows, cols)
    # where letters fill a tile its neighbours know better
    p, s = np.pad(ground, 1, mode='edge'), np.pad(sure, 1, mode='edge')
    near = np.stack([p[1 + a:1 + a + rows, 1 + b:1 + b + cols] for a in (0, -1, 1) for b in (0, -1, 1)])
    trust = np.stack([s[1 + a:1 + a + rows, 1 + b:1 + b + cols] * (1.25 if a == b == 0 else 1) for a in (0, -1, 1) for b in (0, -1, 1)])
    ground = np.where(sure < .5, np.take_along_axis(near, trust.argmax(0)[None], 0)[0], ground)
    full = np.repeat(np.repeat(ground, t, 0), t, 1)[:h, :w]
    off = np.abs(grey - full)
    # as strong as the letters around are: faint text becomes black too
    peak = np.pad(np.pad(off, ((0, -h % t), (0, -w % t))).reshape(rows, t, cols, t).max((1, 3)), 2)
    peak = np.stack([peak[2 + a:2 + a + rows, 2 + b:2 + b + cols] for a in range(-2, 3) for b in range(-2, 3)]).max(0)
    peak = np.repeat(np.repeat(np.maximum(peak, 60), t, 0), t, 1)[:h, :w]
    return (255 - np.clip(off * (235 / peak), 0, 255)).astype(np.uint8)


def _size(text, h):
    """The size of the letters from the height they take: "Cancel" is lower than "Settings" of the same size."""
    if WIDE.search(text):
        return h / .93
    top = .74 if re.search(r'[A-Z0-9bdfhklit(){}\[\]/|!?&%$#@"]', text) else .55
    return h / (top + (.21 if re.search(r'[gjpqy,;(){}\[\]/|Q@$]', text) else .01))


def _touch(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _lines(tsv, k, sure=30):
    rows = {}
    for row in tsv.split('\n')[1:]:
        f = row.split('\t')
        if len(f) < 12 or f[0] != '5' or not f[11].strip():
            continue
        x, y, w, h = ((int(v) - 12 * (n < 2)) / k for n, v in enumerate(f[6:10]))
        if float(f[10]) < sure or w < 2 or h < 4 or not re.search(r'\w|[!?。，、]', f[11]):
            continue                                      # an icon or a line taken for a letter
        rows.setdefault(tuple(int(v) for v in f[1:5]), []).append((f[11].strip(), (x, y, w, h)))
    out = []
    for key in sorted(rows):
        words, part = rows[key], []
        tall = statistics.median(b[3] for _t, b in words)
        for t, b in words:
            if part and b[0] - (part[-1][1][0] + part[-1][1][2]) > 2.2 * tall:       # a gap: another column or button
                out.append((key, Line(part)))
                part = []
            part.append((t, b))
        out.append((key, Line(part)))
    return out


def _paragraphs(lines):
    """Lines that follow each other closely, start at the same place and are of one size belong together, unless they are
    short, like the entries of a menu, or the one before ended early."""
    groups = []
    for _key, ln in lines:
        x, y, w, h = ln.box
        for g in reversed(groups[-6:]):
            px, py, pw, ph = g[-1].box
            gap, right = y - (py + ph), max(q.box[0] + q.box[2] for q in g)
            if (abs(x - g[0].box[0]) < 1.6 * h and -.3 * h < gap < 1.15 * h and .62 < h / ph < 1.6 and pw > 9 * ph
                    and px + pw > max(right, x + w) - .28 * max(right - px, w)):
                g.append(ln)
                break
        else:
            groups.append([ln])
    return [Paragraph(g) for g in groups]


def _in_order(out):
    """What was added goes where one would read it: behind the last one that is above it or left of it in its row."""
    done = []
    for p in out:
        x, y, w, h = p.box
        at = next((n for n, q in enumerate(done) if q.box[1] > y + h * .6 or abs(q.box[1] + q.box[3] / 2 - y - h / 2) < h * .5 and q.box[0] > x + w), None)
        done.insert(len(done) if at is None or not getattr(p, 'added', False) else at, p)
    return done


def _same_sizes(out):
    """Sizes that are nearly the same are the same; headlines are bold."""
    if not out:
        return
    group = []
    for p in sorted(out, key=lambda p: p.size) + [None]:
        if group and (p is None or p.size > group[0].size * 1.16):
            size = statistics.median(q.size for q in group)
            for q in group:
                q.size = size
            group = []
        group.append(p)
    usual = statistics.median(p.size for p in out for _ in range(1 + len(p.text) // 20))
    for p in out:
        p.bold = p.size > 1.3 * usual


def _colours(p, pixels):
    """The paper is the colour there is most of, the ink what is farthest from it."""
    x, y, w, h = (int(v) for v in p.box)
    part = pixels[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2, 2::-1].reshape(-1, 3)
    if not len(part):
        return
    coarse = (part >> 3).astype(np.int32)
    codes = coarse[:, 0] << 10 | coarse[:, 1] << 5 | coarse[:, 2]
    most = np.bincount(codes).argmax()
    paper = part[codes == most].mean(0)
    far = np.abs(part - paper).sum(1)
    ink = part[far >= max(60, np.percentile(far, 97) * .8)]
    ink = ink.mean(0) if len(ink) else (np.zeros(3) if paper.mean() > 128 else np.full(3, 255.0))
    p.paper, p.ink = tuple(float(v) / 255 for v in paper), tuple(float(v) / 255 for v in ink)
    # the boxes are not always tight, and the size is taken from their height
    sizes = []
    for ln in p.lines:
        x, y, w, h = ln.box
        top, left = max(0, int(y)), max(0, int(x))
        rows = (np.abs(pixels[top:int(y + h) + 1, left:int(x + w) + 1, 2::-1].astype(np.float32) - paper).sum(2) > 110).any(1)
        a = b = len(rows) // 2
        gap = max(2, len(rows) // 7)                      # the dot of an i belongs to it, the edge of a button does not
        while a > 0 and rows[max(0, a - gap):a].any():
            a -= 1
        while b < len(rows) and rows[b:b + gap].any():
            b += 1
        rows = np.flatnonzero(rows[a:b])
        tall = rows[-1] - rows[0] + 1 if len(rows) else h
        sizes.append(_size(ln.text, tall if .45 * h < tall < h else h))
        if len(p.lines) == 1 and len(rows) and .45 * h < tall < h:
            p.box = ln.box = (x, top + a + rows[0], w, float(tall))
    p.size = statistics.median(sizes)
