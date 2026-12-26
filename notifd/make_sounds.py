"""Makes the desktop's own sounds: sounds/<style>/<scene>.ogg for every pair. Needs numpy and ffmpeg.
Usage: python3 make_sounds.py [output folder]. Which scene uses which style is chosen in desk_sounds.py / the settings app."""
import os, subprocess, sys, wave
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); SR = 48000; rng = np.random.default_rng(7)
N = {n: i for i, n in enumerate('C C# D D# E F F# G G# A A# B'.split())}
def hz(s): return 440 * 2 ** ((N[s[:-1]] + 12 * (int(s[-1]) + 1) - 69) / 12)
def T(d): return np.arange(int(d * SR)) / SR
def att(t, a): return 1 - np.exp(-t / a)
def modes(f, d, parts, a=.0015):                       # parts: (ratio, level, decay seconds)
    t = T(d); return att(t, a) * sum(l * np.exp(-t / q) * np.sin(2 * np.pi * f * r * t) for r, l, q in parts if f * r < 15000)
def low(x, fc):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR); return np.fft.irfft(X / (1 + (f / fc) ** 4) ** .5, len(x))
def drop(f):                                           # a water drop: the pitch slides up as the bubble closes, then glass rings
    t = T(1.1); p = f * (1 - .42 * np.exp(-t / .016)); body = np.sin(2 * np.pi * np.cumsum(p) / SR) * np.exp(-t / .11) * att(t, .003)
    return body + modes(f, 1.1, ((2.0, .16, .28), (2.76, .10, .20), (5.4, .035, .09)), .004)
def wood(f):
    x = modes(f, .9, ((1, 1, .16), (3.93, .22, .045), (9.2, .05, .015)), .001); n = low(rng.standard_normal(len(x)), 1800) * np.exp(-T(.9) / .006)
    return x + .35 * n / np.abs(n).max()
def bell(f):
    return modes(f, 2.4, ((1, .9, .75), (1.003, .35, .8), (2, .32, .45), (3.01, .14, .28), (4.2, .07, .16), (.5, .18, .5)), .004)
def keys(f):
    t = T(1.8); m = 1.1 * np.exp(-t / .22); return att(t, .006) * np.exp(-t / .5) * (np.sin(2 * np.pi * f * t + m * np.sin(2 * np.pi * f * t)) + .12 * np.exp(-t / .1) * np.sin(2 * np.pi * f * 7 * t))
def tap(f):
    return modes(f, .4, ((1, 1, .045), (1.5, .35, .03), (2.7, .15, .015)), .001)
def mix(notes, voice, wet, room, tail):                # notes: (when, pitch, level, pan -1..1)
    L = int((max(n[0] for n in notes) + 2.4 + tail) * SR); out = np.zeros((2, L))
    for when, p, lv, pan in notes:
        x = voice(hz(p)) * lv; i = int(when * SR); out[0, i:i + len(x)] += x * (1 - .35 * pan); out[1, i:i + len(x)] += x * (1 + .35 * pan)
    if wet:
        n = 1 << int(np.ceil(np.log2(L * 2)))
        for c in (0, 1):
            t = T(tail); ir = low(rng.standard_normal(len(t)), 5200) * np.exp(-t / room) * att(t, .008); ir /= np.sqrt((ir ** 2).sum())
            out[c] += wet * np.fft.irfft(np.fft.rfft(out[c], n) * np.fft.rfft(ir, n), n)[:L]
    return out
def rep(notes, times, every): return [(w + k * every, p, l * (1 - .0 * k), a) for k in range(times) for w, p, l, a in notes]
def finish(x, level=.085):                             # same loudness for all: loudest 60 ms at one level, soft peaks, no clicks at the end
    m = np.sqrt(np.convolve((x ** 2).mean(0), np.ones(2880) / 2880, 'same').max()); x = x * level / m
    pk = np.abs(x).max(); x = x if pk < .8 else x * .8 / pk
    e = np.where(np.abs(x).max(0) > .0006)[0][-1] + 1; x = x[:, :e]; k = min(e, 2400); x[:, -k:] *= np.linspace(1, 0, k); return x
def pack(voice, wet, room, tail, msg, plan, done, urgent):
    return {n: finish(mix(s, voice, wet, room, tail), g) for n, s, g in (('通知', msg, .075), ('日程提醒', plan, .085), ('计时结束', done, .10), ('紧急', urgent, .11))}

def box(f):                                            # music box: a thin steel comb
    return modes(f, 1.8, ((1, 1, .42), (2.0, .12, .3), (6.27, .16, .07), (.5, .06, .2)), .001)
def pluck(f):                                          # a plucked string (Karplus-Strong), nylon rather than steel
    p = int(SR / f); d = 1.8; n = int(d * SR); b = low(rng.standard_normal(p * 4), 3000)[:p]; b -= b.mean(); out = np.empty(n)
    for i in range(0, n, p):
        k = min(p, n - i); out[i:i + k] = b[:k]; b = .9965 * (.5 * b + .5 * np.roll(b, 1))
    out = np.interp(np.arange(n) * (p + .5) * f / SR, np.arange(n), out, right=0)      # exact pitch: a period is p + 1/2 samples
    return out / np.abs(out).max() * np.exp(-T(d) / .7)[:n]
def horn(f):                                           # soft reed-like tone that swells and stops: hard to miss, not shrill
    t = T(.22); e = np.minimum(1, t / .015) * np.minimum(1, (.22 - t) / .05); return e * sum(l * np.sin(2 * np.pi * f * k * t) for k, l in ((1, 1), (2, .42), (3, .26), (4, .1)))

# voice, octave shift, wet, room, tail
V = {'drop': (drop, 0, .30, .28, 1.0), 'wood': (wood, -1, .14, .16, .5), 'bell': (bell, 0, .38, .55, 1.8), 'keys': (keys, 0, .20, .30, .9),
     'tap': (tap, 0, .10, .10, .3), 'box': (box, 1, .22, .30, .9), 'pluck': (pluck, 0, .22, .30, .9), 'horn': (horn, -1, .16, .22, .6)}
TUNE = {
    'notify': ([(0, 'E5', 1, -.4), (.09, 'B5', .8, .4)], .075),
    'urgent': (rep([(0, 'B5', 1, -.2), (.24, 'G5', .95, .2)], 3, .62), .11),
    'plan': ([(0, 'C5', .8, -.3), (.14, 'F5', .7, 0), (.28, 'A5', .6, .3)], .085),
    'alarm': (rep([(0, 'A4', .9, -.4), (.22, 'E5', .8, 0), (.44, 'A5', .7, .4), (.80, 'C#6', .5, 0)], 3, 1.7), .11),
    'timer': (rep([(0, 'G5', 1, -.4), (.13, 'B5', .9, -.1), (.26, 'D6', .9, .1), (.39, 'G6', .9, .4)], 2, 1.0), .10),
    'focus': ([(0, 'G5', .8, .3), (.22, 'E5', .8, .1), (.44, 'C5', .8, -.1), (.66, 'D5', .7, -.3), (1.0, 'C5', .9, 0), (1.0, 'E5', .5, .2)], .09),
    'rest': ([(0, 'C5', .8, -.4), (.13, 'E5', .8, -.2), (.26, 'G5', .85, 0), (.39, 'C6', .9, .2), (.60, 'G5', .6, .3), (.73, 'C6', .9, 0)], .09),
}
def shift(p, o): return p[:-1] + str(int(p[-1]) + o)
OWN = {                                                # tunes written for one voice
    ('keys', 'notify'): [(0, 'F4', .7, -.2), (0, 'C5', .6, .2), (.11, 'A5', .5, 0)], ('bell', 'notify'): [(0, 'A5', .8, .2)], ('tap', 'notify'): [(0, 'C6', 1, 0)],
    ('drop', 'timer'): rep([(0, 'E5', 1, -.4), (.11, 'G#5', .9, 0), (.22, 'B5', .85, .4), (.40, 'E6', .6, 0)], 2, 1.05),
}
def wav(p, x):
    with wave.open(p, 'wb') as w: w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x.T * 32767).astype('<i2').tobytes())
def ogg(src, dst): subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-c:a', 'libvorbis', '-q:a', '6', dst], check=True)

if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'sounds')
    for v, (fn, octave, wet, room, tail) in V.items():
        os.makedirs(os.path.join(out, v), exist_ok=True)
        for scene, (notes, level) in TUNE.items():
            notes = OWN.get((v, scene)) or [(w, shift(p, octave), l, a) for w, p, l, a in notes]
            x = finish(mix(notes, fn, wet, room, tail), level); p = os.path.join(out, v, scene + '.wav')
            wav(p, x); ogg(p, p[:-3] + 'ogg'); os.remove(p)
            print(v, scene, '%.2fs peak %.2f' % (x.shape[1] / SR, np.abs(x).max()))
