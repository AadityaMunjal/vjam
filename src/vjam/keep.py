"""A loop pedal that works backwards: play something good, then keep it."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import controls
from .controls import Tempo, to_trigger

LATE = 0.75  # beats after a phrase that a tap can come and still catch all of it
EARLY = 0.125  # beats before a beat that a hit can come and still be meant for it
HOLD = 0.6  # seconds


@dataclass
class Note:
    """A key or pad that was played, timed in beats."""
    source: tuple
    velocity: float
    start: float
    end: float | None  # None while it's still down
    pressed: bool = True  # False if it was already down when the loop starts
    kept: bool = False


@dataclass
class Pedal:
    """What a keep() remembers. It lives in Controls.memory, so a save doesn't stop the loops."""
    at: float | None = None  # the beat that has been played up to
    notes: list[Note] = field(default_factory=list)  # played live, lately
    layers: list[tuple[int, list[Note]]] = field(default_factory=list)  # (beats, what repeats)
    tapped: float | None = None  # when the pedal went down, if it still is
    fired: list[tuple] = field(default_factory=list)  # presses to repeat in this frame
    ringing: list[tuple] = field(default_factory=list)  # and what's being held down


class Keep:
    def __init__(self, beat, trigger, beats):
        if not isinstance(beat, Tempo):
            raise TypeError(f"keep() needs a tempo(), not {type(beat).__name__}")
        if isinstance(beats, bool) or not isinstance(beats, int) or beats < 1:
            raise ValueError(f"beats must be a whole number above 0, not {beats!r}")
        self.beat, self.beats, self.loops = beat, beats, controls.loops
        trigger = to_trigger(trigger)
        self.name = ("keep", trigger.name)
        self.trigger = trigger.used_for("keep", f"loop {beats} beat{'s' * (beats > 1)}",
                                        (self.name, None))

    def step(self, ctx) -> Pedal:
        return ctx.controls.remember(self.name, ctx, None, lambda p: self._step(p or Pedal(), ctx))

    def _step(self, pedal, ctx):
        now, held = self.beat.beats.eval(ctx), ctx.controls.held
        # Tapping the tempo moves the beat by half at most. More means it's a different clock,
        # or that the sketch went without its keep() for a while.
        if pedal.at is None or abs(now - pedal.at) > 1:
            pedal.at, pedal.notes = now, []
        self._listen(pedal, now, ctx.controls.events, held)
        if self.trigger.presses(ctx):
            self._keep(pedal, now)
            pedal.tapped = ctx.time
        if not any(self.trigger.matches(source) for source in held):
            pedal.tapped = None
        elif pedal.tapped is not None and ctx.time - pedal.tapped >= HOLD:
            pedal.layers, pedal.tapped = [], None
        self._play(pedal, now)
        return pedal

    def _listen(self, pedal, now, events, held):
        for note in pedal.notes:
            if note.end is None and note.source not in held:
                note.end = now
        for source, velocity in events:
            for note in pedal.notes:
                if note.source == source and note.end is None:  # let go and hit again at once
                    note.end = now
            pedal.notes.append(Note(source, velocity, now, None if source in held else now))
        pedal.notes = [n for n in pedal.notes if n.end is None or n.end > now - self.beats - 1]

    def _keep(self, pedal, now):
        """Loop the last few beats of what was played, except what's looping already."""
        end = math.floor(now + 1 - LATE) - EARLY
        start, layer = end - self.beats, []
        for n in pedal.notes:
            stop = end if n.end is None else min(n.end, end)
            inside = start <= n.start < end or n.start < start < stop
            if inside and not n.kept and self.loops.repeats(n.source):
                n.kept = True
                layer.append(Note(n.source, n.velocity, max(n.start, start), stop, n.start >= start))
        if layer:
            pedal.layers.append((self.beats, layer))

    @staticmethod
    def _play(pedal, now):
        pedal.fired, pedal.ringing = [], []
        for beats, layer in pedal.layers:
            for n in layer:
                if n.pressed and (now - n.start) // beats > (pedal.at - n.start) // beats:
                    pedal.fired.append((n.source, n.velocity))
                if (now - n.start) % beats < n.end - n.start:
                    pedal.ringing.append((n.source, n.velocity))
        # Tapping the tempo can move the beat back a little. Don't play that part twice.
        pedal.at = max(pedal.at, now)


def keep(beat, key, beats=4):
    """Tap a key to loop what you just played: keep(beat, "enter", beats=4)

    Repeats the hits, holds and builds of the last few beats, in time with a tempo(). Tap
    again to add what you've played since, and hold the key to clear everything. Scenes,
    toggles, counters and knobs are left alone, so a loop never undoes what you do next.
    """
    controls.loops.keeps.append(Keep(beat, key, beats))
