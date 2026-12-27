#!/usr/bin/env python3
"""Archipel native Wayland session locker (Gtk4SessionLock + PAM).

Styles:
  - grok  : Grok Bot Guard Squad (interactive Cairo + Rsvg + spring physics)
  - zihui : Zihui (25,000-character GPU living typography + frosted unlock pill)

Supports --preview for safe visual testing (Esc exits without PAM) and SIGUSR1 emergency unlock.
"""
import argparse
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
import kit  # noqa: E402

kit.start()
sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(kit.ROOT / 'bar'),
    str(kit.ROOT / 'islands/frame'),
    str(kit.ROOT / 'islands/zihui'),
]

import gi  # noqa: E402

for _n, _v in (('Gtk', '4.0'), ('Gdk', '4.0'), ('Pango', '1.0'), ('PangoCairo', '1.0'), ('Gtk4SessionLock', '1.0'), ('GLibUnix', '2.0')):
    gi.require_version(_n, _v)

from gi.repository import Gdk, Gio, GLib, GLibUnix, Gtk, Gtk4SessionLock  # noqa: E402

import capture  # noqa: E402
import common as C  # noqa: E402
import facts  # noqa: E402
from grok_view import GrokLockView  # noqa: E402
from zihui_view import ZihuiLockView  # noqa: E402


class ArchipelLocker:
    def __init__(self, app, style, preview=False, up_file=None):
        self.app = app
        self.style = style
        self.preview = preview
        self.up_file = Path(up_file) if up_file else None
        self.ls = C.lock_config()
        self.views = []
        self.windows = []
        self.exit_code = 1
        self.lock = None
        self.unlocked = False

        # Capture focused output & desktop screenshot BEFORE session-lock engages (needed by Zihui!)
        out_info = facts.niri('FocusedOutput') or {}
        self.primary_output = out_info.get('name')
        self.pre_shot = None
        if self.style == 'zihui' and self.primary_output:
            try:
                self.pre_shot = capture.output(self.primary_output)
            except Exception:
                self.pre_shot = None

        self.facts = facts.Facts(self._facts_changed)
        self.facts.watch(True)
        self.state = C.LockState(self._state_changed, self._do_unlock, preview=preview)
        self.state.on_key_event = self._on_key_event

        # Emergency unlock via SIGUSR1 (same convention as hyprlock / swaylock)
        GLibUnix.signal_add_full(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._on_sigusr1)

    def start(self):
        C.kit_css = 'window.archipel-lock { background: #0e0f16; }'
        kit.css(C.kit_css)

        if self.preview:
            self._start_preview()
            return

        if not Gtk4SessionLock.is_supported():
            sys.stderr.write('archipel-lock: Gtk4SessionLock is not supported on this compositor\n')
            self.exit_code = 2
            self.app.quit()
            return

        self.lock = Gtk4SessionLock.Instance.new()
        self.lock.connect('monitor', self._on_monitor)
        self.lock.connect('locked', self._on_locked)
        self.lock.connect('failed', self._on_failed)
        self.lock.connect('unlocked', self._on_unlocked)

        if not self.lock.lock():
            sys.stderr.write('archipel-lock: failed to start session lock\n')
            self.exit_code = 2
            self.app.quit()

    def _start_preview(self):
        win = Gtk.Window(application=self.app, decorated=False, title='Archipel Lock Preview')
        win.add_css_class('archipel-lock')
        view = self._make_view(self.primary_output, primary=True)
        self._attach_window(win, view)
        win.fullscreen()
        win.present()
        view.grab_focus()
        self._mark_up()

    def _make_view(self, output_name, primary):
        if self.style == 'zihui':
            return ZihuiLockView(self.state, self.facts, self.ls, output_name=output_name,
                                 shot=self.pre_shot if primary else None, primary=primary)
        return GrokLockView(self.state, self.facts, self.ls, primary=primary)

    def _attach_window(self, win, view):
        win.set_child(view)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._on_key)
        win.add_controller(keys)
        self.windows.append(win)
        self.views.append(view)

    def _on_monitor(self, _inst, monitor):
        conn = monitor.get_connector() if monitor else None
        has_primary = any(v.primary for v in self.views)
        if has_primary:
            is_primary = False
        elif not self.primary_output or conn == self.primary_output:
            is_primary = True
        else:
            # Check if primary_output exists at all on the display; if not, make the first monitor primary
            disp = Gdk.Display.get_default()
            conns = [m.get_connector() for m in disp.get_monitors()] if disp else []
            is_primary = self.primary_output not in conns
        win = Gtk.Window(application=self.app, decorated=False)
        win.add_css_class('archipel-lock')
        view = self._make_view(conn, primary=is_primary)
        self._attach_window(win, view)
        self.lock.assign_window_to_monitor(win, monitor)
        if is_primary:
            view.grab_focus()

    def _mark_up(self):
        if self.up_file:
            try:
                self.up_file.write_text('locked\n')
            except OSError:
                pass

    def _on_locked(self, _inst):
        self._mark_up()

    def _on_failed(self, _inst):
        sys.stderr.write('archipel-lock: session lock failed\n')
        self.exit_code = 1
        self._cleanup()
        self.app.quit()

    def _on_unlocked(self, _inst):
        self.exit_code = 0
        self._cleanup()
        self.app.quit()

    def _on_sigusr1(self):
        self._do_unlock()
        return GLib.SOURCE_REMOVE

    def _do_unlock(self):
        if self.unlocked:
            return
        self.unlocked = True
        self.exit_code = 0
        if self.preview:
            self._cleanup()
            self.app.quit()
        elif self.lock is not None and self.lock.is_locked():
            self.lock.unlock()
        else:
            self._cleanup()
            self.app.quit()

    def _cleanup(self):
        try:
            self.facts.watch(False)
        except Exception:
            pass
        for v in self.views:
            try:
                v.cleanup()
            except Exception:
                pass
        self.views.clear()

    def _facts_changed(self, what):
        for v in self.views:
            if hasattr(v, 'on_facts_changed'):
                v.on_facts_changed(what)
            else:
                v.queue_draw()

    def _state_changed(self):
        for v in self.views:
            v.queue_draw()

    def _on_key_event(self, kind):
        for v in self.views:
            if hasattr(v, 'on_state_event'):
                v.on_state_event(kind)

    def _on_key(self, _ctrl, val, _code, state):
        # Tab cycles canvas in Zihui lock mode when not mid-typing (or with Ctrl+Tab)
        if self.style == 'zihui' and val in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
            if ctrl or not self.state.password:
                for v in self.views:
                    if isinstance(v, ZihuiLockView) and v.primary:
                        v.handle_tab()
                        return True
        # Space opens input pill on Zihui when poster mode is active (instead of typing a leading space!)
        if self.style == 'zihui' and val == Gdk.KEY_space and not self.state.input_open and not self.state.password:
            self.state.open_input()
            return True
        return self.state.handle_key(val, state)


def main():
    p = argparse.ArgumentParser(description='Archipel native session locker')
    p.add_argument('--style', choices=('grok', 'zihui'), default=None)
    p.add_argument('--preview', action='store_true', help='Run in a safe fullscreen preview window (Esc exits)')
    p.add_argument('--up-file', default=None, help='Path to touch once session lock is active')
    args = p.parse_args()

    ls = C.lock_config()
    style = args.style or str(ls.get('style') or 'grok')
    if style not in ('grok', 'zihui'):
        style = 'grok'

    app = Gtk.Application(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
    holder = []

    def _activate(a):
        if holder:
            return
        a.hold()
        locker = ArchipelLocker(a, style=style, preview=args.preview, up_file=args.up_file)
        holder.append(locker)
        locker.start()

    app.connect('activate', _activate)
    app.run([])
    code = holder[0].exit_code if holder else 1
    sys.exit(code)


if __name__ == '__main__':
    main()
