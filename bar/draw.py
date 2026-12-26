from functools import lru_cache

from gi.repository import Gdk, Graphene, Gsk

# The init functions of these structs return a pointer into the struct itself: keep the struct, not the return value,
# or Python frees the memory while it is still in use. The cached ones are shared: never change them.


def rect(x, y, w, h):
    r = Graphene.Rect()
    r.init(x, y, w, h)
    return r


def point(x, y):
    p = Graphene.Point()
    p.init(x, y)
    return p


@lru_cache(8)
def shade(radius, alpha):
    """What keeps words readable without a ground of their own."""
    s = Gsk.Shadow()
    s.color, s.dx, s.dy, s.radius = rgba('#000000', alpha), 0, 1, radius
    return s


@lru_cache(256)
def rounded(x, y, w, h, r):
    out = Gsk.RoundedRect()
    out.init_from_rect(rect(x, y, w, h), max(0, min(r, w / 2, h / 2)))
    return out


@lru_cache(256)
def rgba(value, alpha=1.0):
    c = Gdk.RGBA()
    if not c.parse(str(value)):
        c.parse('#ffffff')
    c.alpha *= alpha
    return c
