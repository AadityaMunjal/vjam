import math

import numpy as np
import pytest

import vjam as vj
from vjam.audio import WINDOW, Analyzer
from vjam.compiler import compile_graph
from vjam.engine import Engine, Frame
from vjam.runner import Live, load_sketch


@pytest.fixture(scope="module")
def engine():
    return Engine()


def show(engine, node, count=1, size=(64, 64), start=0, **kw):
    engine.program = None
    engine.resize(*size)
    engine.load(node)
    for i in range(start, start + count):
        image = engine.read(Frame(time=i / 60, frame=i, **kw))
    return image.astype(int)


def at(image, x, y):
    """Red, green, blue at a position in sketch coordinates."""
    h, w, _ = image.shape
    return image[int((1 - y) / 2 * h), int((x * h / w + 1) / 2 * w), :3].tolist()


a = vj.noise()
NODES = {
    "noise": a, "color_noise": vj.color_noise(), "voronoi": vj.voronoi(),
    "osc": vj.osc(offset=0.1), "circle": vj.circle(), "ring": vj.ring(),
    "polygon": vj.polygon(5), "rect": vj.rect(), "gradient": vj.gradient(0.1),
    "solid": vj.solid(0.5), "spectrum": vj.spectrum(), "waveform": vj.waveform(),
    "zoom": a.zoom(2), "rotate": a.rotate(0.1, speed=1), "move": a.move(0.1, 0.2),
    "scroll": a.scroll(1), "tile": a.tile(3), "mirror": a.mirror(), "kaleido": a.kaleido(),
    "pixelate": a.pixelate(8), "swirl": a.swirl(), "displace": a.displace(vj.color_noise()),
    "rgb_shift": a.rgb_shift(), "hue": a.hue(0.3), "saturate": a.saturate(),
    "brightness": a.brightness(2), "contrast": a.contrast(), "gamma": a.gamma(2),
    "threshold": a.threshold(), "posterize": a.posterize(), "tint": a.tint(1, 0.5, 0.2),
    "palette": a.palette("fire"), "sub": 1 - a, "div": a / 2, "add": a + a * vj.lfo(1),
    "lighten": a.lighten(vj.osc()), "darken": a.darken(0.2), "diff": a.diff(vj.osc()),
    "screen": a.screen(a), "mix": a.mix(vj.osc(), vj.gradient()), "mask": a.mask(vj.circle()),
    "over": vj.circle().over(a), "buffer": a.buffer(), "blur": a.blur(), "bloom": a.bloom(),
    "feedback": vj.feedback(a), "invert": vj.circle().invert(),
    "node as parameter": a.hue(vj.osc()),
    "blur inside feedback": a.feedback(lambda last: last.blur(0.01) * 0.9),
    "nested feedback": vj.feedback(vj.feedback(a).zoom(1.1), hue=0.1),
}


@pytest.mark.parametrize("name", NODES)
def test_every_node_draws(engine, name):
    levels = lv_levels()
    assert show(engine, NODES[name], count=2, audio=levels)[..., :3].max() > 0


def test_layers_have_clean_edges(engine):
    white, shape = vj.solid(1), vj.circle(0.5, soft=0.3)
    grey = vj.solid(0.5)
    assert show(engine, shape.over(white))[..., :3].min() == 255
    assert show(engine, white.mask(shape).over(white))[..., :3].min() == 255
    # Stacking order doesn't matter to the edges either.
    a, b = shape * 0.8, shape.move(0.4) * 0.3
    one, other = (show(engine, x) for x in (a.over(b).over(grey), a.over(b.over(grey))))
    assert abs(one - other).max() <= 1
    # Outside a shape nothing shows, whatever its colour was turned into there.
    for look in (shape.invert(), shape.palette("rainbow"), shape.contrast(3), shape - 0.5):
        assert at(show(engine, look.over(grey)), 0.95, 0.95) == at(show(engine, grey), 0, 0)


@pytest.mark.parametrize("fade", [0, 1])
def test_overlay_has_clean_edges(engine, fade):
    from vjam.controls import Controls
    node, controls = vj.solid(1).overlay(vj.circle(0.5, soft=0.3), over="a", fade=fade), Controls()
    engine.program = None
    engine.resize(64, 64)
    engine.load(node)
    controls.press(("key", "a"))
    for i in range(10):
        controls.begin_frame()
        image = engine.read(Frame(i / 60, 1 / 60, i, controls=controls))
        assert image[..., :3].min() >= 254


def lv_levels():
    sound = np.sin(np.arange(WINDOW) / 44100 * math.tau * 100).astype(np.float32)
    return Analyzer(44100).process(sound, 1 / 60)


def test_every_palette_draws(engine):
    for name in vj.PALETTES:
        assert show(engine, vj.gradient().palette(name))[..., :3].max() > 0


def test_coordinates(engine):
    dot = vj.circle(0.1).move(0.5, 0.5)
    for size in [(64, 64), (128, 64)]:
        image = show(engine, dot, size=size)
        assert at(image, 0.5, 0.5) == [255] * 3
        assert at(image, -0.5, 0.5) == at(image, 0.5, -0.5) == [0] * 3
        assert (show(engine, dot.buffer(), size=size) == image).all()
    # A quarter turn anticlockwise takes the right side to the top.
    assert at(show(engine, vj.circle(0.1).move(0.5).rotate(0.25)), 0, 0.5) == [255] * 3


def test_colour_is_exact(engine):
    assert at(show(engine, vj.solid(1, 0.5, 0)), 0, 0) == pytest.approx([255, 128, 0], abs=1)
    assert at(show(engine, vj.solid(1, 0, 0).hue(1 / 3)), 0, 0) == pytest.approx([0, 255, 0], abs=1)


def test_feedback_leaves_a_fading_trail(engine):
    flash = vj.solid(vj.signal(lambda t: 1.0 if t == 0 else 0.0))
    image = show(engine, vj.feedback(flash, fade=0.5), count=3)
    assert at(image, 0, 0)[0] == pytest.approx(64, abs=2)


def test_feedback_survives_reload(engine):
    flash = vj.solid(vj.signal(lambda t: 1.0 if t == 0 else 0.0))
    show(engine, vj.feedback(flash, fade=1.0))
    engine.load(vj.feedback(vj.solid(0), fade=1.0).hue(0))
    assert at(engine.read(Frame(frame=1)).astype(int), 0, 0) == [255] * 3


def test_speed_signal_is_integrated(engine):
    """Motion must not jump when an audio-driven speed changes."""
    speed = vj.signal(lambda t: 2.0)
    phase = speed.integrate()
    frames = [Frame(frame=i, dt=0.5) for i in range(3)]
    assert [phase.eval(f) for f in frames] == [1, 2, 3]
    assert phase.eval(frames[-1]) == 3  # once per frame, however often it's read


def test_signals():
    f = Frame(time=0.25, frame=1)
    assert vj.lfo(1, 10, 20).eval(f) == pytest.approx(15)
    assert vj.lfo(1, shape="square").eval(f) == 1
    assert (1 - vj.t * 2).eval(f) == 0.5
    assert (2 / vj.signal(lambda t: 4)).eval(f) == 0.5
    with pytest.raises(TypeError, match="changes over time"):
        bool(vj.t)


def test_audio_is_only_used_when_needed():
    assert not compile_graph(vj.noise()).needs_audio
    assert compile_graph(vj.noise(speed=vj.audio.bass * 2)).needs_audio
    assert compile_graph(vj.noise() + vj.spectrum()).needs_audio


def test_broken_signal_holds_last_value(engine, capsys):
    node = vj.solid(vj.signal(lambda t: 1 / (1 if t == 0 else 0)))
    assert at(show(engine, node, count=3), 0, 0) == [255] * 3
    assert capsys.readouterr().err.count("ZeroDivisionError") == 1


@pytest.mark.parametrize("bad", [
    "out(noise(",  # syntax error
    "out(nope())",
    "noise()",  # never shows anything
    "import sys; sys.exit()",
    "out(shader('return banana;'))",  # invalid WGSL
])
def test_bad_save_keeps_last_working_version(engine, tmp_path, bad):
    sketch = tmp_path / "s.py"
    sketch.write_text("from vjam import *\nout(solid(1))")
    live = Live(sketch, engine)
    assert live.load()
    good = engine.program
    sketch.write_text("from vjam import *\n" + bad)
    live.poll()
    assert engine.program is good
    assert at(engine.read(Frame(frame=1)).astype(int), 0, 0) == [255] * 3
    sketch.write_text("from vjam import *\nout(solid(0))  # fixed")
    live.poll()
    assert at(engine.read(Frame(frame=2)).astype(int), 0, 0) == [0] * 3


def test_helpful_errors():
    with pytest.raises(TypeError, match="radius must be a number"):
        vj.circle("big")
    with pytest.raises(ValueError, match="sunset"):
        vj.noise().palette("nope")
    with pytest.raises(TypeError, match="speed"):
        vj.noise(speed=vj.noise())


def test_audio_bands():
    def levels(freq, volume=0.5):
        an = Analyzer(44100)
        time = np.arange(WINDOW) / 44100
        return an.process((volume * np.sin(time * math.tau * freq)).astype(np.float32), 1 / 60)
    low, high = levels(80), levels(6000)
    assert low.bass > 0.9 and low.beat == 1
    assert high.high > 0.9 and high.bass < 0.1
    assert low.spectrum.argmax() < 12 and high.spectrum.argmax() > 50
    silent = levels(80, 0)
    assert silent.bass == silent.level == silent.beat == 0 and silent.spectrum.max() == 0


def test_examples_load(engine):
    from pathlib import Path
    for path in (Path(__file__).parent.parent / "examples").glob("*.py"):
        assert show(engine, load_sketch(path), count=3)[..., :3].max() > 0, path


def test_wide_blurs_are_drawn_small():
    def blur_heights(radius):
        return [p.height for p in compile_graph(vj.circle().blur(radius)).passes
                if "i <= 12" in p.source]
    assert blur_heights(0.12) == [256, 256]
    assert blur_heights(0.03) == [512, 512]
    assert blur_heights(0.12) == blur_heights(0.13)  # small edits don't recompile
    # Full resolution when there's detail to lose, or the radius isn't known ahead.
    assert blur_heights(0.005) == blur_heights(0.0) == blur_heights(vj.t) == [None, None]


@pytest.mark.parametrize("radius", [0.03, 0.12, 0.4])
def test_wide_blur_matches_an_exact_one(engine, radius):
    def exact(src, d):
        return src.buffer().shader(f"""
            var sum = vec4f(0.0); var total = 0.0;
            for (var i = -200; i <= 200; i++) {{
                let x = f32(i) / 200.0; let w = exp(-4.0 * x * x);
                sum += A(p + {d} * x * radius) * w; total += w;
            }}
            return sum / total;""", radius=radius)
    src = vj.circle(0.02).tile(5).buffer()  # small enough to be missed by sparse samples
    size = (1280, 720)
    want = show(engine, exact(exact(src, "vec2f(1.0, 0.0)"), "vec2f(0.0, 1.0)"), size=size)
    assert abs(show(engine, src.blur(radius), size=size) - want).max() <= 3
