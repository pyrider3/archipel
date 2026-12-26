"""Draws the picture made of letters with the graphics card: some 25000 of them, every one by itself.

The textures are few and always the same ones (a ring of three for the pictures): see islands/frame/liquid.py for why.
"""
import ctypes
import struct

import cairo
from gi.repository import Gdk

RING = 3
COMMON = '''precision highp float;
uniform float T, open, play, lens, swap; uniform vec2 M, O, Z; uniform vec4 RP[3]; uniform float SP[24];
const float LR = 250.;
float h1(float n) { return fract(sin(n * 127.1 + 3.1) * 43758.5453); }
float h2(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
vec2 unlens(vec2 p) { vec2 d = p - M; float r = length(d); if (lens < .01 || r >= LR || r < .01) return p;
  float D = 2.4 * lens, y = r / LR, x = y / (D + 1. - D * y); return M + d * (x / y); }
vec2 pan() { return vec2(sin(T * .21) * 9., cos(T * .17) * 6.) * smoothstep(.8, 1., open); }
float wave(vec2 c) { float a = 0.; for (int i = 0; i < 3; i++) { float t = T - RP[i].z; if (t > 0. && t < 3. && RP[i].w > 0.) {
  float d = length(c - RP[i].xy) - t * 760.; a += exp(-d * d / 5200.) * (1. - t / 3.) * RP[i].w; } } return a; }
float beat(vec2 c) { float x = clamp(c.x / Z.x * 23., 0., 22.99); int i = int(x); float v = mix(SP[i], SP[i + 1], fract(x));
  return v * smoothstep(Z.y - v * 620. - 240., Z.y, c.y) * play * smoothstep(.9, 1., open); }
// a wave runs out from the pointer: first the screen turns into letters, then they set off for the picture
float first(vec2 c) { float d = length((c - O) / Z.x) * .30 + h2(floor(c / 10.)) * .06; return smoothstep(0., .13, open - d); }
float second(vec2 c) { float d = .16 + length((c - O) / Z.x) * .26 + h2(floor(c / 10.) + 9.) * .12; return smoothstep(0., .42, open - d); }
'''
LETTER_V = COMMON + '''in vec4 A; in float B; uniform sampler2D WL, SC; out vec2 u; out vec4 C; flat out float g;
void main() {
  int n = gl_VertexID; vec2 q = vec2(n == 1 || n == 2 || n == 4 ? 1. : 0., n == 2 || n == 4 || n == 5 ? 1. : 0.);
  float s = A.z, r1 = h1(B), r2 = h1(B + 17.), r3 = h1(B + 31.); vec2 c = A.xy + s * .5;
  float k1 = first(c), k2 = second(c), way = max(4. * k2 * (1. - k2), swap);
  float lod = clamp(log2(s * .667) - 1., 0., 7.);
  vec3 a = textureLod(SC, c / Z, lod + .6).rgb, b = textureLod(WL, (c + pan()) / Z, lod).rgb;
  vec3 col = mix(a, b, smoothstep(.25, .75, k2)); float lum = dot(col, vec3(.3, .59, .11));
  float an = r2 * 6.283 + k2 * 3.4 + swap * 2.6; vec2 p = c + vec2(cos(an), sin(an)) * way * (50. + 330. * r3 * r3) + vec2(0., -40.) * way;
  vec2 d = p - M; float r = length(d), z = 1., hot = 0.;
  if (lens > .01 && r < LR) { float D = 2.4 * lens, x = r / LR, f = 1. / (D * x + 1.); p = M + d * (D + 1.) * f;
    z = (D + 1.) * f * f * mix(1., .62, smoothstep(15., 60., s)); hot = lens * (1. - x * x); }
  float w = wave(c), bt = beat(c); z *= 1. + w * .5 + bt * .3 + way * (.9 * r1 - .1) * step(s, 30.); p += normalize(c - RP[0].xy + .01) * w * 9.;
  float ch = floor(T * .35 + r1 * 9.), turn = fract(T * .35 + r1 * 9.), new = h1(B + ch * 3.);           // now and then one turns over
  float flip = s < 30. && new > .80 ? abs(cos(3.14159 * smoothstep(0., .16, turn))) : 1.;
  vec2 e = (q - .5) * s * 1.04 * z; e.y *= max(.08, flip); float ro = way * (r1 - .5) * 3.; e = mat2(cos(ro), -sin(ro), sin(ro), cos(ro)) * e; p += e;
  gl_Position = vec4(p / Z * 2. - 1., 0., 1.); u = q; g = mod(A.w + (new > .80 && turn > .08 ? ch * 7. : 0.), 256.);
  col = mix(vec3(lum) * vec3(.62, .68, .95), col, .25 + .75 * max(max(play, hot), 1. - k2));
  C = vec4(min(vec3(1.35), (col * 1.42 + .03) * (1. + w * .55 + bt * .6 + hot * .30) * (s > 70. ? .86 : 1.)), k1 * .97);
}'''
LETTER_F = COMMON + '''in vec2 u; in vec4 C; flat in float g; uniform sampler2D AT; out vec4 o;
void main() { vec2 q = (vec2(mod(g, 16.), floor(g / 16.)) + clamp(u, .01, .99)) / 16.; float a = smoothstep(.22, .74, texture(AT, q).r) * C.a; o = vec4(C.rgb * a, a); }'''
PLAIN_V = 'void main() { gl_Position = vec4(vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2. - 1., 0., 1.); }'
GROUND_F = COMMON + '''uniform sampler2D WL, SC; uniform vec2 R; out vec4 o;
void main() { vec2 p0 = gl_FragCoord.xy / R * Z, p = unlens(p0), c = (floor(p / 10.) + .5) * 10.; float k1 = first(c), k2 = second(c), way = max(4. * k2 * (1. - k2), swap);
  vec3 b = textureLod(WL, (c + pan()) / Z, 2.8).rgb; b = mix(vec3(dot(b, vec3(.3, .59, .11))) * vec3(.62, .68, .95), b, .25 + .75 * play);
  vec3 a = textureLod(SC, c / Z, 3.4).rgb, crisp = textureLod(SC, p0 / Z, 0.).rgb;
  vec3 m = mix(a, b, k2) * (.52 + .28 * wave(c) + .35 * beat(c)) * (1. - .45 * lens * smoothstep(LR, LR * .6, length(p0 - M))) * (1. - .72 * way) + vec3(.012, .012, .05);
  o = vec4(mix(crisp, m, k1), 1.); }'''
WORDS_F = COMMON + '''uniform sampler2D MA, MB, AT; uniform float mt; uniform vec2 R; out vec4 o;
void main() { vec2 p = unlens(gl_FragCoord.xy / R * Z), c = floor(p / 20.); float r = h2(c), k = clamp(mt * 1.5 - r * .5, 0., 1.), flip = abs(1. - 2. * k);
  vec2 f = fract(p / 20.), q = p; if (k > 0. && k < 1.) { float y = (f.y - .5) / max(flip, .06); if (abs(y) > .5) discard; q.y = (c.y + .5 + y) * 20.; }
  vec4 a = k < .5 ? textureLod(MA, q / Z, 0.) : textureLod(MB, q / Z, 0.);
  float near = mix(textureLod(MA, p / Z, 5.).a, textureLod(MB, p / Z, 5.).a, mt) * .6 + mix(textureLod(MA, p / Z, 3.5).a, textureLod(MB, p / Z, 3.5).a, mt) * .6;
  float there = smoothstep(r * .16 + .78, r * .16 + .84, open) * (1. - smoothstep(r * .5, r * .5 + .3, swap)), dark = clamp(near * 1.9, 0., .80) * smoothstep(.76, 1., open) * (1. - swap);
  float n = floor(h2(c * 1.7 + floor(T * .22 + r * 5.)) * 256.); vec2 gc = vec2(mod(n, 16.), floor(n / 16.));
  float l = smoothstep(.25, .7, textureLod(AT, (gc + clamp(fract(q / 20.), .02, .98)) / 16., 2.4).r);
  vec3 col = a.rgb / max(a.a, .001) * mix(.80, 1.08, l) * (1. + wave(p) * .3); float al = a.a * there; o = vec4(col * al, al + dark * (1. - al)); }'''
_I, _U, _F, _P, _S = ctypes.c_int, ctypes.c_uint, ctypes.c_float, ctypes.c_void_p, ctypes.c_ssize_t
CALLS = dict(GenTextures=(None, _I, _P), DeleteTextures=(None, _I, _P), BindTexture=(None, _U, _U), TexParameteri=(None, _U, _U, _I), ActiveTexture=(None, _U),
             GenerateMipmap=(None, _U), PixelStorei=(None, _U, _I), TexImage2D=(None, _U, _I, _I, _I, _I, _I, _U, _U, _P), GenFramebuffers=(None, _I, _P),
             BindFramebuffer=(None, _U, _U), FramebufferTexture2D=(None, _U, _U, _U, _U, _I), Viewport=(None, _I, _I, _I, _I), Enable=(None, _U), Disable=(None, _U),
             BlendFunc=(None, _U, _U), CreateShader=(_U, _U), ShaderSource=(None, _U, _I, _P, _P), CompileShader=(None, _U), GetShaderiv=(None, _U, _U, _P),
             GetShaderInfoLog=(None, _U, _I, _P, _P), CreateProgram=(_U,), AttachShader=(None, _U, _U), LinkProgram=(None, _U), GetProgramiv=(None, _U, _U, _P),
             UseProgram=(None, _U), GetUniformLocation=(_I, _U, ctypes.c_char_p), GetAttribLocation=(_I, _U, ctypes.c_char_p), Uniform1f=(None, _I, _F),
             Uniform1i=(None, _I, _I), Uniform2f=(None, _I, _F, _F), Uniform1fv=(None, _I, _I, _P), Uniform4fv=(None, _I, _I, _P), GenVertexArrays=(None, _I, _P),
             BindVertexArray=(None, _U), GenBuffers=(None, _I, _P), BindBuffer=(None, _U, _U), BufferData=(None, _U, _S, _P, _U), EnableVertexAttribArray=(None, _U),
             VertexAttribPointer=(None, _U, _I, _U, ctypes.c_ubyte, _I, _P), VertexAttribDivisor=(None, _U, _U), DrawArrays=(None, _U, _I, _I),
             DrawArraysInstanced=(None, _U, _I, _I, _I), Flush=(None,))
TEX, UNITS = 0x0DE1, dict(WL=0, SC=1, MA=2, MB=3, AT=4)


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


class Letters:
    def __init__(self, surface):
        self.context = surface.create_gl_context()
        self.context.realize()
        self.context.make_current()
        self.gl = GL()
        self.head = '#version 300 es\n' if self.context.get_use_es() else '#version 330 core\n'
        gl = self.gl
        self.ground, self.letter, self.words = self.program(PLAIN_V, GROUND_F), self.program(LETTER_V, LETTER_F), self.program(PLAIN_V, WORDS_F)
        self.none, self.cells, self.buffer, self.fbo = gl.one(gl.GenVertexArrays), gl.one(gl.GenVertexArrays), gl.one(gl.GenBuffers), gl.one(gl.GenFramebuffers)
        gl.BindVertexArray(self.cells)
        gl.BindBuffer(0x8892, self.buffer)
        a, b = gl.GetAttribLocation(self.letter[0], b'A'), gl.GetAttribLocation(self.letter[0], b'B')
        for at, size, start in ((a, 4, 0), (b, 1, 16)):
            gl.EnableVertexAttribArray(at)
            gl.VertexAttribPointer(at, size, 0x1406, 0, 20, start)
            gl.VertexAttribDivisor(at, 1)
        gl.BindVertexArray(self.none)
        self.textures, self.ring, self.turn, self.size, self.count, self.pictures = {}, [], 0, (0, 0), 0, 0

    def program(self, vertex, fragment):
        gl, p, n = self.gl, self.gl.CreateProgram(), _I()
        for kind, text in ((0x8B31, vertex), (0x8B30, fragment)):
            sh, raw = gl.CreateShader(kind), ctypes.c_char_p((self.head + text).encode())
            gl.ShaderSource(sh, 1, ctypes.byref(raw), None)
            gl.CompileShader(sh)
            gl.GetShaderiv(sh, 0x8B81, ctypes.byref(n))
            if not n.value:
                log = ctypes.create_string_buffer(3000)
                gl.GetShaderInfoLog(sh, 3000, None, log)
                raise OSError(log.value.decode(errors='replace'))
            gl.AttachShader(p, sh)
        gl.LinkProgram(p)
        gl.GetProgramiv(p, 0x8B82, ctypes.byref(n))
        if not n.value:
            raise OSError('the program does not link')
        return p, {k: gl.GetUniformLocation(p, k.encode()) for k in ('T', 'open', 'play', 'lens', 'swap', 'M', 'O', 'Z', 'RP', 'SP', 'R', 'mt', *UNITS)}

    def load(self, name, width, height, data, kind='rgba'):
        """name: WL the picture, SC the screen, MA and MB the large words, AT the letters. kind: rgba, cairo (blue first) or grey."""
        gl = self.gl
        self.context.make_current()
        gl.ActiveTexture(0x84C0 + UNITS[name])
        if name not in self.textures:
            self.textures[name] = gl.one(gl.GenTextures)
            gl.BindTexture(TEX, self.textures[name])
            for k, v in ((0x2801, 0x2703), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
                gl.TexParameteri(TEX, k, v)
            if kind == 'cairo':
                gl.TexParameteri(TEX, 0x8E42, 0x1905)
                gl.TexParameteri(TEX, 0x8E44, 0x1903)
        gl.BindTexture(TEX, self.textures[name])
        gl.PixelStorei(0x0CF5, 1 if kind == 'grey' else 4)
        form, inside = (0x1903, 0x8229) if kind == 'grey' else (0x1908, 0x8058)
        # not ctypes.cast(): what it returns and the data hold each other for ever, 20 MB every time
        hold = (ctypes.c_char * len(data)).from_buffer(data) if not isinstance(data, bytes) else None
        at = ctypes.addressof(hold) if hold is not None else ctypes.addressof(ctypes.c_char.from_buffer(data := bytearray(data)))
        gl.TexImage2D(TEX, 0, inside, width, height, 0, form, 0x1401, at)
        gl.GenerateMipmap(TEX)

    def fill(self, count, data):
        self.context.make_current()
        self.gl.BindBuffer(0x8892, self.buffer)
        self.gl.BufferData(0x8892, len(data), data, 0x88E4)
        self.count = count

    def forget(self):
        """Closed: give back everything that is large."""
        self.context.make_current()
        for t in (*self.ring, *self.textures.values()):
            self.gl.DeleteTextures(1, ctypes.byref(_U(t)))
        self.ring, self.textures, self.turn, self.size = [], {}, 0, (0, 0)
        self.gl.Flush()

    def slot(self, w, h):
        gl = self.gl
        if self.size != (w, h):
            for t in self.ring:
                gl.DeleteTextures(1, ctypes.byref(_U(t)))
            self.ring, self.size = [], (w, h)
        if len(self.ring) >= RING:
            self.turn = (self.turn + 1) % RING
            return self.ring[self.turn]
        t = gl.one(gl.GenTextures)
        gl.ActiveTexture(0x84C0 + 7)
        gl.BindTexture(TEX, t)
        gl.TexImage2D(TEX, 0, 0x8058, w, h, 0, 0x1908, 0x1401, None)
        for k, v in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
            gl.TexParameteri(TEX, k, v)
        self.ring.append(t)
        self.turn = len(self.ring) - 1
        return t

    def picture(self, w, h, v):
        """A texture of w x h pixels. v: the values of the uniforms."""
        gl = self.gl
        self.context.make_current()
        t = self.slot(w, h)
        for name, n in UNITS.items():
            gl.ActiveTexture(0x84C0 + n)
            gl.BindTexture(TEX, self.textures.get(name, 0))
        gl.BindFramebuffer(0x8D40, self.fbo)
        gl.FramebufferTexture2D(0x8D40, 0x8CE0, TEX, t, 0)
        gl.Viewport(0, 0, w, h)
        for what in (0x0B71, 0x0C11, 0x0B44):
            gl.Disable(what)
        for program, how in ((self.ground, 0), (self.letter, 1), (self.words, 2)):
            p, at = program
            gl.UseProgram(p)
            for k in ('T', 'open', 'play', 'lens', 'swap', 'mt'):
                gl.Uniform1f(at[k], v[k])
            for k in ('M', 'O', 'Z'):
                gl.Uniform2f(at[k], *v[k])
            gl.Uniform2f(at['R'], w, h)
            gl.Uniform4fv(at['RP'], 3, struct.pack('12f', *v['RP']))
            gl.Uniform1fv(at['SP'], 24, struct.pack('24f', *v['SP']))
            for name, n in UNITS.items():
                gl.Uniform1i(at[name], n)
            if how:
                gl.Enable(0x0BE2)
                gl.BlendFunc(1, 0x0303)
            else:
                gl.Disable(0x0BE2)
            gl.BindVertexArray(self.cells if how == 1 else self.none)
            if how == 1:
                gl.DrawArraysInstanced(4, 0, 6, self.count)
            else:
                gl.DrawArrays(4, 0, 3)
        gl.BindVertexArray(self.none)
        gl.BindFramebuffer(0x8D40, 0)
        gl.Flush()
        b = Gdk.GLTextureBuilder()
        b.set_context(self.context)
        b.set_id(t)
        b.set_width(w)
        b.set_height(h)
        b.set_format(Gdk.MemoryFormat.R8G8B8X8)
        self.pictures += 1
        return b.build(None, None)


def surface_bytes(s):
    """A cairo surface's memory, for load()."""
    s.flush()
    return s.get_data()


def paper(w, h):
    return cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
