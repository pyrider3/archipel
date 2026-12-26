"""How many pixels a logical pixel has on the screen, so that the capsules are drawn exactly as they will be shown.

The bar writes RUN/scale.json: "bar" for the screen's scale, "ruler" for the same times the ruler's own size. Pictures
drawn at any other scale get resampled, which makes small text soft. When it changes, a canvas ends itself and the bar
starts it again.
"""
import json
import math
import os
import sys
import threading
import time

FILE = os.path.join(os.environ.get('ARCHIPEL_RUN') or os.path.join(
    os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid(), 'archipel'), 'scale.json')
NAME = os.path.splitext(os.path.basename(sys.argv[0] if sys.argv else ''))[0]
KEY = 'ruler' if NAME == 'ruler' else 'bar'


def read():
    try:
        with open(FILE) as f:
            return max(.5, min(6.0, float(json.load(f)[KEY])))
    except (OSError, ValueError, KeyError, TypeError):
        return 2.0


SCALE = read()


def dots(n):
    """Whole pixels that hold n logical ones."""
    return math.ceil(n * SCALE - 1e-6)


def whole(n, scale=None):
    """The next size from n on that is also a whole number of pixels on the screen (at 1.75: a multiple of 4).

    A window of any other size gets a picture that is a fraction of a pixel too large, and the compositor squeezes it
    back, which blurs everything in it.
    """
    k = round((scale or read()) * 120)                        # Wayland counts scales in 120ths
    step = 120 // math.gcd(k, 120)
    return math.ceil(n / step) * step if step <= 24 else math.ceil(n)


def fit():
    """From now on every window of this process gets such a size. They only grow, by a few empty pixels."""
    from gi.repository import Gtk
    if getattr(Gtk, '_archipel_fit', False):
        return
    Gtk._archipel_fit = True
    width, height, size = Gtk.DrawingArea.set_content_width, Gtk.DrawingArea.set_content_height, Gtk.Window.set_default_size
    Gtk.DrawingArea.set_content_width = lambda w, n: width(w, whole(n))
    Gtk.DrawingArea.set_content_height = lambda w, n: height(w, whole(n))
    Gtk.Window.set_default_size = lambda w, x, y: size(w, whole(x) if x > 0 else x, whole(y) if y > 0 else y)


def follow():
    """End this process when the scale is another one (for canvases, which are started again)."""
    def watch():
        while True:
            time.sleep(1)
            if os.path.exists(FILE) and abs(read() - SCALE) > 1e-4:
                os._exit(0)
    threading.Thread(target=watch, daemon=True).start()
