#!/usr/bin/env python3
"""Warms the screen: gamma.py, then a colour temperature in kelvin per line on stdin. 6500 leaves the colours alone.

Speaks wlr-gamma-control directly, for every monitor. The compositor restores the colours when this program ends.
"""
import math
import os
import select
import socket
import struct
import sys

MANAGER = 'zwlr_gamma_control_manager_v1'


def white(kelvin):
    """(r, g, b) of white at this temperature, 0..1 (Tanner Helland's fit)."""
    if kelvin >= 6500:
        return 1.0, 1.0, 1.0
    t = max(1000, kelvin) / 100
    g = 99.4708025861 * math.log(t) - 161.1195681661
    b = 138.5177312231 * math.log(t - 10) - 305.0447927307 if t > 19 else 0
    return 1.0, max(0, min(1, g / 255)), max(0, min(1, b / 255))


def ramps(size, kelvin):
    """Three curves of `size` 16-bit values, red, green, blue; brought to exactly neutral at 6500 K."""
    base, rgb = white(6499), white(kelvin)
    out = b''
    for part, full in zip(rgb, base):
        k = part / full if kelvin < 6500 else 1.0
        out += struct.pack('<%dH' % size, *(int(65535 * i / (size - 1) * min(1, k)) for i in range(size)))
    return out


class Gamma:
    def __init__(self):
        path = os.path.join(os.environ['XDG_RUNTIME_DIR'], os.environ.get('WAYLAND_DISPLAY', 'wayland-0'))
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(path)
        self.buf, self.last = b'', 2
        self.manager, self.kelvin = None, 6500
        self.outputs, self.controls, self.names = {}, {}, {}     # output object -> name; control -> ramp size; name -> control
        self.early = []
        self.send(1, 1, struct.pack('<I', 2))                       # get_registry

    def send(self, obj, op, body=b'', fd=None):
        data = struct.pack('<IHH', obj, op, 8 + len(body)) + body
        if fd is None:
            self.s.sendall(data)
        else:
            socket.send_fds(self.s, [data], [fd])

    def new(self):
        self.last += 1
        return self.last

    def bind(self, name, interface, version):
        obj = self.new()
        text = interface.encode() + b'\0'
        self.send(2, 0, struct.pack('<II', name, len(text)) + text + b'\0' * (-len(text) % 4) + struct.pack('<II', version, obj))
        return obj

    def control(self, output, name):
        c = self.new()
        self.controls[c], self.names[name] = 0, c
        self.send(self.manager, 0, struct.pack('<II', c, output))   # get_gamma_control

    def read(self):
        data = self.s.recv(65536)
        if not data:
            raise SystemExit(0)                                     # the session is over
        self.buf += data
        while len(self.buf) >= 8:
            obj, op, size = struct.unpack('<IHH', self.buf[:8])
            if len(self.buf) < size:
                break
            body, self.buf = self.buf[8:size], self.buf[size:]
            self.event(obj, op, body)

    def event(self, obj, op, body):
        if obj == 1 and op == 0:
            raise SystemExit('wayland error')
        if obj == 2 and op == 0:
            name, n = struct.unpack('<II', body[:8])
            interface = body[8:8 + n - 1].decode()
            if interface == MANAGER:
                self.manager = self.bind(name, interface, 1)
                for output, n2 in self.early:
                    self.control(output, n2)
            elif interface == 'wl_output':
                output = self.bind(name, interface, 1)
                self.control(output, name) if self.manager else self.early.append((output, name))
        elif obj == 2 and op == 1:                                  # a monitor is gone
            c = self.names.pop(struct.unpack('<I', body)[0], None)
            if c is not None:
                self.controls.pop(c, None)
        elif obj in self.controls and op == 0:
            self.controls[obj] = struct.unpack('<I', body)[0]
            self.apply(obj)
        elif obj in self.controls and op == 1:                      # refused: another program holds this monitor's colours
            self.controls.pop(obj)

    def apply(self, c):
        size = self.controls.get(c, 0)
        if size < 2:
            return
        fd = os.memfd_create('archipel-gamma')
        os.write(fd, ramps(size, self.kelvin))
        os.lseek(fd, 0, os.SEEK_SET)
        self.send(c, 0, b'', fd)                                    # set_gamma
        os.close(fd)

    def run(self):
        text, target = '', None
        while True:
            busy = target is not None and target != self.kelvin
            ready, _, _ = select.select([self.s, sys.stdin], [], [], .03 if busy else None)
            if self.s in ready:
                self.read()
            if sys.stdin in ready:
                chunk = os.read(0, 4096).decode()
                if not chunk:
                    return
                *lines, text = (text + chunk).split('\n')
                target = next((int(x) for x in reversed(lines) if x.strip().isdigit()), target)
            if target is not None and target != self.kelvin:        # slide there, about a second for the whole way
                step = max(-110, min(110, target - self.kelvin))
                self.kelvin += step
                for c in list(self.controls):
                    self.apply(c)


if __name__ == '__main__':
    Gamma().run()
