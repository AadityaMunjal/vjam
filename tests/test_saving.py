"""Shaders compile while the old version plays, so a save never freezes the picture."""
import threading
import time

import pytest

from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.runner import Live


class Show:
    def __init__(self, path):
        self.path, self.n = path, 0
        self.engine, self.controls = Engine(), Controls()
        self.engine.resize(16, 16)
        self.live = Live(path, self.engine)
        self.gate = threading.Event()  # shaders finish compiling when this is set
        self.gate.set()
        make = self.engine._make

        def slowly(source, *args, **kw):
            if threading.current_thread() is not threading.main_thread():
                assert self.gate.wait(5)
            return make(source, *args, **kw)
        self.engine._make = slowly

    def save(self, code):
        self.path.write_text("from vjam import *\n" + code)
        self.live.poll()

    def frame(self):
        """One frame as run_live does it. Returns the colour on screen."""
        self.n += 1
        self.live.finish()
        self.controls.begin_frame()
        frame = Frame(self.n / 60, 1 / 60, self.n, controls=self.controls)
        return self.engine.read(frame)[8, 8, :3].tolist()

    def compiled(self):
        self.gate.set()
        self.live.wait()


@pytest.fixture
def show(tmp_path):
    (tmp_path / "s.py").write_text("from vjam import *\nout(solid(1, 0, 0))")
    show = Show(tmp_path / "s.py")
    assert show.live.load() and show.frame() == [255, 0, 0]
    yield show
    show.compiled()


def test_the_old_version_plays_while_the_new_one_compiles(show):
    show.gate.clear()
    show.save("out(solid(0, 1, 0).move(0))")
    assert [show.frame() for _ in range(3)] == [[255, 0, 0]] * 3
    show.compiled()
    assert show.frame() == [0, 255, 0]


def test_changing_numbers_needs_no_compiling(show):
    show.gate.clear()
    show.save("out(solid(0, 0, 1))")
    assert show.frame() == [0, 0, 255]


def test_a_broken_shader_is_reported_and_never_shown(show, capsys):
    show.save("out(shader('return banana;'))")
    show.live.wait()
    assert show.frame() == [255, 0, 0]
    assert "still showing" in capsys.readouterr().err
    assert show.live.error == ("no definition in scope for identifier: `banana`, "
                               "in the shader line: return banana;")
    show.save("out(solid(0, 1, 0))")
    assert show.frame() == [0, 255, 0] and show.live.error is None


def test_a_mistake_does_not_cancel_the_save_before_it(show):
    show.gate.clear()
    show.save("out(solid(0, 1, 0).move(0))")
    show.save("out(nope())")
    show.compiled()
    assert show.frame() == [0, 255, 0]
    assert "nope" in show.live.error  # still true of what's in the file


def test_only_the_newest_save_arrives(show):
    show.gate.clear()
    show.save("out(solid(0, 1, 0).move(0))")
    first = show.live.pending
    show.save("out(solid(0, 0, 1).hue(0))")
    show.gate.set()
    first.thread.join()
    show.live.wait()
    assert show.frame() == [0, 0, 255] and show.live.pending is None


def test_going_back_while_it_compiles(show):
    show.gate.clear()
    show.save("out(solid(0, 1, 0).move(0))")
    show.save("out(solid(1, 0, 0))")  # undone: that's what's playing already
    show.compiled()
    assert [show.frame() for _ in range(3)] == [[255, 0, 0]] * 3


def test_moving_things_move_on_while_it_compiles(show):
    show.save("out(solid(0).rotate(speed=1))")
    show.live.wait()
    show.frame()
    show.gate.clear()
    show.save("out(solid(0).rotate(speed=2).hue(0))")
    for _ in range(60):
        show.frame()
    turned = show.engine.program.values[4]
    show.compiled()
    show.frame()
    assert show.engine.program.values[4] == pytest.approx(turned + 2 / 60)


def test_the_sheet_changes_with_the_picture(show):
    show.gate.clear()
    show.save('out(solid(key("j")).move(0))')
    show.frame()
    assert not show.live.sheet.cues  # the presenter lists what's playing
    show.compiled()
    show.frame()
    assert [c.keys for c in show.live.sheet.cues] == [["j"]]


def test_a_real_compile_does_not_hold_up_frames(show):
    """However long it takes, polling returns straight away."""
    slow = "out(noise()" + "".join(f".blur(0.0{i})" for i in range(1, 9)) + f".hue({time.time()} * t))"
    start = time.perf_counter()
    show.gate.clear()
    show.save(slow)
    assert time.perf_counter() - start < 0.5 and show.live.pending
