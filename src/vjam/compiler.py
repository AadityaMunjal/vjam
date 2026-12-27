"""Turns a node graph into WGSL: one shader per texture the graph needs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .media import Media
from .nodes import Buffer, Node
from .scenes import Scenes
from .signals import Signal

UNIFORM_VEC4S = 1024
PARAM_OFFSET = 50  # vec4s: 2 header + 16 spectrum + 32 waveform
MAX_PARAMS = (UNIFORM_VEC4S - PARAM_OFFSET) * 4

PRELUDE = f"""
const TAU = 6.283185307179586;
@group(0) @binding(0) var<uniform> U: array<vec4f, {UNIFORM_VEC4S}>;
@group(0) @binding(1) var samp: sampler;
fn param(i: i32) -> f32 {{ return U[{PARAM_OFFSET} + i / 4][i % 4]; }}
fn audio_bin(i: i32) -> f32 {{ return U[2 + i / 4][i % 4]; }}
fn audio_wave(x: f32) -> f32 {{
    let i = i32(clamp(x, 0.0, 126.0));
    let a = U[18 + i / 4][i % 4]; let b = U[18 + (i + 1) / 4][(i + 1) % 4];
    return mix(a, b, clamp(x - f32(i), 0.0, 1.0));
}}
fn to_uv(p: vec2f) -> vec2f {{ return vec2f(p.x * U[0].y / U[0].x, -p.y) * 0.5 + 0.5; }}
fn frame_uv(p: vec2f) -> vec2f {{ return vec2f(p.x * U[0].y / U[0].x, p.y) * 0.5 + 0.5; }}
fn from_uv(uv: vec2f) -> vec2f {{ return (uv * 2.0 - 1.0) * vec2f(U[0].x / U[0].y, 1.0); }}
fn to_yiq(c: vec3f) -> vec3f {{
    return vec3f(dot(c, vec3f(0.299, 0.587, 0.114)), dot(c, vec3f(0.596, -0.274, -0.322)),
                 dot(c, vec3f(0.211, -0.523, 0.312)));
}}
fn from_yiq(c: vec3f) -> vec3f {{
    return vec3f(c.x + 0.956 * c.y + 0.621 * c.z, c.x - 0.272 * c.y - 0.647 * c.z,
                 c.x - 1.106 * c.y + 1.703 * c.z);
}}
fn bayer2(a: vec2f) -> f32 {{ return fract(a.x * 0.5 + a.y * a.y * 0.75); }}
fn bayer(cell: vec2f) -> f32 {{ // 4x4 ordered dither threshold, 0..15/16
    return bayer2(floor(cell * 0.5) % 2.0) * 0.25 + bayer2(cell % 2.0);
}}
fn rot(p: vec2f, a: f32) -> vec2f {{
    let c = cos(a); let s = sin(a); return vec2f(p.x * c - p.y * s, p.x * s + p.y * c);
}}
fn luma(c: vec4f) -> f32 {{ return dot(c.rgb, vec3f(0.2126, 0.7152, 0.0722)); }}
fn layer(a: vec4f, b: vec4f) -> vec4f {{ // a on top of b
    // Soft edges are already faded: rgb is up to alpha. Recoloured ones may be brighter.
    let k = clamp(a.a, 0.0, 1.0);
    let top = clamp(a.rgb, min(a.rgb, vec3f(0.0)) * k, max(a.rgb, vec3f(1.0)) * k);
    return vec4f(top + b.rgb * (1.0 - k), k + b.a * (1.0 - k));
}}
fn hue_rotate(c: vec3f, turns: f32) -> vec3f {{
    let k = vec3f(0.57735); let a = turns * TAU;
    return c * cos(a) + cross(k, c) * sin(a) + k * dot(k, c) * (1.0 - cos(a));
}}
fn pcg(v: vec3u) -> vec3u {{
    var x = v * 1664525u + 1013904223u;
    x.x += x.y * x.z; x.y += x.z * x.x; x.z += x.x * x.y;
    x ^= x >> vec3u(16u);
    x.x += x.y * x.z; x.y += x.z * x.x; x.z += x.x * x.y;
    return x;
}}
fn hash3(p: vec3f) -> vec3f {{
    return vec3f(pcg(bitcast<vec3u>(vec3i(floor(p))))) / 4294967295.0;
}}
fn noise3(p: vec3f) -> f32 {{
    let i = floor(p); let f = fract(p); let w = f * f * (3.0 - 2.0 * f);
    let o = vec2f(0.0, 1.0);
    let a = mix(mix(hash3(i).x, hash3(i + o.yxx).x, w.x),
                mix(hash3(i + o.xyx).x, hash3(i + o.yyx).x, w.x), w.y);
    let b = mix(mix(hash3(i + o.xxy).x, hash3(i + o.yxy).x, w.x),
                mix(hash3(i + o.xyy).x, hash3(i + o.yyy).x, w.x), w.y);
    return mix(a, b, w.z);
}}
@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {{
    return vec4f(f32(i & 1u) * 4.0 - 1.0, f32(i >> 1u) * 4.0 - 1.0, 0.0, 1.0);
}}
"""


SCENES = PRELUDE + """
@group(0) @binding(2) var current: texture_2d<f32>;
@group(0) @binding(3) var previous: texture_2d<f32>;
@fragment fn fs(@builtin(position) pos: vec4f) -> @location(0) vec4f {
    let at = vec2i(pos.xy);
    return mix(textureLoad(previous, at, 0), textureLoad(current, at, 0), param(MIX));
}
"""


@dataclass
class Pass:
    source: str = ""
    # What it samples, in binding order from binding 2: ("pass", i), ("previous", i) for
    # last frame's version of pass i, or ("media", i).
    reads: list[tuple[str, int]] = field(default_factory=list)
    feedback: bool = False
    height: int | None = None  # None is full resolution
    scenes: Scenes | None = None  # if set, `reads` lists every scene and two are bound


@dataclass
class Graph:
    passes: list[Pass]  # pass i draws texture i; the last one is the final image
    params: list  # floats and Signals
    needs_audio: bool
    media: list[Media]


def compile_graph(root: Node) -> Graph:
    params: list = []
    passes: list[Pass] = []
    texture_of: dict[int, int] = {}  # id(buffer node) -> texture index
    tops: list[Node] = []  # what each pass draws
    media: list[Media] = []
    audio = [False]

    def children(n: Node):
        return [*n.inputs, *(v for v in n.params.values() if isinstance(v, Node))]

    def schedule(n: Node, seen: set[int]):
        """Schedule every buffer that n depends on, dependencies first."""
        if id(n) in seen:
            return
        seen.add(id(n))
        for c in children(n):
            schedule(c, seen)
        if isinstance(n, Buffer):
            texture_of[id(n)] = len(passes)
            passes.append(Pass(feedback=n.kind == "feedback", height=n.height))
            tops.append(n if isinstance(n, Scenes) else n.inputs[0])

    def emit(top: Node, pas: Pass) -> str:
        functions: list[str] = []
        names: dict[int, str] = {}

        def texture(kind, index):
            key = (kind, index)
            if key not in pas.reads:
                pas.reads.append(key)
            return f"tex{pas.reads.index(key)}"

        def visit(n: Node) -> str:
            if id(n) in names:
                return names[id(n)]
            audio[0] |= n.needs_audio
            if isinstance(n, Buffer):
                tex = texture("pass", texture_of[id(n)])
                if n.sharp:
                    body = (f"let d = vec2f(textureDimensions({tex})); let uv = to_uv(p);"
                            f"return textureLoad({tex}, vec2i(clamp(uv, vec2f(0.0),"
                            f" vec2f(0.99999)) * d), 0);")
                else:
                    body = f"return textureSampleLevel({tex}, samp, to_uv(p), 0.0);"
            elif n.kind == "previous":
                if id(n.owner) not in texture_of:
                    raise ValueError("a feedback's previous frame can only be used "
                                     "inside its own feedback function")
                tex = texture("previous", texture_of[id(n.owner)])
                # Transparent outside the frame, so edges don't smear.
                body = (f"let uv = to_uv(p); let k = step(abs(uv - 0.5), vec2f(0.5));"
                        f"return textureSampleLevel({tex}, samp, uv, 0.0) * k.x * k.y;")
            elif isinstance(n, Media):
                if n not in media:
                    media.append(n)
                body = n.body.replace("{tex}", texture("media", media.index(n)))
            else:
                inputs = [visit(i) for i in n.inputs]
                lines = []
                for name, v in n.params.items():
                    if isinstance(v, Node):
                        lines.append(f"let {name} = luma({visit(v)}(p));")
                        continue
                    if isinstance(v, Signal):
                        audio[0] |= v.needs_audio
                    if len(params) >= MAX_PARAMS:
                        raise ValueError(f"too many parameters (limit {MAX_PARAMS})")
                    lines.append(f"let {name} = param({len(params)});")
                    params.append(v)
                body = re.sub(r"\bT\b", "U[0]", n.body)
                for letter, fn in zip("AB", inputs):
                    body = re.sub(rf"\b{letter}\(", f"{fn}(", body)
                body = "\n    ".join([*lines, body])
            name = f"n{len(names)}"
            names[id(n)] = name
            functions.append(f"fn {name}(p: vec2f) -> vec4f {{\n    {body}\n}}")
            return name

        main = visit(top)
        textures = "".join(f"@group(0) @binding({i + 2}) var tex{i}: texture_2d<f32>;\n"
                           for i in range(len(pas.reads)))
        size = (f"vec2f(max(floor(U[0].x / U[0].y * {pas.height}.0 + 0.5), 1.0), {pas.height}.0)"
                if pas.height else "U[0].xy")
        # The clamp stops feedback from running away to infinity.
        return PRELUDE + textures + "\n".join(functions) + f"""
@fragment fn fs(@builtin(position) pos: vec4f) -> @location(0) vec4f {{
    let uv = pos.xy / {size} * 2.0 - 1.0;
    let p = vec2f(uv.x * U[0].x / U[0].y, -uv.y);
    return clamp({main}(p), vec4f(-16.0), vec4f(16.0));
}}
"""

    if isinstance(root, Buffer):
        root = root.buffer()  # the final image is always full resolution
    schedule(root, set())
    if not isinstance(root, Buffer):
        passes.append(Pass())
        tops.append(root)
    # Written only once every texture has an index: a blur inside a feedback loop reads
    # the loop's previous frame, though it is drawn before the loop itself.
    for top, pas in zip(tops, passes):
        if isinstance(top, Scenes):
            pas.scenes = top
            pas.reads = [("pass", texture_of[id(n)]) for n in top.inputs]
            pas.source = SCENES.replace("MIX", str(len(params)))
            params.append(Signal(lambda c, s=top: s.progress))
        else:
            pas.source = emit(top, pas)
    return Graph(passes, params, audio[0], media)
