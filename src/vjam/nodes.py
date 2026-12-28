"""Nodes: images described as code. Nothing here draws; compiler.py turns these into shaders.

Each node becomes a WGSL function `fn(p: vec2f) -> vec4f`, where p is centred on the
screen, y points up and spans -1..1, and x spans -aspect..aspect. In a node's WGSL body,
A(...) and B(...) sample its first and second inputs, and parameters are plain variables.
T is (width, height, seconds, frame number). The helper functions are at the top of compiler.py.
"""
from __future__ import annotations

import difflib
import math
import re

from . import looks
from .controls import radio
from .signals import Phase, Signal

Number = "float | Signal | Node"
_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
_RESERVED = {"p", "A", "B", "T", "U"}


class Node:
    kind = "op"
    title = None  # what to call it in the presenter view

    def __init__(self, body="", inputs=(), params=None, needs_audio=False):
        self.body = body
        self.inputs = list(inputs)
        self.params = params or {}
        self.needs_audio = needs_audio
        for name, v in self.params.items():
            if not _IDENT.match(name) or name in _RESERVED:
                raise ValueError(f"{name!r} can't be used as a parameter name")
            if isinstance(v, bool) or not isinstance(v, (int, float, Signal, Node)):
                raise TypeError(f"{name} must be a number, signal or node, "
                                f"not {type(v).__name__}")
            if isinstance(v, (int, float)) and not math.isfinite(v):
                raise ValueError(f"{name} must be finite, not {v}")

    def _op(self, body, *others, **params):
        for o in others:
            if not isinstance(o, Node):
                raise TypeError(f"expected a node, got {type(o).__name__}")
        return Node(body, (self, *others), params)

    def label(self, title):
        """Name this for the presenter view. Scenes are otherwise named after their variable."""
        self.title = str(title)
        return self

    # ---- where: move the image around ----
    def zoom(self, amount=1.0):
        """Above 1 magnifies, below 1 shrinks."""
        return self._op("return A(p / max(amount, 1e-4));", amount=amount)

    def rotate(self, angle=0.0, speed=0.0):
        """Angle and speed are in turns: 0.25 is a quarter turn."""
        return self._op("return A(rot(p, -(angle + phase) * TAU));",
                        angle=angle, phase=Phase("rotate", speed))

    def move(self, x=0.0, y=0.0):
        return self._op("return A(p - vec2f(x, y));", x=x, y=y)

    def scroll(self, x=0.0, y=0.0):
        """Move continuously, x and y in units per second."""
        return self.move(Phase("scroll x", x), Phase("scroll y", y))

    def tile(self, x=2.0, y=None):
        """Repeat the image in a grid."""
        return self._op("let n = max(vec2f(x, y), vec2f(1e-4));"
                        "return A((fract(p * n * 0.5 + 0.5) - 0.5) * 2.0);",
                        x=x, y=x if y is None else y)

    def mirror(self):
        """Reflect the right half onto the left."""
        return self._op("return A(vec2f(abs(p.x), p.y));")

    def kaleido(self, sides=6):
        return self._op("""
            let seg = TAU / max(sides, 1.0);
            let a = atan2(p.y, p.x);
            let m = abs(a - seg * floor(a / seg) - seg * 0.5);
            return A(length(p) * vec2f(cos(m), sin(m)));""", sides=sides)

    def pixelate(self, cells=40):
        """`cells` is how many blocks fit in the height of the screen."""
        return self._op("let s = 2.0 / max(cells, 1.0);"
                        "return A((floor(p / s) + 0.5) * s);", cells=cells)

    def swirl(self, amount=1.0, radius=1.0):
        return self._op("""
            let f = max(1.0 - length(p) / max(radius, 1e-4), 0.0);
            return A(rot(p, amount * TAU * f * f));""", amount=amount, radius=radius)

    def displace(self, by, amount=0.2):
        """Push pixels around using another node's red and green."""
        return self._op("return A(p + (B(p).rg - 0.5) * 2.0 * amount);", by, amount=amount)

    def rgb_shift(self, amount=0.02):
        """Split the colour channels sideways."""
        return self._op("""
            let d = vec2f(amount, 0.0); let c = A(p);
            return vec4f(A(p - d).r, c.g, A(p + d).b, c.a);""", amount=amount)

    def glitch(self, amount=1.0, bands=24, rate=15):
        """Tear the image into sliding bands and split its colours. 0 is off."""
        return self._op("""
            let seed = floor(tick); let band = floor((p.y * 0.5 + 0.5) * bands);
            let r = hash3(vec3f(band, seed, 7.0));
            let q = p + vec2f((r.x - 0.5) * 0.35 * amount * step(0.55, r.y), 0.0);
            let d = vec2f(0.03 * amount * hash3(vec3f(seed, 3.0, 1.0)).x, 0.0);
            let l = A(q - d); let c = A(q); let h = A(q + d);
            return vec4f(l.r, c.g, h.b, max(c.a, max(l.a, h.a)));""",
            amount=amount, bands=bands, tick=Phase("glitch", rate))

    # ---- colour ----
    def hue(self, amount=0.0):
        """Rotate hue, in turns: 1 is a full trip round the colour wheel."""
        return self._op("let c = A(p); return vec4f(hue_rotate(c.rgb, amount), c.a);",
                        amount=amount)

    def saturate(self, amount=1.5):
        return self._op("let c = A(p); return vec4f(mix(vec3f(luma(c)), c.rgb, amount), c.a);",
                        amount=amount)

    def brightness(self, amount=1.0):
        return self._op("let c = A(p); return vec4f(c.rgb * amount, c.a);", amount=amount)

    def contrast(self, amount=1.5):
        return self._op("let c = A(p); return vec4f((c.rgb - 0.5) * amount + 0.5, c.a);",
                        amount=amount)

    def gamma(self, amount=1.0):
        return self._op("let c = A(p); return vec4f(pow(max(c.rgb, vec3f(0.0)),"
                        " vec3f(1.0 / max(amount, 1e-4))), c.a);", amount=amount)

    def invert(self):
        return self._op("let c = A(p); return vec4f(1.0 - c.rgb, c.a);")

    def threshold(self, level=0.5, soft=0.02):
        return self._op("""
            let c = A(p); let s = max(soft, 1e-4);
            return vec4f(vec3f(smoothstep(level - s, level + s, luma(c))), c.a);""",
            level=level, soft=soft)

    def posterize(self, levels=4):
        return self._op("let c = A(p); let n = max(levels, 1.0);"
                        "return vec4f(floor(c.rgb * n + 0.5) / n, c.a);", levels=levels)

    def tint(self, r=1.0, g=1.0, b=1.0):
        """Multiply by a colour: tint("hotpink"), or tint(1, 0.4, 0.7)."""
        if isinstance(r, str):
            r, g, b = parse_color(r)
        return self._op("let c = A(p); return vec4f(c.rgb * vec3f(r, g, b), c.a);",
                        r=r, g=g, b=b)

    def palette(self, name="rainbow", shift=0.0, cycles=1.0):
        """Recolour by brightness. See PALETTES for names."""
        if name not in PALETTES:
            raise ValueError(f"unknown palette {name!r}; choose from {', '.join(PALETTES)}")
        a, b, c, d = ("vec3f({}, {}, {})".format(*map(float, v)) for v in PALETTES[name])
        return self._op(f"""
            let s = A(p); let x = luma(s) * cycles + shift;
            return vec4f({a} + {b} * cos(TAU * ({c} * x + {d})), s.a);""",
            shift=shift, cycles=cycles)

    # ---- combine ----
    def _blend(self, other, expr):
        if not isinstance(other, Node):
            if not isinstance(other, (int, float, Signal)):
                return NotImplemented
            return self._op(f"let a = A(p); let b = vec4f(vec3f(value), a.a);"
                            f"return vec4f({expr}, a.a);", value=other)
        return self._op(f"let a = A(p); let b = B(p); return vec4f({expr}, max(a.a, b.a));",
                        other)

    def __add__(self, o): return self._blend(o, "a.rgb + b.rgb")
    def __sub__(self, o): return self._blend(o, "a.rgb - b.rgb")
    def __rsub__(self, o): return self._blend(o, "b.rgb - a.rgb")
    def __mul__(self, o): return self._blend(o, "a.rgb * b.rgb")
    __radd__, __rmul__ = __add__, __mul__

    def __truediv__(self, o):
        return self * (1 / o) if isinstance(o, (int, float, Signal)) else NotImplemented

    def lighten(self, other): return self._blend(other, "max(a.rgb, b.rgb)")
    def darken(self, other): return self._blend(other, "min(a.rgb, b.rgb)")
    def diff(self, other): return self._blend(other, "abs(a.rgb - b.rgb)")
    def screen(self, other): return self._blend(other, "1.0 - (1.0 - a.rgb) * (1.0 - b.rgb)")

    def mix(self, other, amount=0.5):
        """Crossfade: 0 is this node, 1 is the other."""
        return self._op("return mix(A(p), B(p), amount);", other, amount=amount)

    def mask(self, by):
        """Keep this node only where `by` is bright."""
        return self._op("return A(p) * clamp(luma(B(p)), 0.0, 1.0);", by)

    def over(self, below):
        """Layer on top of another node. Shapes are see-through outside their edges."""
        return self._op("return layer(A(p), B(p));", below)

    def overlay(self, top, over=None, inside=None, fade=0.1):
        """Switch another node on and off on top of this one, usually text.

        stage.overlay(words, over="a", inside="s")

        The `over` key lays it on top. The `inside` key shows this node only through it,
        with black around. Pressing the same key again takes it off, and the other key
        swaps straight to that look. `fade` is the time in seconds to come and go.
        """
        options = [(k, x) for k, x in ((0, over), (1, inside)) if x is not None]
        if not options:
            raise ValueError("overlay() needs an `over` key, an `inside` key, or both")
        chosen = radio(*(x for _, x in options), off=True,
                       actions=["inside" if k else "on top" for k, _ in options])
        last = [options[0][0]]

        def look(c):
            now = int(chosen.eval(c))
            if now:
                last[0] = options[now - 1][0]
            return last[0]  # kept while fading out
        shown = Signal(lambda c: min(chosen.eval(c), 1), (chosen,)).smooth(fade / 3)
        return self._op("""
            let a = A(p); let b = B(p); let on = layer(b, a);
            let through = a.rgb * clamp(luma(b), 0.0, 1.0);
            let both = select(on.rgb, through, within > 0.5);
            return vec4f(mix(a.rgb, both, shown), mix(a.a, on.a, shown));""",
            top, within=Signal(look), shown=shown)

    # ---- effects that need a finished image ----
    def buffer(self, height=None, sharp=False):
        """Draw to a texture first. Speeds up heavy nodes that are sampled many times.

        Give a `height` in pixels to draw at a lower resolution, which is far faster for
        heavy shaders. sharp=True keeps the enlarged pixels square.
        """
        return Buffer(self, height, sharp)

    def blur(self, radius=0.03):
        """Wide blurs are drawn small, which looks the same and is many times faster.

        A radius that is a signal or node can reach 0, so it's drawn at full resolution.
        """
        height = _blur_height(radius)

        def one(src, d):
            return src._op(f"""
                var sum = vec4f(0.0); var total = 0.0;
                for (var i = -12; i <= 12; i++) {{
                    let x = f32(i) / 12.0; let w = exp(-4.0 * x * x);
                    sum += A(p + {d} * x * radius) * w; total += w;
                }}
                return sum / total;""", radius=radius).buffer(height)
        src = self.buffer()
        if height:
            # Average every pixel on the way down, or small bright ones would flicker.
            src = src._op(f"""
                let n = i32(clamp(ceil(T.y / {height}.0 * 0.5), 1.0, 16.0));
                var sum = vec4f(0.0);
                for (var y = 0; y < n; y++) {{ for (var x = 0; x < n; x++) {{
                    let at = (vec2f(f32(x), f32(y)) + 0.5) / f32(n) - 0.5;
                    sum += A(p + at * 2.0 / {height}.0);
                }} }}
                return sum / f32(n * n);""").buffer(height)
        return one(one(src, "vec2f(1.0, 0.0)"), "vec2f(0.0, 1.0)")

    def bloom(self, amount=0.8, radius=0.12, level=0.5):
        """Make bright areas glow."""
        src = self.buffer()
        bright = src._op("let c = A(p);"
                         "return vec4f(max(c.rgb - level, vec3f(0.0)), c.a);", level=level)
        return src + bright.blur(radius) * amount

    def feedback(self, fn=None, **kw):
        return feedback(self, fn, **kw)

    def shader(self, body, *other, **params):
        """Custom WGSL effect. A(p) samples this node, and B(p) a second one if given."""
        if len(other) > 1:
            raise TypeError("shader() takes at most one other node")
        return self._op(body, *other, **params)

    # ---- looks for the whole picture. At 0 they change nothing, so leave them in the chain ----
    def screens(self, grid=3, gap=0.06, crt=1.0):
        """A wall of `grid` x `grid` old TVs. 1 is the plain picture."""
        return self.buffer()._op(looks.SCREENS, grid=grid, gap=gap, crt=crt)

    def film(self, amount=1.0, contrast=0.5, grain=0.5, scratches=0.5):
        """Scratchy black and white film."""
        return self.buffer()._op(looks.FILM, amount=amount, contrast=contrast, grain=grain,
                                 scratches=scratches)

    def dots(self, amount=1.0, size=3):
        """Coloured dots, like a cheap print."""
        return self._op(looks.DOTS, amount=amount, size=size)

    def vhs(self, amount=1.0, kick=0.0):
        """A worn tape on an old TV. `kick` adds tracking errors: try audio.bass."""
        src = self.buffer()
        return Feedback(lambda last: src._op(looks.VHS, last, amount=amount, kick=kick))


class Buffer(Node):
    kind = "buffer"

    height = None  # None is full resolution
    sharp = False

    def __init__(self, src, height=None, sharp=False):
        super().__init__(inputs=(src,))
        if height is not None and (not isinstance(height, int) or height < 1):
            raise ValueError(f"height must be a whole number of pixels, not {height!r}")
        self.height, self.sharp = height, sharp

    def buffer(self, height=None, sharp=False):
        # Already a full-size texture, so there's nothing to add.
        return self if height is self.height is None else Buffer(self, height, sharp)


class Feedback(Buffer):
    """A buffer whose source can read the buffer's own previous frame."""
    kind = "feedback"

    def __init__(self, build):
        self.prev = Previous()
        self.prev.owner = self
        result = build(self.prev)
        if not isinstance(result, Node):
            raise TypeError("the feedback function must return a node")
        super().__init__(result)


class Previous(Node):
    kind = "previous"
    owner: Feedback


def feedback(src, fn=None, *, zoom=1.0, rotate=0.0, x=0.0, y=0.0, hue=0.0, fade=0.95,
             blend="lighten"):
    """Leave trails by feeding the last frame back in.

    Use the keywords for common trails, or pass a function that transforms the
    previous frame: feedback(src, lambda prev: prev.zoom(1.02).displace(noise()) * 0.97)

    blend="none" shows just what the function returns, leaving it to add `src` itself.
    """
    modes = ("lighten", "add", "screen", "diff", "over", "none")
    if blend not in modes:
        raise ValueError(f"unknown blend {blend!r}; choose from {', '.join(modes)}")

    def build(prev):
        if fn is not None:
            old = fn(prev)
            if not isinstance(old, Node):
                raise TypeError("the feedback function must return a node")
        else:
            old = prev.zoom(zoom).rotate(rotate).move(x, y)
            if isinstance(hue, (Signal, Node)) or hue != 0:
                old = old.hue(hue)
            old = old * fade
        if blend == "none":
            return old
        if blend == "add":
            return src + old
        return getattr(src, blend)(old)
    return Feedback(build)


def _blur_height(radius):
    """A resolution just fine enough for a blur this wide, or None for full resolution.

    Powers of two, so that nudging the radius rarely needs new shaders.
    """
    if not isinstance(radius, (int, float)) or radius < 0.025:
        return None
    return min(max(2 ** math.ceil(math.log2(17 / radius)), 16), 512)


# ---- sources ----
def noise(scale=3.0, speed=0.2, octaves=3):
    """Soft, drifting clouds."""
    return Node("""
        var q = vec3f(p * scale, phase); var sum = 0.0; var amp = 0.5; var total = 0.0;
        for (var i = 0; i < i32(clamp(octaves, 1.0, 8.0)); i++) {
            sum += amp * noise3(q); total += amp; q = q * 2.03 + 17.1; amp *= 0.5;
        }
        return vec4f(vec3f(sum / total), 1.0);""",
        params=dict(scale=scale, phase=Phase("noise", speed), octaves=octaves))


def color_noise(scale=3.0, speed=0.2):
    """Three independent noises in red, green and blue. Good for displace()."""
    return Node("""
        let q = vec3f(p * scale, phase);
        return vec4f(noise3(q), noise3(q + 31.7), noise3(q + 74.3), 1.0);""",
        params=dict(scale=scale, phase=Phase("color_noise", speed)))


def voronoi(scale=4.0, speed=0.3):
    """Moving cells: dark at the centres, bright at the edges."""
    return Node("""
        let q = p * scale; let cell = floor(q); var best = 8.0;
        for (var y = -1; y <= 1; y++) { for (var x = -1; x <= 1; x++) {
            let c = cell + vec2f(f32(x), f32(y));
            let h = hash3(vec3f(c, 3.0));
            best = min(best, distance(q, c + 0.5 + 0.4 * sin(phase * TAU + h.xy * TAU)));
        } }
        return vec4f(vec3f(clamp(best, 0.0, 1.0)), 1.0);""",
        params=dict(scale=scale, phase=Phase("voronoi", speed)))


def osc(freq=4.0, speed=0.2, offset=0.0):
    """Stripes. `offset` separates red, green and blue for colour."""
    return Node("""
        let x = p.x * freq * 0.5 - phase;
        return vec4f(0.5 + 0.5 * cos(TAU * (x + offset * vec3f(0.0, 1.0, 2.0))), 1.0);""",
        params=dict(freq=freq, phase=Phase("osc", speed), offset=offset))


def circle(radius=0.5, soft=0.01):
    return Node("let v = 1.0 - smoothstep(-1.0, 1.0, (length(p) - radius) / max(soft, 1e-4));"
                "return vec4f(v);", params=dict(radius=radius, soft=soft))


def ring(radius=0.5, width=0.05, soft=0.01):
    return Node("""
        let d = abs(length(p) - radius) - width * 0.5;
        return vec4f(1.0 - smoothstep(-1.0, 1.0, d / max(soft, 1e-4)));""",
        params=dict(radius=radius, width=width, soft=soft))


def polygon(sides=3, radius=0.5, soft=0.01):
    return Node("""
        let seg = TAU / max(sides, 3.0); let a = atan2(p.x, p.y);
        let d = cos(floor(0.5 + a / seg) * seg - a) * length(p) - radius * cos(seg * 0.5);
        return vec4f(1.0 - smoothstep(-1.0, 1.0, d / max(soft, 1e-4)));""",
        params=dict(sides=sides, radius=radius, soft=soft))


def rect(width=1.0, height=1.0, soft=0.01):
    return Node("""
        let q = abs(p) - vec2f(width, height) * 0.5;
        return vec4f(1.0 - smoothstep(-1.0, 1.0, max(q.x, q.y) / max(soft, 1e-4)));""",
        params=dict(width=width, height=height, soft=soft))


def gradient(angle=0.0):
    """Black to white. Angle in turns."""
    return Node("return vec4f(vec3f(clamp(rot(p, -angle * TAU).x * 0.5 + 0.5, 0.0, 1.0)), 1.0);",
                params=dict(angle=angle))


def solid(r=0.0, g=None, b=None):
    """A flat colour. One number gives grey."""
    return Node("return vec4f(r, g, b, 1.0);",
                params=dict(r=r, g=r if g is None else g, b=r if b is None else b))


def parse_color(name) -> tuple[float, float, float]:
    from PIL import ImageColor
    try:
        return tuple(v / 255 for v in ImageColor.getrgb(name)[:3])
    except ValueError:
        close = difflib.get_close_matches(name.lower(), ImageColor.colormap, 3)
        hint = f"; did you mean {' or '.join(close)}?" if close else ""
        raise ValueError(f"no colour called {name!r}{hint}") from None


def color(name):
    """A flat colour by name or hex: color("hotpink"), color("#ff00b3").

    Multiply by a signal to fade it: color("orange") * key("k").hit()
    """
    return solid(*parse_color(name))


def spectrum(height=1.6, gap=0.2):
    """Audio frequency bars, low to high."""
    return Node("""
        let x = (p.x / T.x * T.y * 0.5 + 0.5) * 64.0;
        if (x < 0.0 || x >= 64.0) { return vec4f(0.0); }
        let h = audio_bin(i32(x)) * height;
        return vec4f(step(p.y, h - 0.8) * step(-0.8, p.y) * step(abs(fract(x) - 0.5), 0.5 - gap * 0.5));""",
        params=dict(height=height, gap=gap), needs_audio=True)


def waveform(height=0.5, width=0.02):
    """The audio signal as a line."""
    return Node("""
        let x = (p.x / T.x * T.y * 0.5 + 0.5) * 127.0;
        let d = abs(p.y - audio_wave(x) * height);
        return vec4f(1.0 - smoothstep(width * 0.5, width * 0.5 + 0.01, d));""",
        params=dict(height=height, width=width), needs_audio=True)


def shader(body, **params):
    """Custom WGSL source: shader("return vec4f(fract(p * n), 0.0, 1.0);", n=4)"""
    return Node(body, params=params)


# Cosine palettes: colour = a + b * cos(2pi * (c * x + d))
PALETTES = {
    "rainbow": ((.5, .5, .5), (.5, .5, .5), (1, 1, 1), (0, .33, .67)),
    "sunset": ((.5, .3, .35), (.5, .35, .35), (.5, .5, .5), (.5, .62, .25)),
    "ocean": ((.1, .4, .5), (.1, .4, .5), (.5, .5, .5), (.5, .55, .45)),
    "neon": ((.5, .25, .6), (.5, .35, .4), (1, 1, 1), (.8, .25, .5)),
    "fire": ((.6, .3, .1), (.6, .4, .15), (.5, .5, .5), (.5, .58, .68)),
    "ice": ((.5, .6, .7), (.5, .4, .3), (.5, .5, .5), (.6, .55, .5)),
    "forest": ((.25, .4, .2), (.25, .4, .2), (.7, .5, .6), (.6, .5, .45)),
}
