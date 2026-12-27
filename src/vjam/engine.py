"""Runs compiled graphs on the GPU."""
from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field

import numpy as np
import wgpu

from .audio import AudioLevels
from .compiler import PARAM_OFFSET, UNIFORM_VEC4S, Graph, Pass, compile_graph
from .controls import Controls
from .landing import Landing
from .signals import Phase, Signal, carry_on

FORMAT = "rgba16float"
PREVIEW_HEIGHT = 216
MAX_LAYERS = 3  # versions drawn at once, when saving faster than they can land

BLIT = """
@group(0) @binding(0) var tex: texture_2d<f32>;
@group(0) @binding(1) var samp: sampler;
struct V { @builtin(position) pos: vec4f, @location(0) uv: vec2f }
@vertex fn vs(@builtin(vertex_index) i: u32) -> V {
    let q = vec2f(f32(i & 1u) * 2.0, f32(i >> 1u) * 2.0);
    return V(vec4f(q * 2.0 - 1.0, 0.0, 1.0), vec2f(q.x, 1.0 - q.y));
}
@fragment fn fs(v: V) -> @location(0) vec4f {
    return vec4f(clamp(textureSampleLevel(tex, samp, v.uv, 0.0).rgb, vec3f(0.0), vec3f(1.0)), 1.0);
}
"""


@dataclass
class Frame:
    """What signals can see while being evaluated."""
    time: float = 0.0
    dt: float = 1 / 60
    frame: int = 0
    mouse: tuple = (0.0, 0.0, 0.0)
    audio: AudioLevels = field(default_factory=AudioLevels)
    controls: Controls = field(default_factory=Controls)
    offline: bool = False  # rendering to a file: wait for video instead of dropping frames


class MediaSlot:
    """A player and the texture it fills."""

    def __init__(self, node, player):
        self.key, self.look = node.key, node.look
        self.player = player
        self.texture = self.view = None


class Program:
    """A compiled graph: pipelines ready to draw. Raises if any shader is invalid."""

    def __init__(self, engine: "Engine", root):
        self.graph: Graph = compile_graph(root)
        self.steps = [engine.pipeline(p) for p in self.graph.passes]
        self.values = [0.0 if isinstance(v, Signal) else float(v) for v in self.graph.params]
        self.signals = [(i, v) for i, v in enumerate(self.graph.params) if isinstance(v, Signal)]
        self.media: list[MediaSlot] = []  # one per graph.media
        self.phases: list[Phase] = []  # everything that moves
        self.arriving: Landing | None = None  # fades in over the versions in Engine.leaving
        self.glide: tuple[Program, Landing] | None = None  # from a version with other numbers
        self.eased: set[int] = set()  # parameters that get there by themselves in a glide
        self.surface: Surface | None = None  # what's on screen
        self.previews: Surface | None = None  # small copies of hidden scenes
        self.warned: set[str] = set()

    def update(self, frame: Frame):
        for p in self.graph.passes:
            if p.scenes:
                p.scenes.update(frame)
        for i, s in self.signals:
            try:
                self.values[i] = s.eval(frame)
            except Exception as e:  # a bad signal holds its last value; the show goes on
                self.warn(f"signal error, holding last value: {type(e).__name__}: {e}")
        if self.glide:
            before, landing = self.glide
            # After this version, so that where they share a tempo or counter, the new rules win.
            before.update(frame)
            if landing.step(frame) >= 1:
                self.glide = None

    def current(self) -> list[float]:
        """The value of each parameter, on its way from the version before if need be."""
        if not self.glide:
            return self.values
        before, landing = self.glide
        return [b if i in self.eased else a + (b - a) * landing.progress
                for i, (a, b) in enumerate(zip(before.current(), self.values))]

    def shape(self) -> tuple:
        """Everything but the numbers. If this matches, one version can glide into another."""
        return ([(p.source, p.reads, p.feedback, p.scenes and p.scenes.name)
                 for p in self.graph.passes], [(m.key, m.look) for m in self.graph.media])

    def warn(self, message):
        if message not in self.warned:
            self.warned.add(message)
            print(f"vjam: {message}", file=sys.stderr)

    def bound(self, i):
        """What pass i actually samples this frame."""
        p = self.graph.passes[i]
        if not p.scenes:
            return p.reads
        current = p.reads[p.scenes.current]
        return [current, p.reads[p.scenes.previous] if p.scenes.progress < 1 else current]

    def visible(self, top=None) -> set[int]:
        """Passes needed to draw pass `top`, or the final picture. Hidden scenes cost nothing."""
        found, todo = set(), [len(self.steps) - 1 if top is None else top]
        while todo:
            i = todo.pop()
            if i not in found:
                found.add(i)
                todo += [j for kind, j in self.bound(i) if kind == "pass"]
        return found


class Surface:
    """The textures a graph draws into, at one size."""

    def __init__(self, engine, graph, size, uniforms, previous=None, share=False):
        self.size = size
        self.uniforms = uniforms
        self.groups: dict = {}
        self.textures: list[list] = []  # one per pass, or two for feedback
        self.latest = [0] * len(graph.passes)  # which of the two was drawn last
        self.drawn: dict[int, int] = {}  # pass -> the last frame it was drawn in
        # Carry trails over a reload, so saving the file doesn't blank the screen. If the old
        # version is still being drawn (`share`), each needs its own.
        kept = previous.feedback_state if previous and previous.size == size else []
        self._feedback_passes = [i for i, p in enumerate(graph.passes) if p.feedback]
        for i, p in enumerate(graph.passes):
            if p.feedback and kept:
                pair, self.latest[i], self.drawn[i] = kept.pop(0)
                pair = [engine._copy_of(view) for view in pair] if share else pair
            else:
                pair = [engine._texture(self._pass_size(p)) for _ in range(1 + p.feedback)]
            self.textures.append(pair)

    @property
    def feedback_state(self):
        return [(self.textures[i], self.latest[i], self.drawn.get(i, -9))
                for i in self._feedback_passes]

    def _pass_size(self, p):
        w, h = self.size
        # Rounds halves up, unlike round(). Keep in step with the shader in compiler.py.
        return (max(int(w / h * p.height + 0.5), 1), p.height) if p.height else self.size

    def view(self, i):
        return self.textures[i][self.latest[i]]


class Engine:
    def __init__(self, device=None):
        if device is None:
            adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
            device = adapter.request_device_sync()
        self.device = device
        self.sampler = device.create_sampler(mag_filter="linear", min_filter="linear",
                                             address_mode_u="mirror-repeat",
                                             address_mode_v="mirror-repeat")
        self.uniforms, self.preview_uniforms = (
            device.create_buffer(size=UNIFORM_VEC4S * 16, usage=wgpu.BufferUsage.UNIFORM
                                 | wgpu.BufferUsage.COPY_DST) for _ in range(2))
        self.previewing = False  # keep small pictures of hidden scenes up to date
        self.data = np.zeros(UNIFORM_VEC4S * 4, np.float32)
        self.pipelines: dict[str, tuple] = {}
        self.blits: dict[str, object] = {}
        self.program: Program | None = None
        self.leaving: list[Program] = []  # older versions still on screen, oldest first
        self.size = (1280, 720)
        self.black = self._texture((1, 1))  # new textures start out black
        self.mixed = None  # for picture()

    # ---- building ----
    def missing(self, root) -> list[Pass]:
        """What pipeline() would have to compile for a graph, at around 0.1 s each."""
        return [p for p in compile_graph(root).passes if p.source not in self.pipelines]

    def pipeline(self, p: Pass):
        """The compiled shader for a pass. Safe to call on another thread, to have it ready."""
        # Keyed by source, so reloading a sketch only recompiles the shaders that changed.
        source, n_textures = p.source, 2 if p.scenes else len(p.reads)
        if source not in self.pipelines:
            stage = wgpu.ShaderStage.FRAGMENT
            entries = [{"binding": 0, "visibility": stage, "buffer": {"type": "uniform"}},
                       {"binding": 1, "visibility": stage, "sampler": {"type": "filtering"}}]
            entries += [{"binding": i + 2, "visibility": stage, "texture": {}}
                        for i in range(n_textures)]
            layout = self.device.create_bind_group_layout(entries=entries)
            self.pipelines[source] = (self._make(source, layout, FORMAT), layout)
        return self.pipelines[source]

    def _make(self, source, layout, fmt, **blend):
        module = self.device.create_shader_module(code=source)
        return self.device.create_render_pipeline(
            layout=self.device.create_pipeline_layout(bind_group_layouts=[layout]),
            vertex={"module": module, "entry_point": "vs"},
            fragment={"module": module, "entry_point": "fs", "targets": [{"format": fmt, **blend}]},
            primitive={"topology": "triangle-list"})

    def load(self, root, phases=(), landing=None):
        """Swap in a new graph. If it fails to compile, the current one is untouched.

        `phases` is everything that moves in it, to carry on from the current graph's.
        With a `landing`, the current one stays until the new one has taken over.
        """
        new, now = Program(self, root), self.program
        new.phases = list(phases)
        gliding = landing and now and new.shape() == now.shape()
        carry_on(now.phases if now else [], new.phases, landing if gliding else None)
        leaving = []
        if gliding:
            new.glide, new.arriving, leaving = (now, landing), now.arriving, self.leaving
            new.eased = {i for i, (a, b) in enumerate(zip(now.graph.params, new.graph.params))
                         if isinstance(b, Phase) and b.easing and b.easing[0] is a}
        elif landing and now:
            new.arriving, leaving = landing, [*self.leaving, now][1 - MAX_LAYERS:]
        old = self._slots()
        reused = []
        try:
            for node in new.graph.media:
                slot = next((s for s in old if s.key == node.key
                             and (not leaving or s.look == node.look)), None)
                if slot:
                    old.remove(slot)
                    reused.append(slot)
                else:
                    slot = MediaSlot(node, node.player())
                new.media.append(slot)
        except Exception:
            for slot in new.media:
                if slot not in reused:
                    slot.player.close()
            raise
        if gliding:  # the same textures will do, and a run of quick edits would add up
            new.surface, now.surface = now.surface, None
        else:
            new.surface = Surface(self, new.graph, self.size, self.uniforms, now and now.surface,
                                  share=now in leaving)
        self.program, self.leaving = new, leaving
        if now:
            now.previews = None
        for slot, node in zip(new.media, new.graph.media):
            slot.look = node.look
        for slot in set(old) - set(self._slots()):
            slot.player.close()
        self.pipelines = {p.source: self.pipelines[p.source] for p in new.graph.passes}

    def _slots(self) -> list[MediaSlot]:
        """Every player in use, the newest version's first."""
        newest_first = [self.program, *reversed(self.leaving)] if self.program else []
        return list(dict.fromkeys(slot for p in newest_first for slot in p.media))

    def _texture(self, size=None):
        return self.device.create_texture(
            size=(*(size or self.size), 1), format=FORMAT,
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.TEXTURE_BINDING
            | wgpu.TextureUsage.COPY_SRC | wgpu.TextureUsage.COPY_DST,
        ).create_view()

    def _copy_of(self, view):
        source, new = view.texture, self._texture(view.texture.size[:2])
        encoder = self.device.create_command_encoder()
        encoder.copy_texture_to_texture({"texture": source}, {"texture": new.texture}, source.size)
        self.device.queue.submit([encoder.finish()])
        return new

    def resize(self, width, height):
        limit = self.device.limits["max-texture-dimension-2d"]
        self.size = (min(max(int(width), 1), limit), min(max(int(height), 1), limit))

    # ---- drawing ----
    def _update_media(self, frame, layers):
        todo: dict = {}  # each player once, however many versions show it
        for prog in layers:
            shown = {j for i in prog.visible() for kind, j in prog.bound(i) if kind == "media"}
            for i, (node, slot) in enumerate(zip(prog.graph.media, prog.media)):
                todo[slot] = prog, node, i in shown or slot in todo and todo[slot][2]
        for slot, (prog, node, shown) in todo.items():
            # A preview of a hidden video shows the frame it's paused on.
            preview = (self.previewing and prog is self.program
                       and (slot.view is None or node.key[0] != "video"))
            try:
                pixels = slot.player.update(node, frame, self.size, shown or preview)
            except Exception as e:
                prog.warn(f"{node.key[0]}: {type(e).__name__}: {e}")
                continue
            if pixels is None:
                continue
            h, w = pixels.shape[:2]
            channels = 1 if pixels.ndim == 2 else 4
            if slot.texture is None or slot.texture.size[:2] != (w, h):
                slot.texture = self.device.create_texture(
                    size=(w, h, 1), format="r8unorm" if channels == 1 else "rgba8unorm",
                    usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST)
                slot.view = slot.texture.create_view()
                for surface in filter(None, (s for p in layers for s in (p.surface, p.previews))):
                    surface.groups = {}
            self.device.queue.write_texture(
                {"texture": slot.texture}, np.ascontiguousarray(pixels),
                {"bytes_per_row": w * channels, "rows_per_image": h}, (w, h, 1))

    def _upload(self, frame: Frame, prog):
        d, a = self.data, frame.audio
        d[:8] = (*self.size, frame.time, frame.frame, *frame.mouse, 0)
        d[8:72] = a.spectrum
        d[72:200] = a.waveform
        values = prog.current()
        d[PARAM_OFFSET * 4:PARAM_OFFSET * 4 + len(values)] = np.clip(values, -1e30, 1e30)
        self.device.queue.write_buffer(self.uniforms, 0, d)

    def _draw(self, encoder, view, pipeline, group):
        rp = encoder.begin_render_pass(color_attachments=[
            {"view": view, "load_op": "clear", "store_op": "store", "clear_value": (0, 0, 0, 1)}])
        rp.set_pipeline(pipeline)
        rp.set_bind_group(0, group)
        rp.draw(3)
        rp.end()

    def draw(self, frame: Frame, target=None, target_format=None):
        """Render one frame, and copy it to a texture view if one is given."""
        for prog in [self.program, *reversed(self.leaving)]:  # newest first, as in update()
            if prog.surface.size != self.size:
                prog.surface = Surface(self, prog.graph, self.size, self.uniforms)
            prog.update(frame)
            if prog.arriving and prog.arriving.step(frame) >= 1:
                prog.arriving = None
        self._drop_landed()
        layers = [*self.leaving, self.program]
        self._update_media(frame, layers)
        for prog in layers:
            self._upload(frame, prog)
            encoder = self.device.create_command_encoder()
            self._run(encoder, prog, prog.surface, prog.visible(), frame.frame)
            if target is not None and prog is self.program:
                self._copy(encoder, target, target_format)
            # One at a time, since they take turns with the uniforms.
            self.device.queue.submit([encoder.finish()])

    def _drop_landed(self):
        """Let go of the versions that a newer one now covers completely."""
        layers = [*self.leaving, self.program]
        covered = max((i for i, p in enumerate(layers) if not p.arriving), default=0)
        if covered:
            before, self.leaving = self._slots(), layers[covered:-1]
            for slot in set(before) - set(self._slots()):
                # Closing a video waits for its decoder, and this is right on the beat.
                threading.Thread(target=slot.player.close, daemon=True).start()

    def _run(self, encoder, prog, surface, wanted, frame=None):
        """Draw some passes. Without a frame number, old trails are never thrown away."""
        before = list(surface.latest)

        def resolve(kind, i):
            if kind == "media":
                return kind, i, 0
            if kind == "pass":
                return kind, i, surface.latest[i]
            # A scene coming back on screen shouldn't show trails from its last visit.
            if frame is not None and frame - surface.drawn.get(i, -9) > 1:
                return "none", 0, 0
            return kind, i, before[i]

        def view(kind, i, which):
            if kind == "none":
                return self.black
            if kind == "media":
                return prog.media[i].view or self.black
            return surface.textures[i][which]

        for i in sorted(wanted):
            pipeline, layout = prog.steps[i]
            write = (before[i] + 1) % len(surface.textures[i])
            reads = tuple(resolve(*r) for r in prog.bound(i))
            key = (i, reads)
            if key not in surface.groups:
                entries = [{"binding": 0, "resource": {"buffer": surface.uniforms}},
                           {"binding": 1, "resource": self.sampler}]
                entries += [{"binding": j + 2, "resource": view(*r)} for j, r in enumerate(reads)]
                surface.groups[key] = self.device.create_bind_group(layout=layout, entries=entries)
            self._draw(encoder, surface.textures[i][write], pipeline, surface.groups[key])
            surface.latest[i] = write
        if frame is not None:
            surface.drawn.update(dict.fromkeys(wanted, frame))

    def _copy(self, encoder, target, fmt):
        """Draw the final picture: each version that's arriving, faded in over the ones before."""
        pipeline, layout = self._blit(fmt)
        rp = encoder.begin_render_pass(color_attachments=[
            {"view": target, "load_op": "clear", "store_op": "store", "clear_value": (0, 0, 0, 1)}])
        rp.set_pipeline(pipeline)
        for i, prog in enumerate([*self.leaving, self.program]):
            surface, last = prog.surface, len(prog.steps) - 1
            key = ("blit", surface.latest[last])
            if key not in surface.groups:
                surface.groups[key] = self.device.create_bind_group(layout=layout, entries=[
                    {"binding": 0, "resource": surface.view(last)},
                    {"binding": 1, "resource": self.sampler}])
            rp.set_bind_group(0, surface.groups[key])
            rp.set_blend_constant((prog.arriving.progress if i else 1.0,) * 4)
            rp.draw(3)
        rp.end()

    def picture(self):
        """What the audience sees, as a texture."""
        if not self.leaving:
            return self.program.surface.view(-1)
        if self.mixed is None or self.mixed.size[:2] != self.size:
            self.mixed = self._texture()
        encoder = self.device.create_command_encoder()
        self._copy(encoder, self.mixed, FORMAT)
        self.device.queue.submit([encoder.finish()])
        return self.mixed

    # ---- previews ----
    def draw_previews(self, tops):
        """Draw small pictures of hidden passes, using the values from the last frame."""
        prog = self.program
        w, h = self.size
        size = (max(round(w / h * PREVIEW_HEIGHT), 1), PREVIEW_HEIGHT)
        if prog.previews is None or prog.previews.size != size:
            prog.previews = Surface(self, prog.graph, size, self.preview_uniforms)
        data = self.data.copy()
        data[:2] = size
        self.device.queue.write_buffer(self.preview_uniforms, 0, data)
        encoder = self.device.create_command_encoder()
        wanted = set().union(*(prog.visible(i) for i in tops))
        self._run(encoder, prog, prog.previews, wanted)
        self.device.queue.submit([encoder.finish()])

    def scene_view(self, scenes_pass, n):
        """The best picture there is of scene `n`: the real one if it's showing."""
        prog = self.program
        index = prog.graph.passes[scenes_pass].reads[n][1]
        if index in prog.visible():
            return prog.surface.view(index)
        return prog.previews.view(index) if prog.previews else self.black

    def _blit(self, fmt):
        if fmt not in self.blits:
            stage = wgpu.ShaderStage.FRAGMENT
            layout = self.device.create_bind_group_layout(entries=[
                {"binding": 0, "visibility": stage, "texture": {}},
                {"binding": 1, "visibility": stage, "sampler": {"type": "filtering"}}])
            fade = {"src_factor": "constant", "dst_factor": "one-minus-constant"}
            self.blits[fmt] = (self._make(BLIT, layout, fmt, blend={"color": fade, "alpha": fade}),
                               layout)
        return self.blits[fmt]

    def close(self):
        for slot in self._slots():
            slot.player.close()

    def read(self, frame: Frame) -> np.ndarray:
        """Render one frame and return it as a (height, width, 4) uint8 array."""
        self.draw(frame)
        return self.capture()

    def capture(self) -> np.ndarray:
        """The frame that was last drawn."""
        return self.develop(self.photo(self.program.surface.size))

    def photo(self, size):
        """What the audience sees now, as a texture that nothing else will draw into."""
        tex = self.device.create_texture(
            size=(*size, 1), format="rgba8unorm",
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC)
        encoder = self.device.create_command_encoder()
        self._copy(encoder, tex.create_view(), "rgba8unorm")
        self.device.queue.submit([encoder.finish()])
        return tex

    def develop(self, tex) -> np.ndarray:
        """Read a photo's pixels. It waits for the GPU, but any thread can do it."""
        w, h = tex.size[:2]
        data = self.device.queue.read_texture(
            {"texture": tex}, {"bytes_per_row": w * 4, "rows_per_image": h}, (w, h, 1))
        return np.frombuffer(data, np.uint8).reshape(h, w, 4)
