"""Signals: numbers that change over time. Evaluated once per frame on the CPU."""
from __future__ import annotations

import math
import random


class Signal:
    """A number recomputed every frame. Supports normal arithmetic."""

    def __init__(self, fn, deps=(), needs_audio=False):
        self._fn = fn
        self._frame = None
        self._value = 0.0
        self.needs_audio = needs_audio or any(d.needs_audio for d in deps)

    def eval(self, ctx) -> float:
        # Cached per Frame object so stateful signals (smooth, integrate) step only once.
        if self._frame is not ctx:
            value = float(self._fn(ctx))
            if not math.isfinite(value):
                raise ValueError(f"signal produced {value}")
            self._value = value
            self._frame = ctx
        return self._value

    def _bin(self, other, f, swap=False):
        if not isinstance(other, (int, float, Signal)):
            return NotImplemented
        other = to_signal(other)
        a, b = (other, self) if swap else (self, other)
        return Signal(lambda c: f(a.eval(c), b.eval(c)), (a, b))

    def __add__(self, o): return self._bin(o, lambda a, b: a + b)
    def __radd__(self, o): return self._bin(o, lambda a, b: a + b, True)
    def __sub__(self, o): return self._bin(o, lambda a, b: a - b)
    def __rsub__(self, o): return self._bin(o, lambda a, b: a - b, True)
    def __mul__(self, o): return self._bin(o, lambda a, b: a * b)
    def __rmul__(self, o): return self._bin(o, lambda a, b: a * b, True)
    def __truediv__(self, o): return self._bin(o, lambda a, b: a / b)
    def __rtruediv__(self, o): return self._bin(o, lambda a, b: a / b, True)
    def __mod__(self, o): return self._bin(o, lambda a, b: a % b)
    def __pow__(self, o): return self._bin(o, lambda a, b: a ** b)
    def __neg__(self): return Signal(lambda c: -self.eval(c), (self,))
    def __abs__(self): return Signal(lambda c: abs(self.eval(c)), (self,))

    def __bool__(self):
        raise TypeError("a signal changes over time, so it can't be used in `if`; "
                        "use signal(lambda t: ...) instead")

    def range(self, lo, hi):
        """Map 0..1 to lo..hi."""
        return lo + self * (hi - lo)

    def clamp(self, lo=0.0, hi=1.0):
        return Signal(lambda c: min(max(self.eval(c), lo), hi), (self,))

    def equals(self, value):
        """1 while the signal equals `value`, else 0."""
        return Signal(lambda c: float(abs(self.eval(c) - value) < 1e-6), (self,))

    def smooth(self, seconds=0.2):
        """Ease towards the value instead of jumping to it."""
        state = [None]

        def step(c):
            v = self.eval(c)
            if state[0] is None:
                state[0] = v
            k = 1 - math.exp(-c.dt / max(seconds, 1e-6))
            state[0] += (v - state[0]) * k
            return state[0]
        return Signal(step, (self,))

    def integrate(self):
        """Running total over time. Turns a changing speed into a smooth position."""
        return Phase("integrate", self)


# Everything that moves in the sketch being loaded. Cleared before each load.
phases: list[Phase] = []


class Phase(Signal):
    """How far something moving has got: its speed, added up over time.

    Saving a sketch makes new ones. They take over from the old ones in carry_on(), so
    changing a speed never makes the picture jump.
    """

    def __init__(self, kind, speed):
        if not isinstance(speed, (int, float, Signal)):
            raise TypeError(f"speed must be a number or a signal, not {type(speed).__name__}")
        self.changes = isinstance(speed, Signal)
        super().__init__(self._move, (speed,) if self.changes else ())
        self.kind = kind  # what's moving, such as "rotate"
        self.speed = speed
        self.offset = 0.0
        self.at = None  # (position, time) when it was last worked out
        self.easing = None  # (the phase before, its last position, the landing)
        phases.append(self)

    def _move(self, c):
        if self.easing:
            position = self._ease(c)
        elif self.changes:
            self.offset += self.speed.eval(c) * c.dt
            position = self.offset
        else:
            position = self.offset + c.time * self.speed
        if math.isfinite(position):
            self.at = position, c.time
        return position

    def _ease(self, c):
        """Change from the old speed to the new one. Blending positions instead would lurch."""
        before, was, landing = self.easing
        speed, now = self.speed.eval(c) if self.changes else self.speed, before.eval(c)
        k = landing.progress
        position = self.at[0] + (now - was) * (1 - k) + speed * c.dt * k
        self.easing = (before, now, landing) if k < 1 else None
        self._continue_from(position, c.time)
        return position

    def _continue_from(self, position, time):
        self.offset = position if self.changes else position - time * self.speed

    def take_over(self, old, landing=None):
        if old.at:
            self.at = old.at
            self._continue_from(*old.at)
            self.easing = landing and (old, old.at[0], landing)


def carry_on(old, new, landing=None):
    """Let each phase in a new version of a sketch continue from the one it replaces.

    Lines the two lists up with the fewest edits, so changing, adding or removing one
    moving thing leaves the others alone. With a `landing`, speeds ease across.
    """
    def edits(a, b):
        if a.kind != b.kind:
            return math.inf
        return 0 if a.changes and b.changes else int(a.speed != b.speed)

    # cost[i][j]: the fewest edits that turn old[i:] into new[j:]
    cost = [[len(old) - i + len(new) - j for j in range(len(new) + 1)]
            for i in range(len(old) + 1)]
    for i in reversed(range(len(old))):
        for j in reversed(range(len(new))):
            cost[i][j] = min(cost[i + 1][j + 1] + edits(old[i], new[j]),
                             cost[i + 1][j] + 1, cost[i][j + 1] + 1)
    i = j = 0
    while i < len(old) and j < len(new):
        if cost[i][j] == cost[i + 1][j + 1] + edits(old[i], new[j]):
            new[j].take_over(old[i], landing)
            i, j = i + 1, j + 1
        elif cost[i][j] == cost[i + 1][j] + 1:
            i += 1
        else:
            j += 1


def to_signal(x) -> Signal:
    if isinstance(x, Signal):
        return x
    value = float(x)
    return Signal(lambda c: value)


def signal(fn) -> Signal:
    """Make a signal from any function of time: signal(lambda t: t % 1)."""
    return Signal(lambda c: fn(c.time))


def sin(x) -> Signal:
    x = to_signal(x)
    return Signal(lambda c: math.sin(x.eval(c)), (x,))


def cos(x) -> Signal:
    x = to_signal(x)
    return Signal(lambda c: math.cos(x.eval(c)), (x,))


def lfo(freq=1.0, lo=0.0, hi=1.0, shape="sine") -> Signal:
    """Oscillate between lo and hi, `freq` times a second.

    Shapes: sine, saw, square, triangle.
    """
    shapes = {
        "sine": lambda x: 0.5 - 0.5 * math.cos(x * math.tau),
        "saw": lambda x: x,
        "square": lambda x: 1.0 if x < 0.5 else 0.0,
        "triangle": lambda x: 1 - abs(2 * x - 1),
    }
    if shape not in shapes:
        raise ValueError(f"unknown lfo shape {shape!r}; choose from {', '.join(shapes)}")
    phase = Phase("lfo", freq)
    wave = Signal(lambda c: shapes[shape](phase.eval(c) % 1.0), (phase,))
    return wave.range(lo, hi)


def rand(lo=0.0, hi=1.0, rate=30) -> Signal:
    """A new random number `rate` times a second."""
    state = [None, 0.0]

    def step(c):
        tick = math.floor(c.time * rate)
        if tick != state[0]:
            state[:] = tick, random.uniform(lo, hi)
        return state[1]
    return Signal(step)


class _Clock(Signal):
    """Seconds since the start. `t * 0.1` is a speed, so it carries on over a save like one."""

    def __mul__(self, o):
        return Phase("t", o) if isinstance(o, (int, float)) else super().__mul__(o)
    __rmul__ = __mul__

    def __truediv__(self, o):
        return self * (1 / o) if isinstance(o, (int, float)) else super().__truediv__(o)


class _Mouse:
    """Pointer position: x and y from -1 to 1 (y up), `down` is 1 while pressed."""
    x = Signal(lambda c: c.mouse[0])
    y = Signal(lambda c: c.mouse[1])
    down = Signal(lambda c: c.mouse[2])


class _Audio:
    """Live audio levels, each roughly 0..1. `beat` jumps to 1 on a hit and decays."""
    bass = Signal(lambda c: c.audio.bass, needs_audio=True)
    mid = Signal(lambda c: c.audio.mid, needs_audio=True)
    high = Signal(lambda c: c.audio.high, needs_audio=True)
    level = Signal(lambda c: c.audio.level, needs_audio=True)
    beat = Signal(lambda c: c.audio.beat, needs_audio=True)


t = _Clock(lambda c: c.time)
mouse = _Mouse()
audio = _Audio()
