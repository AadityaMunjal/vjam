"""Playing with your hands in front of the camera."""
import json
import math
import sys
import time

import pytest
from PIL import Image, ImageDraw, ImageFilter

from vjam import hand, hands
from vjam.controls import Controls, clashes, forget
from vjam.cues import build_sheet
from vjam.engine import Engine, Frame
from vjam.hands import GRACE, Camera, Tracks, check, watched
from vjam.runner import load_sketch
from vjam.tracker import measure

HERE = [0.0, 0.0, 0.5, 0.0, 1.0]  # x, y, near, pinch, open


def at(x, y=0.0, pinch=0.0, near=0.5, open=1.0):
    return [x, y, near, pinch, open]


@pytest.fixture(autouse=True)
def clean():
    forget()
    yield
    forget()


class Player:
    """Moves hands about, as the camera would report them."""

    def __init__(self):
        self.controls, self.n = Controls(), 0

    def frames(self, *signals, count=60, **sides):
        """Play for a second, with each hand as given, or None once it's out of view."""
        for _ in range(count):
            self.n += 1
            for side, values in sides.items():
                self.controls.queue.append(
                    (("hand", side, *values), 1.0) if values else (("hand", side), 0.0))
            self.controls.begin_frame()
            frame = Frame(self.n / 60, 1 / 60, self.n, controls=self.controls)
            result = [s.eval(frame) for s in signals]
        return [round(v, 2) for v in result]


# ---- in a sketch ----
def test_each_part_of_a_hand():
    p, h = Player(), hand("right")
    parts = h.x, h.y, h.near, h.pinch, h.open, h.seen
    assert p.frames(*parts) == [0, 0, 0, 0, 0, 0]
    assert p.frames(*parts, right=[0.5, -0.25, 0.4, 0.8, 0.6]) == [0.5, -0.25, 0.4, 0.8, 0.6, 1]
    # Positions stay, and everything else lets go.
    assert p.frames(*parts, right=None) == [0.5, -0.25, 0, 0, 0, 0]


def test_a_range_covers_the_whole_picture():
    p, h = Player(), hand("right")
    sides = h.x.range(2, 12), h.y.smooth(0.01).range(2, 12), h.near.range(2, 12)
    assert p.frames(*sides, right=at(-1, -1, near=0)) == [2, 2, 2]
    assert p.frames(*sides, right=at(0, 0, near=0.5)) == [7, 7, 7]
    assert p.frames(*sides, right=at(1, 1, near=1)) == [12, 12, 12]


def test_left_and_right_are_separate():
    p = Player()
    left, right, either = hand("left").x, hand("right").x, hand().x
    assert p.frames(left, right, either, right=at(0.5)) == [0, 0.5, 0.5]
    assert p.frames(left, right, either, left=at(-0.5), right=at(0.5)) == [-0.5, 0.5, 0.5]
    assert p.frames(left, right, either, right=None) == [-0.5, 0.5, -0.5]
    assert p.frames(left, right, either, left=None) == [-0.5, 0.5, -0.5]  # the last one seen


def test_movement_is_smooth():
    """The camera is slower than the screen, and shaky."""
    p, x = Player(), hand("right").x
    p.frames(x, right=at(0))
    steps = [p.frames(x, count=1, right=at(1))[0] for _ in range(30)]
    assert steps == sorted(steps) and steps[0] < 0.4 and steps[-1] == 1


def test_a_hand_starts_where_it_comes_in():
    """Easing there from the middle would draw a line across the picture."""
    p, x = Player(), hand("right").x
    assert p.frames(x) == [0]
    assert p.frames(x, count=1, right=at(0.8)) == [0.8]
    assert p.frames(x, count=1, right=None) == [0.8]
    assert p.frames(x, count=1, right=at(-0.6)) == [-0.6]


def test_waving():
    p, speed = Player(), hand("right").speed
    assert p.frames(speed, right=at(0)) == [0]
    readings = []
    for camera in (1, 2, 4):  # frames shown for each picture: 60, 30 and 15 pictures a second
        for i in range(120 // camera):
            reading, = p.frames(speed, count=camera, right=at(0.6 * math.sin(i * camera * 0.12)))
        readings.append(reading)
    assert min(readings) > 0.6 and max(readings) - min(readings) < 0.12
    assert p.frames(speed, count=120, right=None) == [0]
    assert p.frames(speed, count=2, right=at(-1)) == [0]  # coming back somewhere else isn't a wave


def test_dragging_only_moves_while_pinching():
    p, level = Player(), hand("right").drag("y", start=0.5)
    assert p.frames(level, right=at(0, 0.8)) == [0.5]
    assert p.frames(level, right=at(0, -0.5)) == [0.5]
    assert p.frames(level, right=at(0, -0.5, pinch=1)) == [0.5]  # taking hold doesn't jump
    p.frames(level, count=5, right=at(0, -0.3, pinch=1))
    assert p.frames(level, right=at(0, 0.1, pinch=1)) == [0.8]
    assert p.frames(level, right=at(0, 0.1, pinch=0.5)) == [0.8]  # still holding on
    assert p.frames(level, right=at(0, -0.1, pinch=0.5)) == [0.7]
    p.frames(level, count=5, right=at(0, -0.1))
    assert p.frames(level, right=at(0, 0.9)) == [0.7]
    assert p.frames(level, right=None) == [0.7]


def test_dragging_stops_at_the_ends():
    p, across = Player(), hand("right").drag("x", start=0.9)
    for x in (0, 0.4, 0.8):
        p.frames(across, count=5, right=at(x, pinch=1))
    assert p.frames(across, right=at(0.8, pinch=1)) == [1]
    assert p.frames(across, right=at(0.6, pinch=1)) == [0.9]


def test_a_drag_never_jumps_to_another_hand():
    p, level = Player(), hand().drag("y")
    p.frames(level, left=at(-0.5, 0.9, pinch=1))
    p.frames(level, left=at(-0.5, 0.9, pinch=1), right=at(0.5, -0.9, pinch=1))
    assert p.frames(level, left=None, right=at(0.5, -0.9, pinch=1)) == [0.5]


def test_a_drag_survives_a_save():
    p, level = Player(), hand("left").drag()
    p.frames(level, count=5, left=at(0, 0, pinch=1))
    assert p.frames(level, left=at(0, 0.4, pinch=1)) == [0.7]
    forget()
    assert p.frames(hand("left").drag(), left=None) == [0.7]


def test_both_hands():
    p, parts = Player(), (hands.gap, hands.tilt)
    assert p.frames(*parts, left=at(-0.5)) == [0, 0]
    assert p.frames(*parts, left=at(-0.5), right=at(0.5)) == [0.5, 0]
    assert p.frames(*parts, left=at(-0.5, -0.5), right=at(0.5, 0.5)) == [0.71, 0.12]
    assert p.frames(*parts, left=None) == [0.71, 0.12]
    assert p.frames(*parts, right=at(-0.9, 0.9)) == [0.71, 0.12]  # one alone changes nothing


def test_turning_past_half_a_turn():
    p, tilt, readings = Player(), hands.tilt, []
    for i in range(31):
        x, y = 0.5 * math.cos(i * math.tau / 40), 0.5 * math.sin(i * math.tau / 40)
        readings += p.frames(tilt, count=3, left=at(-x, -y), right=at(x, y))
    assert readings == sorted(readings) and p.frames(tilt) == [0.75]


def test_bad_hands():
    with pytest.raises(ValueError, match="left"):
        hand("middle")
    with pytest.raises(ValueError, match="x"):
        hand().drag("z")


# ---- which hand is which ----
def sides(inputs):
    return {source[1]: source[2] if value else None for (source, value) in inputs}


def test_a_hand_keeps_its_name_as_it_moves():
    tracks = Tracks()
    assert sides(tracks.update([at(0.6)], 0)) == {"right": 0.6}
    for i in range(1, 7):
        found = sides(tracks.update([at(0.6 - i * 0.2)], i / 30))
    assert found == {"right": pytest.approx(-0.6)}


def test_two_hands_are_named_by_where_they_are():
    tracks = Tracks()
    assert sides(tracks.update([at(0.4), at(-0.4)], 0)) == {"left": -0.4, "right": 0.4}
    assert sides(tracks.update([at(-0.35), at(0.45)], 0.03)) == {"left": -0.35, "right": 0.45}
    tracks = Tracks()  # a right hand held up on the left, and then the left hand
    assert sides(tracks.update([at(-0.1)], 0)) == {"left": -0.1}
    assert sides(tracks.update([at(-0.1), at(-0.7)], 0.03)) == {"left": -0.7, "right": -0.1}


def test_hands_can_cross():
    tracks = Tracks()
    for i in range(21):
        found = sides(tracks.update([at(-0.5 + i * 0.05, 0.3), at(0.5 - i * 0.05, -0.3)], i / 30))
    assert found == {"left": pytest.approx(0.5), "right": pytest.approx(-0.5)}


def test_a_missed_picture_is_not_a_hand_leaving():
    tracks = Tracks()
    tracks.update([at(0.5)], 0)
    assert tracks.update([], GRACE * 0.8) == []
    assert sides(tracks.update([], GRACE * 1.2)) == {"right": None}
    assert tracks.update([], GRACE * 1.4) == []


def test_a_hand_can_not_jump_across_the_picture():
    """One leaves as another comes in on the other side."""
    tracks = Tracks()
    tracks.update([at(-0.8)], 0)
    assert sides(tracks.update([at(0.6)], 0.03)) == {"right": 0.6}


def test_one_hand_found_twice():
    assert sides(Tracks().update([at(0.5), at(0.52)], 0)) == {"right": 0.5}


def test_hidden_fingers():
    """The camera can't always see whether you're pinching, so it stays as it was."""
    tracks = Tracks()
    tracks.update([at(0.5, pinch=0.9)], 0)
    (source, _), = tracks.update([[0.5, 0, 0.5, None, None]], 0.03)
    assert source == ("hand", "right", 0.5, 0, 0.5, 0.9, 1.0)


# ---- measuring ----
def points(tips=1.7, pinch=1.0, x=0.5, y=0.4, size=0.2):
    """A hand held up straight: tips are this many hand sizes from the wrist."""
    p = {"wrist": (0, 0), "index_base": (-0.35, 0.9), "middle_base": (0, 1), "little_base": (0.35, 0.8),
         "index": (-0.35, tips), "middle": (0, tips), "ring": (0.2, tips), "little": (0.4, tips),
         "thumb": (-0.35 - pinch, tips)}
    return {k: (x + a * size * 720 / 1280, y + b * size) for k, (a, b) in p.items()}


def test_measuring_a_hand():
    x, y, near, pinch, open = measure(points(), 1280, 720)
    assert (x, near, pinch, open) == (pytest.approx(0, abs=0.01), pytest.approx(0.444, abs=0.01), 0, 1)
    assert measure(points(pinch=0.1), 1280, 720)[3] == 1
    assert measure(points(tips=0.7), 1280, 720)[4] == 0  # a fist
    assert measure(points(x=0.8), 1280, 720)[0] == pytest.approx(-0.75, abs=0.01)  # mirrored
    assert measure(points(x=0.05), 1280, 720)[0] == 1 and measure(points(y=0.9), 1280, 720)[1] == 1
    assert measure(points(size=0.35), 1280, 720)[2] == 1
    some = {k: v for k, v in points().items() if k not in ("thumb", "middle", "ring", "little")}
    assert measure(some, 1280, 720)[3:] == [None, None]
    assert measure({"wrist": (0, 0)}, 1280, 720) is None and measure({}, 1280, 720) is None


# ---- the camera program ----
def drawn(folder, *spots):
    """Pictures of hands that Apple's tracker accepts as real ones."""
    im = Image.new("RGB", (1280, 720), (62, 66, 74))
    d = ImageDraw.Draw(im)

    def line(cx, cy, s, pts, w0, w1, grow, fill):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            for k in range(25):
                f = k / 24
                r = (w0 + (w1 - w0) * f) * s / 2 + grow
                x, y = cx + (x0 + (x1 - x0) * f) * s, cy - (y0 + (y1 - y0) * f) * s
                d.ellipse((x - r, y - r, x + r, y + r), fill=fill)
    for cx, cy, s in spots:
        fingers = [((x, y), (x + math.sin(math.radians(a)) * n, y + math.cos(math.radians(a)) * n))
                   for x, y, a, n in ((-.36, .42, -10, .86), (-.12, .5, -2, .95), (.12, .47, 7, .88),
                                      (.34, .36, 18, .68))]
        for fill, grow in (((178, 122, 94), s * 0.025), ((224, 172, 138), 0)):
            line(cx, cy, s, [(0, -1.6), (0, -.55)], .5, .46, grow, fill)
            d.rounded_rectangle((cx - .5 * s - grow, cy - .55 * s - grow, cx + .48 * s + grow,
                                 cy + .55 * s + grow), radius=s * 0.3, fill=fill)
            line(cx, cy, s, [(-.2, -.3), (-.5, -.02), (-.8, .24), (-.98, .42)], .3, .19, grow, fill)
            for f in fingers:
                line(cx, cy, s, f, .23, .17, grow, fill)
    folder.mkdir(exist_ok=True)
    im.filter(ImageFilter.GaussianBlur(1.2)).save(folder / f"{len(list(folder.iterdir()))}.png")


def until(done, controls, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "it never happened"
        controls.begin_frame()
        time.sleep(0.01)


def tracker(*args):
    from vjam import tracker
    return [sys.executable, "-I", tracker.__file__, *map(str, args)]


def test_finding_real_hands(tmp_path, capsys):
    pytest.importorskip("Vision")
    drawn(tmp_path / "hands", (320, 430, 130), (960, 330, 130))
    controls = Controls()
    camera = Camera(controls, command=tracker("--pictures", tmp_path / "hands"))
    try:
        until(lambda: len(controls.in_view) == 2, controls)
        left, right = controls.hands["left"], controls.hands["right"]
        # Mirrored, so the one drawn on the left of the picture is on the right.
        assert right[0] == pytest.approx(0.65, abs=0.1) and left[0] == pytest.approx(-0.62, abs=0.1)
        assert left[1] > right[1]
        assert left[4] > 0.9 and left[3] < 0.1  # open, and not pinching
        assert camera.status == "2 hands in view"
    finally:
        camera.close()
    assert camera.process.returncode == 0  # it stopped by itself, so the camera's light is off


def test_pictures_from_the_camera(tmp_path, capfd):
    """What macOS calls for each picture, with one made here."""
    pytest.importorskip("Vision")
    import CoreMedia
    import Quartz
    from vjam.tracker import Finder, receiver
    drawn(tmp_path / "hands", (640, 430, 170))
    im = Image.open(tmp_path / "hands/0.png").convert("RGBA")
    r, g, b, a = im.split()
    pixels = bytearray(Image.merge("RGBA", (b, g, r, a)).tobytes())
    _, buffer = Quartz.CVPixelBufferCreateWithBytes(
        None, 1280, 720, Quartz.kCVPixelFormatType_32BGRA, pixels, 1280 * 4, None, None, None, None)
    _, kind = CoreMedia.CMVideoFormatDescriptionCreateForImageBuffer(None, buffer, None)
    _, sample = CoreMedia.CMSampleBufferCreateReadyWithImageBuffer(
        None, buffer, kind, CoreMedia.kCMTimingInfoInvalid, None)
    calls = []
    pictures = receiver(Finder(), lambda: calls.append(1))
    pictures.captureOutput_didOutputSampleBuffer_fromConnection_(None, sample, None)
    message = json.loads(capfd.readouterr().out)
    assert calls and len(message["hands"]) == 1 and message["hands"][0][4] > 0.9


def pretend(tmp_path, *lines, then=""):
    """A camera program that says what it's told to."""
    file = tmp_path / "pretend.py"
    file.write_text("import json, os, sys, time\n" + "".join(
        f"print({json.dumps(json.dumps(line))}, flush=True)\n" for line in lines) + then)
    return [sys.executable, str(file)]


def test_the_show_goes_on_if_macos_kills_the_camera(tmp_path, capsys):
    controls = Controls()
    camera = Camera(controls, command=pretend(
        tmp_path, {"camera": "Test"}, {"hands": [HERE], "ms": 1},
        then="time.sleep(0.5); os.abort()"))
    try:
        until(lambda: controls.in_view == ["right"], controls)
        until(lambda: not controls.in_view, controls)  # nothing is left stuck on
        until(lambda: "System Settings" in camera.status, controls)
    finally:
        camera.close()
    assert "hands: allow the camera in System Settings" in capsys.readouterr().err


def test_closing_the_camera_lets_go(tmp_path):
    """A save without hands closes it. Adding them back mustn't find one stuck in view."""
    controls = Controls()
    camera = Camera(controls, command=pretend(
        tmp_path, {"camera": "Test"}, {"hands": [HERE], "ms": 1}, then="sys.stdin.read()"))
    until(lambda: controls.in_view, controls)
    camera.close()
    until(lambda: not controls.in_view, controls)


def test_problems_are_said_once(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(Camera, "retry", 0.05)
    controls, tries = Controls(), tmp_path / "tries"
    command = pretend(tmp_path, {"problem": "no camera connected"},
                      then=f"open({str(tries)!r}, 'a').write('.')")
    camera = Camera(controls, command=command)
    until(lambda: tries.exists() and len(tries.read_text()) == 3, controls)
    camera.close()
    assert capsys.readouterr().err == "vjam: hands: no camera connected\n"


def test_a_camera_program_that_will_not_start(capsys):
    controls = Controls()
    camera = Camera(controls, command=["/no/such/program"])
    until(lambda: "FileNotFoundError" in camera.status, controls)
    camera.close()


def test_the_camera_comes_back(tmp_path, capsys, monkeypatch):
    """Unplugged and plugged in again, say."""
    monkeypatch.setattr(Camera, "retry", 0.05)
    controls, gone = Controls(), tmp_path / "gone"
    camera = Camera(controls, command=pretend(
        tmp_path, {"camera": "Test"}, {"hands": [HERE], "ms": 1},
        then=f"time.sleep(0.2 if not os.path.exists({str(gone)!r}) else 9); "
             f"open({str(gone)!r}, 'w')"))
    try:
        until(lambda: controls.in_view, controls)
        until(lambda: not controls.in_view, controls)
        until(lambda: controls.in_view and camera.status == "1 hand in view", controls)
    finally:
        camera.close()


def test_checking_the_camera(tmp_path, capsys):
    check(command=pretend(tmp_path, {"camera": "Test"}, *[{"hands": [at(0.5, pinch=1)], "ms": 12}] * 3,
                          then="time.sleep(5)"), seconds=0.6)
    said = capsys.readouterr().out
    assert "watching for hands with Test" in said and "right: x +0.50" in said


# ---- in the presenter ----
def test_what_the_presenter_says(tmp_path):
    (tmp_path / "s.py").write_text("""from vjam import *
h = hand("right")
glow = h.pinch
out(noise(h.x.range(2, 12)).kaleido(h.drag("y").range(2, 9)).rotate(hands.tilt).brightness(glow)
    .bloom(h.x))""")
    engine, controls = Engine(), Controls()
    engine.resize(8, 8)
    engine.load(load_sketch(tmp_path / "s.py"))
    sheet = build_sheet()
    rows = {(c.keys[0], c.what, c.action): c for c in sheet.cues}
    assert set(rows) == {
        ("right hand", "glow", "pinch"), ("right hand", "noise", "left/right"),
        ("right hand", "kaleido", "pinch and drag up/down"), ("both hands", "rotate", "tilt"),
        ("right hand", "bloom", "left/right")}
    assert watched(sheet) and not clashes()

    def lit():
        return {what for (_, what, _), cue in rows.items() if cue.status(controls)[2]}
    assert not lit()
    for side in ("right", "left"):
        controls.queue.append((("hand", side, *HERE), 1.0))
        controls.begin_frame()
        engine.draw(Frame(1, 1 / 60, 1, controls=controls))
        assert lit() == {"glow", "noise", "kaleido", "bloom"} | ({"rotate"} if side == "left" else set())
    drag = rows["right hand", "kaleido", "pinch and drag up/down"]
    assert drag.status(controls) == ("pinch and drag up/down", 0.5, True)


def test_a_sketch_without_hands_leaves_the_camera_off(tmp_path):
    (tmp_path / "s.py").write_text('from vjam import *\nout(noise(cc(21)) + key("j").hit())')
    load_sketch(tmp_path / "s.py")
    assert not watched(build_sheet())
