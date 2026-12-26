"""Who is asked when the rules do not know: a service with a key (ai.py), or the Claude Code of this computer.

Claude is started once, when a line is being written that will need it, and answers all lines until the sentence is closed: starting it
takes longer than the answer. It gets no tools, no settings and no files, only what ai.message() says, and keeps no record of it.
"""
import json
import signal
import sys
from pathlib import Path

import ai
import kit
from chat import CLAUDE_WAIT, Failed, claude_argv, claude_env, object_in, why
from gi.repository import Gio, GLib


class Service:
    def __init__(self, order):
        self.order, self.p = order, None

    def ready(self):
        """Nothing to prepare."""

    def ask(self, order, done):
        """done({'do': [...], 'say': '...'}) or done({'error': '...'}), unless stop() comes first."""
        self.p = p = Gio.Subprocess.new([sys.executable, '-I', str(Path(__file__).resolve().parent / 'ai.py')],
                                        Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)

        def got(p, result):
            try:
                out = json.loads(p.communicate_utf8_finish(result)[1])
            except (GLib.Error, ValueError, TypeError):
                out = dict(error='AI 没有答上来')
            if p is self.p:
                self.p = None
                done(out)
        p.communicate_utf8_async(json.dumps(dict(self.order, **order), ensure_ascii=False), None, got)

    def stop(self):
        p, self.p = self.p, None
        if p is not None:
            p.force_exit()


class Claude:
    def __init__(self, order):
        self.path, self.model = order['path'], order['model']
        self.p = self.lines = self.done = None
        self.timer = 0

    def ready(self):
        if self.p is not None:
            return
        start = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        start.set_environ(['%s=%s' % kv for kv in claude_env().items()])
        start.set_cwd(str(kit.RUN))
        self.p = start.spawnv(claude_argv(self.path, self.model, ai.RULES, True))
        self.fresh = True                                     # it does not know yet what was said before
        self.lines = Gio.DataInputStream.new(self.p.get_stdout_pipe())
        self.listen(self.p)

    def listen(self, p):
        def got(stream, result):
            if p is not self.p:
                return
            try:
                line, _n = stream.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:                                  # it has ended
                self.p = None
                return self.answer(dict(error='本机的 Claude 没有答上来'))
            try:
                d = json.loads(line)
            except ValueError:
                d = {}
            if d.get('type') == 'result':
                if d.get('is_error'):
                    self.answer(dict(error=why(d.get('result'))))
                    self.stop()
                    return
                try:
                    self.answer(object_in(d.get('result'), 'Claude'))
                except Failed as e:
                    self.answer(dict(error=str(e)))
            self.listen(p)
        self.lines.read_line_async(GLib.PRIORITY_DEFAULT, None, got)

    def ask(self, order, done):
        self.ready()
        text = ai.message(order)
        if self.fresh and order.get('past'):
            text = '（刚才说过的：%s）\n%s' % (json.dumps(order['past'], ensure_ascii=False), text)
        self.fresh, self.done = False, done
        self.timer = GLib.timeout_add_seconds(CLAUDE_WAIT, self.late)
        line = json.dumps(dict(type='user', message=dict(role='user', content=text)), ensure_ascii=False) + '\n'
        try:
            self.p.get_stdin_pipe().write_all(line.encode(), None)
        except GLib.Error:
            self.answer(dict(error='本机的 Claude 没有启动'))
            self.stop()

    def late(self):
        self.timer = 0
        self.answer(dict(error='Claude 太久没有回答'))
        self.stop()
        return False

    def answer(self, out):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        done, self.done = self.done, None
        if done is not None:
            done(dict(do=out.get('do'), say=out.get('say') if isinstance(out.get('say'), str) else '') if 'error' not in out else out)

    def stop(self):
        """Let it go; the next question starts a new one."""
        p, self.p, self.done = self.p, None, None
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if p is not None:
            p.send_signal(signal.SIGTERM)
            GLib.timeout_add(1500, lambda: p.force_exit() or False)


def of(order):
    return (Claude if order['kind'] == 'claude' else Service)(order)
