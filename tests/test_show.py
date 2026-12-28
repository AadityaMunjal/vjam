"""Scenes, video, images and text, played through the real renderer."""
import numpy as np
import pytest
from PIL import Image

import vjam as vj
from vjam.controls import Controls
from vjam.engine import Engine, Frame


class Show:
    def __init__(self, node, size=(64, 64)):
        self.engine = Engine()
        self.engine.resize(*size)
        self.engine.load(node)
        self.controls, self.n = Controls(), 0

    def frame(self, *keys, dt=0.1):
        for k in keys:
            self.controls.press(("key", k), 1.0)
            self.controls.release(("key", k))
        self.controls.begin_frame()
        self.n += 1
        self.image = self.engine.read(Frame(self.n * dt, dt, self.n, controls=self.controls,
                                            offline=True)).astype(int)
        return self.image[32, 32, :3].tolist()


RED, GREEN, BLUE = [255, 0, 0], [0, 255, 0], [0, 0, 255]
red, green, blue = vj.solid(1, 0, 0), vj.solid(0, 1, 0), vj.solid(0, 0, 1)


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """One second at 10 fps. Frame n has brightness n * 20."""
    import av
    path = tmp_path_factory.mktemp("media") / "clip.mp4"
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=10)
        context = stream.codec_context
        context.width = context.height = 64
        context.pix_fmt = "yuv420p"
        for i in range(10):
            frame = av.VideoFrame.from_ndarray(np.full((64, 64, 3), i * 20, np.uint8), "rgb24")
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    return path


def test_switching_scenes():
    show = Show(vj.scenes({"1": red, "2": green, vj.key("3") | vj.note(38): blue},
                          next="right", prev="left"))
    assert [show.frame(k) for k in ("", "2", "3", "right", "left", "1", "x")] == \
        [RED, GREEN, BLUE, RED, BLUE, RED, RED]
    show.controls.press(("note", 1, 38), 0.2)
    assert show.frame() == BLUE


def test_crossfade():
    show = Show(vj.scenes({"1": red, "2": green}, fade=0.4))
    show.frame()
    assert show.frame("2") == RED
    assert show.frame() == pytest.approx([191, 64, 0], abs=2)
    for _ in range(3):
        last = show.frame()
    assert last == GREEN


def test_only_visible_scenes_are_drawn():
    show = Show(vj.scenes({str(i): vj.noise().blur() for i in range(9)}))
    show.frame()
    assert len(show.engine.program.visible()) == 6
    # Each scene is noise, shrink, two blur passes and enlarge. Then one for scenes().
    assert len(show.engine.program.steps) == 9 * 5 + 1


def test_scene_survives_reload():
    show = Show(vj.scenes({"1": red, "2": green}))
    show.frame("2")
    show.engine.load(vj.scenes({"1": red, "2": blue}).hue(0))
    assert show.frame() == BLUE


def test_returning_scene_has_no_old_trails():
    flash = vj.solid(vj.key("j"))
    show = Show(vj.scenes({"1": vj.feedback(flash, fade=1.0), "2": green}))
    show.frame("j")
    assert show.frame() == [255] * 3
    show.frame("2")
    show.frame()
    assert show.frame("1") == [0] * 3


def test_video_plays_loops_and_restarts(clip):
    show = Show(vj.video(clip, restart="r"))
    levels = [show.frame()[0] for _ in range(12)]
    # dt is one clip frame, so frame 1 shows picture 1 and it wraps after 9.
    assert levels == pytest.approx([20, 40, 60, 80, 100, 120, 140, 160, 180, 0, 20, 40], abs=4)
    assert show.frame("r")[0] == pytest.approx(0, abs=4)
    show.engine.close()


def test_video_keeps_playing_through_reload(clip):
    show = Show(vj.video(clip))
    for _ in range(4):
        show.frame()
    show.engine.load(vj.video(clip).hue(0))
    assert show.frame()[0] == pytest.approx(100, abs=4)
    show.engine.load(red)
    show.frame()
    show.engine.close()


def test_video_pauses_while_hidden(clip):
    show = Show(vj.scenes({"1": vj.video(clip), "2": green}))
    show.frame()
    show.frame("2")
    show.frame()
    assert show.frame("1")[0] == pytest.approx(40, abs=4)
    show.engine.close()


@pytest.mark.parametrize("sharp", [False, True])
def test_image_orientation_and_fit(tmp_path, sharp):
    pixels = np.zeros((2, 4, 3), np.uint8)
    pixels[0, :2], pixels[1, 2:] = (255, 0, 0), (0, 0, 255)  # red top left, blue bottom right
    Image.fromarray(pixels).save(tmp_path / "a.png")
    show = Show(vj.image(tmp_path / "a.png", sharp=sharp), size=(128, 64))
    show.frame()
    assert show.image[4, 4, :3].tolist() == RED
    assert show.image[60, 120, :3].tolist() == BLUE
    show = Show(vj.image(tmp_path / "a.png", fit="contain"))  # letterboxed in a square
    show.frame()
    assert show.image[4, 4, :3].tolist() == [0, 0, 0] and show.image[20, 4, :3].tolist() == RED


def test_text_pages_and_mask():
    words = vj.text(["I", "", "WIDE WORDS"], index=vj.counter("right"), size=1)
    show = Show(words.over(red))
    assert show.frame() == [255] * 3 and show.image[2, 2, :3].tolist() == RED
    assert show.frame("right") == RED  # an empty page
    show.frame("right")
    assert 0 < (show.image[..., 1] > 128).mean() < 0.5
    masked = Show(red.mask(vj.text("I", size=1)))
    assert masked.frame() == RED and masked.image[2, 2, :3].tolist() == [0, 0, 0]


def test_long_text_fits_on_screen():
    show = Show(vj.text("AN EXTREMELY LONG LINE OF LYRICS " * 5, size=1.5), size=(128, 64))
    show.frame()
    lit = show.image[..., 0] > 60
    assert lit.any() and not lit[0].any() and not lit[-1].any()
    assert not lit[:, 0].any() and not lit[:, -1].any()


def test_pages():
    assert vj.pages("\n one\ntwo \n\n \n three\n") == ["one\ntwo", "three"]


def test_glitch_is_invisible_at_zero():
    a, b = Show(vj.voronoi(speed=0)), Show(vj.voronoi(speed=0).glitch(vj.key("q")))
    a.frame(), b.frame()
    assert (a.image == b.image).all()
    b.frame("q")
    assert (a.image != b.image).any()


def test_helpful_errors(tmp_path):
    with pytest.raises(FileNotFoundError, match="nope.mp4"):
        vj.video(tmp_path / "nope.mp4")
    with pytest.raises(ValueError, match="no font called"):
        vj.text("hi", font="Papyruss")
    with pytest.raises(TypeError, match="scenes"):
        vj.scenes([red])


def test_effects_work_on_scenes():
    stage = vj.scenes({"1": red, "2": green})
    for name in dir(vj.Node):
        if not name.startswith("_") and callable(getattr(vj.Node, name)):
            assert callable(getattr(stage, name)), f"Scenes hides Node.{name}"
    assert Show(stage.mix(blue, 1)).frame() == BLUE


def test_image_from_array():
    show = Show(vj.image(np.full((4, 4, 3), (0, 255, 0), np.uint8)))
    assert show.frame() == GREEN


@pytest.mark.parametrize("sharp", [False, True])
def test_low_resolution_buffer(sharp):
    show = Show(vj.gradient().buffer(height=4, sharp=sharp))
    show.frame()
    assert (len(np.unique(show.image[32, :, 0])) == 4) == sharp
    half = Show(vj.scenes({"1": vj.rect(1, 2, soft=0).move(0.5).buffer(height=8)}))
    half.frame()
    assert half.image[32, 60, 0] == 255 and half.image[32, 4, 0] == 0


def test_live_text_is_prompt():
    """Stepping through prepared pages is instant, and a burst lands on the last one."""
    import time
    node = vj.text([f"PAGE {i}" for i in range(12)], index=vj.counter("right"),
                   font=["Arial Black", None])
    player, controls = node.player(), Controls()

    def step(presses):
        for _ in range(presses):
            controls.press(("key", "right"))
        controls.begin_frame()
        player.update(node, Frame(controls=controls), (1280, 720), True)
        return player.shown and player.shown[0]

    def wait_for(page):
        end = time.time() + 5
        while step(0) != page:
            assert time.time() < end
            time.sleep(0.005)
    wait_for("PAGE 0")
    time.sleep(1.5)
    assert step(1) == "PAGE 1"
    assert step(3) == "PAGE 4"
    player.close()


LOOKS = {"screens": lambda n, x: n.screens(1 + 2 * x), "film": lambda n, x: n.film(x),
         "dots": lambda n, x: n.dots(x), "vhs": lambda n, x: n.vhs(x)}


@pytest.mark.parametrize("name", LOOKS)
def test_looks_do_nothing_at_zero(name):
    """So a show can keep them all in the chain and switch them with keys."""
    plain, look = Show(vj.osc(offset=0.2)), Show(LOOKS[name](vj.osc(offset=0.2), vj.key("8")))
    plain.frame(), look.frame()
    assert (plain.image == look.image).all()
    plain.frame(), look.frame("8")
    assert (plain.image != look.image).any() and look.image[..., :3].max() > 0


def test_film_is_grey_and_screens_repeat():
    film = Show(vj.osc(offset=0.2).film())
    film.frame()
    assert np.ptp(film.image[..., :3], axis=2).max() < 10
    wall = Show(red.screens(3, gap=0.1, crt=0))
    wall.frame()
    assert wall.image[10, 10, :3].tolist() == RED and wall.image[21, 21, :3].tolist() == [0] * 3


def test_feedback_without_blending():
    show = Show(vj.feedback(red, lambda last: last + vj.solid(0, 0.25, 0), blend="none"))
    show.frame()
    assert show.frame() == pytest.approx([0, 128, 0], abs=1)


def test_editing_an_imported_file_reloads(tmp_path):
    from vjam.runner import Live
    (tmp_path / "my_colours.py").write_text("from vjam import solid\nmain = solid(1, 0, 0)")
    (tmp_path / "s.py").write_text("from vjam import *\nimport my_colours\nout(my_colours.main)")
    engine = Engine()
    engine.resize(8, 8)
    live = Live(tmp_path / "s.py", engine)
    assert live.load()
    (tmp_path / "my_colours.py").write_text("from vjam import solid\nmain = solid(0, 1, 0)")
    live.poll()
    assert engine.read(Frame(frame=1))[4, 4, :3].tolist() == GREEN
    program = engine.program
    live.poll()
    assert engine.program is program  # nothing changed, nothing reloaded


def test_overlay():
    words = vj.rect(1, 1)  # covers the centre but not the corner
    show = Show(red.overlay(words, over="a", inside="s", fade=0))

    def press(*keys):
        centre = show.frame(*keys)
        return centre, show.image[2, 2, :3].tolist()
    white, black = [255] * 3, [0] * 3
    assert press() == (RED, RED)
    assert press("a") == (white, RED)
    assert press("s") == (RED, black)
    assert press("s") == (RED, RED)
    only = Show(red.overlay(words, inside="s", fade=0))
    only.frame("s")
    assert only.image[2, 2, :3].tolist() == black
    with pytest.raises(ValueError, match="needs an"):
        red.overlay(words)


def test_overlay_keeps_its_look_while_fading_out():
    show = Show(red.overlay(vj.rect(1, 1), over="a", inside="s", fade=1))
    for k in ["s"] + [""] * 40:
        show.frame(k)
    show.frame("s")
    assert show.frame() == RED and 0 < show.image[2, 2, 0] < 255


def test_colours():
    assert Show(vj.color("hotpink")).frame() == pytest.approx([255, 105, 180], abs=1)
    assert Show(vj.solid(1).tint("#ff8000")).frame() == pytest.approx([255, 128, 0], abs=1)
    with pytest.raises(ValueError, match="did you mean .*hotpink"):
        vj.color("hotpnik")


def clash(tmp_path, code):
    from vjam.controls import clashes
    from vjam.runner import load_sketch
    (tmp_path / "s.py").write_text("from vjam import *\n" + code + "\nout(noise())")
    load_sketch(tmp_path / "s.py")
    return clashes()


def test_key_clashes(tmp_path):
    found = clash(tmp_path, 'a = key("q").toggle()\nb = counter("q")')
    assert found == ["q is used for toggle (s.py line 2), counter (s.py line 3)"]
    assert "note 36" in clash(tmp_path, "note(36).hit()\nnote(36, channel=2).toggle()")[0]


@pytest.mark.parametrize("code", [
    'q = key("q")\nq.hit(); q.toggle()',  # one key, named once
    'scenes({"1": noise(), key("3") | "j": osc()})\nkey("j").hit()',  # jump and hit
    'key("q").toggle()\nkey("q").toggle()',  # the same thing twice
    'key("0").toggle()\nkey("0", shared=True)',
    'key("0").toggle()\nkey("shift+0").toggle()',
    "note(36, channel=1).hit()\nnote(36, channel=2).toggle()",
])
def test_not_clashes(tmp_path, code):
    assert clash(tmp_path, code) == []


def test_previews_show_hidden_scenes_without_disturbing_the_show(clip):
    trail = vj.feedback(vj.solid(0.25, 0, 0), fade=1.0, blend="add")
    stage = vj.scenes({"1": green, "2": blue, "3": trail, "4": vj.video(clip)})
    plain, show = Show(stage), Show(stage)
    show.engine.previewing = True
    for _ in range(3):
        plain.frame(), show.frame()
        reads = show.engine.program.graph.passes[-1].reads
        show.engine.draw_previews([i for _, i in reads[1:]])
    assert (plain.image == show.image).all()
    views = [show.engine.scene_view(len(show.engine.program.steps) - 1, n) for n in range(4)]
    assert views[0] is show.engine.program.surface.view(reads[0][1])  # live, full size
    assert views[1].size[:2] == (216, 216)
    plain.engine.close(), show.engine.close()
