"""Friends playing the same show from their browser."""
import io
import json
import socket
import time
import urllib.error
import urllib.request

import numpy as np
import pytest
from PIL import Image
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from vjam import key, note
from vjam.controls import Controls, clashes, forget
from vjam.cues import build_sheet
from vjam.engine import Engine, Frame
from vjam.friends import MOST, Friends, _new_code, valid_code
from vjam.runner import load_sketch

SKETCH = '''from vjam import *
beat = tempo(120)
stage = scenes({"1": solid(0, 0, 0), "2": solid(0, 0, 1), key("3", player=1): solid(1, 1, 1)})
red = key("j", "red flash").hit(1)
green = key("g", "green", player=2) * 1
mine = key("m", "mine", player=1) * 1
pad = (note(36, "pad") | key("p", player=3)) * 1
out(stage + solid(red, green, mine) + solid(pad * 0.1) + beat.pulse * 0 + cc(21, title="size") * 0
    + key("t", "word").toggle() * 0)
'''


@pytest.fixture(scope="module")
def engine():
    return Engine()


class Show:
    def __init__(self, folder, engine, code=SKETCH):
        self.file, self.engine, self.controls, self.n = folder / "s.py", engine, Controls(), 0
        self.engine.resize(96, 54)
        self.room = Friends(self.controls, "s.py", "Fish", host="127.0.0.1", port=18765)
        self.friends = []
        self.save(code)

    def save(self, code):
        self.file.write_text(code)
        self.engine.load(load_sketch(self.file))
        self.sheet = build_sheet()

    def frame(self):
        self.n += 1
        self.controls.begin_frame()
        self.engine.draw(Frame(self.n / 60, 1 / 60, self.n, controls=self.controls))
        self.room.show(self.engine, self.sheet)

    def until(self, done):
        """Play until something is so. Other threads are involved, so it takes a few frames."""
        end = time.monotonic() + 20  # far longer than it needs, for a busy computer
        while not (found := done()):
            assert time.monotonic() < end, "it never happened"
            self.frame()
            for f in self.friends:
                f.listen()
            time.sleep(0.004)
        return found

    def colour(self):
        return self.engine.capture()[27, 48, :3].tolist()

    def join(self):
        before = len(self.room.friends)
        friend = Browser(self.room.port)
        self.until(lambda: len(self.room.friends) == before + 1)
        self.friends.append(friend)
        self.until(lambda: friend.state)
        return friend

    def close(self):
        for f in self.friends:
            f.socket.close()
        self.room.close()


class Browser:
    """Does what friend.html does."""

    def __init__(self, port, code="fish"):
        self.socket = connect(f"ws://127.0.0.1:{port}/{code}/play", compression=None).__enter__()
        self.hello = self.sheet = self.state = self.picture = None
        self.pictures, self.polite = 0, True

    def listen(self):
        while True:
            try:
                message = self.socket.recv(timeout=0)
            except TimeoutError:
                return
            if isinstance(message, bytes):
                self.picture = np.asarray(Image.open(io.BytesIO(message)))
                self.pictures += 1
                if self.polite:
                    self.send(got=1)
            else:
                (what, value), = json.loads(message).items()
                setattr(self, what, value)

    def send(self, **message):
        self.socket.send(json.dumps(message))


@pytest.fixture
def show(tmp_path, engine):
    show = Show(tmp_path, engine)
    yield show
    show.close()


def get(port, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/{path}") as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


# ---- whose key it is ----
def test_a_key_can_belong_to_one_player():
    forget()
    host, friend = ("key", "j"), ("key", 2, "j")
    assert [key("j").matches(s) for s in (host, friend)] == [True, True]
    assert [key("j", player=1).matches(s) for s in (host, friend)] == [True, False]
    assert [key("j", player=2).matches(s) for s in (host, friend)] == [False, True]
    assert not key("j").matches(("note", 1, 36)) and not note(36).matches(friend)
    for bad in (0, -1, 1.5, "2", True):
        with pytest.raises(ValueError, match="player"):
            key("j", player=bad)


def test_the_same_key_for_two_players_is_not_a_clash():
    forget()
    key("j", player=1).hit(), key("j", player=2).toggle()
    assert not clashes()
    key("j").rise()
    assert "j" in clashes()[0]


def test_their_toggles_are_separate():
    forget()
    controls = Controls()
    mine, theirs = key("j", player=1).toggle(), key("j", player=2).toggle()
    controls.press(("key", 2, "j"))
    controls.begin_frame()
    frame = Frame(controls=controls)
    assert (mine.eval(frame), theirs.eval(frame)) == (0, 1)


# ---- joining ----
def test_the_page_needs_the_code(show):
    assert get(show.room.port, "")[1].count('data-room="ask"') == 1
    assert get(show.room.port, "fish")[1].count('data-room="play"') == 1
    assert get(show.room.port, "FISH/")[0] == 200  # phones like to start with a capital
    status, page = get(show.room.port, "dish")
    assert status == 404 and 'data-room="wrong"' in page and "fish" not in page
    for code in ("dish", "fishy", "fish/x"):
        with pytest.raises(InvalidStatus):
            Browser(show.room.port, code)
    assert not show.room.friends


def test_codes():
    codes = {_new_code() for _ in range(200)}
    assert len(codes) > 190 and all(valid_code(c) and len(c) == 5 for c in codes)
    assert not any(set(c) & set("l1o0i") for c in codes)
    assert valid_code("fish-2") and not valid_code("a/b") and not valid_code("")


def test_the_port_is_taken(show):
    other = Friends(Controls(), host="127.0.0.1", port=show.room.port)
    assert other.port > show.room.port
    other.close()


def test_players_are_numbered(show):
    a, b = show.join(), show.join()
    assert (a.hello["player"], b.hello["player"]) == (2, 3)
    show.until(lambda: b.state["players"] == 3)
    show.friends.remove(a)
    a.socket.close()
    show.until(lambda: len(show.room.friends) == 1)
    assert show.join().hello["player"] == 2  # as when someone reloads the page


def test_a_full_show(show):
    for _ in range(MOST):
        show.join()
    with connect(f"ws://127.0.0.1:{show.room.port}/fish/play") as extra:
        with pytest.raises(ConnectionClosed, match="full"):
            extra.recv(timeout=2)
    assert len(show.room.friends) == MOST


# ---- playing ----
def test_a_friend_plays_the_show(show):
    friend = show.join()
    assert show.colour() == [0, 0, 0]
    friend.send(press=["key", "j"])
    show.until(lambda: show.colour()[0] > 200)
    friend.send(press=["key", "g"])  # theirs alone
    show.until(lambda: show.colour()[1] == 255)
    friend.send(release=["key", "g"])
    show.until(lambda: show.colour()[1] == 0)
    friend.send(press=["scene", 0, 1])
    show.until(lambda: show.colour()[2] == 255)
    friend.send(knob=[1, 21, 0.25])
    show.until(lambda: show.controls.cc.get((1, 21)) == 0.25)


def test_a_friend_can_not_press_the_hosts_keys(show):
    friend = show.join()
    friend.send(press=["key", "m"])
    friend.send(press=["key", "3"])
    friend.send(press=["key", "g"])
    show.until(lambda: show.colour()[1] == 255)
    assert show.colour()[2] == 0


def test_letting_go_of_a_key_someone_else_holds(show):
    """One of them lets go, and the other is still holding it."""
    friend = show.join()
    glow = key("q") * 1
    show.controls.press(("key", "q"))
    friend.send(press=["key", "q"])
    show.until(lambda: len(show.controls.held) == 2)
    friend.send(release=["key", "q"])
    show.until(lambda: len(show.controls.held) == 1)
    assert glow.eval(Frame(controls=show.controls)) == 1


@pytest.mark.parametrize("how", ["leaves", "looks away"])
def test_nothing_stays_stuck_down(show, how):
    friend = show.join()
    friend.send(press=["key", "g"])
    friend.send(press=["note", 1, 36])
    show.until(lambda: len(show.controls.held) == 2)
    if how == "leaves":
        friend.socket.close()
        show.friends.clear()
    else:
        friend.send(release="all")
    show.until(lambda: not show.controls.held)


def test_nonsense_is_ignored(show):
    friend = show.join()
    for text in ("", "hello", "[]", "3", "null", "{}", '{"press": 3}', '{"press": []}',
                 '{"press": ["key"]}', '{"press": ["key", 5]}', '{"press": ["key", ""]}',
                 '{"press": ["scene", 9, 0]}', '{"press": ["scene", 0, 99]}',
                 '{"press": ["scene", "a", 0]}', '{"press": ["note", 1, 900]}',
                 '{"press": ["note", [1], 36]}', '{"release": ["key", "never pressed"]}',
                 '{"knob": [1, 21, 7]}', '{"knob": [1, 21, "x"]}', '{"knob": [1, 21, NaN]}',
                 '{"knob": 1}', '{"a": 1, "b": 2}', '{"press": {"key": "j"}}'):
        friend.socket.send(text)
    friend.socket.send(b"\x00\xff")
    friend.send(press=["key", "g"])
    show.until(lambda: show.colour()[1] == 255)  # still listening
    assert list(show.controls.held) == [("key", 2, "g")] and not show.controls.cc


# ---- what they see ----
def test_their_controls(show):
    friend = show.join()
    assert [(c["keys"], c["what"]) for c in friend.sheet["cues"]] == [
        (["j"], "red flash"), (["g"], "green"), (["note 36"], "pad"), (["cc 21"], "size"),
        (["t"], "word")]
    assert [c["press"] for c in friend.sheet["cues"]] == [
        ["key", "j"], ["key", "g"], ["note", 1, 36], ["cc", 1, 21], ["key", "t"]]
    assert [s["keys"] for s in friend.sheet["scenes"]] == [["1"], ["2"]]
    third = show.join()
    assert [c["what"] for c in third.sheet["cues"]] == ["red flash", "pad", "size", "word"]


def test_hands_are_the_hosts(show):
    """They can see what the hands are doing, but not reach into the picture."""
    show.save(SKETCH.replace("beat.pulse * 0", 'hand("right").pinch * 0'))
    friend = show.join()
    row, = [c for c in friend.sheet["cues"] if c["keys"] == ["right hand"]]
    assert row["press"] is None
    friend.send(press=["hand", "right", 0.1, 0.1, 0.5, 1, 1])
    friend.send(press=["hand", "right"])
    friend.send(press=["key", "g"])
    show.until(lambda: show.controls.held)
    assert not show.controls.in_view and not show.controls.hands


def test_they_see_what_is_on(show):
    friend = show.join()
    at = {c["what"]: c["at"] for c in friend.sheet["cues"]}
    assert friend.state["cues"][at["word"]] == ["on/off", None, False]
    friend.send(press=["key", "t"])
    friend.send(press=["key", "t"])  # clicked while the key is down: still one press
    friend.send(release=["key", "t"])
    show.until(lambda: friend.state["cues"][at["word"]] == ["on", None, True])
    show.controls.press(("key", "2"))
    show.until(lambda: friend.state["scenes"] == [1])
    show.controls.press(("key", "j"))  # the host's playing shows too
    show.until(lambda: friend.state["cues"][at["red flash"]][2])
    assert friend.state["bpm"] == 120 and friend.state["beat"] in range(4)


def test_they_see_the_picture(show):
    friend = show.join()
    show.controls.press(("key", "2"))
    show.until(lambda: friend.picture is not None and friend.picture[180, 320, 2] > 240)
    assert friend.picture.shape == (360, 640, 3)
    assert friend.picture[180, 320, 0] < 15


def test_a_slow_connection_never_falls_behind(show):
    friend, other = show.join(), show.join()  # the other one is quick
    show.until(lambda: friend.pictures > 3)
    friend.polite = False
    show.until(lambda: not show.room.friends[2].ready)
    seen, others = friend.pictures, other.pictures
    show.controls.press(("key", "2"))
    show.until(lambda: other.pictures > others + 5)
    assert friend.pictures <= seen + 1
    friend.send(got=1)
    show.until(lambda: friend.picture[180, 320, 2] > 240)  # straight to the newest
    assert friend.pictures <= seen + 3


def test_a_save_changes_their_controls(show):
    friend = show.join()
    show.save('from vjam import *\nout(solid(key("z", "new one").hit()))')
    show.until(lambda: [c["what"] for c in friend.sheet["cues"]] == ["new one"])
    show.until(lambda: friend.state["sheet"] == friend.sheet["number"])
    assert len(friend.state["cues"]) == 1 and friend.state["bpm"] is None


def test_it_does_nothing_with_nobody_there(show):
    for _ in range(5):
        show.frame()
        time.sleep(0.04)
    assert show.room.photo is None and show.room.picture is None and not show.room.state


def test_closing_is_quick(tmp_path, engine):
    show = Show(tmp_path, engine)
    show.join()
    with socket.create_connection(("127.0.0.1", show.room.port)):  # browsers open spare ones
        time.sleep(0.2)
        start = time.monotonic()
        show.room.close()
        assert time.monotonic() - start < 4
