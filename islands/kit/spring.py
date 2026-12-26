"""What moves, without GTK: gfx passes it on, and the canvases take it from here."""


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


class Spring:
    """Under-damped spring; zeta < 1 gives the overshoot that makes motion feel alive."""

    def __init__(self, x=0.0, omega=26.0, zeta=.62):
        self.x = self.t = float(x)
        self.v = 0.0
        self.o, self.z = omega, zeta

    def step(self, dt):
        dt = min(.05, max(0.0, dt))
        n = int(dt / .004) + 1
        h = dt / n
        for _ in range(n):
            self.v += (-2 * self.z * self.o * self.v - self.o * self.o * (self.x - self.t)) * h
            self.x += self.v * h
        if abs(self.x - self.t) < .01 and abs(self.v) < .02:
            self.x, self.v = self.t, 0.0

    def snap(self, value):
        self.x = self.t = float(value)
        self.v = 0.0

    @property
    def settled(self):
        return self.x == self.t and self.v == 0.0
