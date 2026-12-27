"""Recording what caused a show, and drawing it again."""
import random
import shutil
import sqlite3
import time

import numpy as np
import pytest

from vjam.audio import AudioLevels, LiveInput
from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.runner import Live
from vjam.takes import Recorder, Take, pacing, render_take, replay

SIZE = (48, 32)


@pytest.fixture(scope="module")
def engine():
    return Engine()


class Gig:
    """Plays a sketch as run_live does, without a window. Keeps a copy of every frame."""

    def __init__(self, folder, engine, code, sound=False):
        self.sketch, self.engine = folder / "gig.py", engine
        engine.program = None
        engine.resize(*SIZE)
        self.write(self.sketch, code)
        self.live = Live(self.sketch, engine)
        assert self.live.load()
        self.tape = self.live.recorder = Recorder(folder / "friday", self.live.version)
        self.controls, self.audio = Controls(), None
        if sound:
            self.audio = LiveInput("no such device", self.tape.sound)
            self.tape.about(rate=self.audio.analyzer.rate)
        self.now, self.time, self.n, self.mouse, self.seen = 100.0, 0.0, 0, (0.0, 0.0, 0.0), []

    @staticmethod
    def write(file, code):
        file.write_text("from vjam import *\n" + code)

    def frame(self, *keys, dt=1 / 60, save=None, sound=None):
        for k in keys:
            self.controls.press(("key", k))
            self.controls.release(("key", k))
        if sound is not None:
            self.audio._callback(sound, len(sound), None, None)
        self.now += dt
        dt = min(dt, 0.1)
        self.time += dt
        self.n += 1
        self.live.finish()
        if save:
            self.write(*save)
            self.live.load(wait=False)
        self.controls.begin_frame()
        levels = self.audio.update(dt) if self.audio else AudioLevels()
        frame = Frame(self.time, dt, self.n, self.mouse, levels, self.controls)
        self.tape.frame(self.now, frame, SIZE, self.audio and self.audio.heard)
        self.seen.append(self.engine.read(frame).copy())

    def end(self):
        self.tape.close()
        return self.tape.path


@pytest.mark.parametrize("landing", ["", "landing(beat, bars=1)"])
def test_a_replay_matches_the_show_exactly(tmp_path, engine, landing):
    helper, luck = tmp_path / "gig_shapes.py", random.Random(1)
    Gig.write(helper, "dot = circle(0.3).move(rand(-0.5, 0.5, rate=20))")
    sketch = """
import random
import numpy as np
import gig_shapes
beat = tempo(120, tap="space")
keep(beat, "enter", beats=1)
stage = scenes({"1": gig_shapes.dot, "2": noise(speed=audio.bass) * np.random.rand(),
                key("3") | note(38): spectrum()}, fade=0.2)
red = key("j").hit() + key("f", player=2).hit()
show = feedback(stage + color("red") * red, zoom=1.05, hue=0.02)
show = show.rotate(speed=SPEED).move(mouse.x * 0.2, beat.pulse * 0.2) + waveform()
show = show.zoom(1 + hand("right").drag() * 0.3 + hands.gap * 0.2).hue(hand().speed + hand().x * 0.1)
out(show.vhs(cc(21)).screens(counter("0", start=1)) * random.uniform(0.6, 1))
""" + landing
    gig = Gig(tmp_path, engine, sketch.replace("SPEED", "0.3"), sound=True)
    keys = {5: ["j"], 12: ["2"], 20: ["space"], 35: ["space", "j"], 47: ["enter"], 50: ["1"], 61: ["0"], 80: ["3"]}
    saves = {30: (gig.sketch, sketch.replace("SPEED", "0.5")),
             40: (gig.sketch, "import random; random.random(); out(nope())"),
             55: (helper, "dot = rect(0.5, 0.5).move(rand(-0.5, 0.5, rate=20))"),
             56: (gig.sketch, sketch.replace("SPEED", "signal(lambda t: random.random())"))}
    wave = np.random.default_rng(1).normal(0, 0.2, (90, 700, 2)).astype(np.float32)
    for i in range(90):
        gig.mouse = (luck.uniform(-1, 1), 0.0, 0.0)
        if i % 7 == 0:
            gig.controls.knob(1, 21, luck.random())
        if i % 2 == 0:  # the camera is slower than the screen
            place = [luck.uniform(-1, 1) for _ in range(4)]
            gig.controls.queue += [(("hand", "right", *place[:2], 0.5, i / 90, 1.0), 1.0),
                                   (("hand", "left", *place[2:], 0.5, 0.0, 1.0), 1.0 * (i < 60))]
        if i == 64:
            gig.live.wait()  # so that it surely arrives in time to be compared
        if i == 70:
            stage = next(p.scenes for p in engine.program.graph.passes if p.scenes)
            gig.controls.press(("scene", stage.name, 1))  # clicked in the presenter view
        if i in (25, 77):
            gig.controls.press(("key", 2, "f"))  # a friend is playing too
        gig.frame(*keys.get(i, []), dt=0.4 if i == 45 else luck.uniform(0.01, 0.03),
                  save=saves.get(i), sound=wave[i, :luck.randrange(300, 700)] * (i % 20 < 5))
    assert gig.controls.memory["keep", "key:enter"][0].layers  # something was looping
    path = gig.end()
    assert len(Take(path).versions()) == 3  # the broken one and the one replaced don't count
    for file in (gig.sketch, helper):
        file.write_text("raise Exception('this has moved on since the show')")

    again = [e.capture().copy() for e, _ in replay(Take(path), SIZE)]
    assert len(again) == 90
    assert len({a.tobytes() for a in again}) == 90  # it was worth comparing
    different = [i for i, (a, b) in enumerate(zip(gig.seen, again)) if (a != b).any()]
    assert not different


def test_replaying_with_new_code(tmp_path, engine):
    gig = Gig(tmp_path, engine, 'out(solid(key("j").toggle(), 0, 0))')
    for k in ([], ["j"], [], ["j"]):
        gig.frame(*k)
    path = gig.end()
    fixed = tmp_path / "fixed.py"
    Gig.write(fixed, 'out(solid(0, 0, key("j").toggle()))')
    colours = [e.capture()[0, 0, :3].tolist() for e, _ in replay(Take(path), SIZE, fixed)]
    assert colours == [[0, 0, 0], [0, 0, 255], [0, 0, 255], [0, 0, 0]]


def test_recording_never_replaces_a_take(tmp_path, engine):
    paths = []
    for _ in range(3):
        gig = Gig(tmp_path, engine, "out(solid(1))")
        gig.frame()
        paths.append(gig.end().name)
    assert paths == ["friday.take", "friday-2.take", "friday-3.take"]


def test_a_take_can_be_read_after_a_crash(tmp_path, engine):
    """It's written as the show goes along, so nothing depends on closing it."""
    gig = Gig(tmp_path, engine, "out(solid(1))")
    for _ in range(5):
        gig.frame()
    time.sleep(1.5)
    shutil.copy(gig.tape.path, tmp_path / "copy.take")
    assert len(list(replay(Take(tmp_path / "copy.take"), SIZE))) == 5
    gig.end()


def test_a_full_disk_does_not_stop_the_show(tmp_path, engine, capsys):
    gig = Gig(tmp_path, engine, "out(solid(1))")
    gig.frame()
    gig.tape.queue.put(("insert into nowhere values (?)", (1,)))
    gig.tape.thread.join(5)
    gig.frame()
    gig.end()
    assert "stopped recording" in capsys.readouterr().err
    assert gig.tape.queue.qsize() <= 1  # nothing piles up in memory either


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("live", [35, 59.94, 60, 120])
def test_video_keeps_time_with_the_show(fps, live):
    luck = random.Random(1)
    clocks = [i / live + luck.uniform(-0.002, 0.002) * (i > 0) for i in range(6000)]
    counts = pacing(clocks, fps)
    behind = np.cumsum(counts) - np.array(clocks) * fps
    assert -0.5 <= behind.min() and behind.max() <= 2.5
    if fps == 60 and live >= 59 and live <= 60:  # hardly ever a repeat or a skip
        assert sum(n != 1 for n in counts) <= 8


def test_a_stall_holds_the_picture_that_was_up():
    assert pacing([0, 1 / 60, 11 / 60, 12 / 60], 60) == [1, 10, 1, 1]


def test_nowhere_to_record(tmp_path):
    with pytest.raises(OSError, match="can't record to"):
        Recorder(tmp_path / "no such folder" / "friday", (1, "s.py", "", {}))


def test_not_a_take(tmp_path):
    with pytest.raises(FileNotFoundError, match="no such take"):
        Take(tmp_path / "typo.take")
    assert not list(tmp_path.iterdir())
    (tmp_path / "a.take").write_text("hello there, this is not a take at all")
    with pytest.raises(ValueError, match="a.take isn't a take"):
        Take(tmp_path / "a.take")
    sqlite3.connect(tmp_path / "b.take").close()
    with pytest.raises(ValueError, match="b.take isn't a take"):
        Take(tmp_path / "b.take")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_rendering_a_take_to_video_with_its_sound(tmp_path, engine):
    import av
    gig = Gig(tmp_path, engine, 'out(solid(key("j")))', sound=True)
    for i in range(60):
        # A click in the sound at the same moment as the flash on screen.
        sound = np.zeros((735, 2), np.float32)
        sound[-100:] = 0.8 * (i == 30)
        gig.frame(*(["j"] if i == 30 else []), sound=sound)
    render_take(gig.end(), tmp_path / "gig.mp4")
    with av.open(str(tmp_path / "gig.mp4")) as video:
        images = [(float(f.time), f.to_ndarray(format="gray")) for f in video.decode(video=0)]
    assert images[0][1].shape[::-1] == SIZE
    shown = [(at, image.mean()) for at, image in images]
    with av.open(str(tmp_path / "gig.mp4")) as video:
        heard = [(float(f.time), np.abs(f.to_ndarray()).max()) for f in video.decode(audio=0)]
    assert len(shown) == 60
    flash = max(shown, key=lambda x: x[1])[0]
    click = max(heard, key=lambda x: x[1])[0]
    assert flash == pytest.approx(0.5, abs=0.02) and click == pytest.approx(flash, abs=0.05)
    render_take(gig.tape.path, tmp_path / "still.png", seconds=0.5, size=(20, 10))
    from PIL import Image
    assert Image.open(tmp_path / "still.png").size == (20, 10)
