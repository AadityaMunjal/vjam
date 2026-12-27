import time

import numpy as np
import pytest
import wgpu

from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.presenter import Presenter, Status, _key_text
from vjam.runner import Live

SKETCH = '''from vjam import *
stage = scenes({"1": solid(1, 0, 0), "2": solid(0, 1, 0)})
beat = tempo(120)
out(stage.film(key("9").toggle()).brightness(cc(21, start=1.0)) + beat.pulse * 0 + audio.bass * 0)
'''


class Desk:
    def __init__(self, tmp_path, code=SKETCH):
        (tmp_path / "s.py").write_text(code)
        self.engine = Engine()
        self.engine.resize(64, 36)
        self.live = Live(tmp_path / "s.py", self.engine)
        assert self.live.load()
        self.controls, self.n = Controls(), 0
        self.engine.previewing = True
        self.view = Presenter(self.engine, self.controls, "rgba8unorm")
        self.target = self.engine.device.create_texture(
            size=(900, 600, 1), format="rgba8unorm",
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC)

    def frame(self, **status):
        self.controls.begin_frame()
        self.n += 1
        frame = Frame(self.n / 60, 1 / 60, self.n, controls=self.controls)
        self.engine.draw(frame)
        self.view.draw(Status(sheet=self.live.sheet, audio=frame.audio, **status),
                       self.target.create_view(), 900, 600, 1.0)
        data = self.engine.device.queue.read_texture(
            {"texture": self.target}, {"bytes_per_row": 3600, "rows_per_image": 600},
            (900, 600, 1))
        return np.frombuffer(data, np.uint8).reshape(600, 900, 4)[..., :3].astype(int)

    def spot(self, test):
        return next(s for s in self.view.spots if test(s))

    def click(self, spot, along=0.5):
        x, y = spot[0] + spot[2] * along, spot[1] + spot[3] / 2
        self.view.pointer("pointer_down", x, y)
        self.view.pointer("pointer_up", x, y)


def test_shows_hidden_scenes_and_switches_by_click(tmp_path):
    desk = Desk(tmp_path)
    desk.frame()
    image = desk.frame()
    scene = desk.spot(lambda s: s[4] and s[4][0] == "scene" and s[4][2] == 1)
    x, y = int(scene[0] + scene[2] / 2), int(scene[1] + 20)
    assert image[y, x].tolist() == [0, 255, 0]
    desk.click(scene)
    desk.frame()
    assert desk.engine.capture()[18, 32, :3].tolist() == [0, 255, 0]


def test_player_labels():
    assert (_key_text("p2 j"), _key_text("p3 left"), _key_text("p")) == ("P2 J", "P3 ←", "P")


def test_another_players_key(tmp_path):
    desk = Desk(tmp_path, """from vjam import *
theirs = key("j", player=2) * 1
mine = key("j", player=1) * 1
out(solid(theirs, mine))""")
    desk.frame(friends=(1, "192.168.1.5:8765/fish"))
    assert [c.keys for c in desk.live.sheet.cues] == [["p2 j"], ["j"]]
    for cue, source in zip(desk.live.sheet.cues, (("key", 2, "j"), ("key", "j"))):
        x, y, w, h, *_ = desk.spot(lambda s: s[4] == source)
        desk.view.pointer("pointer_down", x + w / 2, y + h / 2)
        desk.frame(friends=(0, "192.168.1.5:8765/fish"))
        assert [c for c in desk.live.sheet.cues if c.pressed(desk.controls)] == [cue]
        desk.view.pointer("pointer_up", x + w / 2, y + h / 2)


def test_hands(tmp_path):
    desk = Desk(tmp_path, """from vjam import *
glow = hand("right").pinch
flash = key("j").hit()
out(solid(glow, flash))""")
    desk.frame()
    # Clicking can't stand in for a hand.
    assert [s[4] for s in desk.view.spots if s[4] and s[4][0] != "scene"] == [("key", "j")]
    without = desk.frame()
    said = desk.frame(hands="2 hands in view")
    changed = np.argwhere((said != without).any(axis=2))
    assert len(changed) and changed[:, 0].min() > 480  # in the row of panels at the bottom
    problem = desk.frame(hands="allow the camera in System Settings > Privacy & Security")
    assert (problem.max(axis=2) - problem.min(axis=2))[changed[:, 0].min():].max() > 60  # coloured


def test_click_a_control_and_drag_a_knob(tmp_path):
    desk = Desk(tmp_path)
    desk.frame()
    film = desk.live.sheet.cues[0]
    desk.click(desk.spot(lambda s: s[4] == ("key", "9")))
    desk.frame()
    assert film.value(desk.controls) is True and not film.pressed(desk.controls)
    desk.click(desk.spot(lambda s: s[5]), along=0.25)
    desk.frame()
    assert desk.live.sheet.cues[1].value(desk.controls) == pytest.approx(0.25)


@pytest.mark.parametrize("code", [
    "from vjam import *\nout(noise())",  # no scenes, no controls
    "from vjam import *\nout(scenes({str(i): solid(i / 40) for i in range(40)}))",
    "from vjam import *\nout(sum((solid(0) * key(c) for c in 'abcdefghijklmnopqrstuvwxyz'),"
    " solid(0)))",
])
def test_draws_whatever_the_sketch(tmp_path, code):
    desk = Desk(tmp_path, code)
    for status in ({}, dict(error="it broke " * 40, typing=False),
                   dict(midi=["Pad"], midi_last=(("cc", 1, 99), 0.5, time.monotonic()))):
        assert desk.frame(**status).max() > 100


def test_key_text():
    assert [_key_text(k) for k in ("q", "shift+0", "left", "space", "+", "note 36")] == \
        ["Q", "⇧0", "←", "space", "+", "note 36"]
