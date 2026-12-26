"""Grok Bot's faces on the bar: which face shows which frame when. strip_canvas.py turns the result into pixels.

A port of face.luau and peek.luau (their SVG geometry follows the MIT-licensed Face.qml of omarchy-grok-bot); it uses
the same picture cache, so pictures made by either are shared.
"""
import json
import math
import os
import re
import time
from pathlib import Path

from settings import STATE, read_json

DATA = STATE / 'archipel/grok'
FACES = Path((os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache'))) / 'archipel/faces'
RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'grok-bot-strip'
_d = json.loads((Path(__file__).resolve().parent / 'grok_shapes.json').read_text())
PALETTE, SHAPES, POSES = _d['palette'], _d['shapes'], _d['poses']
BLINKS = (1.9, 4.8, 5.15, 8.6, 12.0, 15.7, 16.05, 20.0, 24.1, 27.3, 27.65, 31.5, 34.8)
LIMIT, STEP = 10, 20


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def frame_at(ms, offset=0):
    """Frame 0..1079 on a 30 fps grid shared by all faces, so that whole strips repeat and can be cached."""
    return (int(ms * 3 // 100) + offset) % 1080


class Faces:
    def __init__(self):
        FACES.mkdir(parents=True, exist_ok=True)
        self.known, self.last = set(), {}
        self.tick_at, self.made = 0, 0

    def path(self, mood, elapsed, shape, color, frame, animate, colors, now):
        if not animate or mood == 'asleep':
            frame = 0
        role = 'error' if mood == 'waiting' else 'accent' if mood in ('working', 'unread') else 'text'
        literal = color if isinstance(color, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}', color) else None
        color = PALETTE.get(color) or literal or colors[role]
        shape = shape if shape in SHAPES else 'blob'
        arrival = animate and mood == 'unread' and elapsed < 650
        key = 'avatar-v8-%s-%s-%s-%d%s' % (shape, mood, color[1:], frame, '-arrival' if arrival else '')
        path, kind = FACES / (key + '.svg'), (shape, mood, color)
        if key in self.known or path.exists():
            self.known.add(key)
            self.last[kind] = path
            return path
        # with an empty cache every frame is new: make a few per tick, show the previous one meanwhile
        if now - self.tick_at > 20:
            self.tick_at, self.made = now, 0
        if self.made >= 2 and kind in self.last:
            return self.last[kind]
        self.made += 1
        tmp = path.with_suffix('.tmp')
        tmp.write_text(self.svg(mood, elapsed, shape, color, frame, animate, arrival))
        os.replace(tmp, path)
        self.known.add(key)
        self.last[kind] = path
        return path

    @staticmethod
    def svg(mood, elapsed, shape, color, frame, animate, arrival):
        t = frame / 1080 * 36
        gaze = gaze_y = angle = hop = 0.0
        breath = 1.0
        openness = dict(asleep=.66, idle=1, working=.74, unread=.9, waiting=1.22).get(mood, 1)
        tilt = dict(asleep=-72, waiting=-8, working=-34).get(mood, -28)
        if animate and mood != 'asleep':
            for a, b in zip(POSES, POSES[1:]):
                if a[0] <= t < b[0]:
                    k = clamp((t - a[0] - .25) / .48, 0, 1)
                    k = k * k * (3 - 2 * k)
                    gaze, gaze_y, tilt = (a[i] + (b[i] - a[i]) * k for i in (1, 2, 3))
                    break
            angle = math.sin(t * 1.37) * 6 + math.sin(t * .63) * 2
            hop = math.sin(t * 2.3) * .9
            breath = 1 + .025 * math.sin(t * 2.1)
            openness *= 1 + .17 * math.sin(t * 1.8)
            if mood == 'working':
                gaze = gaze * .65 + math.sin(t * 4.2) * 1.5
                tilt -= 8
            elif mood == 'waiting':
                angle += math.sin(t * 7) * 4
                hop -= max(0, math.sin(t * 3)) * 1.1
            for at in BLINKS:
                d = abs(t - at)
                if d < .15:
                    openness *= .12 + .88 * d / .15
            if arrival:
                hop -= 2 * math.sin(elapsed / 650 * math.pi)
        if shape != 'blob':
            gaze, gaze_y = gaze * .65, gaze_y * .65
            angle += -18 if shape == 'tablet' else -12
        height = max(2.2, 9.8 * openness)
        eyes = ''
        for i in (1, 2):
            x = 20 + (-4 if i == 1 else 4) + gaze
            y = 20 + gaze_y + (1 if i == 1 else -1) + (-.6 if mood == 'working' else .5)
            eyes += ('<rect x="%.2f" y="%.2f" width="4.2" height="%.2f" rx="2.1" transform="rotate(%.2f %.2f %.2f)" fill="black"/>'
                     % (x - 2.1, y - height / 2, height, tilt, x, y))
        body = '<g fill="%s" color="%s">%s</g><g>%s</g>' % (color, color, SHAPES[shape], eyes.replace('fill="black"', 'fill="#16161C"'))
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80" viewBox="0 0 40 40"><defs><mask id="eyes">'
                '<rect width="40" height="40" fill="white"/>%s</mask></defs><g transform="translate(20 %.2f) rotate(%.2f) scale(%.3f) '
                'translate(-20 -20)" opacity="%.2f">%s</g></svg>') % (eyes, 20 + hop, angle, breath, .4 if mood == 'asleep' else 1, body)


def members(snap, pins, limit=LIMIT):
    """Who stands on the strip beside the leader: pinned ones in a fixed order, then whoever works or waits."""
    out, seen = [], set()
    agents = snap['agents']
    pinned = sorted((a for a in agents if pins.get(a['id'])), key=lambda a: a['id'])
    active = [a for a in agents if a.get('state') in ('working', 'waiting')] if snap.get('running') else []
    for a in pinned + active:
        if a['id'] not in seen and not is_lead(a):
            seen.add(a['id'])
            out.append(a)
    return out[:limit], max(0, len(out) - limit)


def is_lead(a):
    return a.get('name') == 'Grok Bot' and a.get('avatarShape') == 'blob'


class Strip:
    """The strip as strip_canvas.py wants it. One for all monitors: they show the same picture."""

    def __init__(self):
        self.faces, self.actors = Faces(), {}
        self.mood, self.since, self.sent = '', 0, ''
        self.overflow, self.label = 0, ''

    def update(self, snap, pins, colors, animate=True, show_name=True, now=None):
        now = time.time() * 1000 if now is None else now
        if snap['mood'] != self.mood:
            self.mood, self.since = snap['mood'], now
        lead_color = next((a.get('avatarColor') or 'black' for a in snap['agents'] if is_lead(a)), 'black')
        lead = self.faces.path(self.mood, now - self.since, 'blob', lead_color, frame_at(now), animate, colors, now)
        spec = self.compose(snap, pins, lead, colors, animate, now)
        waiting = snap['counts'].get('waiting', 0) if snap.get('running') else 0
        self.label = ''
        if waiting and show_name:
            name = snap['agents'][0].get('name') or ''
            self.label = (name[:12] + '…' if len(name) > 12 else name) + (' +%d' % (waiting - 1) if waiting > 1 else '')
        if spec != self.sent:
            tmp = RUN / 'frame.tmp'
            try:
                tmp.write_text(spec)
                os.replace(tmp, RUN / 'frame')
                self.sent = spec
            except OSError:
                pass
        return spec

    def compose(self, snap, pins, lead, colors, animate, now):
        wanted, self.overflow = members(snap, pins)
        targets = {a['id'] for a in wanted}
        for slot, a in enumerate(wanted):
            if a['id'] not in self.actors:
                seed = 0
                for c in a['id'].encode():
                    seed = (seed * 31 + c) % 36000
                self.actors[a['id']] = dict(p=0.0, last=now, start=now + slot * 65, offset=seed % 1080)
            self.actors[a['id']]['agent'] = a
        shown = []
        for key, actor in list(self.actors.items()):
            step = clamp(now - actor['last'], 0, 60) / 300
            actor['last'] = now
            if now >= actor['start'] or key not in targets:
                actor['p'] = clamp(actor['p'] + (step if key in targets else -step), 0, 1)
            if actor['p'] <= 0 and key not in targets:
                del self.actors[key]
            else:
                shown.append(actor)
        shown.sort(key=lambda x: (not x['agent'].get('waiting'), x['agent']['id']))
        del shown[LIMIT:]
        faces = {x['agent']['id'] for x in shown}
        count, lead_waiting = 0, False                    # the leader's badge counts what no face on the strip shows
        if snap.get('running'):
            for a in snap['agents']:
                if is_lead(a):
                    count += a.get('unread') or 0
                    lead_waiting = bool(a.get('waiting'))
                elif (a.get('waiting') or (a.get('unread') or 0) > 0) and a['id'] not in faces:
                    count += 1
        lines, extent = [], 0.0
        for x in shown:
            p, a = x['p'] ** 2 * (3 - 2 * x['p']), x['agent']
            extent += STEP * p
            path = self.faces.path(a.get('state', 'idle') if snap.get('running') else 'asleep', now, a.get('avatarShape'),
                                   a.get('avatarColor'), frame_at(now, x['offset']), animate, colors, now)
            waiting = bool(a.get('waiting'))
            lines.append('M %s %.2f %.3f %d %d' % (path, extent, p, 1 if waiting else a.get('unread') or 0, waiting))
        alone = not shown and count <= 0 and not lead_waiting
        return 'W %.2f\n' % (26 if alone else 26 + extent + 3) + '\n'.join(lines + ['L %s %d %d' % (lead, count, lead_waiting)])


def summary(s):
    if not s.get('running'):
        return 'Grok Bot 未运行'
    c = s['counts']
    for key, text in (('waiting', '%d 个代理等你处理'), ('working', '%d 个代理正在工作'), ('unread', '%d 个代理有未读回复')):
        if c.get(key):
            return text % c[key]
    return '一切就绪，随时待命' if c.get('total') else '还没有代理'


def snapshot():
    """What the plugin's service (service.luau) saw last, or None."""
    s = read_json(RUN / 'snapshot.json')
    if not isinstance(s.get('agents'), list):
        s['agents'] = [] if s.get('agents') in ({}, None) else None       # Luau writes an empty list as {}
    if s['agents'] is None or not isinstance(s.get('counts'), dict) or not isinstance(s.get('mood'), str):
        return None
    s['agents'] = [a for a in s['agents'] if isinstance(a, dict) and isinstance(a.get('id'), str)]
    if time.time() * 1000 - (s.get('updated') or 0) > 15000:              # nobody is watching the bots any more
        s.update(running=False, mood='asleep')
    return s


def pins():
    return read_json(DATA / 'bar-pins.json')
