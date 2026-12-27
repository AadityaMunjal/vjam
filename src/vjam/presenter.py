"""The presenter window: what's on, what's next, and everything you can press.

It only reads the show's state. Clicking something here queues the same press as the real key.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field

from .cues import Sheet, matches
from .ui import UI

# Kept dark, since it glows in a dark booth. Red only ever means "the audience sees this".
BACKGROUND = (0.055, 0.055, 0.063, 1)
PANEL = (0.098, 0.098, 0.110, 1)
LINE = (0.20, 0.20, 0.22, 1)
TEXT = (0.91, 0.91, 0.89, 1)
DIM = (0.56, 0.56, 0.58, 1)
LIVE = (1.0, 0.27, 0.23, 1)
ON = (0.98, 0.76, 0.30, 1)
DARK = (0.06, 0.06, 0.07, 1)

PREVIEW_TIME = 0.002  # seconds per frame spent asking for pictures of hidden scenes
LOST = 3  # seconds that the place where a hand was lost stays marked
_SIGNS = {"left": "←", "right": "→", "up": "↑", "down": "↓", "enter": "⏎"}


@dataclass
class Status:
    """What the presenter shows besides the sketch itself."""
    title: str = ""
    time: float = 0.0
    fps: float = 0.0
    error: str | None = None
    sheet: Sheet = field(default_factory=Sheet)
    audio: object = None  # AudioLevels, or None if the sketch doesn't listen
    audio_name: str = ""
    midi: list[str] = field(default_factory=list)
    midi_last: tuple | None = None
    typing: bool = True  # whether one of our windows has the keyboard
    friends: tuple | None = None  # (how many are playing, the address to join at)
    hands: str = ""  # what the camera is up to, if the sketch uses it


class Presenter:
    def __init__(self, engine, controls, fmt):
        self.engine = engine
        self.controls = controls
        self.ui = UI(engine.device, fmt)
        self.spots: list[tuple] = []  # (x, y, w, h, press, drag), front to back
        self.pressed = None  # source being held down with the mouse
        self.dragging = None
        self.turn = 0
        self.seen: dict[str, float] = {}  # side -> when that hand was last in view

    # ---- pointer ----
    def pointer(self, kind, x, y):
        if kind == "pointer_down":
            for sx, sy, sw, sh, press, drag in self.spots:
                if sx <= x <= sx + sw and sy <= y <= sy + sh:
                    if drag:
                        self.dragging = (sx, sw, drag)
                        self._drag(x)
                    else:
                        self.pressed = press
                        self.controls.press(press)
                    return
        elif kind == "pointer_move" and self.dragging:
            self._drag(x)
        elif kind == "pointer_up":
            if self.pressed:
                self.controls.release(self.pressed)
            self.pressed = self.dragging = None

    def _drag(self, x):
        left, width, (channel, number) = self.dragging
        self.controls.knob(channel or 1, number, min(max((x - left) / width, 0.0), 1.0))

    # ---- drawing ----
    def draw(self, status: Status, target, width, height, ratio):
        self._refresh_previews()
        self.spots = []
        ui = self.ui
        ui.begin(width, height, ratio)
        edge = 20
        top = self._header(status, edge, width) + 14
        foot = 92
        bottom = height - foot - edge
        left = round((width - edge * 3) * 0.62)
        self._picture_and_scenes(status, edge, top, left, bottom - 16 - top)
        self._controls(status.sheet, edge * 2 + left, top, width - left - edge * 3,
                       bottom - 16 - top)
        self._footer(status, edge, bottom, width - edge * 2, foot)
        ui.end(target, BACKGROUND)

    def _header(self, s: Status, edge, width) -> float:
        ui = self.ui
        after = edge + ui.text(edge, 14, s.title, 15, TEXT, bold=True) + 24
        if s.friends:
            count, address = s.friends
            who = "Friends join at" if not count else (
                f"{count} friend{'s' * (count > 1)} playing. Others join at")
            ui.text(after, 15, f"{who} {address}", 13, ON if count else TEXT)
        clock = f"{int(s.time // 3600)}:{int(s.time // 60 % 60):02}:{int(s.time % 60):02}"
        w, h = self.engine.size
        ui.text(width - edge, 15, f"{clock}     {s.fps:.0f} fps     {w} × {h}", 13,
                DIM if s.fps > 45 else ON, align="right")
        if not s.error:
            return 38
        ui.rect(edge, 42, width - edge * 2, 30, ON, 5)
        ui.text(edge + 12, 49, f"Last save has an error, so the version before it is playing:  "
                f"{s.error}", 13, DARK, width=width - edge * 2 - 24)
        return 72

    def _scene_passes(self):
        return [(i, p.scenes) for i, p in enumerate(self.engine.program.graph.passes) if p.scenes]

    def _picture_and_scenes(self, s: Status, x, y, w, h):
        ui, engine = self.ui, self.engine
        aspect = engine.size[0] / engine.size[1]
        groups = self._scene_passes()
        count = sum(len(s.nodes) for _, s in groups)

        # Give the scenes a row or more underneath, and the live picture the rest.
        gap, caption = 12, 26
        columns = min(max(count, 3), 5 if count <= 5 else 6)
        cell = (w - gap * (columns - 1)) / columns
        rows = sum(math.ceil(len(s.nodes) / columns) for _, s in groups)
        row = cell / aspect + caption + gap
        room = rows * row if groups else 0
        if room > h * 0.6:  # many scenes: shrink them to fit
            row = h * 0.6 / rows
            cell = max((row - caption - gap) * aspect, 24)
        big_h = min(h - min(room, h * 0.6) - (14 if groups else 0), w / aspect)
        big_w = big_h * aspect
        left = x + (w - big_w) / 2
        ui.picture(engine.picture(), left, y, big_w, big_h, 4)
        ui.rect(left, y, big_w, big_h, LIVE, 4, outline=2)
        ui.rect(left + 10, y + 10, ui.measure("LIVE", 12, bold=True) + 16, 22, LIVE, 4)
        ui.text(left + 18, y + 14, "LIVE", 12, (1, 1, 1, 1), bold=True)
        if s.hands:
            self._hands(s.time, left, y, big_w, big_h)

        y += big_h + 14
        for index, scenes in groups:
            titles = scenes.titles()
            for n in range(len(scenes.nodes)):
                cx = x + n % columns * (cell + gap)
                cy = y + n // columns * row
                self._scene(index, scenes, n, titles[n], cx, cy, cell, cell / aspect)
            y += math.ceil(len(scenes.nodes) / columns) * row

    def _hands(self, now, x, y, w, h):
        """Rings over the picture where your hands are. The audience doesn't see them.

        They grow as you come closer and fill up as you pinch. A lost hand leaves a fading ring,
        so you can tell whether it left the edge or just wasn't seen.
        """
        ui, c = self.ui, self.controls
        for side, (hx, hy, near, pinch, _) in c.hands.items():
            here = side in c.in_view
            if here:
                self.seen[side] = now
            strength = 1.0 if here else 0.6 * (1 - (now - self.seen.get(side, -LOST)) / LOST)
            if strength <= 0:
                continue
            r = h * (0.03 + 0.04 * near)
            cx = min(max(x + w * (hx + 1) / 2, x + r + 4), x + w - r - 4)
            cy = min(max(y + h * (1 - hy) / 2, y + r + 4), y + h - r - 4)

            def ring(r, color, **how):
                ui.rect(cx - r, cy - r, r * 2, r * 2, (*color[:3], strength), r, **how)
            ring(r + 2, DARK, outline=6)  # so that it shows on bright pictures too
            if here and pinch > 0.05:
                ring(r * pinch, ON)
            ring(r, TEXT, outline=2)
            if here:
                above = cy + r + 24 > y + h
                ty, wide = cy - r - 24 if above else cy + r + 5, ui.measure(side, 12) + 12
                ui.rect(cx - wide / 2, ty, wide, 19, (*DARK[:3], 0.75), 4)
                ui.text(cx, ty + 2, side, 12, TEXT, align="center")

    def _scene(self, index, scenes, n, title, x, y, w, h):
        ui = self.ui
        ui.rect(x, y, w, h, PANEL, 4)
        ui.picture(self.engine.scene_view(index, n), x, y, w, h, 4)
        live = n == scenes.current
        leaving = n == scenes.previous and scenes.progress < 1
        if live or leaving:
            strength = scenes.progress if live else 1 - scenes.progress
            ui.rect(x - 2, y - 2, w + 4, h + 4, (*LIVE[:3], 0.25 + 0.75 * strength), 6, outline=3)
        at = x
        labels = [o.label for o in scenes.triggers[n].origins]
        for label in labels[:1]:
            at += self._cap(at, y + h + 5, label, live) + 7
        ui.text(at, y + h + 7, title or f"scene {n + 1}", 12, TEXT if live else DIM,
                width=max(x + w - at, 10))
        self.spots.append((x, y, w, h + 24, ("scene", scenes.name, n), None))

    def _cap(self, x, y, label, lit=False) -> float:
        """A key cap. Returns its width."""
        words, width = _key_text(label), self._cap_width(label)
        self.ui.rect(x, y, width, 19, TEXT if lit else LINE, 4)
        self.ui.text(x + width / 2, y + 2, words, 12, DARK if lit else TEXT, align="center")
        return width

    def _cap_width(self, label) -> float:
        return max(self.ui.measure(_key_text(label), 12) + 12, 20)

    def _controls(self, sheet: Sheet, x, y, w, h):
        ui = self.ui
        keys = [c for c in sheet.cues if not c.is_knob]
        knobs = [c for c in sheet.cues if c.is_knob]
        ui.rect(x, y, w, h, PANEL, 6)
        x, y, w, h = x + 14, y + 12, w - 28, h - 24
        if not sheet.cues:
            ui.text(x, y, "This sketch has no controls yet.", 13, DIM)
            ui.text(x, y + 20, 'Add one with key("q"), note(36) or cc(21).', 13, DIM, width=w)
            return
        total = len(sheet.cues) + (1 if keys and knobs else 0)
        step = min(28, max(h / total, 21))
        fit = max(int(h // step), 1)
        shown = 0
        widest = max(sum(self._cap_width(k) + 4 for k in c.keys) for c in sheet.cues)
        names_at = min(widest + 10, w * 0.45)
        for group in (keys, knobs):
            if group is knobs and keys and knobs:
                y += step * 0.5
            for cue in group:
                if shown >= fit - (total > fit):
                    ui.text(x, y + 3, f"and {len(sheet.cues) - shown} more: "
                            "make this window taller", 12, DIM)
                    return
                self._cue(cue, x, y, w, step, names_at)
                y += step
                shown += 1

    def _cue(self, cue, x, y, w, step, names_at):
        ui, c = self.ui, self.controls
        words, value, lit = cue.status(c)
        at = x
        for label in cue.keys:
            at += self._cap(at, y, label, cue.pressed(c)) + 4
        names = max(x + names_at, at + 6)
        status_at = x + w
        if cue.is_knob:
            bar = w * 0.36
            ui.rect(status_at - bar, y + 6, bar, 8, LINE, 4)
            ui.rect(status_at - bar, y + 6, max(bar * value, 8), 8, ON, 4)
            _, channel, number = cue.sources[0]
            self.spots.append((status_at - bar, y, bar, step, None, (channel, number)))
            length = bar
        else:
            length = 0
            if value is not None:
                length = ui.text(status_at, y + 1, f"{value:g}", 13, TEXT, bold=True,
                                 align="right") + 10
            length += ui.text(status_at - length, y + 2, words, 12, ON if lit else DIM,
                              align="right")
            kind, channel, name = cue.sources[0]
            source = (kind, name) if kind == "key" and channel in (None, 1) else (
                kind, channel or 1, name)
            if not cue.is_hand:
                self.spots.append((x - 6, y - 3, w + 12, step, source, None))
        ui.text(names, y + 1, cue.what or "unnamed", 13, TEXT if lit or not cue.is_knob
                else DIM, width=max(status_at - length - 12 - names, 20))

    def _footer(self, s: Status, x, y, w, h):
        third = (w - 32) / 3
        self._panel(x, y, third, h, "Sound")
        self._sound(s, x + 14, y + 34, third - 28, h - 46)
        self._panel(x + third + 16, y, third, h, "MIDI")
        self._midi(s, x + third + 30, y + 34, third - 28)
        self._panel(x + (third + 16) * 2, y, third, h, "Tempo and keyboard")
        self._tempo(s, x + (third + 16) * 2 + 14, y + 34, third - 28)

    def _panel(self, x, y, w, h, title):
        self.ui.rect(x, y, w, h, PANEL, 6)
        self.ui.text(x + 14, y + 10, title, 12, DIM)

    def _sound(self, s, x, y, w, h):
        ui = self.ui
        if s.audio is None:
            ui.text(x, y, "This sketch doesn't listen to sound.", 13, DIM, width=w)
            return
        ui.text(x + w, y - 24, s.audio_name or "No input: levels stay at 0", 12,
                DIM if s.audio_name else ON, align="right", width=w * 0.75)
        a, spectrum = s.audio, w * 0.5
        for i, v in enumerate(a.spectrum[::2]):
            bar = max(float(v) * h, 1)
            ui.rect(x + i * spectrum / 32, y + h - bar, spectrum / 32 - 1.5, bar, DIM)
        for i, name in enumerate(("bass", "mid", "high", "beat")):
            step = w * 0.46 / 4
            at = x + w * 0.56 + i * step
            bar = max(float(getattr(a, name)) * (h - 18), 1)
            ui.rect(at, y + h - 18 - bar, step - 8, bar, ON if name == "beat" else TEXT, 2)
            ui.text(at, y + h - 14, name, 11, DIM)

    def _midi(self, s, x, y, w):
        ui = self.ui
        if not s.midi:
            ui.text(x, y, "No controller connected. Plug one in any time.", 13, DIM, width=w)
            return
        ui.rect(x, y + 5, 7, 7, ON, 3.5)
        ui.text(x + 14, y, ", ".join(s.midi), 13, TEXT, width=w - 14)
        if s.midi_last:
            source, value, when = s.midi_last
            known = any(matches(mine, source) for c in s.sheet.cues for mine in c.sources) or any(
                t.matches(source) for _, scenes in self._scene_passes() for t in scenes.triggers)
            recent = time.monotonic() - when < 0.4
            kind, channel, number = source
            ui.text(x + 14, y + 21, f"{kind}({number})   channel {channel}   {value:.2f}"
                    + ("" if known else "   not used in this sketch"), 12,
                    ON if recent else DIM, width=w - 14)

    def _tempo(self, s, x, y, w):
        ui = self.ui
        if s.sheet.tempos:
            beats, bpm, *_ = self.controls.memory.get(s.sheet.tempos[0], ((0, 0),))[0]
            length = ui.text(x, y - 2, f"{bpm:.1f} bpm", 16, TEXT, bold=True)
            for i in range(4):
                on = int(beats) % 4 == i
                glow = (1 - beats % 1) if on else 0
                color = tuple(a + (b - a) * glow for a, b in zip(LINE, ON))
                ui.rect(x + length + 16 + i * 18, y + 2, 12, 12, color, 6)
        else:
            ui.text(x, y, "No tempo() in this sketch.", 13, DIM, width=w)
        ui.text(x, y + 23, "Keys are live in both windows." if s.typing else
                "Click either window to play with the keyboard.", 12,
                DIM if s.typing else ON, width=w)
        if s.hands:
            ui.text(x, y + 40, s.hands, 12, DIM if "in view" in s.hands else ON, width=w)

    # ---- previews ----
    def _refresh_previews(self):
        """Redraw hidden scenes in turn, for as long as the time allows."""
        engine, hidden = self.engine, []
        showing = engine.program.visible()
        for i, _ in self._scene_passes():
            hidden += [r[1] for r in engine.program.graph.passes[i].reads if r[1] not in showing]
        start = time.perf_counter()
        for _ in hidden:
            self.turn += 1
            engine.draw_previews([hidden[self.turn % len(hidden)]])
            if time.perf_counter() - start > PREVIEW_TIME:
                break


def _key_text(label) -> str:
    if player := re.fullmatch(r"p(\d+) (.+)", label):
        return f"P{player[1]} {_key_text(player[2])}"
    parts = label.split("+") if len(label) > 1 else [label]
    parts = ["⇧" if p == "shift" else _SIGNS.get(p, p) for p in parts]
    return "".join(p.upper() if len(p) == 1 else p for p in parts)
