"""A save that glides in instead of cutting."""
import numpy as np
import pytest

import vjam as vj
from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.landing import Landing
from vjam.media import Media
from vjam.runner import Live

DT = 0.1


@pytest.fixture(scope="module")
def engine():
    return Engine()


class Session:
    def __init__(self, path, engine):
        self.path, self.n, self.engine, self.controls = path, 0, engine, Controls()
        engine.program, engine.leaving = None, []
        engine.resize(32, 32)
        self.live = Live(path, engine)

    def save(self, code):
        self.path.write_text("from vjam import *\n" + code)
        return self.live.load()

    def swap(self, node, seconds=None):
        self.engine.load(node, (), seconds and Landing(seconds))

    def play(self, frames=1, *keys):
        """The colour in the middle of the screen after some frames."""
        for _ in range(frames):
            for k in keys:
                self.controls.press(("key", k))
                self.controls.release(("key", k))
            keys, self.n = (), self.n + 1
            self.controls.begin_frame()
            self.image = self.engine.read(Frame(self.n * DT, DT, self.n, controls=self.controls,
                                                offline=True)).astype(int)
        return self.image[16, 16, :3].tolist()


@pytest.fixture
def show(tmp_path, engine):
    session = Session(tmp_path / "s.py", engine)
    yield session
    engine.close()


def eased(x):
    return x * x * (3 - 2 * x)


def test_numbers_glide_without_drawing_twice(show):
    show.save("out(solid(0))")
    show.play()
    show.save("landing(1)\nout(solid(1))")
    greys = []
    for _ in range(12):
        greys.append(show.play()[0])
        assert not show.engine.leaving
    assert greys == pytest.approx([255 * eased(min(i / 10, 1)) for i in range(12)], abs=1)


def test_a_new_structure_crossfades(show):
    show.save("out(solid(1, 0, 0))")
    show.play()
    show.save("landing(1)\nout(solid(0, 0, 1).move(0))")
    assert show.play() == [255, 0, 0]
    assert show.play(5) == pytest.approx([128, 0, 128], abs=1)
    assert len(show.engine.leaving) == 1
    assert show.play(5) == [0, 0, 255] and not show.engine.leaving


@pytest.mark.parametrize("saved, lands", [(6, 40), (17, 60), (39, 80)])
def test_it_lands_on_a_bar_line(show, saved, lands):
    """At 120 bpm and 10 frames a second, a bar is 20 frames. This one takes about two."""
    code = "beat = tempo(120)\nlanding(beat, bars=2)\nout(solid({}, beat.beats * 0, 0))"
    show.save(code.format(0))
    show.play(saved)
    show.save(code.format(1))
    show.play(lands - saved - 1)
    assert show.engine.program.glide
    assert show.play()[0] == 255 and not show.engine.program.glide


@pytest.mark.parametrize("line", ["", "landing(0)\n", "landing(tempo(120), bars=0)\n"])
@pytest.mark.parametrize("node", ["solid(1)", "solid(1).move(0)"])
def test_cutting(show, line, node):
    show.save("out(solid(0))")
    show.play()
    show.save(line + f"out({node})")
    assert show.play()[0] == 255
    assert not show.engine.leaving


@pytest.mark.parametrize("node", ["solid(1)", "solid(1).move(0)"])
def test_a_key_lands_it_now(show, node):
    show.save("out(solid(0))")
    show.play()
    show.save(f'landing(60, now="enter")\nout({node})')
    assert show.play(3)[0] < 10
    assert show.play(1, "enter")[0] == 255


def test_a_cut_ends_any_landing(show):
    show.save("out(solid(0))")
    show.play()
    show.save("landing(60)\nout(solid(1).move(0))")
    show.play(3)
    show.save("out(solid(0.5).move(0))")
    assert show.play()[0] == pytest.approx(128, abs=1) and not show.engine.leaving


def test_saving_again_on_the_way_never_jumps(show):
    """Numbers and structure change in every order, faster than any of it can land."""
    versions = ["solid(0)", "solid(1)", "solid(1).move(0)", "solid(0).move(0)", "solid(0.5)",
                "solid(1)", "solid(0).move(0)", "solid(1).move(0)"]
    show.save(f"out({versions[0]})")
    greys = [show.play()[0]]
    for node in versions[1:] * 2:
        show.save(f"landing(1.5)\nout({node})")
        greys += [show.play()[0] for _ in range(6)]
    greys += [show.play()[0] for _ in range(16)]
    assert greys[-1] == 255 and not show.engine.leaving
    assert np.abs(np.diff(greys)).max() < 60


def test_a_burst_of_saves_stays_cheap(show):
    show.swap(vj.solid(0))
    for i in range(8):
        show.swap(vj.solid(1).move(0) if i % 2 else vj.solid(1), 5)
        show.play()
        assert len(show.engine.leaving) <= 2


def test_quick_edits_share_their_textures(show):
    show.swap(vj.noise().feedback(), 5)
    show.play()
    surface = show.engine.program.surface
    for i in range(20):
        show.swap(vj.noise(scale=i).feedback(), 5)
        assert show.engine.program.surface is surface
        before = show.engine.program.glide[0]
        assert before.surface is None  # nothing full-size is kept for each step


def test_an_unchanged_save_changes_nothing(show):
    code = "landing(1)\nout(noise(speed=0.5).feedback().rotate(speed=0.1))"
    show.save(code)
    show.play(20)
    show.save(code)
    show.play(5)
    saved = show.image
    show.controls, show.n, show.engine.program = Controls(), 0, None
    show.save(code)
    show.play(25)
    assert abs(saved - show.image).max() <= 1


def test_the_new_tempo_counts_from_the_save(show):
    code = "beat = tempo({})\nlanding(9)\nout(solid(beat.beats * 0.01{}))"
    for change in ("", ").move(0"):
        show.save(code.format(120, ""))
        show.play(10)
        name = next(iter(show.live.sheet.tempos))
        before = show.controls.memory[name][0][0]
        show.save(code.format(240, change))
        show.play(5)
        assert show.controls.memory[name][0][0] == pytest.approx(before + 5 * DT * 4)


@pytest.mark.parametrize("slow, fast", [
    ("rotate(speed=1)", "rotate(speed=2)"), ("rotate(t * 1)", "rotate(t * 2)"),
    ("rotate(speed=signal(lambda t: 1))", "rotate(speed=signal(lambda t: 2))"),
    ("rotate(speed=1)", "rotate(speed=signal(lambda t: 2))")])
def test_a_speed_eases_across(show, slow, fast):
    """It never jumps, never goes faster than the faster one, and ends up at the new speed."""
    show.save(f"landing(2)\nout(solid(0).{slow})")
    param = 3 if "t *" in slow else 4  # its angle, or its phase

    def speeds(frames):
        at = []
        for _ in range(frames):
            show.play()
            at.append(show.engine.program.current()[param])
        return at
    at = speeds(300)[-1:]
    show.save(f"landing(2)\nout(solid(0).{fast})")
    at += speeds(8)
    show.save(f"landing(2)\nout(solid(0).{fast}) ")  # saved again on the way
    at += speeds(5)
    show.save(f"landing(2)\nout(solid(0).{slow})")  # and back
    at += speeds(30)
    steps = np.diff(at) / DT
    assert steps.min() > 1 - 1e-6 and 1.5 < steps.max() < 2 + 1e-6
    assert np.abs(np.diff(steps)).max() < 0.2 and steps[-1] == pytest.approx(1)


def test_trails_carry_on_in_both_versions(show):
    show.save('out(solid(key("j")).feedback(fade=1.0))')
    show.play(1, "j")
    assert show.play()[0] == 255
    show.save('landing(1)\nout(solid(key("j")).feedback(fade=0.5).move(0))')
    greys = [show.play()[0] for _ in range(11)]
    new = [255 * 0.5 ** (i + 1) for i in range(11)]
    ks = [eased(i / 10) for i in range(11)]
    assert greys == pytest.approx([255 * (1 - k) + n * k for k, n in zip(ks, new)], abs=2)


def test_a_broken_save_leaves_it_landing(show):
    show.save("out(solid(0))")
    show.play()
    show.save("landing(1)\nout(solid(1).move(0))")
    show.play(4)
    assert not show.save("landing(1)\nout(nope())")
    assert not show.save("landing(1)\nout(shader('return banana;'))")
    assert show.play(2)[0] == pytest.approx(128, abs=1)
    assert show.play(5)[0] == 255


def test_resizing_on_the_way(show):
    show.save("out(solid(1, 0, 0))")
    show.play()
    show.save("landing(1)\nout(solid(0, 0, 1).move(0))")
    show.play(3)
    show.engine.resize(40, 36)
    assert show.play(3) == pytest.approx([128, 0, 128], abs=1)
    assert show.image.shape[:2] == (36, 40)


class Reel(Media):
    """Media that counts how often it's asked for a picture."""

    def __init__(self, name="reel", look=None):
        super().__init__((name,), "cover")
        self.look = look
        self.players = []

    def player(self):
        self.players.append(self)
        self.updates, self.closed = [], False
        return self

    def update(self, node, ctx, size, visible):
        self.updates.append((ctx.frame, visible))

    def close(self):
        self.closed = True


def closed(reel):
    import time
    end = time.time() + 2  # it's closed on a thread of its own
    while not reel.closed and time.time() < end:
        time.sleep(0.01)
    return reel.closed


def test_a_video_in_both_versions_plays_once(show):
    first, again = Reel(), Reel()
    show.swap(first)
    show.play(3)
    show.swap(again.move(0), 1)
    show.play(20)
    assert not again.players and not first.closed  # the same player throughout
    assert first.updates == [(n, True) for n in range(1, 24)]


def test_a_video_only_in_the_old_version_plays_until_it_has_gone(show):
    reel = Reel()
    show.swap(reel)
    show.play()
    show.swap(vj.solid(1), 1)
    show.play(10)
    assert len(reel.updates) == 11 and not reel.closed
    show.play(2)
    assert closed(reel) and len(reel.updates) in (11, 12)


def test_going_back_finds_the_video_still_playing(show):
    reel, again = Reel(), Reel()
    show.swap(reel)
    show.play()
    show.swap(vj.solid(1), 1)
    show.play(3)
    show.swap(again, 1)
    show.play(15)
    assert not again.players and not reel.closed


def test_new_words_fade_in(show):
    wide = vj.text("■■■■", size=2, font=None)
    show.swap(vj.text(" ", size=2, font=None))
    show.play()
    show.swap(wide, 1)
    assert len(show.engine.leaving) == 1  # it's the same shader, but not only numbers changed
    first = show.play() and show.image[..., 0].max()
    middle = show.play(5) and show.image[..., 0].max()
    last = show.play(6) and show.image[..., 0].max()
    assert first == 0 and 0.4 * last < middle < 0.6 * last


def test_the_presenter_sees_both(show):
    show.swap(vj.solid(1, 0, 0))
    show.play()
    assert show.engine.picture() is show.engine.program.surface.view(-1)
    show.swap(vj.solid(0, 0, 1).move(0), 1)
    show.play(3)
    assert show.engine.picture().size[:2] == (32, 32)
    assert show.engine.picture() is not show.engine.program.surface.view(-1)


def test_bad_landings():
    for bad in ("fast", vj.t, -1, True):
        with pytest.raises((TypeError, ValueError), match="landing"):
            vj.landing(bad)
    with pytest.raises(ValueError, match="bars"):
        vj.landing(vj.tempo(120), bars=-1)
