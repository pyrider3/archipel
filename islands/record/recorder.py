#!/usr/bin/env python3
"""recorder.py OUTPUT [X Y W H]: record a monitor or a part of it to ~/Videos until SIGTERM.

niri hands out the picture through the interface GNOME's recorder uses (org.gnome.Mutter.ScreenCast), GStreamer packs
it: with a graphics chip if it can, else with the processor. RUN/recording.json tells the bar that and since when.
Settings: record.fps, record.sound, record.quality (kbit/s, 0 = by size).
"""
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import desk  # noqa: E402
import kit  # noqa: E402

import gi  # noqa: E402

gi.require_version('Gst', '1.0')
gi.require_version('GLibUnix', '2.0')
from gi.repository import Gio, GLib, GLibUnix, Gst  # noqa: E402

NOTE = kit.RUN / 'recording.json'
CAST = 'org.gnome.Mutter.ScreenCast'
DOOR = 'org.freedesktop.portal.Desktop'
LEAVE = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'archipel/record-leave'      # not to be asked every time


class Recorder:
    def __init__(self, output, part):
        self.output, self.part, self.loop = output, part, GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.pipe = self.session = None
        self.error, self.began, self.stopping = '', None, False
        folder = Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or Path.home() / 'Videos') / '录屏'
        folder.mkdir(parents=True, exist_ok=True)
        self.file = folder / ('录屏 %s.mp4' % dt.datetime.now().strftime('%Y-%m-%d %H-%M-%S'))
        for s in (signal.SIGINT, signal.SIGTERM):
            GLibUnix.signal_add(GLib.PRIORITY_HIGH, s, self.stop)

    def call(self, path, interface, method, args=None):
        return self.bus.call_sync(CAST, path, CAST + interface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def run(self):
        self.session = self.call('/org/gnome/Mutter/ScreenCast', '', 'CreateSession', GLib.Variant('(a{sv})', ({},)))[0]
        stream = self.call(self.session, '.Session', 'RecordMonitor', GLib.Variant('(sa{sv})', (
            self.output, {'cursor-mode': GLib.Variant('u', 1)})))[0]
        self.bus.signal_subscribe(CAST, CAST + '.Stream', 'PipeWireStreamAdded', stream, None, Gio.DBusSignalFlags.NONE,
                                  lambda *a: self.record(a[5].unpack()[0]))
        self.bus.signal_subscribe(CAST, CAST + '.Session', 'Closed', self.session, None, Gio.DBusSignalFlags.NONE, lambda *_: self.stop())
        self.call(self.session, '.Session', 'Start')
        GLib.timeout_add_seconds(8, lambda: self.fail('没有收到画面') if self.began is None else False)
        self.loop.run()
        return self.finish()

    # ---------------------------------------------------------------- pipeline
    def record(self, node):
        if self.pipe is not None:
            return
        for coder in ('nv', 'va', 'cpu'):
            text = self.describe(node, coder)
            if text is None:
                continue
            try:
                self.pipe = Gst.parse_launch(text)
            except GLib.Error as e:
                self.error = e.message
                continue
            bus = self.pipe.get_bus()
            bus.add_signal_watch()
            bus.connect('message', self.message)
            if self.pipe.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE:
                return
            self.pipe.set_state(Gst.State.NULL)
        self.fail(self.error or '编码器启动不了')

    def describe(self, node, coder):
        """The pipeline for one kind of encoder, or None if this computer does not have it."""
        fps = max(10, min(120, kit.option('record.fps', 60)))
        crop = ''
        if self.part:
            left, top, right, bottom = self.part
            crop = 'videocrop left=%d top=%d right=%d bottom=%d ! ' % (left, top, right, bottom)
        rate = kit.option('record.quality', 0) or 0
        have = lambda n: Gst.ElementFactory.find(n) is not None
        nv12 = 'videoconvertscale n-threads=4 ! video/x-raw,format=NV12 ! queue max-size-buffers=3 ! '
        if coder == 'nv' and have('nvh264enc'):                  # takes the picture as it is: by far the least work
            pack = crop + 'nvh264enc gop-size=%d %s' % (fps * 2, 'rc-mode=vbr bitrate=%d' % rate if rate else
                                                       'rc-mode=constqp qp-const-i=20 qp-const-p=23 qp-const-b=25')
        elif coder == 'va' and have('vah264enc'):
            pack = crop + nv12 + 'vah264enc key-int-max=%d %s' % (fps * 2, 'rate-control=cbr bitrate=%d' % rate if rate else 'rate-control=cqp qpi=20 qpp=23')
        elif coder == 'cpu' and have('x264enc'):
            pack = crop + nv12 + 'x264enc speed-preset=veryfast tune=zerolatency threads=6 key-int-max=%d %s' % (
                fps * 2, 'bitrate=%d' % rate if rate else 'pass=qual quantizer=22')
        else:
            return None
        out = 'mp4mux name=mux faststart=true ! filesink location="%s" ' % self.file
        video = ('pipewiresrc path=%d do-timestamp=true keepalive-time=66 ! video/x-raw ! queue max-size-buffers=4 leaky=downstream ! '
                 'videorate drop-only=true ! video/x-raw,framerate=%d/1 ! %s ! h264parse ! queue ! mux. ' % (node, fps, pack))
        sound = ''
        if kit.option('record.sound', True):
            coder = next((c for c in ('fdkaacenc bitrate=160000', 'avenc_aac bitrate=160000') if have(c.split()[0])), None)
            if coder:
                sound = ('pulsesrc device=@DEFAULT_MONITOR@ do-timestamp=true ! queue max-size-time=3000000000 ! audioconvert ! audioresample ! '
                         'audio/x-raw,rate=48000,channels=2 ! %s ! aacparse ! queue ! mux. ' % coder)
        return out + video + sound

    def message(self, _bus, m):
        if m.type == Gst.MessageType.ERROR:
            e, debug = m.parse_error()
            print(e.message, debug, file=sys.stderr, flush=True)
            self.fail(e.message)
        elif m.type == Gst.MessageType.EOS:
            self.loop.quit()
        elif m.type == Gst.MessageType.STATE_CHANGED and m.src is self.pipe and m.parse_state_changed()[1] == Gst.State.PLAYING and not self.began:
            self.began = time.time()
            NOTE.write_text(json.dumps(dict(pid=os.getpid(), since=self.began, file=str(self.file))))

    def fail(self, why):
        self.error = why
        self.loop.quit()
        return False

    def stop(self):
        if self.stopping:
            return True
        self.stopping = True
        NOTE.unlink(missing_ok=True)
        if self.pipe is None or self.began is None:
            self.loop.quit()
        else:
            self.pipe.send_event(Gst.Event.new_eos())          # so that the file gets its end; without it it is unreadable
            GLib.timeout_add_seconds(10, lambda: self.loop.quit() or False)
        return True

    def finish(self):
        NOTE.unlink(missing_ok=True)
        if self.pipe is not None:
            self.pipe.set_state(Gst.State.NULL)
        try:
            self.call(self.session, '.Session', 'Stop')
        except GLib.Error:
            pass
        good = self.began is not None and not self.error and self.file.exists() and self.file.stat().st_size > 1000
        if good:
            self.tell('录屏已保存', '%s · %.1f MB' % (self.file.name, self.file.stat().st_size / 1e6))
        else:
            self.file.unlink(missing_ok=True)
            subprocess.run(['notify-send', '-a', '录屏', '-u', 'critical', '没有录成', self.error or '时间太短'])
        return 0 if good else 1

    def tell(self, title, text):
        if '--quiet' in sys.argv:
            print(self.file)
            return
        try:
            r = subprocess.run(['notify-send', '-a', '录屏', '-i', 'video-x-generic', '-A', 'open=播放', '-A', 'dir=所在文件夹', title, text],
                               capture_output=True, text=True, timeout=40)
        except (OSError, subprocess.SubprocessError):
            return
        what = {'open': self.file, 'dir': self.file.parent}.get(r.stdout.strip())
        if what:
            subprocess.Popen(['xdg-open', str(what)], start_new_session=True)


class ByPortal(Recorder):
    """The same through the desktop portal, for Umbriel: it asks which screen, the first time."""
    fd = -1

    def ask(self, method, kinds, *args, **options):
        """Call it and wait for what the portal's answer says."""
        self.n = getattr(self, 'n', 0) + 1
        token, got, loop = 'archipel%d_%d' % (os.getpid(), self.n), [], GLib.MainLoop()
        path = '/org/freedesktop/portal/desktop/request/%s/%s' % (self.bus.get_unique_name()[1:].replace('.', '_'), token)
        hear = self.bus.signal_subscribe(DOOR, 'org.freedesktop.portal.Request', 'Response', path, None, Gio.DBusSignalFlags.NONE,
                                         lambda *a: (got.append(a[5].unpack()), loop.quit()))
        options['handle_token'] = GLib.Variant('s', token)
        self.bus.call_sync(DOOR, '/org/freedesktop/portal/desktop', 'org.freedesktop.portal.ScreenCast', method,
                           GLib.Variant('(%sa{sv})' % kinds, (*args, options)), None, Gio.DBusCallFlags.NONE, 10000, None)
        limit = GLib.timeout_add_seconds(120, loop.quit)
        if not got:
            loop.run()
        self.bus.signal_unsubscribe(hear)
        if got:
            GLib.source_remove(limit)
        if not got or got[0][0] or self.stopping:
            raise OSError('没有选要录的屏幕')
        return got[0][1]

    def run(self):
        self.session = self.ask('CreateSession', '', session_handle_token=GLib.Variant('s', 'archipel%d' % os.getpid()))['session_handle']
        more = dict(types=GLib.Variant('u', 1), cursor_mode=GLib.Variant('u', 2), persist_mode=GLib.Variant('u', 2))
        if LEAVE.exists():
            more['restore_token'] = GLib.Variant('s', LEAVE.read_text().strip())
        self.ask('SelectSources', 'o', self.session, **more)
        got = self.ask('Start', 'os', self.session, '')
        if got.get('restore_token'):
            LEAVE.parent.mkdir(parents=True, exist_ok=True)
            with open(LEAVE, 'w', opener=lambda p, f: os.open(p, f, 0o600)) as f:
                f.write(got['restore_token'])
        out, fds = self.bus.call_with_unix_fd_list_sync(DOOR, '/org/freedesktop/portal/desktop', 'org.freedesktop.portal.ScreenCast', 'OpenPipeWireRemote',
                                                        GLib.Variant('(oa{sv})', (self.session, {})), None, Gio.DBusCallFlags.NONE, 5000, None, None)
        self.fd = fds.get(out.unpack()[0])
        GLib.timeout_add_seconds(8, lambda: self.fail('没有收到画面') if self.began is None else False)
        self.record(got['streams'][0][0])
        self.loop.run()
        return self.finish()

    def describe(self, node, coder):
        text = super().describe(node, coder)
        return text and text.replace('pipewiresrc ', 'pipewiresrc fd=%d ' % os.dup(self.fd), 1)

    def call(self, path, interface, method, args=None):       # finish() ends the session
        self.bus.call_sync(DOOR, path, 'org.freedesktop.portal.Session', 'Close', None, None, Gio.DBusCallFlags.NONE, 5000, None)


def main():
    lock = kit.only_one('record')
    if lock is None:
        return 1
    Gst.init(None)
    words = [a for a in sys.argv[1:] if not a.startswith('--')]
    part = None
    if len(words) == 5:                                          # logical px of the region → what to cut off, in real px
        out = json.loads(subprocess.run(['niri', 'msg', '--json', 'outputs'], capture_output=True).stdout)[words[0]]
        mode, scale = out['modes'][out['current_mode']], out['logical']['scale']
        x, y, w, h = (round(float(v) * scale) for v in words[1:])
        w, h = max(64, w // 2 * 2), max(64, h // 2 * 2)          # the encoder wants even numbers
        x, y = max(0, min(x, mode['width'] - w)) // 2 * 2, max(0, min(y, mode['height'] - h)) // 2 * 2
        part = x, y, max(0, mode['width'] - x - w), max(0, mode['height'] - y - h)
        part = None if part == (0, 0, 0, 0) else part
    try:
        return (ByPortal if desk.foreign() else Recorder)(words[0], part).run()
    except (GLib.Error, OSError, KeyError, ValueError) as e:
        NOTE.unlink(missing_ok=True)
        subprocess.run(['notify-send', '-a', '录屏', '-u', 'critical', '没有录成', str(e)[:200]])
        return 1


if __name__ == '__main__':
    sys.exit(main())
