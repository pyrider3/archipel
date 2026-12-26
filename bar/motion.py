"""Springs for the bar. Everything that moves goes through one of these, so nothing ever jumps."""


class Spring:
    """x runs to t. zeta < 1 overshoots a little, 1 does not. Changing t on the way keeps the speed: moves can be interrupted."""

    def __init__(self, x=0.0, omega=20.0, zeta=.8):
        self.x = self.t = float(x)
        self.v, self.o, self.z = 0.0, omega, zeta

    def step(self, dt):
        n = int(dt / .004) + 1
        h = dt / n
        for _ in range(n):
            self.v += (-2 * self.z * self.o * self.v - self.o * self.o * (self.x - self.t)) * h
            self.x += self.v * h
        if abs(self.x - self.t) < .002 and abs(self.v) < .02:
            self.x, self.v = self.t, 0.0

    def snap(self, x):
        self.x = self.t = float(x)
        self.v = 0.0

    @property
    def settled(self):
        return self.x == self.t and self.v == 0.0


class Slot:
    """How one component moves on the bar."""

    def __init__(self, born=0.0):
        self.here = Spring(0, 17, .74)           # 0 = not there, 1 = there: its size, its room on the bar and its opacity
        self.off = Spring(0, 17, .78)            # how far it still is from its place, in px
        self.press = Spring(0, 30, .55)
        self.hover = Spring(0, 22, 1.0)
        self.lift = Spring(0, 20, .7)            # picked up while arranging
        self.born = born                         # not before this time (they come in one after another)
        self.width = 0.0                         # the last width it had, for fading out
        self.left = None                         # where its box is drawn
        self.leaving = False

    def springs(self):
        return self.here, self.off, self.press, self.hover, self.lift


def mix(a, b, k):
    return a + (b - a) * k
