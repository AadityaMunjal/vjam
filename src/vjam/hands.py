"""Moving your hands in front of the camera to change the picture."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
import time
from pathlib import Path

from .controls import Origin, Use, declared, used
from .signals import Signal

GRACE = 0.25  # seconds a hand can go missing for. In the dark, some pictures miss it
GRIP, LET_GO = 0.7, 0.4  # how much of a pinch takes hold, and how little lets go again


# ---- in sketches ----
class Place(Signal):
    """Where a hand is, from -1 to 1."""

    def range(self, lo, hi):
        """Map one side of the picture to the other to lo..hi."""
        return ((self + 1) / 2).range(lo, hi)

    def smooth(self, seconds=0.2):
        return Place(super().smooth(seconds).eval, (self,))


def _control(label, which, part, action, fn, state=None, kind=Signal) -> Signal:
    """A signal that the presenter lists, in the words of the sketch."""
    origin = Origin(label, ("hand", which, part), shared=True)
    declared.append(origin)
    used.append(Use((origin,), action, state))
    return kind(fn)


class Hand:
    """One hand, or whichever is in view. Positions stay where they were when it leaves the
    picture, and everything else goes back to 0."""

    def __init__(self, which=None):
        if which not in (None, "left", "right"):
            raise ValueError(f'hand() is "left", "right" or nothing for either, not {which!r}')
        self.which = which
        self.label = f"{which} hand" if which else "hand"

    def _place(self, i, part, action):
        eased, was_here = None, False

        def step(c):
            nonlocal eased, was_here
            values, here = c.controls.hand(self.which)
            if values is None:
                return 0.0
            if eased is None or here and not was_here:
                eased = values[i]  # start where it comes in, not where it was before
            eased += (values[i] - eased) * (1 - math.exp(-c.dt / 0.05))
            was_here = here
            return eased
        return _control(self.label, self.which, part, action, step, kind=Place)

    def _amount(self, i, part, action):
        def read(c):
            values, here = c.controls.hand(self.which)
            return values[i] if here else 0.0
        return _control(self.label, self.which, part, action, read).smooth(0.08)

    @property
    def x(self):
        """-1 at the left of the picture, 1 at the right."""
        return self._place(0, "x", "left/right")

    @property
    def y(self):
        """-1 at the bottom, 1 at the top."""
        return self._place(1, "y", "up/down")

    @property
    def near(self):
        """0 far from the camera, 1 close to it."""
        return self._amount(2, "near", "closer")

    @property
    def pinch(self):
        """1 with finger and thumb together. A fist counts too."""
        return self._amount(3, "pinch", "pinch")

    @property
    def open(self):
        """0 for a fist, 1 for a flat hand."""
        return self._amount(4, "open", "open your hand")

    @property
    def seen(self):
        """1 while it's in view."""
        return _control(self.label, self.which, "seen", "show it",
                        lambda c: float(c.controls.hand(self.which)[1])).smooth(0.1)

    @property
    def speed(self):
        """0 when still, 1 when waving fast."""
        last = [None]  # where it was, eased, since the camera is slower than the screen

        def step(c):
            values, here = c.controls.hand(self.which)
            was = last[0]
            if not here or was is None:
                last[0] = values[:2] if here else None
                return 0.0
            k = 1 - math.exp(-c.dt / 0.05)
            last[0] = [a + (b - a) * k for a, b in zip(was, values)]
            return min(math.dist(last[0], was) / max(c.dt, 1e-6) / 3, 1.0)
        return _control(self.label, self.which, "speed", "wave", step).smooth(0.2)

    def drag(self, axis="y", start=0.5) -> Signal:
        """A value from 0 to 1 that only moves while you pinch, as if you'd taken hold of it.

        It stays where you leave it, and saving keeps it. Axis "y" is up and down, "x" across.
        """
        if axis not in ("x", "y"):
            raise ValueError(f'drag() goes along "x" or "y", not {axis!r}')
        name, i = ("drag", self.which, axis), "xy".index(axis)

        def step(state, c):
            value, was = state  # where the hand was, if it had hold
            values, here = c.controls.hand(self.which)
            if not here or values[3] < (GRIP if was is None else LET_GO):
                return value, None
            moved = 0.0 if was is None else values[i] - was
            if abs(moved) > 0.5:  # too far for one picture, so it's another hand
                moved = 0.0
            return min(max(value + moved / 2, 0.0), 1.0), values[i]
        action = "pinch and drag " + ("up/down" if axis == "y" else "across")
        return _control(self.label, self.which, f"drag {axis}", action, lambda c: (
            c.controls.remember(name, c, (float(start), None), lambda s: step(s, c))[0]),
            (name, None)).smooth(0.05)


def hand(which=None) -> Hand:
    """A hand in front of the camera: hand("left").x, hand("right").pinch, hand().drag()

    "left" is the one that was on the left when it came into view. Without a side, it's
    whichever hand has been in view longest.
    """
    return Hand(which)


class _Hands:
    """Both hands together. The values stay as they were when one of them leaves."""

    def _between(self, part, action, fn):
        last = [0.0]

        def step(c):
            (left, a), (right, b) = c.controls.hand("left"), c.controls.hand("right")
            if a and b:
                last[0] = fn(right[0] - left[0], right[1] - left[1], last[0])
            return last[0]
        return _control("both hands", "both", part, action, step).smooth(0.05)

    @property
    def gap(self):
        """How far apart they are: 0 together, 1 at opposite sides of the picture."""
        return self._between("gap", "apart", lambda x, y, _: min(math.hypot(x, y) / 2, 1.0))

    @property
    def tilt(self):
        """How far you've turned them, like a steering wheel, in turns: rotate(hands.tilt)"""
        def turned(x, y, last):
            # The shorter way round, so that it doesn't spin back after half a turn.
            return last + (math.atan2(y, x) / math.tau - last + 0.5) % 1 - 0.5
        return self._between("tilt", "tilt", turned)


hands = _Hands()


# ---- from the camera ----
class Tracks:
    """Works out which hand is which from one picture to the next."""

    def __init__(self):
        self.hands: dict[str, tuple] = {}  # side -> (values, when it was last seen)

    def update(self, found, now) -> list[tuple]:
        """What to put in Controls.queue. `found` is a list of [x, y, near, pinch, open]."""
        new = []
        for values in found:  # one hand is sometimes found twice
            if all(math.dist(values[:2], v[:2]) > 0.12 for v in new):
                new.append(values)
        nearest = sorted((math.dist(values[:2], v[:2]), side, i)
                         for side, (v, _) in self.hands.items() for i, values in enumerate(new))
        sides: dict[str, list] = {}
        for far, side, i in nearest:
            if far < 0.8 and side not in sides and not any(new[i] is v for v in sides.values()):
                sides[side] = new[i]
        for values in new:
            if any(values is v for v in sides.values()):
                continue
            free = [s for s in ("left", "right") if s not in sides]
            if len(free) == 2:
                sides["left" if values[0] < 0 else "right"] = values
            elif free:
                # Now there are two, so it's clear which is which.
                sides["left"], sides["right"] = sorted([*sides.values(), values])
        inputs = []
        for side, values in sides.items():
            before = self.hands.get(side, ([0.0] * 5, 0))[0]
            values = [b if v is None else v for v, b in zip(values, before)]
            self.hands[side] = values, now
            inputs.append((("hand", side, *values), 1.0))
        for side in [s for s, (_, when) in self.hands.items() if now - when > GRACE]:
            del self.hands[side]
            inputs.append((("hand", side), 0.0))
        return inputs


class Camera:
    """Runs tracker.py, and turns what it sees into inputs like a key or a knob."""

    retry = 5  # seconds before trying again

    def __init__(self, controls, name="", command=None):
        self.controls = controls
        self.command = command or [sys.executable, "-I", str(Path(__file__).with_name("tracker.py")),
                                   "--camera", name or ""]
        self.name = ""  # the camera, once it's running
        self.problem = ""
        self.pictures = 0
        self.ms = 0.0  # to find the hands in the last picture
        self.tracks = Tracks()
        self.process = None
        self.closed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        said = None
        while not self.closed.is_set():
            self.problem, self.name = "", ""
            try:
                self.process = subprocess.Popen(
                    self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, text=True)
                for line in self.process.stdout:
                    self._hear(json.loads(line))
                    if self.closed.is_set():
                        break
                if self.process.wait() < 0 and not self.problem:
                    self.problem = ("allow the camera in System Settings > Privacy & Security, "
                                    "for your terminal app")
            except (OSError, ValueError) as e:
                self.problem = f"{type(e).__name__}: {e}"
            self.controls.queue.extend(self.tracks.update([], math.inf))  # nobody's there now
            if self.closed.is_set():
                return
            self.name = ""
            self.problem = self.problem or "the camera stopped"
            if self.problem != said:
                said = self.problem
                print(f"vjam: hands: {said}", file=sys.stderr)
            self.closed.wait(self.retry)

    def _hear(self, message):
        if "camera" in message:
            self.name, self.problem = message["camera"], ""
            print(f"vjam: watching for hands with {self.name}")
        elif "hands" in message:
            self.pictures += 1
            self.ms, self.problem = message["ms"], ""
            self.controls.queue.extend(self.tracks.update(message["hands"], time.monotonic()))
        else:
            self.problem = message.get("problem") or message.get("status", "")

    @property
    def status(self) -> str:
        """For the presenter view."""
        seen = len(self.controls.in_view)
        return self.problem or ("Starting the camera" if not self.name else
                                f"{seen or 'No'} hand{'s' * (seen != 1)} in view")

    def close(self):
        self.closed.set()
        if self.process:
            try:
                self.process.stdin.close()  # asks it to stop
            except OSError:
                pass
            try:
                self.process.wait(1)
            except subprocess.TimeoutExpired:
                self.process.kill()


def watched(sheet) -> bool:
    """Whether a sketch uses hands."""
    return any(kind == "hand" for cue in sheet.cues for kind, *_ in cue.sources)


def check(name="", command=None, seconds=None):
    """Print what the camera makes of your hands, for trying it out in a dark room."""
    from .controls import Controls
    controls = Controls()
    camera, start = Camera(controls, name, command), time.monotonic()
    recent: list[tuple] = []  # (when, pictures so far, hands in view)
    print("Hold up one hand or both, then pinch, make a fist and move about. Ctrl+C to stop.")
    try:
        while seconds is None or time.monotonic() - start < seconds:
            time.sleep(0.1)
            controls.begin_frame()
            now = time.monotonic()
            recent = [r for r in recent if now - r[0] < 5] + [
                (now, camera.pictures, len(controls.in_view))]
            if camera.problem or not camera.name:
                line = camera.status
            else:
                span = max(now - recent[0][0], 0.1)
                fps = (camera.pictures - recent[0][1]) / span
                seen = sum(r[2] > 0 for r in recent) / len(recent)
                line = "   ".join(
                    f"{side}: x {v[0]:+.2f} y {v[1]:+.2f} near {v[2]:.1f} pinch {v[3]:.1f} "
                    f"open {v[4]:.1f}" for side in ("left", "right")
                    for v, here in [controls.hand(side)] if here) or "no hands"
                line = f"{fps:3.0f} pictures/s, {camera.ms:.0f} ms, seen {seen:4.0%} | {line}"
            print(f"\r{line[:150]:150}", end="", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        print()
        camera.close()
