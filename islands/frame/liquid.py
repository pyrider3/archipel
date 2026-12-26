"""The liquid line round the screen, drawn by the graphics card: one outline that melts together with every bulge.

Only what has changed is drawn anew (the bulge that moves), into textures of our own; at rest nothing is drawn at all.
"""
import ctypes
import struct
from pathlib import Path

import cairo
from gi.repository import Gdk

RING = 3
MOST = 14                                  # bulges at a time
REACH = 74                                 # how far the glow is to be seen
SHADER = '''precision highp float;
uniform vec2 Z; uniform vec4 B[%d]; uniform vec2 Q[%d]; uniform int N; uniform float E, S, G;
out vec4 color;
float bx(vec2 p, vec2 c, vec2 h, float r) { vec2 q = abs(p - c) - h + r; return length(max(q, 0.)) + min(max(q.x, q.y), 0.) - r; }
float mn(float a, float b, float k) { float h = max(k - abs(a - b), 0.) / k; return min(a, b) - h * h * k * .25; }
vec3 hue(float t) { t = fract(t) * 4.;
  vec3 a = vec3(1., .27, .59), b = vec3(1., .75, .31), c = vec3(.37, .94, .75), d = vec3(.35, .63, 1.);
  return t < 1. ? mix(a, b, t) : t < 2. ? mix(b, c, t - 1.) : t < 3. ? mix(c, d, t - 2.) : mix(d, a, t - 3.); }
void main() {
  vec2 p = gl_FragCoord.xy / S;
  float d = -bx(p, Z * .5, Z * .5 - E, 24.);
  for (int i = 0; i < N; i++) d = mn(d, bx(p, B[i].xy, B[i].zw, Q[i].x), Q[i].y);
  vec3 C = hue(atan(p.y - Z.y * .5, p.x - Z.x * .5) / 6.2832 + .75);
  vec4 o = d < 0. ? vec4(vec3(.035, .032, .075) + C * exp(d / 24.) * .20, 1.)
                  : vec4(C * .55, 1.) * exp(-d / 15.) * .34 * G * smoothstep(70., 40., d);
  color = mix(o, vec4(C * .86 + .14, 1.), clamp((1.35 - abs(d)) * S + .5, 0., 1.));
}''' % (MOST, MOST)
VERTEX = 'void main() { gl_Position = vec4(vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2. - 1., 0., 1.); }'
_I, _U, _F, _P = ctypes.c_int, ctypes.c_uint, ctypes.c_float, ctypes.c_void_p
CALLS = dict(GenTextures=(None, _I, _P), DeleteTextures=(None, _I, _P), BindTexture=(None, _U, _U), TexParameteri=(None, _U, _U, _I),
             TexImage2D=(None, _U, _I, _I, _I, _I, _I, _U, _U, _P), GenFramebuffers=(None, _I, _P), BindFramebuffer=(None, _U, _U),
             FramebufferTexture2D=(None, _U, _U, _U, _U, _I), Viewport=(None, _I, _I, _I, _I), Scissor=(None, _I, _I, _I, _I),
             Enable=(None, _U), Disable=(None, _U), CreateShader=(_U, _U), ShaderSource=(None, _U, _I, _P, _P), CompileShader=(None, _U),
             GetShaderiv=(None, _U, _U, _P), GetShaderInfoLog=(None, _U, _I, _P, _P), CreateProgram=(_U,), AttachShader=(None, _U, _U),
             LinkProgram=(None, _U), UseProgram=(None, _U), GetUniformLocation=(_I, _U, ctypes.c_char_p), Uniform1f=(None, _I, _F),
             Uniform1i=(None, _I, _I), Uniform2f=(None, _I, _F, _F), Uniform2fv=(None, _I, _I, _P), Uniform4fv=(None, _I, _I, _P),
             GenVertexArrays=(None, _I, _P), BindVertexArray=(None, _U), DrawArrays=(None, _U, _I, _I), Flush=(None,))


class GL:
    def __init__(self):
        get = ctypes.CDLL('libEGL.so.1').eglGetProcAddress
        get.restype, get.argtypes = _P, [ctypes.c_char_p]
        for name, (back, *takes) in CALLS.items():
            at = get(b'gl' + name.encode())
            if not at:
                raise OSError('no gl' + name)
            setattr(self, name, ctypes.CFUNCTYPE(back, *takes)(at))

    def one(self, make):
        n = _U()
        make(1, ctypes.byref(n))
        return n.value


class Liquid:
    def __init__(self, surface, size):
        """size: of the screen, in logical pixels (it may be a fraction)."""
        self.surface, self.size, self.scale = surface, size, surface.get_scale()
        self.context = surface.create_gl_context()
        self.context.realize()
        self.context.make_current()
        gl = self.gl = GL()
        es = self.context.get_use_es()
        head = '#version 300 es\n' if es else '#version 150\n'
        self.program = gl.CreateProgram()
        for kind, text in ((0x8B31, VERTEX), (0x8B30, SHADER)):
            sh = gl.CreateShader(kind)
            raw = ctypes.c_char_p((head + text).encode())
            gl.ShaderSource(sh, 1, ctypes.byref(raw), None)
            gl.CompileShader(sh)
            ok = _I()
            gl.GetShaderiv(sh, 0x8B81, ctypes.byref(ok))
            if not ok.value:
                log = ctypes.create_string_buffer(2000)
                gl.GetShaderInfoLog(sh, 2000, None, log)
                raise OSError(log.value.decode(errors='replace'))
            gl.AttachShader(self.program, sh)
        gl.LinkProgram(self.program)
        self.at = {n: gl.GetUniformLocation(self.program, n.encode()) for n in ('Z', 'B', 'Q', 'N', 'E', 'S', 'G')}
        self.vao, self.fbo = gl.one(gl.GenVertexArrays), gl.one(gl.GenFramebuffers)
        # A fixed ring of textures, used in turn. Never let their number depend on GTK giving them back: it did not, and at
        # 23 MB a picture that filled the whole computer within minutes.
        self.pool, self.turn = [], 0         # [texture, unused, what has changed since it was drawn (Region) or None: all]
        self.now = self.state = None         # the last picture, and what it shows
        self.pictures = 0

    def pixels(self):
        return round(self.size[0] * self.scale), round(self.size[1] * self.scale)

    def resized(self, size):
        scale = self.surface.get_scale()
        if (size, scale) != (self.size, self.scale):
            self.size, self.scale = size, scale
            self.trim(0)
            self.now = self.state = None

    def trim(self, keep=1):
        """Give back the memory of the pictures that are not needed at rest: all but the one that is shown."""
        if len(self.pool) > keep:
            self.context.make_current()
            shown = self.pool[self.turn] if keep and self.pool else None
            for s in self.pool:
                if s is not shown:
                    self.gl.DeleteTextures(1, ctypes.byref(_U(s[0])))
            self.pool, self.turn = [shown] if shown else [], 0

    def slot(self):
        """The texture whose turn it is: with RING of them, the one shown and the one before it are left alone."""
        if len(self.pool) >= RING:
            self.turn = (self.turn + 1) % RING
            return self.pool[self.turn]
        gl, (w, h) = self.gl, self.pixels()
        t = gl.one(gl.GenTextures)
        gl.BindTexture(0x0DE1, t)
        gl.TexImage2D(0x0DE1, 0, 0x8058, w, h, 0, 0x1908, 0x1401, None)
        for k, v in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
            gl.TexParameteri(0x0DE1, k, v)
        self.pool.append([t, False, None])
        self.turn = len(self.pool) - 1
        return self.pool[-1]

    def picture(self, edge, glow, bulges):
        """The texture of the line `edge` pixels from the border. bulges: [(middle x, y, width, height, radius, softness)]."""
        state = (round(edge, 2), round(glow, 3), tuple(tuple(round(v, 2) for v in b) for b in bulges[:MOST]))
        if state == self.state:
            return self.now
        w, h = self.pixels()
        whole = cairo.RectangleInt(0, 0, w, h)
        if self.state is None or state[:2] != self.state[:2]:
            changed = cairo.Region(whole)
        else:
            changed = cairo.Region()
            for b in set(state[2]) ^ set(self.state[2]):
                m = REACH + b[5] * .3
                x0, y0 = int((b[0] - b[2] / 2 - m) * self.scale), int((b[1] - b[3] / 2 - m) * self.scale)
                changed.union(cairo.RectangleInt(x0, y0, int((b[2] + 2 * m) * self.scale) + 2, int((b[3] + 2 * m) * self.scale) + 2))
            changed.intersect(whole)
        self.context.make_current()
        for s in self.pool:
            if s[2] is not None:
                s[2].union(changed)
        gl, mine = self.gl, self.slot()
        todo = mine[2] if mine[2] is not None else cairo.Region(whole)
        gl.BindFramebuffer(0x8D40, self.fbo)
        gl.FramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, mine[0], 0)
        gl.Viewport(0, 0, w, h)
        gl.Disable(0x0BE2)
        gl.Disable(0x0B71)
        gl.UseProgram(self.program)
        gl.BindVertexArray(self.vao)
        n = len(state[2])
        gl.Uniform2f(self.at['Z'], *self.size)
        if n:
            gl.Uniform4fv(self.at['B'], n, struct.pack('%df' % (4 * n), *(v for b in state[2] for v in (b[0], b[1], b[2] / 2, b[3] / 2))))
            gl.Uniform2fv(self.at['Q'], n, struct.pack('%df' % (2 * n), *(v for b in state[2] for v in b[4:6])))
        gl.Uniform1i(self.at['N'], n)
        for k, v in (('E', edge), ('S', self.scale), ('G', glow)):
            gl.Uniform1f(self.at[k], v)
        gl.Enable(0x0C11)
        for i in range(todo.num_rectangles()):
            r = todo.get_rectangle(i)
            gl.Scissor(r.x, r.y, r.width, r.height)
            gl.DrawArrays(4, 0, 3)
        gl.Disable(0x0C11)
        gl.BindFramebuffer(0x8D40, 0)
        gl.Flush()
        mine[2] = cairo.Region()
        b = Gdk.GLTextureBuilder()
        b.set_context(self.context)
        b.set_id(mine[0])
        b.set_width(w)
        b.set_height(h)
        b.set_format(Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED)
        if self.now is not None:
            b.set_update_texture(self.now)
            b.set_update_region(changed)
        self.now, self.state = b.build(None, None), state
        self.pictures += 1
        return self.now


def held():
    """How many MB of graphics memory this process holds (Intel, AMD: what the kernel counts), or 0 if it does not say."""
    seen, total = set(), 0
    for f in Path('/proc/self/fdinfo').iterdir():
        try:
            rows = dict(l.split(':', 1) for l in f.read_text().splitlines() if ':' in l)
        except (OSError, ValueError):
            continue
        who = rows.get('drm-client-id')
        if who is None or who in seen:
            continue
        seen.add(who)
        for k, v in rows.items():
            if k.startswith('drm-total-'):
                n = v.split()
                total += int(n[0]) / {'KiB': 1024, 'MiB': 1}.get(n[1] if len(n) > 1 else '', 1048576)
    return total
