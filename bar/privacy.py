"""Event-driven PipeWire privacy monitor (microphone, camera, screen sharing) with ~0% idle CPU.

Streams incremental JSON updates from `pw-dump -m -N -R` (blocks silently when idle) and filters out
desktop audio loopbacks/visualizers (cava, linux-wallpaperengine, stream.capture.sink) so only real
recording/capture streams light up the top-bar privacy indicator.
"""
import json
import subprocess
import threading
import time

_MONITOR_NAMES = ('cava', 'wallpaperengine', 'archipel-spectrum', 'easyeffects')
_IGNORE_VIDEO = ('livewin', 'archipel-snap', 'archipel-switch')
_SCREEN_HINTS = ('xdg-desktop-portal', 'xdpw', 'screencast', 'screen-cast', 'screen cast',
                 'pipewire-screen', 'wf-recorder', 'gpu-screen-recorder')


def _clean_app(props):
    app = str(props.get('application.name') or '').strip()
    desc = str(props.get('node.description') or '').strip()
    name = str(props.get('node.name') or '').strip()
    if app and app.lower() not in ('webrtc voiceengine', 'chromium', 'alsa plug-in'):
        return app
    if app.lower() == 'webrtc voiceengine':
        return '网页通话'
    return app or desc or name or '未知应用'


def classify(nodes):
    """Classify active PipeWire nodes into dict(mic=[...], cam=[...], screen=[...])."""
    mic, cam, screen = [], [], []
    cam_source_running = False
    video_inputs = []

    for info in nodes.values():
        if info.get('state') != 'running':
            continue
        p = info.get('props') or {}
        mc = str(p.get('media.class') or '')
        if not mc:
            continue
        name = str(p.get('node.name') or '')
        app = str(p.get('application.name') or '')
        mname = str(p.get('media.name') or '')
        desc = str(p.get('node.description') or '')
        role = str(p.get('media.role') or '')
        low = f'{app} {name} {mname} {desc}'.lower()

        if mc == 'Stream/Input/Audio':
            cap_sink = p.get('stream.capture.sink')
            if cap_sink is True or str(cap_sink).lower() == 'true':
                continue
            target = str(p.get('target.object') or p.get('node.target') or '').lower()
            if 'output monitor' in low or '.monitor' in target or any(k in low for k in _MONITOR_NAMES):
                continue
            mic.append(_clean_app(p))
        elif mc == 'Video/Source':
            if any(k in low for k in _IGNORE_VIDEO):
                continue
            if role == 'Camera' or 'v4l2' in name.lower() or 'libcamera' in name.lower() or 'camera' in low:
                cam_source_running = True
            elif any(k in low for k in _SCREEN_HINTS) or 'niri' in low:
                screen.append(_clean_app(p))
        elif mc == 'Stream/Input/Video':
            if any(k in low for k in _IGNORE_VIDEO):
                continue
            if any(k in low for k in _SCREEN_HINTS) or 'niri' in low:
                screen.append(_clean_app(p))
            else:
                video_inputs.append(_clean_app(p))

    if cam_source_running:
        cam = video_inputs or ['摄像头']
    elif video_inputs:
        # Video input stream without camera source running -> likely screen capture/sharing
        for v in video_inputs:
            if v not in screen:
                screen.append(v)

    def uniq(seq):
        out = []
        for s in seq:
            if s and s not in out:
                out.append(s)
        return out

    return dict(mic=uniq(mic), cam=uniq(cam), screen=uniq(screen))


class Watcher:
    """Runs `pw-dump -m -N -R` in a background thread and invokes `callback(state)` on changes."""

    def __init__(self, callback):
        self.callback = callback
        self.state = dict(mic=[], cam=[], screen=[])
        self._stop = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self._stop:
            nodes = {}
            proc = None
            try:
                proc = subprocess.Popen(
                    ['pw-dump', '-m', '-N', '-R'],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
                )
                buf = []
                for line in proc.stdout:
                    if self._stop:
                        break
                    s = line.strip()
                    if not s:
                        continue
                    # pw-dump -R usually emits one JSON array per line; guard multi-line just in case
                    if not buf and s.startswith('[') and s.endswith(']'):
                        raw = s
                    else:
                        buf.append(s)
                        if not s.endswith(']'):
                            continue
                        raw = '\n'.join(buf)
                        buf.clear()
                    try:
                        objs = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(objs, list):
                        continue
                    changed = False
                    for o in objs:
                        if not isinstance(o, dict) or 'id' not in o:
                            continue
                        oid = o['id']
                        info = o.get('info')
                        if info is None:
                            if oid in nodes:
                                del nodes[oid]
                                changed = True
                        elif o.get('type') == 'PipeWire:Interface:Node':
                            nodes[oid] = info
                            changed = True
                    if changed:
                        nxt = classify(nodes)
                        if nxt != self.state:
                            self.state = nxt
                            self.callback(nxt)
            except OSError:
                pass
            finally:
                if proc is not None:
                    try:
                        proc.terminate()
                        proc.wait(1)
                    except Exception:
                        pass
            if not self._stop:
                time.sleep(3)
