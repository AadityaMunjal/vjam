"""Switching between scenes."""
from __future__ import annotations

from pathlib import Path

from .controls import to_trigger
from .nodes import Buffer, Node
from .signals import to_signal


class Scenes(Buffer):
    """Shows one of several nodes. Only what's on screen is drawn, so add as many as you like."""
    kind = "scenes"

    def __init__(self, table, fade, next, prev):
        if not isinstance(table, dict) or not table:
            raise TypeError('scenes() needs a dict, like {"1": noise(), "2": osc()}')
        for node in table.values():
            if not isinstance(node, Node):
                raise TypeError(f"a scene must be a node, got {type(node).__name__}")
        Node.__init__(self, inputs=[n.buffer() for n in table.values()])
        self.nodes = list(table.values())
        self.triggers = [to_trigger(k, "scene") for k in table]
        self.fade = to_signal(fade)
        self.next = None if next is None else to_trigger(next, "next scene", "next")
        self.prev = None if prev is None else to_trigger(prev, "previous scene", "previous")
        # Named by its keys, so a reload stays on the scene that was showing.
        self.name = ("scenes", *(x.name for x in self.triggers))
        self.current = self.previous = 0
        self.progress = 1.0  # 0 is all previous, 1 is all current

    def titles(self) -> list[str]:
        """What to call each scene in the presenter view."""
        return [n.title or _file_name(n) for n in self.nodes]

    def update(self, ctx):
        start = (0, 0, 1.0)

        def step(state):
            current, previous, mix = state
            count = len(self.inputs)
            current, previous = current % count, previous % count
            fade = self.fade.eval(ctx)
            mix = min(mix + ctx.dt / fade, 1.0) if fade > 0 else 1.0
            target = current
            for source, _ in ctx.controls.events:
                if source[:2] == ("scene", self.name):  # clicked in the presenter view
                    target = source[2] % count
                elif self.next is not None and self.next.matches(source):
                    target = (target + 1) % count
                elif self.prev is not None and self.prev.matches(source):
                    target = (target - 1) % count
                else:
                    target = next((i for i, x in enumerate(self.triggers) if x.matches(source)),
                                  target)
            if target != current:
                current, previous, mix = target, current, 0.0 if fade > 0 else 1.0
            return current, previous, mix
        self.current, self.previous, self.progress = ctx.controls.remember(
            self.name, ctx, start, step)


def _file_name(node) -> str:
    """The video or image a node is made from, if any."""
    from .media import Media
    while node.inputs:
        node = node.inputs[0]
    return Path(node.key[1]).stem if isinstance(node, Media) and node.key[0] in (
        "video", "image") and isinstance(node.key[1], str) else ""


def scenes(table, fade=0.0, next=None, prev=None) -> Scenes:
    """Switch between visuals with keys or pads.

    scenes({"1": clouds, "2": tunnel, key("3") | note(38): flash}, fade=0.5)

    `fade` is the crossfade in seconds. `next` and `prev` step through in order.
    """
    return Scenes(table, fade, next, prev)
