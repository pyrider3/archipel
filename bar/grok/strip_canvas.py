#!/usr/bin/env python3
"""Pixel streamer for Grok Bot's animated faces (bar strip and squad panel).

ui.image decodes every new file asynchronously and shows nothing until it is ready, so swapping face
SVGs 30 times a second made them flash dark/white. The Lua side now only writes which SVG each stream
should show (and at what size); this process rasterises them and pushes pixels to ui.pixelStream
nodes, which never show an empty frame.

Streams (sockets in the state dir):
  canvas.sock          bar strip, spec file `frame` = composite spec from peek.luau, or one SVG path
  p1.sock .. p32.sock  squad grid slots, spec file `panel` lines "pN <svg path> <size>" (BOX x BOX)
  head.sock            chat header face, same `panel` file, line "head <svg path> <size>" (HEAD x HEAD)
"""
import array, collections, fcntl, json, mmap, os, select, socket, struct, sys, time, zlib
from pathlib import Path

import cairo
import gi
gi.require_version('Rsvg', '2.0')
from gi.repository import Rsvg

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'islands/kit'))
from pix import SCALE, follow, dots  # noqa: E402

BAR_H = 26
BAR_MAXW = 260
BOX = 52     # keep in sync with squad.luau PORTRAIT_BOX
HEAD = 34    # keep in sync with squad.luau HEAD_BOX
SLOTS = 32
LINK = Path((os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local/state'))) / 'grok-bot-strip'
RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'grok-bot-strip'


def ensure_dirs():
    # Lua writes specs ~30x/s; keep that on tmpfs by pointing the state dir at the runtime dir.
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    if LINK.is_symlink():
        if os.readlink(LINK) != str(RUN):
            LINK.unlink(); LINK.symlink_to(RUN)
    elif LINK.exists():
        for p in LINK.iterdir():
            p.unlink()
        LINK.rmdir(); LINK.symlink_to(RUN)
    else:
        LINK.symlink_to(RUN)


cache = collections.OrderedDict()
handles = collections.OrderedDict()


def handle_for(path):
    h = handles.get(path)
    if h is None:
        h = Rsvg.Handle.new_from_file(path)
        handles[path] = h
        while len(handles) > 100:
            handles.popitem(last=False)
    else:
        handles.move_to_end(path)
    return h


def to_rgba(surf):
    surf.flush()
    raw = memoryview(surf.get_data()).cast('B')
    out = bytearray(raw)
    out[0::4] = raw[2::4]
    out[2::4] = raw[0::4]
    return bytes(out)


def remember(key, value):
    cache[key] = value[0], value[1], zlib.compress(value[2], 1)          # 22 KB of mostly nothing become 2
    while len(cache) > 1500:
        cache.popitem(last=False)
    return value


def recall(key):
    if key in cache:
        cache.move_to_end(key)
        w, h, packed = cache[key]
        return w, h, zlib.decompress(packed)
    return None


sources = {}


def face_source(path, tag, x):
    svg = sources.get(path)
    if svg is None:
        svg = Path(path).read_text()
        sources[path] = svg
        while len(sources) > 1000:
            sources.pop(next(iter(sources)))
    svg = svg.replace('id="eyes"', 'id="eyes%s"' % tag).replace('#eyes', '#eyes%s' % tag)
    svg = svg.replace('width="80" height="80"', 'width="26" height="26"')
    return svg.replace('<svg ', '<svg x="%.2f" y="0" ' % x, 1)


def badge(x, count, waiting):
    if count <= 0 and not waiting:
        return ''
    text = '!' if waiting else ('9+' if count > 9 else str(count))
    r = 6.4 if text == '9+' else 5.4
    ring = '#FF3E51' if waiting else '#8FB4FF'
    cx, cy = x + 21.5, 20.5
    return ('<g><circle cx="%.2f" cy="%.2f" r="%s" fill="#050507" stroke="%s" stroke-width="1.3"/>'
            '<text x="%.2f" y="%.2f" font-size="8.5" font-weight="700" font-family="sans-serif" '
            'text-anchor="middle" fill="#ffffff">%s</text></g>') % (cx, cy, r, ring, cx, cy + 3.1, text)


def compose(spec):
    """Spec from peek.luau: 'W <width>', member lines 'M <svg> <x> <p> <count> <waiting>', then 'L <svg> <count> <waiting>'."""
    width, members, lead = 26.0, [], None
    for line in spec.splitlines():
        f = line.split(' ')
        if f[0] == 'W':
            width = float(f[1])
        elif f[0] == 'M' and len(f) == 6:
            members.append((f[1], float(f[2]), float(f[3]), int(f[4]), f[5] == '1'))
        elif f[0] == 'L' and len(f) == 4:
            lead = (f[1], int(f[2]), f[3] == '1')
    body = []
    # Draw the leader last: members emerge from behind its silhouette.
    for i in range(len(members), 0, -1):
        path, x, p, count, waiting = members[i - 1]
        body.append('<g opacity="%.3f">%s%s</g>' % (p, face_source(path, str(i), x), badge(x, count, waiting)))
    if lead:
        body.append(face_source(lead[0], 'lead', 0))
        body.append(badge(0, lead[1], lead[2]))
    return width, ('<svg xmlns="http://www.w3.org/2000/svg" width="%.2f" height="26" viewBox="0 0 %.2f 26">%s</svg>'
                   % (width, width, ''.join(body)))


def raster_bar(spec):
    key = ('bar', spec)
    known = recall(key)
    if known:
        return known
    if spec.startswith('W '):
        width, svg = compose(spec)
        h = Rsvg.Handle.new_from_data(svg.encode())
    else:   # plain SVG path
        h = handle_for(spec)
        ok, width, _ = h.get_intrinsic_size_in_pixels()
        width = width if ok else 26
    w = max(1, min(BAR_MAXW, int(round(width))))
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, dots(w), dots(BAR_H))
    vp = Rsvg.Rectangle(); vp.x = 0; vp.y = 0; vp.width = w * SCALE; vp.height = BAR_H * SCALE
    h.render_document(cairo.Context(surf), vp)
    return remember(key, (w, BAR_H, to_rgba(surf)))


def raster_box(path, size, box):
    size = max(0.0, min(float(box), size))
    q = round(size * 2) / 2
    key = ('box', path, q, box)
    known = recall(key)
    if known:
        return known
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, dots(box), dots(box))
    if q >= 1:
        vp = Rsvg.Rectangle()
        vp.width = vp.height = q * SCALE
        vp.x = vp.y = (box - q) / 2 * SCALE
        handle_for(path).render_document(cairo.Context(surf), vp)
    return remember(key, (box, box, to_rgba(surf)))


class Stream:
    def __init__(self, name, max_w, max_h):
        self.name, self.max_w, self.max_h = name, max_w, max_h
        self.spec = None
        self.frame = None
        self.generation = 0
        self.clients = {}
        path = RUN / (name + '.sock')
        path.unlink(missing_ok=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.server.bind(str(path)); os.chmod(path, 0o600); self.server.listen(4)

    def set_spec(self, spec, render):
        if spec == self.spec or spec is None:
            return
        try:
            self.frame = render(spec)
        except Exception:
            return
        self.spec = spec
        self.generation += 1

    def accept(self):
        peer, _ = self.server.accept()
        size = dots(self.max_w) * dots(self.max_h) * 4
        fd = os.memfd_create('grok-bot-' + self.name, os.MFD_ALLOW_SEALING)
        os.ftruncate(fd, size); fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK)
        self.clients[peer] = dict(fd=fd, pixels=mmap.mmap(fd, size), pending=False, hello=False, dims=None, last=-1)

    def close(self, conn):
        item = self.clients.pop(conn)
        conn.close(); item['pixels'].close(); os.close(item['fd'])

    def receive(self, conn):
        try:
            msg = conn.recv(128)
            if not msg:
                self.close(conn); return
            kind, value = struct.unpack('<II', msg[:8])
            if kind == 1:
                if value != 1:
                    self.close(conn); return
                self.clients[conn]['hello'] = True
            elif kind == 2:
                self.clients[conn]['pending'] = True
        except (OSError, ValueError, struct.error):
            self.close(conn)

    def flush(self):
        if self.frame is None:
            return
        w, h, data = self.frame
        for conn, item in list(self.clients.items()):
            if not item['hello']:
                continue
            try:
                if item['dims'] is None or (item['pending'] and item['dims'] != (w, h)):
                    conn.sendmsg([struct.pack('<IIIId',1,0,dots(w),dots(h),SCALE)],
                                 [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [item['fd']]))])
                    item['dims'] = (w, h)
                if item['pending'] and item['last'] != self.generation:
                    item['last'] = self.generation
                    item['pixels'].seek(0); item['pixels'].write(data)
                    conn.send(struct.pack('<II', 2, 0)); item['pending'] = False
            except OSError:
                self.close(conn)


def read(name):
    try:
        return (RUN / name).read_text()
    except OSError:
        return None


def main():
    ensure_dirs()
    lock = open(RUN / 'canvas.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    follow()
    bar = Stream('canvas', BAR_MAXW, BAR_H)
    slots = {'p%d' % i: Stream('p%d' % i, BOX, BOX) for i in range(1, SLOTS + 1)}
    slots['head'] = Stream('head', HEAD, HEAD)
    streams = [bar] + list(slots.values())
    blank_box = (BOX, BOX, bytes(dots(BOX) * dots(BOX) * 4))
    for s in streams:
        s.frame = blank_box if s.name != 'canvas' else (26, BAR_H, bytes(dots(26) * dots(BAR_H) * 4))
        if s.name == 'head':
            s.frame = (HEAD, HEAD, bytes(dots(HEAD) * dots(HEAD) * 4))
    owner = {}
    for s in streams:
        owner[s.server] = (s, None)
    last_status = 0
    last_panel = None
    changed, before_ = 0.0, None            # when a face last looked different
    while True:
        socks = list(owner)
        # faces change at 30 fps, 60 Hz polling is plenty; and nobody asks for a picture while the bar is out of sight
        wanted = any(i['pending'] or i['dims'] is None for s in streams for i in s.clients.values())
        ready, _, _ = select.select(socks, [], [], (1 / 60 if time.monotonic() - changed < 1 else .06) if wanted else .2)
        for sock in ready:
            s, conn = owner[sock]
            if conn is None:
                before = set(s.clients)
                s.accept()
                for c in set(s.clients) - before:
                    owner[c] = (s, c)
            else:
                s.receive(conn)
                if conn not in s.clients:
                    owner.pop(conn, None)
        p = read('frame')
        if p:
            bar.set_spec(p.strip(), raster_bar)
        panel = read('panel')
        if panel and panel != last_panel:
            last_panel = panel
            for line in panel.splitlines():
                parts = line.split(' ')
                if len(parts) == 3 and parts[0] in slots:
                    try:
                        spec = (parts[1], float(parts[2]))
                    except ValueError:
                        continue
                    box = HEAD if parts[0] == 'head' else BOX
                    slots[parts[0]].set_spec(spec, lambda sp, box=box: raster_box(sp[0], sp[1], box))
        if sum(s.generation for s in streams) != before_:
            changed, before_ = time.monotonic(), sum(s.generation for s in streams)
        for s in streams:
            if s.clients:
                s.flush()
                for c in list(owner):
                    if owner[c][1] is not None and owner[c][0] is s and c not in s.clients:
                        owner.pop(c, None)
        now = time.time()
        if now - last_status > 1:
            last_status = now
            tmp = RUN / 'status.json.tmp'
            tmp.write_text(json.dumps({'updated': now, 'width': bar.frame[0]}))
            tmp.replace(RUN / 'status.json')


if __name__ == '__main__':
    main()
