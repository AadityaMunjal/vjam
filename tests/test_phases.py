"""Saving a sketch must never make anything that moves jump."""
import pytest

from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.runner import Live
from vjam.signals import Phase

DT = 0.1


class Session:
    """A show whose sketch is edited while it plays."""

    def __init__(self, path, engine):
        self.path, self.n = path, 0
        self.engine, self.controls = engine, Controls()
        engine.program = None
        engine.resize(8, 8)
        self.live = Live(path, engine)

    def save(self, code):
        self.path.write_text("from vjam import *\n" + code)
        return self.live.load()

    def play(self, seconds=DT):
        """Play for a while, then return every parameter's value."""
        for _ in range(round(seconds / DT)):
            self.n += 1
            self.controls.begin_frame()
            self.engine.draw(Frame(self.n * DT, DT, self.n, controls=self.controls))
        return list(self.engine.program.values)


@pytest.fixture(scope="module")
def engine():
    return Engine()


@pytest.fixture
def show(tmp_path, engine):
    return Session(tmp_path / "s.py", engine)


def spin(*speeds):
    return "out(solid(0)" + "".join(f".rotate(speed={s})" for s in speeds) + ")"


def turns(show, *args):
    """How far each .rotate() has got, first one first."""
    values = show.play(*args)
    return [v for v, p in zip(values, show.engine.program.graph.params) if isinstance(p, Phase)]


STEADY = "signal(lambda t: {})"


@pytest.mark.parametrize("before, after", [
    ("0.1", "0.11"), (STEADY.format(0.1), STEADY.format(0.11)),
    ("0.1", STEADY.format(0.11)), (STEADY.format(0.1), "0.11")])
def test_a_new_speed_carries_on_from_the_old_one(show, before, after):
    show.save(f"out(osc(8, speed={before}))")
    assert show.play(10)[1] == pytest.approx(1)
    show.save(f"out(osc(8, speed={after}))")
    assert show.play()[1] == pytest.approx(1 + 0.11 * DT)
    assert show.play(10)[1] == pytest.approx(1 + 0.11 * (10 + DT))


@pytest.mark.parametrize("node", [
    "solid(0).rotate(speed={})", "solid(0).scroll({})", "solid(0).scroll(0, {})",
    "noise(speed={})", "color_noise(speed={})", "voronoi(speed={})", "solid(0).glitch(rate={})",
    "solid(lfo({}, shape='saw'))", "solid(t * {})", "solid({} * t)", "solid(1 + t / (1 / {}))"])
def test_everything_with_a_speed(show, node):
    show.save(f"out({node.format(0.03)})")
    before = show.play(10)
    show.save(f"out({node.format(0.04)})")
    after = show.play()
    moved = {round(b - a, 9) for a, b in zip(before, after) if a != b}
    assert moved == {round(0.04 * DT, 9)}


def test_a_save_without_changes_is_seamless(show):
    code = "out(solid(0).rotate(speed=0.3).rotate(speed=signal(lambda t: t)))"
    show.save(code)
    show.play(5)
    show.save(code)
    saved = turns(show)
    show.controls, show.n, show.engine.program = Controls(), 0, None
    show.save(code)
    show.play(5)
    assert saved == pytest.approx(turns(show))


@pytest.mark.parametrize("before, after, kept", [
    ([1, 2, 3], [1, 5, 3], [0, 1, 2]),
    ([1, 2, 3], [1, 3], [0, 2]),  # removed one
    ([1, 2, 3], [2, 3], [1, 2]),
    ([1, 3], [1, 2, 3], [0, None, 1]),  # added one
    ([1, 2], [2, 2], [0, 1]),  # edited to match its neighbour
    ([1, 2, 3], [4, 2, 3, 3], [0, 1, 2, None]),
])
def test_only_what_was_edited_is_affected(show, before, after, kept):
    show.save(spin(*before))
    was = turns(show, 1)
    assert was == pytest.approx(before)
    show.save(spin(*after))
    now = turns(show)
    for speed, position, old in zip(after, now, kept):
        if old is not None:
            assert position == pytest.approx(was[old] + speed * DT)


def test_two_saves_between_frames(show):
    show.save(spin(0.1))
    show.play(10)
    show.save(spin(0.5))
    show.save(spin(0.7))
    assert turns(show) == pytest.approx([1 + 0.7 * DT])


def test_a_broken_save_changes_nothing(show):
    show.save(spin(0.1))
    show.play(10)
    assert not show.save(spin(0.5) + "\nnope()")
    assert turns(show) == pytest.approx([1 + 0.1 * DT])
    assert not show.save("out(shader('return banana;').rotate(speed=9))")
    show.save(spin(0.2))
    assert turns(show) == pytest.approx([1 + 0.3 * DT])


def test_an_impossible_speed_can_be_fixed(show, capsys):
    show.save(spin(0.1))
    show.play(1)
    show.save(spin("1e400"))  # infinite
    show.play()
    show.save(spin(0.1))
    assert turns(show) == pytest.approx([0.1 * (1 + 2 * DT)])  # as if it never happened


def test_changing_the_tempo_keeps_the_beat(show):
    show.save("out(solid(tempo(120).beats))")
    assert show.play(10)[0] == pytest.approx(20)
    show.save("out(solid(tempo(180).beats))")
    assert show.play()[0] == pytest.approx(20 + 3 * DT)


def test_tempos_with_different_speeds_stay_apart(show):
    show.save("out(solid(tempo(60).beats, tempo(120).beats, 0))")
    assert show.play(10)[:2] == pytest.approx([10, 20])
    show.save("out(solid(tempo(60).beats, tempo(240).beats, 0))")
    assert show.play(1)[:2] == pytest.approx([11, 24])
