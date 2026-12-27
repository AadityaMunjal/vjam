"""Works out what every key, pad and knob in a sketch does, by reading the sketch."""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from .controls import Origin, channel_of, declared, tempos, used

# Calls that shape a control rather than being the thing it controls.
_SHAPING = {"key", "note", "cc", "hit", "toggle", "rise", "counter", "radio", "range", "smooth",
            "clamp", "equals", "drag", "integrate", "rand", "sin", "cos", "lfo", "abs", "int", "float",
            "out"}


@dataclass
class Cue:
    """One line on the sheet: these keys do this."""
    keys: list[str]
    sources: list[tuple]  # (kind, channel or None, name)
    what: str
    action: str
    state: tuple | None = None  # where to look up whether it's on
    start: float = 0.0  # knobs only

    @property
    def is_knob(self):
        return self.sources[0][0] == "cc"

    @property
    def is_hand(self):
        return self.sources[0][0] == "hand"

    def pressed(self, controls) -> bool:
        if self.is_hand:
            which, seen = self.sources[0][1], controls.in_view
            return len(seen) == 2 if which == "both" else which in seen or not which and bool(seen)
        return any(matches(mine, held) for mine in self.sources for held in controls.held)

    def value(self, controls):
        """A knob's position, a counter's number, or whether it's switched on. Else None."""
        if self.is_knob:
            _, channel, number = self.sources[0]
            return controls.cc.get((channel, number), self.start)
        if self.state is None:
            return None
        name, index = self.state
        value = controls.memory.get(name, (None,))[0]
        if name[0] == "toggle":
            return bool(value)
        if name[0] == "keep":
            return len(value.layers) if value else 0
        if name[0] == "drag":
            return round(value[0], 2) if value else None
        return value == index if name[0] == "radio" else value

    def status(self, controls) -> tuple:
        """What to say about it: (words, a number or None, whether it's lit)."""
        value = self.value(controls)
        if value is None or isinstance(value, bool):
            return "on" if value else self.action, None, bool(value) or self.pressed(controls)
        if self.state and self.state[0][0] == "keep":
            return ("hold to clear", value, True) if value else (
                self.action, None, self.pressed(controls))
        return self.action, value, self.pressed(controls)


def matches(declared_source, pressed) -> bool:
    """Whether a pressed key or note is this control. See Controls.held for how those look."""
    kind, channel, name = declared_source
    return pressed[0] == kind and pressed[-1] == name and channel in (None, channel_of(pressed))


@dataclass
class Sheet:
    cues: list[Cue] = field(default_factory=list)
    tempos: list[tuple] = field(default_factory=list)  # names to look up in controls.memory


def build_sheet() -> Sheet:
    """Describe the sketch that was just loaded."""
    reader = _Reader()
    rows = [(u.origins, u.action, u.state) for u in used if u.action]
    busy = {id(o) for u in used for o in u.origins}
    # key("q") | note(38) is one control with two ways to press it.
    rows += [([x for x in o.joined if id(x) not in busy],
              "knob" if o.source[0] == "cc" else "hold", None)
             for o in declared if id(o) not in busy]
    rows.sort(key=lambda row: declared.index(row[0][0]))
    cues: dict = {}
    for origins, action, state in rows:
        what = origins[0].title or reader.describe(origins[0])
        # Each key is a button to press, but both hands doing the same thing can share a row.
        sources = tuple(o.source for o in origins if o.source[0] != "hand")
        group = (what, action, state, origins[0].path, origins[0].line, sources)
        if action == "knob":
            group = id(origins[0])
        cue = cues.setdefault(group, Cue([], [], what, action, state))
        for o in origins:
            if o.source not in cue.sources:
                cue.keys.append(o.label)
                cue.sources.append(o.source)
                cue.start = o.start
    return Sheet(list(cues.values()), list(tempos))


class _Reader:
    """Finds where a control sits in the code: film(key("9").toggle()) is "film"."""

    def __init__(self):
        self.files: dict = {}

    def describe(self, origin: Origin) -> str:
        try:
            tree, parents = self._parse(origin.path)
        except (OSError, SyntaxError, ValueError):
            return ""
        nodes = [n for n in ast.walk(tree) if isinstance(n, ast.expr)]
        spot = next((n for n in nodes if (n.lineno, n.end_lineno, n.col_offset, n.end_col_offset)
                     == origin.position), None)
        spot = spot or next((n for n in nodes if isinstance(n, ast.Call)
                             and n.lineno == origin.line), None)
        if spot is None:
            return ""
        return ", ".join(self._climb(spot, tree, parents, set())[:3]).replace("_", " ")

    def _parse(self, path):
        if path not in self.files:
            tree = ast.parse(Path(path).read_text(encoding="utf-8"))
            self.files[path] = tree, {child: node for node in ast.walk(tree)
                                      for child in ast.iter_child_nodes(node)}
        return self.files[path]

    def _climb(self, node, tree, parents, seen) -> list[str]:
        if isinstance(node, ast.Call) and _called(node) not in _SHAPING:
            return [_called(node)]
        while node in parents:
            child, node = node, parents[node]
            if isinstance(node, ast.Call) and child is not node.func:
                if _called(node) not in _SHAPING:
                    return [_called(node)]
            elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if len(name) > 2 or name in seen:
                    return [name]
                # A name like `q` says nothing, so say where it goes instead.
                seen.add(name)
                uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
                        and n.id == name and isinstance(n.ctx, ast.Load)]
                uses.sort(key=lambda n: (n.lineno, n.col_offset))
                places = [place for n in uses for place in self._climb(n, tree, parents, seen)]
                return list(dict.fromkeys(places)) or [name]
        return []


def _called(call) -> str:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
