"""A tiny GPU drawing kit for the presenter window: boxes, text and pictures."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import wgpu

from .media import _fonts

ATLAS = 2048
FLOATS = 16  # per box: rect, uv, colour, (corner radius, kind, outline width, unused)
SOLID, GLYPH, PICTURE = 0.0, 1.0, 2.0

SHADER = """
@group(0) @binding(0) var<uniform> screen: vec4f;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex: texture_2d<f32>;
struct V {
    @builtin(position) pos: vec4f, @location(0) uv: vec2f, @location(1) color: vec4f,
    @location(2) at: vec2f, @location(3) extent: vec2f, @location(4) style: vec4f,
}
@vertex fn vs(@builtin(vertex_index) i: u32, @location(0) rect: vec4f, @location(1) uv: vec4f,
              @location(2) color: vec4f, @location(3) style: vec4f) -> V {
    let c = vec2f(f32(i & 1u), f32(i >> 1u)); let p = rect.xy + c * rect.zw;
    var v: V;
    v.pos = vec4f(p / screen.xy * vec2f(2.0, -2.0) + vec2f(-1.0, 1.0), 0.0, 1.0);
    v.uv = mix(uv.xy, uv.zw, c); v.color = color; v.style = style;
    v.extent = rect.zw * 0.5; v.at = (c - 0.5) * rect.zw;
    return v;
}
@fragment fn fs(v: V) -> @location(0) vec4f {
    let t = textureSampleLevel(tex, samp, v.uv, 0.0);
    if (v.style.y == 1.0) { return vec4f(v.color.rgb, v.color.a * t.r); }
    let q = abs(v.at) - v.extent + v.style.x;
    let d = length(max(q, vec2f(0.0))) + min(max(q.x, q.y), 0.0) - v.style.x;
    var a = clamp(0.5 - d, 0.0, 1.0);
    if (v.style.z > 0.0) { a *= clamp(d + v.style.z + 0.5, 0.0, 1.0); }
    if (v.style.y == 2.0) { return vec4f(clamp(t.rgb, vec3f(0.0), vec3f(1.0)), a); }
    return vec4f(v.color.rgb, v.color.a * a);
}
"""


@lru_cache
def _font(pixels, bold):
    from PIL import ImageFont
    for name in ("sfns", "segoeui", "dejavusans", "helvetica", "arial"):
        path = _fonts().get(name)
        if path:
            font = ImageFont.truetype(path, pixels)
            if bold:
                try:
                    font.set_variation_by_name("Semibold")
                except (OSError, ValueError, NotImplementedError):
                    pass  # not a variable font, so make do with regular
            return font
    return ImageFont.load_default(pixels)


class UI:
    """Collects boxes between begin() and end(), then draws them in one go.

    Positions are in logical pixels from the top left.
    """

    def __init__(self, device, fmt):
        self.device = device
        self.sampler = device.create_sampler(mag_filter="linear", min_filter="linear")
        self.screen = device.create_buffer(
            size=16, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.buffer = None
        stage = wgpu.ShaderStage
        self.layout = device.create_bind_group_layout(entries=[
            {"binding": 0, "visibility": stage.VERTEX, "buffer": {"type": "uniform"}},
            {"binding": 1, "visibility": stage.FRAGMENT, "sampler": {"type": "filtering"}},
            {"binding": 2, "visibility": stage.FRAGMENT, "texture": {}}])
        module = device.create_shader_module(code=SHADER)
        over = {"src_factor": "src-alpha", "dst_factor": "one-minus-src-alpha", "operation": "add"}
        self.pipeline = device.create_render_pipeline(
            layout=device.create_pipeline_layout(bind_group_layouts=[self.layout]),
            vertex={"module": module, "entry_point": "vs", "buffers": [{
                "array_stride": FLOATS * 4, "step_mode": "instance", "attributes": [
                    {"format": "float32x4", "offset": i * 16, "shader_location": i}
                    for i in range(4)]}]},
            fragment={"module": module, "entry_point": "fs",
                      "targets": [{"format": fmt, "blend": {"color": over, "alpha": over}}]},
            primitive={"topology": "triangle-strip"})
        self.atlas = device.create_texture(
            size=(ATLAS, ATLAS, 1), format="r8unorm",
            usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST)
        self.atlas_view = self.atlas.create_view()
        self._clear_atlas()

    def _clear_atlas(self):
        self.glyphs: dict = {}
        self.lines: dict = {}
        self.shelf = [1, 1, 0]  # x, y, height of the row being filled
        self.full = False

    def begin(self, width, height, ratio):
        if self.full:
            self._clear_atlas()
        self.size, self.ratio = (width, height), ratio
        self.parts: list[tuple] = []  # (picture or None, boxes)

    # ---- drawing ----
    def rect(self, x, y, w, h, color, radius=0, outline=0):
        self._box(None, x, y, w, h, color, radius, SOLID, outline)

    def picture(self, view, x, y, w, h, radius=0):
        self._box(view, x, y, w, h, (1, 1, 1, 1), radius, PICTURE, 0)

    def _box(self, view, x, y, w, h, color, radius, kind, outline):
        r = self.ratio
        self.parts.append((view, np.array([[x * r, y * r, w * r, h * r, 0, 0, 1, 1, *color,
                                            radius * r, kind, outline * r, 0]], np.float32)))

    def text(self, x, y, words, size=13, color=(1, 1, 1, 1), bold=False, align="left",
             width=None) -> float:
        """Draw one line with its top at y. Cut to `width` with an ellipsis. Returns its width."""
        boxes, length = self._line(str(words), size, bold)
        if width is not None and length > width:
            words = str(words)
            while words and length > width:
                words = words[:-1]
                boxes, length = self._line(words.rstrip() + "…", size, bold)
        if len(boxes):
            x -= {"left": 0, "center": length / 2, "right": length}[align]
            boxes = boxes.copy()
            # Whole pixels keep small text sharp.
            boxes[:, 0] += round(x * self.ratio)
            boxes[:, 1] += round(y * self.ratio)
            boxes[:, 8:12] = color
            self.parts.append((None, boxes))
        return length

    def measure(self, words, size=13, bold=False) -> float:
        return self._line(str(words), size, bold)[1]

    def _line(self, words, size, bold):
        key = (words, size, bold, self.ratio)
        if key not in self.lines:
            if len(self.lines) > 4000:
                self.lines.clear()
            pixels, pen, boxes = max(round(size * self.ratio), 1), 0.0, []
            for char in words:
                uv, w, h, left, top, advance = self._glyph(char, pixels, bold)
                if w:
                    boxes.append([round(pen) + left, top, w, h, *uv, 0, 0, 0, 0, 0, GLYPH, 0, 0])
                pen += advance
            self.lines[key] = (np.array(boxes, np.float32).reshape(-1, FLOATS), pen / self.ratio)
        return self.lines[key]

    def _glyph(self, char, pixels, bold):
        key = (char, pixels, bold)
        if key in self.glyphs:
            return self.glyphs[key]
        from PIL import Image, ImageDraw
        font = _font(pixels, bold)
        left, top, right, bottom = (int(v) for v in font.getbbox(char))
        w, h, advance = right - left, bottom - top, font.getlength(char)
        blank = ((0, 0, 0, 0), 0, 0, 0, 0, advance)
        if w <= 0 or h <= 0:
            self.glyphs[key] = blank
            return blank
        x, y, tall = self.shelf
        if x + w + 1 > ATLAS:
            x, y, tall = 1, y + tall + 1, 0
        if y + h + 1 > ATLAS:
            self.full = True  # start afresh next frame
            return blank
        self.shelf = [x + w + 1, y, max(tall, h)]
        image = Image.new("L", (w, h))
        ImageDraw.Draw(image).text((-left, -top), char, fill=255, font=font)
        self.device.queue.write_texture(
            {"texture": self.atlas, "origin": (x, y, 0)}, np.ascontiguousarray(image),
            {"bytes_per_row": w, "rows_per_image": h}, (w, h, 1))
        uv = (x / ATLAS, y / ATLAS, (x + w) / ATLAS, (y + h) / ATLAS)
        self.glyphs[key] = (uv, w, h, left, top, advance)
        return self.glyphs[key]

    def end(self, target, background):
        """Draw everything into a texture view."""
        r = self.ratio
        self.device.queue.write_buffer(self.screen, 0, np.array(
            [self.size[0] * r, self.size[1] * r, 0, 0], np.float32))
        data = np.concatenate([boxes for _, boxes in self.parts])
        if self.buffer is None or self.buffer.size < data.nbytes:
            self.buffer = self.device.create_buffer(
                size=data.nbytes * 2, usage=wgpu.BufferUsage.VERTEX | wgpu.BufferUsage.COPY_DST)
        self.device.queue.write_buffer(self.buffer, 0, data)
        encoder = self.device.create_command_encoder()
        rp = encoder.begin_render_pass(color_attachments=[{
            "view": target, "load_op": "clear", "store_op": "store",
            "clear_value": background}])
        rp.set_pipeline(self.pipeline)
        rp.set_vertex_buffer(0, self.buffer)
        groups, start, i = {}, 0, 0
        while i < len(self.parts):
            # Neighbours that use the same picture go in one call.
            view, count = self.parts[i][0], 0
            while i < len(self.parts) and self.parts[i][0] is view:
                count += len(self.parts[i][1])
                i += 1
            if id(view) not in groups:
                groups[id(view)] = self.device.create_bind_group(layout=self.layout, entries=[
                    {"binding": 0, "resource": {"buffer": self.screen}},
                    {"binding": 1, "resource": self.sampler},
                    {"binding": 2, "resource": view or self.atlas_view}])
            rp.set_bind_group(0, groups[id(view)])
            rp.draw(4, count, 0, start)
            start += count
        rp.end()
        self.device.queue.submit([encoder.finish()])
