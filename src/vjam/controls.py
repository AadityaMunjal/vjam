"""Things you play: keyboard keys, MIDI notes and knobs, and what they can drive."""
from __future__ import annotations

import math
import sys
import time
from collections import deque
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from .signals import Signal, phases, to_signal


class Controls:
    """What's pressed and where the knobs are.

    One of these lasts the whole session, so reloading a sketch keeps the current
    scene, toggles, knob positions and tempo.
    """

    def __init__(self):
        self.queue = deque()  # filled from other threads, drained once per frame
        self.inputs: list[tuple] = []  # everything that came in this frame, for takes
        self.events: list[tuple] = []
        # ("key", "q"), or ("key", 2, "q") from player 2, or ("note", channel, 36) -> velocity
        self.held: dict[tuple, float] = {}
        self.cc: dict[tuple, float] = {}  # (channel, number) -> 0..1
        # side -> (x, y, near, pinch, open), as last seen. See hands.py
        self.hands: dict[str, tuple] = {}
        self.in_view: list[str] = []  # sides, longest first
        self.last_hand = "right"
        self.memory: dict = {}

    def press(self, source, velocity=1.0):
        self.queue.append((source, velocity))

    def release(self, source):
        self.queue.append((source, 0.0))

    def knob(self, channel, number, value):
        self.queue.append((("cc", channel, number), value))

    def begin_frame(self):
        self.inputs, self.events = [], []
        while self.queue:
            source, value = self.queue.popleft()
            self.inputs.append((source, value))
            if source[0] == "cc":
                self.cc[source[1:]] = self.cc[None, source[2]] = value
                continue
            if source[0] == "hand":
                self._see(source[1], source[2:] if value else None)
                continue
            if value > 0:
                self.held[source] = value
                self.events.append((source, value))
            else:
                self.held.pop(source, None)

    def _see(self, side, values):
        if values:
            self.hands[side] = values
            if side not in self.in_view:
                self.in_view.append(side)
        elif side in self.in_view:
            self.in_view.remove(side)
            self.last_hand = side

    def hand(self, which=None) -> tuple:
        """(what was last seen of a hand or None, whether it's in view). Either, by default."""
        side = which or (self.in_view[0] if self.in_view else self.last_hand)
        return self.hands.get(side), side in self.in_view

    def remember(self, name, ctx, start, step):
        """State that outlives reloads. Steps once per frame however many signals share it."""
        value, last = self.memory.get(name, (start, None))
        if last is not ctx:
            value = step(value)
            self.memory[name] = (value, ctx)
        return value


class Origin:
    """One place in a sketch that names a key or note, and what it's used for there."""

    def __init__(self, label, source, shared=False, title=None, start=0.0):
        self.label = label  # how to show it, like "0" or "note 36"
        self.source = source  # (kind, channel or None, name). For keys, channel is the player
        self.shared = shared
        self.title = title  # what it does, in the user's words
        self.start = start  # knobs only
        self.uses: set[str] = set()
        self.joined = (self,)  # with the others in key("q") | note(38)
        frame = sys._getframe(1)
        while frame.f_back and frame.f_globals.get("__name__", "").startswith("vjam."):
            frame = frame.f_back
        self.path, self.line = frame.f_code.co_filename, frame.f_lineno
        self.file = Path(self.path).name
        # Exactly which expression on the line. Python 3.10 can't say.
        positions = getattr(frame.f_code, "co_positions", None)
        self.position = positions and next(islice(positions(), frame.f_lasti // 2, None), None)

    def overlaps(self, other):
        (kind, channel, name), (kind2, channel2, name2) = self.source, other.source
        return (kind, name) == (kind2, name2) and (
            channel == channel2 or None in (channel, channel2))


@dataclass
class Use:
    """Something a key or note was made to do."""
    origins: tuple
    action: str | None  # for the presenter's list; None leaves it out
    state: tuple | None  # (name in Controls.memory, which one it is)


# What the sketch being loaded has asked for. Cleared before each load.
declared: list[Origin] = []  # every place that names a key, note or knob
used: list[Use] = []
tempos: dict[tuple, float] = {}  # name in Controls.memory -> bpm in the sketch
landings: list = []  # the last one is how this version arrives


class Loops:
    """The keep()s in one version of a sketch, and the keys they can repeat."""

    def __init__(self):
        self.keeps: list = []
        self.repeatable: dict = {}  # name -> matches, for keys used as hits, holds or builds

    def repeats(self, source) -> bool:
        return (any(matches(source) for matches in self.repeatable.values())
                and not any(k.trigger.matches(source) for k in self.keeps))

    def playing(self, trigger, ctx) -> tuple[list[float], list[float]]:
        """Velocities of a trigger's repeated presses in this frame, and of repeated holds."""
        pedals = [k.step(ctx) for k in self.keeps]
        return tuple([v for p in pedals for source, v in getattr(p, kind)
                      if trigger.matches(source)] for kind in ("fired", "ringing"))


loops = Loops()  # each version has its own, since the last one may still be fading out


def forget():
    global loops
    loops = Loops()
    for found in (declared, used, tempos, phases, landings):
        found.clear()


def clashes() -> list[str]:
    """Keys that the sketch uses for two different things in two different places."""
    found = {}
    for i, a in enumerate(declared):
        for b in declared[i + 1:]:
            if not a.overlaps(b) or a.shared or b.shared:
                continue
            uses = [o.uses or {"held"} for o in (a, b)]
            # One key that jumps to a scene and fires a hit in it is a normal thing to want.
            if uses[0] == uses[1] or {"scene"} in uses and {"hit"} in uses:
                continue
            for o in (a, b):
                found.setdefault(a.label, {})[o.file, o.line, " and ".join(sorted(
                    o.uses or {"held"}))] = None
    return [f"{label} is used for " + ", ".join(
        f"{use} ({file} line {line})" for file, line, use in sorted(places))
        for label, places in found.items()]


class Trigger(Signal):
    """A key or note. As a number it is 1 (or the note's velocity) while held, else 0."""

    def __init__(self, name, matches, origins=()):
        self.name = name
        self.matches = matches
        self.origins = tuple(origins)
        self.loops = loops
        super().__init__(self._held)

    def used_for(self, use, action=None, state=None):
        for o in self.origins:
            o.uses.add(use)
        used.append(Use(self.origins, action, state))
        return self

    def _held(self, ctx):
        self.loops.repeatable[self.name] = self.matches
        held = [v for s, v in ctx.controls.held.items() if self.matches(s)]
        fired, ringing = self.loops.playing(self, ctx)
        # Include presses, so a tap shorter than one frame still shows.
        return max([*held, *self.presses(ctx), *fired, *ringing], default=0.0)

    def presses(self, ctx) -> list[float]:
        """Velocity of each press since the last frame. Leaves out what keep() repeats, since
        that must only reach things that fade by themselves."""
        return [v for s, v in ctx.controls.events if self.matches(s)]

    def __or__(self, other):
        """Either one: key("j") | note(36)"""
        other = to_trigger(other)
        either = Trigger(f"{self.name}|{other.name}",
                         lambda s: self.matches(s) or other.matches(s),
                         self.origins + other.origins)
        for o in either.origins:
            o.joined = either.origins
        return either

    def hit(self, decay=0.3):
        """Jump to 1 (or the velocity) when pressed, then fade out over `decay` seconds."""
        self.used_for("hit", "hit")
        self.loops.repeatable[self.name] = self.matches
        level = [0.0]

        def step(c):
            level[0] *= math.exp(-3 * c.dt / max(decay, 1e-6))
            level[0] = max([level[0], *self.presses(c), *self.loops.playing(self, c)[0]])
            return level[0]
        return Signal(step)

    def rise(self, seconds=1.0, start=0.0):
        """Climb from `start` to 1 while held, for effects that build. 0 when let go."""
        self.used_for("rise", "hold to build")
        self.loops.repeatable[self.name] = self.matches
        level = [0.0]

        def step(c):
            if self.eval(c) <= 0:
                level[0] = 0.0
            else:
                level[0] = min(max(level[0], start) + c.dt * (1 - start) / max(seconds, 1e-6), 1)
            return level[0]
        return Signal(step)

    def toggle(self, start=False):
        """Flip between 0 and 1 on each press."""
        name = ("toggle", self.name)
        self.used_for("toggle", "on/off", (name, None))
        return Signal(lambda c: c.controls.remember(
            name, c, float(start),
            lambda v: (v + len(self.presses(c))) % 2))


_KEYS = {"arrowleft": "left", "arrowright": "right", "arrowup": "up", "arrowdown": "down",
         " ": "space", "escape": "esc"}


def key_name(name) -> str:
    name = str(name).lower()
    return _KEYS.get(name, name)


def channel_of(source) -> int:
    """The MIDI channel of something pressed, or which player pressed the key."""
    return source[1] if len(source) == 3 else 1


def key(name, title=None, shared=False, player=None) -> Trigger:
    """A keyboard key: "q", "1", "space", "left", "enter", "shift+q"...

    Shift makes it a different key: "q" ignores shift+Q. `title` is what the presenter
    view says it does. Set `shared` when a key is meant to do two things, to skip the warning.
    With friends playing too, anyone can press it unless `player` says who: 1 is you, 2 the
    first friend to join.
    """
    if not isinstance(name, (str, int)) or name == "":
        raise TypeError(f"key() needs a key name, got {name!r}")
    if player is not None and (isinstance(player, bool) or not isinstance(player, int)
                               or player < 1):
        raise ValueError(f"player must be a number from 1, not {player!r}")
    name = key_name(name)
    origin = Origin(name if player in (None, 1) else f"p{player} {name}", ("key", player, name),
                    shared, title)
    declared.append(origin)
    return Trigger(f"key:{name}" if player is None else f"key:{player}:{name}",
                   lambda s: s[0] == "key" and s[-1] == name and player in (None, channel_of(s)),
                   [origin])


def note(number, title=None, channel=None, shared=False) -> Trigger:
    """A MIDI note or pad, 0-127. Find numbers with `vjam midi`."""
    _check_midi(number, channel)
    origin = Origin(f"note {number}", ("note", channel, number), shared, title)
    declared.append(origin)
    return Trigger(f"note:{channel}:{number}",
                   lambda s: s[0] == "note" and s[2] == number and channel in (None, s[1]),
                   [origin])


def to_trigger(x, use=None, action=None, state=None) -> Trigger:
    if isinstance(x, (str, int)):
        x = key(x)
    if isinstance(x, Trigger):
        return x.used_for(use, action, state) if use else x
    raise TypeError(f"expected a key or note, got {type(x).__name__}")


def cc(number, start=0.0, title=None, channel=None, smooth=0.05) -> Signal:
    """A MIDI knob or fader, 0..1. Sits at `start` until it is first moved."""
    _check_midi(number, channel)
    declared.append(Origin(f"cc {number}", ("cc", channel, number), title=title, start=start))
    return Signal(lambda c: c.controls.cc.get((channel, number), start)).smooth(smooth)


def _check_midi(number, channel):
    if not isinstance(number, int) or not 0 <= number <= 127:
        raise ValueError(f"MIDI numbers go from 0 to 127, not {number!r}")
    if channel is not None and channel not in range(1, 17):
        raise ValueError(f"MIDI channels go from 1 to 16, not {channel!r}")


def counter(up, down=None, start=0, reset=None, low=None, high=None) -> Signal:
    """Count presses: counter("right", "left") steps through slides.

    `reset` goes back to `start`. `low` and `high` are where it stops, if given.
    """
    up, down, reset = (None if x is None else to_trigger(x) for x in (up, down, reset))
    name = ("counter", *(None if x is None else x.name for x in (up, down, reset)))
    up.used_for("counter", "+1", (name, None))
    if down is not None:
        down.used_for("counter", "-1")
    if reset is not None:
        reset.used_for("counter", "reset")

    def step(value, c):
        for source, _ in c.controls.events:
            if up.matches(source):
                value += 1
            elif down is not None and down.matches(source):
                value -= 1
            elif reset is not None and reset.matches(source):
                value = start
            value = value if high is None else min(value, high)
            value = value if low is None else max(value, low)
        return value
    return Signal(lambda c: c.controls.remember(name, c, start, lambda v: step(v, c)))


def radio(*triggers, off=False, actions=None) -> Signal:
    """Which one was pressed last: 1 for the first, 2 for the second, and so on.

    Starts at 1. With off=True it starts at 0, and pressing the active one again
    goes back to 0. `actions` says what each does, for the presenter view.
    """
    triggers = [to_trigger(x) for x in triggers]
    name = ("radio", off, *(x.name for x in triggers))
    for i, x in enumerate(triggers, 1):
        x.used_for("radio", actions[i - 1] if actions else f"pick {i}", (name, i))

    def step(value, c):
        for source, _ in c.controls.events:
            for i, x in enumerate(triggers, 1):
                if x.matches(source):
                    value = 0 if off and value == i else i
                    break
        return value
    return Signal(lambda c: c.controls.remember(name, c, 0 if off else 1, lambda v: step(v, c)))


class Tempo:
    """A beat clock you can tap in time with the music. Made by tempo()."""

    def __init__(self, bpm, tap):
        if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or bpm <= 0:
            raise ValueError("bpm must be a number above 0")
        # Told apart by number, not bpm, so that editing the bpm doesn't lose the beat.
        n = 0
        while tempos.get(name := ("tempo", None if tap is None else tap.name, n), bpm) != bpm:
            n += 1
        tempos[name] = bpm

        def step(state, c):
            beats, rate, taps, written = state
            if written != bpm:
                rate, taps = float(bpm), []
            beats += c.dt * rate / 60
            if tap is not None and tap.presses(c):
                if taps and c.time - taps[-1] > 2:
                    taps = []  # a pause means a new count-in
                taps = [*taps[-7:], c.time]
                if len(taps) > 1 and taps[-1] > taps[0]:
                    rate = 60 * (len(taps) - 1) / (taps[-1] - taps[0])
                beats = float(round(beats))  # the tap is on the beat
            return beats, rate, taps, bpm

        def part(f):
            return Signal(lambda c: f(*c.controls.remember(
                name, c, (0.0, float(bpm), [], bpm), lambda s: step(s, c))[:2]))
        self.beats = part(lambda beats, rate: beats)  # beats so far
        self.bpm = part(lambda beats, rate: rate)
        self.phase = part(lambda beats, rate: beats % 1)  # 0..1 over each beat
        self.bar = part(lambda beats, rate: beats / 4 % 1)  # 0..1 over four beats
        self.pulse = part(lambda beats, rate: (1 - beats % 1) ** 2)  # 1 on the beat, then falls


def tempo(bpm=120, tap=None) -> Tempo:
    """A beat clock: tempo(128, tap="space").pulse"""
    return Tempo(bpm, to_trigger(tap, "tempo", "tap the beat") if tap is not None else None)


class MidiInput:
    """Listens to every connected MIDI device, including ones plugged in later."""

    def __init__(self, controls: Controls, echo=False):
        self.controls = controls
        self.echo = echo
        self.ports: dict = {}
        self.checked = -math.inf
        self.failed: set[str] = set()
        self.last = None  # (source, value, when) of the newest message

    def poll(self):
        """Connect new devices and drop missing ones. Cheap enough to call every frame."""
        now = time.monotonic()
        if now - self.checked < 1:
            return
        self.checked = now
        import mido
        try:
            names = set(mido.get_input_names())
        except Exception as e:
            self._fail("MIDI", e)
            return
        for name in self.ports.keys() - names:
            self.ports.pop(name).close()
            # Its note-offs will never arrive, so don't leave pads stuck down.
            self.controls.queue.extend((s, 0.0) for s in list(self.controls.held)
                                       if s[0] == "note")
            print(f"vjam: MIDI disconnected: {name}")
        for name in names - self.ports.keys():
            try:
                self.ports[name] = mido.open_input(name, callback=self.receive)
                self.failed.discard(name)
                print(f"vjam: MIDI connected: {name}")
            except Exception as e:
                self._fail(name, e)

    def _fail(self, name, error):
        if name not in self.failed:
            self.failed.add(name)
            print(f"vjam: can't open {name}: {error}", file=sys.stderr)

    def receive(self, m):
        if m.type in ("note_on", "note_off"):
            source = ("note", m.channel + 1, m.note)
            velocity = m.velocity / 127 if m.type == "note_on" else 0.0
            if velocity:
                self.last = source, velocity, time.monotonic()
            self.controls.press(source, velocity)  # note_on at velocity 0 means off
            if self.echo and velocity:
                print(f"note({m.note})   channel {m.channel + 1}   velocity {velocity:.2f}")
        elif m.type == "control_change":
            self.last = ("cc", m.channel + 1, m.control), m.value / 127, time.monotonic()
            self.controls.knob(m.channel + 1, m.control, m.value / 127)
            if self.echo:
                print(f"cc({m.control})   channel {m.channel + 1}   value {m.value / 127:.2f}")

    def close(self):
        for port in self.ports.values():
            port.close()
        self.ports = {}
