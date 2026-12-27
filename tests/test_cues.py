import pytest

from vjam.controls import Controls
from vjam.cues import build_sheet
from vjam.runner import load_sketch


@pytest.fixture
def sheet(tmp_path):
    def load(code):
        (tmp_path / "s.py").write_text("from vjam import *\n" + code)
        node = load_sketch(tmp_path / "s.py")
        return node, build_sheet()
    return load


def rows(s):
    return [("/".join(c.keys), c.what, c.action) for c in s.cues]


def test_says_what_each_control_does(sheet):
    _, s = sheet('''
beat = tempo(120, tap="space")
q = key("q")
glitch_amount = key("w") | note(38)
words = text("HI", index=counter(key("right") | "x", "left")).zoom(1 + q)
stage = scenes({"1": noise(cc(21, start=0.5)), "2": osc()}, next="n")
show = stage.overlay(words, over="a", inside="s").film(key("9").toggle()).glitch(q)
show = (show
        + color("red") * key("j", "red flash").hit())
out(show.dots(glitch_amount))
''')
    assert rows(s) == [
        ("space", "tempo", "tap the beat"), ("q", "zoom, glitch", "hold"),
        ("w/note 38", "glitch amount", "hold"), ("right/x", "text", "+1"), ("left", "text", "-1"),
        ("cc 21", "noise", "knob"), ("n", "scenes", "next"), ("a", "overlay", "on top"),
        ("s", "overlay", "inside"), ("9", "film", "on/off"), ("j", "red flash", "hit")]
    assert len(s.tempos) == 1


def test_keys_made_on_one_line_are_separate(sheet):
    _, s = sheet('''
flashes = [key(k, player=2).hit() for k in "jk"]
r, g = (key(k) for k in "rg")
held = key("a") | note(36) | "b"
out(solid(flashes[0], flashes[1], r * g * held))''')
    assert [(c.keys, c.action) for c in s.cues] == [
        (["p2 j"], "hit"), (["p2 k"], "hit"), (["r"], "hold"), (["g"], "hold"),
        (["a", "note 36", "b"], "hold")]
    _, s = sheet('''
left, right = (hand(side).pinch for side in ("left", "right"))
out(noise().rotate(left).zoom(1 + right))''')
    assert [c.keys for c in s.cues] == [["left hand", "right hand"]]


def test_live_state(sheet):
    from vjam.engine import Engine, Frame
    node, s = sheet('''
out(noise(cc(21, start=0.5)).film(key("9").toggle()).screens(counter("0", start=1))
    .overlay(circle(), over="a", inside="s"))''')
    engine, controls = Engine(), Controls()
    engine.resize(8, 8)
    engine.load(node)
    knob, film, screens, over, inside = s.cues

    def play(*keys):
        for k in keys:
            controls.press(("key", k))
        controls.begin_frame()
        engine.draw(Frame(controls=controls))
        return [c.value(controls) for c in (knob, film, screens, over, inside)]
    assert play() == [0.5, False, 1, False, False]
    assert play("9", "0", "s") == [0.5, True, 2, False, True]
    assert film.pressed(controls) and not over.pressed(controls)
    controls.knob(3, 21, 0.25)
    assert play()[0] == 0.25


def test_scene_names_and_clicking(sheet):
    from vjam.engine import Frame
    node, _ = sheet('''
soft_clouds = noise()
stage = scenes({"1": soft_clouds, "2": osc().label("Stripes"), "3": osc()})
out(stage)''')
    assert node.titles() == ["soft clouds", "Stripes", ""]
    controls = Controls()
    controls.press(("scene", node.name, 1))
    controls.begin_frame()
    node.update(Frame(controls=controls))
    assert node.current == 1


def test_error_summary(tmp_path):
    from vjam.engine import Engine
    from vjam.runner import Live
    live = Live(tmp_path / "s.py", Engine())
    for code, message in [("x = (", "line 1"), ("\nfoo()", "name 'foo' is not defined (s.py line 2)"),
                          ("from vjam import *\nout(noise())", None)]:
        (tmp_path / "s.py").write_text(code)
        live.load()
        assert live.error is None if message is None else message in live.error
