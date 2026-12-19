import math

import numpy as np
import pytest

import liveviz as lv
from liveviz.audio import WINDOW, Analyzer
from liveviz.compiler import compile_graph
from liveviz.engine import Engine, Frame
from liveviz.runner import Live, load_sketch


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


a = lv.noise()
NODES = {
    "noise": a, "color_noise": lv.color_noise(), "voronoi": lv.voronoi(),
    "osc": lv.osc(offset=0.1), "circle": lv.circle(), "ring": lv.ring(),
    "polygon": lv.polygon(5), "rect": lv.rect(), "gradient": lv.gradient(0.1),
    "solid": lv.solid(0.5), "spectrum": lv.spectrum(), "waveform": lv.waveform(),
    "zoom": a.zoom(2), "rotate": a.rotate(0.1, speed=1), "move": a.move(0.1, 0.2),
    "scroll": a.scroll(1), "tile": a.tile(3), "mirror": a.mirror(), "kaleido": a.kaleido(),
    "pixelate": a.pixelate(8), "swirl": a.swirl(), "displace": a.displace(lv.color_noise()),
    "rgb_shift": a.rgb_shift(), "hue": a.hue(0.3), "saturate": a.saturate(),
    "brightness": a.brightness(2), "contrast": a.contrast(), "gamma": a.gamma(2),
    "threshold": a.threshold(), "posterize": a.posterize(), "tint": a.tint(1, 0.5, 0.2),
    "palette": a.palette("fire"), "sub": 1 - a, "div": a / 2, "add": a + a * lv.lfo(1),
    "lighten": a.lighten(lv.osc()), "darken": a.darken(0.2), "diff": a.diff(lv.osc()),
    "screen": a.screen(a), "mix": a.mix(lv.osc(), lv.gradient()), "mask": a.mask(lv.circle()),
    "over": lv.circle().over(a), "buffer": a.buffer(), "blur": a.blur(), "bloom": a.bloom(),
    "feedback": lv.feedback(a), "invert": lv.circle().invert(),
    "node as parameter": a.hue(lv.osc()),
    "blur inside feedback": a.feedback(lambda last: last.blur(0.01) * 0.9),
    "nested feedback": lv.feedback(lv.feedback(a).zoom(1.1), hue=0.1),
}


@pytest.mark.parametrize("name", NODES)
def test_every_node_draws(engine, name):
    levels = lv_levels()
    assert show(engine, NODES[name], count=2, audio=levels)[..., :3].max() > 0


def lv_levels():
    sound = np.sin(np.arange(WINDOW) / 44100 * math.tau * 100).astype(np.float32)
    return Analyzer(44100).process(sound, 1 / 60)


def test_every_palette_draws(engine):
    for name in lv.PALETTES:
        assert show(engine, lv.gradient().palette(name))[..., :3].max() > 0


def test_coordinates(engine):
    dot = lv.circle(0.1).move(0.5, 0.5)
    for size in [(64, 64), (128, 64)]:
        image = show(engine, dot, size=size)
        assert at(image, 0.5, 0.5) == [255] * 3
        assert at(image, -0.5, 0.5) == at(image, 0.5, -0.5) == [0] * 3
        assert (show(engine, dot.buffer(), size=size) == image).all()
    # A quarter turn anticlockwise takes the right side to the top.
    assert at(show(engine, lv.circle(0.1).move(0.5).rotate(0.25)), 0, 0.5) == [255] * 3


def test_colour_is_exact(engine):
    assert at(show(engine, lv.solid(1, 0.5, 0)), 0, 0) == pytest.approx([255, 128, 0], abs=1)
    assert at(show(engine, lv.solid(1, 0, 0).hue(1 / 3)), 0, 0) == pytest.approx([0, 255, 0], abs=1)


def test_feedback_leaves_a_fading_trail(engine):
    flash = lv.solid(lv.signal(lambda t: 1.0 if t == 0 else 0.0))
    image = show(engine, lv.feedback(flash, fade=0.5), count=3)
    assert at(image, 0, 0)[0] == pytest.approx(64, abs=2)


def test_feedback_survives_reload(engine):
    flash = lv.solid(lv.signal(lambda t: 1.0 if t == 0 else 0.0))
    show(engine, lv.feedback(flash, fade=1.0))
    engine.load(lv.feedback(lv.solid(0), fade=1.0).hue(0))
    assert at(engine.read(Frame(frame=1)).astype(int), 0, 0) == [255] * 3


def test_speed_signal_is_integrated(engine):
    """Motion must not jump when an audio-driven speed changes."""
    speed = lv.signal(lambda t: 2.0)
    phase = speed.integrate()
    frames = [Frame(frame=i, dt=0.5) for i in range(3)]
    assert [phase.eval(f) for f in frames] == [1, 2, 3]
    assert phase.eval(frames[-1]) == 3  # once per frame, however often it's read


def test_signals():
    f = Frame(time=0.25, frame=1)
    assert lv.lfo(1, 10, 20).eval(f) == pytest.approx(15)
    assert lv.lfo(1, shape="square").eval(f) == 1
    assert (1 - lv.t * 2).eval(f) == 0.5
    assert (2 / lv.signal(lambda t: 4)).eval(f) == 0.5
    with pytest.raises(TypeError, match="changes over time"):
        bool(lv.t)


def test_audio_is_only_used_when_needed():
    assert not compile_graph(lv.noise()).needs_audio
    assert compile_graph(lv.noise(speed=lv.audio.bass * 2)).needs_audio
    assert compile_graph(lv.noise() + lv.spectrum()).needs_audio


def test_broken_signal_holds_last_value(engine, capsys):
    node = lv.solid(lv.signal(lambda t: 1 / (1 if t == 0 else 0)))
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
    sketch.write_text("from liveviz import *\nout(solid(1))")
    live = Live(sketch, engine)
    assert live.load()
    good = engine.program
    sketch.write_text("from liveviz import *\n" + bad)
    live.poll()
    assert engine.program is good
    assert at(engine.read(Frame(frame=1)).astype(int), 0, 0) == [255] * 3
    sketch.write_text("from liveviz import *\nout(solid(0))  # fixed")
    live.poll()
    assert at(engine.read(Frame(frame=2)).astype(int), 0, 0) == [0] * 3


def test_helpful_errors():
    with pytest.raises(TypeError, match="radius must be a number"):
        lv.circle("big")
    with pytest.raises(ValueError, match="sunset"):
        lv.noise().palette("nope")
    with pytest.raises(TypeError, match="speed"):
        lv.noise(speed=lv.noise())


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
