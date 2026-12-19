"""Runs compiled graphs on the GPU."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

import numpy as np
import wgpu

from .audio import AudioLevels
from .compiler import PARAM_OFFSET, UNIFORM_VEC4S, Graph, compile_graph
from .controls import Controls
from .signals import Signal

FORMAT = "rgba16float"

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

    def __init__(self, key, player):
        self.key = key
        self.player = player
        self.texture = self.view = None


class Program:
    """A compiled graph: pipelines ready to draw. Raises if any shader is invalid."""

    def __init__(self, engine: "Engine", root):
        self.graph: Graph = compile_graph(root)
        self.steps = [engine.pipeline(p.source, 2 if p.scenes else len(p.reads))
                      for p in self.graph.passes]
        self.values = [0.0 if isinstance(v, Signal) else float(v) for v in self.graph.params]
        self.signals = [(i, v) for i, v in enumerate(self.graph.params) if isinstance(v, Signal)]
        self.textures: list[list] = []  # one per pass, or two for feedback
        self.size = None
        self.groups: dict = {}
        self.media: list[MediaSlot] = []  # one per graph.media
        self.drawn: dict[int, int] = {}  # pass -> the last frame it was drawn in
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

    def warn(self, message):
        if message not in self.warned:
            self.warned.add(message)
            print(f"liveviz: {message}", file=sys.stderr)

    def bound(self, i):
        """What pass i actually samples this frame."""
        p = self.graph.passes[i]
        if not p.scenes:
            return p.reads
        current = p.reads[p.scenes.current]
        return [current, p.reads[p.scenes.previous] if p.scenes.progress < 1 else current]

    def visible(self) -> set[int]:
        """Passes that end up on screen. Hidden scenes cost nothing."""
        found, todo = set(), [len(self.steps) - 1]
        while todo:
            i = todo.pop()
            if i not in found:
                found.add(i)
                todo += [j for kind, j in self.bound(i) if kind == "pass"]
        return found


class Engine:
    def __init__(self, device=None):
        if device is None:
            adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
            device = adapter.request_device_sync()
        self.device = device
        self.sampler = device.create_sampler(mag_filter="linear", min_filter="linear",
                                             address_mode_u="mirror-repeat",
                                             address_mode_v="mirror-repeat")
        self.uniforms = device.create_buffer(
            size=UNIFORM_VEC4S * 16, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.data = np.zeros(UNIFORM_VEC4S * 4, np.float32)
        self.pipelines: dict[str, tuple] = {}
        self.blits: dict[str, object] = {}
        self.program: Program | None = None
        self.size = (1280, 720)
        self.black = self._texture((1, 1))  # new textures start out black

    # ---- building ----
    def pipeline(self, source, n_textures):
        # Keyed by source, so reloading a sketch only recompiles the shaders that changed.
        if source not in self.pipelines:
            stage = wgpu.ShaderStage.FRAGMENT
            entries = [{"binding": 0, "visibility": stage, "buffer": {"type": "uniform"}},
                       {"binding": 1, "visibility": stage, "sampler": {"type": "filtering"}}]
            entries += [{"binding": i + 2, "visibility": stage, "texture": {}}
                        for i in range(n_textures)]
            layout = self.device.create_bind_group_layout(entries=entries)
            self.pipelines[source] = (self._make(source, layout, FORMAT), layout)
        return self.pipelines[source]

    def _make(self, source, layout, fmt):
        module = self.device.create_shader_module(code=source)
        return self.device.create_render_pipeline(
            layout=self.device.create_pipeline_layout(bind_group_layouts=[layout]),
            vertex={"module": module, "entry_point": "vs"},
            fragment={"module": module, "entry_point": "fs", "targets": [{"format": fmt}]},
            primitive={"topology": "triangle-list"})

    def load(self, root):
        """Swap in a new graph. If it fails to compile, the current one is untouched."""
        new = Program(self, root)
        old = list(self.program.media) if self.program else []
        reused = []
        try:
            for node in new.graph.media:
                slot = next((s for s in old if s.key == node.key), None)
                if slot:
                    old.remove(slot)
                    reused.append(slot)
                else:
                    slot = MediaSlot(node.key, node.player())
                new.media.append(slot)
        except Exception:
            for slot in new.media:
                if slot not in reused:
                    slot.player.close()
            raise
        self._allocate(new, previous=self.program)
        self.program = new
        for slot in old:
            slot.player.close()
        self.pipelines = {p.source: self.pipelines[p.source] for p in new.graph.passes}

    def _allocate(self, program, previous=None):
        kept = []
        if previous is not None and previous.size == self.size:
            kept = [(tex, previous.drawn.get(i, -9)) for i, (p, tex) in
                    enumerate(zip(previous.graph.passes, previous.textures)) if p.feedback]
        program.textures = []
        program.drawn = {}
        for i, p in enumerate(program.graph.passes):
            if p.feedback and kept:
                # Carry trails over a reload, so saving the file doesn't blank the screen.
                texture, program.drawn[i] = kept.pop(0)
                program.textures.append(texture)
            else:
                program.textures.append([self._texture(self._pass_size(p)) for _ in range(2 if p.feedback else 1)])
        program.size = self.size
        program.groups = {}

    def _pass_size(self, p):
        w, h = self.size
        # Rounds halves up, unlike round(). Keep in step with the shader in compiler.py.
        return (max(int(w / h * p.height + 0.5), 1), p.height) if p.height else self.size

    def _texture(self, size=None):
        return self.device.create_texture(
            size=(*(size or self.size), 1), format=FORMAT,
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.TEXTURE_BINDING,
        ).create_view()

    def resize(self, width, height):
        limit = self.device.limits["max-texture-dimension-2d"]
        self.size = (min(max(int(width), 1), limit), min(max(int(height), 1), limit))

    # ---- drawing ----
    def _update_media(self, frame, visible):
        prog = self.program
        shown = {j for i in visible for kind, j in prog.bound(i) if kind == "media"}
        for i, (node, slot) in enumerate(zip(prog.graph.media, prog.media)):
            try:
                pixels = slot.player.update(node, frame, self.size, i in shown)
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
                prog.groups = {}
            self.device.queue.write_texture(
                {"texture": slot.texture}, np.ascontiguousarray(pixels),
                {"bytes_per_row": w * channels, "rows_per_image": h}, (w, h, 1))

    def _upload(self, frame: Frame):
        d, a = self.data, frame.audio
        d[:8] = (*self.size, frame.time, frame.frame, *frame.mouse, 0)
        d[8:72] = a.spectrum
        d[72:200] = a.waveform
        values = self.program.values
        d[PARAM_OFFSET * 4:PARAM_OFFSET * 4 + len(values)] = np.clip(values, -1e30, 1e30)
        self.device.queue.write_buffer(self.uniforms, 0, d)

    def _draw(self, encoder, view, pipeline, group):
        rp = encoder.begin_render_pass(color_attachments=[
            {"view": view, "load_op": "clear", "store_op": "store", "clear_value": (0, 0, 0, 1)}])
        rp.set_pipeline(pipeline)
        rp.set_bind_group(0, group)
        rp.draw(3)
        rp.end()

    def draw(self, frame: Frame, target, target_format):
        """Render one frame into a texture view."""
        prog = self.program
        if prog.size != self.size:
            self._allocate(prog)
        prog.update(frame)
        self._upload(frame)
        visible = prog.visible()
        self._update_media(frame, visible)
        encoder = self.device.create_command_encoder()
        now = frame.frame % 2

        def view(kind, i):
            if kind == "media":
                return prog.media[i].view or self.black
            pair = prog.textures[i]
            return pair[0] if len(pair) == 1 else pair[1 - now if kind == "previous" else now]

        def resolve(read):
            # A scene coming back on screen shouldn't show trails from its last visit.
            kind, i = read
            stale = kind == "previous" and frame.frame - prog.drawn.get(i, -9) > 1
            return ("none", 0) if stale else read

        for i in sorted(visible):
            pipeline, layout = prog.steps[i]
            reads = tuple(resolve(r) for r in prog.bound(i))
            key = (i, now, reads)
            if key not in prog.groups:
                entries = [{"binding": 0, "resource": {"buffer": self.uniforms}},
                           {"binding": 1, "resource": self.sampler}]
                entries += [{"binding": j + 2,
                             "resource": self.black if r[0] == "none" else view(*r)}
                            for j, r in enumerate(reads)]
                prog.groups[key] = self.device.create_bind_group(layout=layout, entries=entries)
            self._draw(encoder, view("pass", i), pipeline, prog.groups[key])
        prog.drawn.update(dict.fromkeys(visible, frame.frame))

        pipeline, layout = self._blit(target_format)
        if ("blit", now) not in prog.groups:
            prog.groups["blit", now] = self.device.create_bind_group(layout=layout, entries=[
                {"binding": 0, "resource": view("pass", len(prog.steps) - 1)},
                {"binding": 1, "resource": self.sampler}])
        self._draw(encoder, target, pipeline, prog.groups["blit", now])
        self.device.queue.submit([encoder.finish()])

    def _blit(self, fmt):
        if fmt not in self.blits:
            stage = wgpu.ShaderStage.FRAGMENT
            layout = self.device.create_bind_group_layout(entries=[
                {"binding": 0, "visibility": stage, "texture": {}},
                {"binding": 1, "visibility": stage, "sampler": {"type": "filtering"}}])
            self.blits[fmt] = (self._make(BLIT, layout, fmt), layout)
        return self.blits[fmt]

    def close(self):
        for slot in self.program.media if self.program else ():
            slot.player.close()

    def read(self, frame: Frame) -> np.ndarray:
        """Render one frame and return it as a (height, width, 4) uint8 array."""
        w, h = self.size
        tex = self.device.create_texture(
            size=(w, h, 1), format="rgba8unorm",
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC)
        self.draw(frame, tex.create_view(), "rgba8unorm")
        data = self.device.queue.read_texture(
            {"texture": tex}, {"bytes_per_row": w * 4, "rows_per_image": h}, (w, h, 1))
        return np.frombuffer(data, np.uint8).reshape(h, w, 4)
