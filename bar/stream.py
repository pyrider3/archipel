"""Client for the capsule canvases' pixel streams (the same protocol Noctalia's ui.pixelStream speaks).

A canvas listens on a SOCK_SEQPACKET unix socket. We say hello (1, 1); it answers (1, 0, width, height) with a memfd
holding RGBA pixels of the screen's scale, which it adds as a double, again whenever the size changes. We ask for a frame with (2, 0), it
fills the memfd and answers (2, 0). It never touches the memfd before we ask again, so a frame cannot tear.
"""
import math
import mmap
import os
import socket
import struct
import time

from gi.repository import Gdk, GLib

SCALE = 2                                     # until the canvas says otherwise


class Stream:
    def __init__(self, path, on_frame, straight=False, calm=False):
        self.calm = calm                      # it moves all the time, but only a little: it never causes a repaint of its own
        self.path, self.on_frame = str(path), on_frame
        self.format = Gdk.MemoryFormat.R8G8B8A8 if straight else Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED
        self.sock = self.map = None
        self.watch = 0
        self.size, self.scale = (0, 0), SCALE
        self.texture = self.pixels = None
        self.width = self.height = 0          # logical size of the newest frame
        self.frames = 0
        self.unseen = 0                       # pictures since the bar was last painted
        self.owed = False                     # the canvas waits to be asked for the next one
        self.retry_at = self.frame_at = 0.0

    def poll(self, now=None):
        """Connect if there is no connection (call it a few times a second)."""
        now = time.monotonic() if now is None else now
        if self.sock is not None or now < self.retry_at:
            return
        self.retry_at = now + .4
        s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        s.setblocking(False)
        try:
            s.connect(self.path)
            s.send(struct.pack('<II', 1, 1))
        except OSError:
            s.close()
            return
        self.sock = s
        self.watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, s.fileno(),
                                           GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, self._ready)

    def close(self):
        """Drop the connection; the last picture stays, so a restarting canvas does not make its capsule blink."""
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        self._drop()

    def _drop(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        if self.map is not None:
            self.map.close()
            self.map = None
        self.size = (0, 0)

    def _ready(self, _fd, _cond):
        try:
            while True:
                try:
                    msg, fds, _flags, _addr = socket.recv_fds(self.sock, 64, 4)
                except BlockingIOError:
                    return True
                if not msg:
                    raise OSError('closed')
                self._message(msg, fds)
        except (OSError, ValueError, struct.error):
            self.watch = 0                    # returning False removes the source
            self._drop()
            return False

    def _message(self, msg, fds):
        kind = struct.unpack_from('<I', msg)[0]
        if kind == 1:
            _, _, w, h = struct.unpack_from('<IIII', msg)
            try:
                if not fds or not 0 < w <= 8192 or not 0 < h <= 1024:
                    raise ValueError('bad size')
                if self.map is not None:
                    self.map.close()
                    self.map = None
                self.map = mmap.mmap(fds[0], w * h * 4, prot=mmap.PROT_READ)
            finally:
                for fd in fds:
                    os.close(fd)
            self.size, self.owed, self.unseen = (w, h), False, 0
            self.scale = struct.unpack_from('<d', msg, 16)[0] if len(msg) >= 24 else SCALE
            self.sock.send(struct.pack('<II', 2, 0))
        elif kind == 2 and self.map is not None:
            w, h = self.size
            pixels = (w, h, self.map[:w * h * 4])
            self.unseen += 1
            self.owed = True
            if self.unseen < 4 and not self.calm:      # else the bar is hidden or covered: seen() asks when it is not any more
                self.ask()
            self.frames += 1
            if pixels == self.pixels:            # some canvases send the same picture again: nothing to paint
                if self.owed:                    # is the bar still seen? If it is painted, seen() goes on
                    self.on_frame(False)
                return
            self.pixels = pixels
            self.texture = Gdk.MemoryTexture.new(w, h, self.format, GLib.Bytes.new(self.pixels[2]), w * 4)
            now = time.monotonic()
            # a canvas in the middle of an animation, or one that changes its size, is shown at once; the rest can wait
            urgent = now - self.frame_at < .024 and not self.calm or (self.width, self.height) != (w / self.scale, h / self.scale)
            self.frame_at = now
            self.width, self.height = w / self.scale, h / self.scale
            self.on_frame(urgent)

    def ask(self):
        """Ask for the next picture."""
        if self.owed and self.sock is not None:
            self.owed = False
            try:
                self.sock.send(struct.pack('<II', 2, 0))
            except OSError:
                pass                          # _ready notices

    def poke(self):
        """There is something new to read: look now (idle canvases look only ten times a second)."""
        if self.sock is not None:
            try:
                self.sock.send(struct.pack('<II', 3, 0))
            except OSError:
                pass

    def seen(self):
        """The bar has just been painted."""
        self.unseen = 0
        self.ask()

    def find(self, rgb, min_run, vchecks, scale=None):
        """(left, right) in logical px of a solid block of exactly this colour in the newest frame, or None.

        min_run and vchecks count screen pixels, as in barpos.py. Only blocks that would keep that many clean pixels
        after being scaled to the screen count, so the answer is the one a screenshot gives.
        """
        if self.pixels is None:
            return None
        w, h, data = self.pixels
        px, stride, k = bytes(rgb[:3]) + b'\xff', w * 4, self.scale / (scale or self.scale)
        pattern = px * math.ceil((min_run + 1) * k)
        run, down = len(pattern), math.ceil((max(vchecks) + 1) * k)
        for y in range(h - down):
            row = data[y * stride:(y + 1) * stride]
            at = row.find(pattern)
            while at >= 0:
                if at % 4 == 0 and all(data[(y + dy) * stride + at:(y + dy) * stride + at + run] == pattern
                                       for dy in range(1, down + 1)):
                    end = at + run
                    while row[end:end + 4] == px:
                        end += 4
                    return at / 4 / self.scale, end / 4 / self.scale
                at = row.find(pattern, at + 1)
        return None
