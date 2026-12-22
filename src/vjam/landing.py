"""Gliding into a new version of a sketch, instead of cutting to it."""
from __future__ import annotations

import sys

from .controls import Tempo, landings, to_trigger


class Landing:
    """How a save arrives, and how far it has got."""

    def __init__(self, over, bars=4, now=None):
        if isinstance(over, bool) or not isinstance(over, (int, float, Tempo)):
            raise TypeError("landing() needs a tempo() or a number of seconds, "
                            f"not {type(over).__name__}")
        if not isinstance(over, Tempo) and over < 0:
            raise ValueError("landing() can't take less than 0 seconds")
        if bars < 0:
            raise ValueError(f"bars can't be below 0, not {bars!r}")
        self.over, self.bars = over, bars
        self.now = None if now is None else to_trigger(now, "landing", "land now")
        self.span = None  # when it starts and ends, set on its first frame
        self.done = 0.0
        self.progress = 0.0  # the same, easing in and out

    def step(self, frame) -> float:
        """0 is all the old version, 1 is all the new one."""
        try:
            tempo = isinstance(self.over, Tempo)
            at = self.over.beats.eval(frame) if tempo else frame.time
            if self.span is None:
                end = at + (self.bars * 4 if tempo else self.over)
                # Arrive on a bar line, unless that's most of the way there.
                self.span = at, round(end / 4) * 4 if tempo and self.bars >= 1 else end
            start, end = self.span
            cut = end <= start or self.now is not None and self.now.presses(frame)
            # Tapping the tempo can move the beat back, but the picture shouldn't go back.
            self.done = 1.0 if cut else min(max((at - start) / (end - start), self.done), 1.0)
        except Exception as e:
            print(f"vjam: landing: {type(e).__name__}: {e}", file=sys.stderr)
            self.done = 1.0
        self.progress = self.done ** 2 * (3 - 2 * self.done)
        return self.progress


def landing(over, bars=4, now=None):
    """Make each save glide into the new version instead of cutting to it.

    landing(beat, bars=4) takes about four bars of a tempo() and arrives on a bar line.
    landing(3) takes three seconds. Changed numbers glide to their new values, and anything
    else crossfades. The `now` key finishes it at once.
    """
    landings.append(Landing(over, bars, now))
