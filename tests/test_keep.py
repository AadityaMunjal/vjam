"""A loop pedal that works backwards: tap it, and what you just played repeats."""
import pytest

from vjam import Signal, cc, controls, counter, keep, key, note, radio, scenes, solid, tempo
from vjam.controls import Controls, forget
from vjam.engine import Frame

STEP = 1 / 16  # beats per frame


@pytest.fixture(autouse=True)
def clean():
    forget()
    yield
    forget()


class Player:
    """Plays at 120 bpm. Beats are exact, since each frame is a 16th of one."""

    def __init__(self, beats=4):
        self.controls, self.n, self.length = Controls(), 0, beats
        self.sketch()

    def sketch(self):
        """What saving the file does: everything is made again."""
        forget()
        self.beat = tempo(120, tap="space")
        keep(self.beat, "enter", beats=self.length)
        self.pedal = controls.loops.keeps[-1]
        self.signals = {"j": key("j").hit(0.1), "k": key("k").hit(0.1), "q": key("q") * 1,
                        "pad": note(36).hit(0.1), "rise": key("7").rise(1)}

    def play(self, until, script=()):
        """Play to a beat. `script` is {beat: "keys to press"}, and "-q" lets go of q.

        Returns {name: the beats on which it was at full}, for whichever ever were.
        """
        script, full = dict(script), {}
        while self.n * STEP < until:
            self.n += 1
            now = self.n * STEP
            for k in script.pop(now, "").split():
                if k.startswith("-"):
                    self.controls.release(("key", k[1:]))
                elif k == "pad":
                    self.controls.press(("note", 1, 36), 0.5)
                    self.controls.release(("note", 1, 36))
                else:
                    self.controls.press(("key", k))
                    if k not in ("q", "7", "enter"):  # those are held until let go
                        self.controls.release(("key", k))
            self.controls.begin_frame()
            self.frame = Frame(self.n / 32, 1 / 32, self.n, controls=self.controls)
            self.values = {name: s.eval(self.frame) for name, s in self.signals.items()}
            for name, v in self.values.items():
                if v == 1:
                    full.setdefault(name, []).append(now)
        assert not script, f"not on a frame: {script}"
        return full

    @property
    def layers(self):
        return self.controls.memory[self.pedal.name][0].layers


TAP = {4.25: "enter", 4.375: "-enter"}


def test_the_last_four_beats_repeat():
    p = Player()
    assert p.play(4.5, {1: "j", 2: "j", 2.5: "k", 3: "j", **TAP}) == {"j": [1, 2, 3], "k": [2.5]}
    assert p.play(13) == {"j": [5, 6, 7, 9, 10, 11, 13], "k": [6.5, 10.5]}


def test_only_the_last_four_beats():
    p = Player()
    p.play(8.5, {1: "j", 2: "j", 5: "j", 7: "j", 8: "enter", 8.0625: "-enter"})
    assert p.play(16) == {"j": [9, 11, 13, 15]}


@pytest.mark.parametrize("tap", [3.75, 4, 4.25, 4.6875])
def test_tapping_late_or_early_catches_the_same_phrase(tap):
    """The phrase is on 0, 1, 2 and 3, played a little out of time, as people do."""
    p = Player()
    p.play(5, {0.0625: "j", 0.9375: "j", 2: "j", 2.9375: "j", tap: "enter", 4.75: "-enter"})
    assert p.play(9) == {"j": [6, 6.9375, 8.0625, 8.9375]}


def test_a_hit_meant_for_the_next_beat_is_left_out():
    p = Player()
    p.play(5, {1: "j", 2: "j", 3: "j", 4: "j", 4.9375: "k", 5: "enter"})
    assert p.play(9, {5.0625: "-enter"}) == {"j": [6, 7, 8, 9]}


def test_what_stays_changed_is_never_repeated():
    """The same key also moves everything else that a key can move."""
    p = Player()
    toggle, count, pick = key("j").toggle(), counter("j"), radio("a", "j", "k")
    stage = scenes({"1": solid(0), "j": solid(1)})
    knob = cc(21, smooth=0)
    p.signals.update(toggle=toggle, count=count, pick=pick, knob=knob,
                     stage=Signal(lambda c: stage.update(c) or stage.current))
    p.controls.knob(1, 21, 0.5)
    p.play(4.5, {1: "j", 3: "j", 3.5: "k", **TAP})
    p.controls.press(("key", "1"))
    p.controls.knob(1, 21, 0.75)
    assert p.values["stage"] == 1
    assert p.play(12.5)["j"] == [5, 7, 9, 11]
    assert (p.values["toggle"], p.values["count"], p.values["pick"]) == (0, 2, 3)
    assert p.values["stage"] == 0 and p.values["knob"] == 0.75


def test_only_changing_scenes_keeps_nothing():
    """So the number of loops in the presenter is what you can see."""
    p = Player()
    scenes({"1": solid(0), "2": solid(1)}), key("9").toggle()
    p.play(4.5, {1: "2", 2: "9", 3: "space", **TAP})
    assert not p.layers


def test_tempo_taps_are_not_repeated():
    p = Player()
    p.play(4.5, {1: "space", 2: "space j", 3: "space", **TAP})
    assert p.play(20)["j"] == [6, 10, 14, 18]
    assert p.beat.bpm.eval(p.frame) == pytest.approx(120)


def test_held_keys_repeat_for_as_long_as_they_were_held():
    p = Player()
    p.play(4.5, {1: "q", 1.25: "-q", **TAP})
    assert p.play(10) == {"q": [5, 5.0625, 5.125, 5.1875, 9, 9.0625, 9.125, 9.1875]}


def test_a_hold_that_began_earlier():
    """The part inside the four beats repeats. It isn't a new press."""
    p = Player()
    p.signals["press"] = key("q").hit(0.1)
    p.play(8, {2: "q", 5: "-q", 8: "enter"})
    assert p.play(12, {8.0625: "-enter"}) == {
        "q": [8.0625 + i * STEP for i in range(15)] + [11.875, 11.9375, 12]}


def test_a_build_repeats():
    p = Player()
    p.play(4.5, {1: "7", 3.5: "-7", **TAP})  # a second is two beats
    assert p.values["rise"] == 0
    p.play(6)
    assert p.values["rise"] == pytest.approx(0.5, abs=0.05)
    assert p.play(8) == {"rise": [7 + i * STEP for i in range(-1, 8)]}


def test_tapping_again_adds_a_layer_of_what_is_new():
    p = Player()
    p.play(4.5, {1: "j", 3: "j", **TAP})
    assert [len(notes) for _, notes in p.layers] == [2]
    p.play(8.5, {6: "k", 8.25: "enter", 8.375: "-enter"})
    assert [len(notes) for _, notes in p.layers] == [2, 1]  # the repeats aren't taken again
    assert p.play(16) == {"j": [9, 11, 13, 15], "k": [10, 14]}


def test_tapping_twice_does_not_double_anything():
    p = Player()
    p.play(5, {1: "j", **TAP, 4.5: "enter", 4.5625: "-enter"})
    assert len(p.layers) == 1


def test_holding_it_clears_everything():
    p = Player()
    p.play(4.5, {1: "j", **TAP})
    p.play(8.5, {6: "k", 8.25: "enter", 8.375: "-enter"})
    p.play(12, {10: "enter"})  # held for a second
    assert not p.layers
    assert p.play(20, {12.5: "-enter"}) == {}
    p.play(24.5, {21: "k", 24.25: "enter", 24.375: "-enter"})  # and it can start again
    assert p.play(29) == {"k": [25, 29]}


def test_nothing_played_nothing_kept():
    p = Player()
    p.play(4.5, TAP)
    assert not p.layers and p.play(9) == {}


def test_pads_keep_their_strength():
    p = Player()
    p.play(4.5, {1: "pad", **TAP})
    p.play(5)
    assert p.values["pad"] == 0.5


def test_playing_over_a_loop():
    p = Player()
    p.play(4.5, {1: "j", **TAP})
    assert p.play(9, {5.5: "j", 7: "j"}) == {"j": [5, 5.5, 7, 9]}


def test_it_follows_the_tempo():
    p = Player()
    p.play(4.5, {1: "j", 3: "j", **TAP})
    p.play(8, {5: "space", 7: "space"})  # half the speed
    assert p.beat.bpm.eval(p.frame) == pytest.approx(60)
    assert len(p.play(24)["j"]) == 4  # rather than 8


def test_correcting_the_beat_never_repeats_a_hit_twice():
    p = Player()
    p.play(4.5, {1.0625: "j", **TAP})
    # A tap a little after the beat pulls the clock back over the hit it just played.
    assert p.play(8, {5.1875: "space"}) == {"j": [5.0625]}


def test_the_pedal_itself_is_not_repeated():
    """It might flash something too, to show that it worked."""
    p = Player()
    p.signals["flash"] = key("enter").hit(0.1)
    p.play(4.5, {1: "j", **TAP})
    p.play(8.5, {8.25: "enter", 8.375: "-enter"})
    assert len(p.layers) == 1 and p.play(13) == {"j": [9, 13]}


def test_coming_back_after_a_while_does_not_catch_up():
    """Everything that would have played in between mustn't go off at once."""
    p = Player()
    p.play(4.5, {1: "j", 1.5: "k", **TAP})
    p.signals = {"beats": p.beat.beats}  # a version without the keys
    p.play(10.25)
    p.sketch()
    assert p.play(12) == {}
    assert p.play(14) == {"j": [13], "k": [13.5]}


def test_it_survives_a_save():
    p = Player()
    p.play(4.5, {1: "j", **TAP})
    p.sketch()
    assert p.play(9) == {"j": [5, 9]}
    p.length = 2  # editing the length leaves what's playing alone
    p.sketch()
    assert p.play(13) == {"j": [13]}
    p.play(17.5, {16: "k", 17.25: "enter", 17.375: "-enter"})
    assert p.play(22) == {"j": [21], "k": [18, 20, 22]}


def test_a_save_that_takes_it_out_stops_it():
    p = Player()
    p.play(4.5, {1: "j", **TAP})
    forget()
    p.signals = {"j": key("j").hit(0.1)}
    assert p.play(12) == {}


def test_a_version_that_is_fading_out_keeps_its_loops():
    p = Player()
    p.play(4.5, {1: "j", **TAP})
    forget()  # as loading the next version does
    assert p.play(12) == {"j": [5, 9]}


def test_two_pedals():
    p = Player()
    keep(p.beat, "e", beats=2)
    other = controls.loops.keeps[-1]
    p.play(4.5, {1: "k", 3: "j", 4.25: "e"})
    assert not p.controls.memory.get(p.pedal.name)[0].layers
    assert len(p.controls.memory[other.name][0].layers) == 1
    assert p.play(9) == {"j": [5, 7, 9]}


def test_the_presenter_says_how_many(tmp_path):
    from vjam.cues import build_sheet
    from vjam.runner import load_sketch
    (tmp_path / "s.py").write_text("""from vjam import *
beat = tempo(120)
keep(beat, "enter", beats=4)
out(solid(key("j").hit() + beat.pulse))""")
    from vjam.engine import Engine
    engine, controls = Engine(), Controls()
    engine.resize(8, 8)
    engine.load(load_sketch(tmp_path / "s.py"))
    cue = next(c for c in build_sheet().cues if c.keys == ["enter"])
    assert (cue.what, cue.action) == ("keep", "loop 4 beats") and not cue.value(controls)
    for i in range(1, 70):
        if i in (30, 64):
            controls.press(("key", "j" if i == 30 else "enter"))
        controls.begin_frame()
        engine.draw(Frame(i / 32, 1 / 32, i, controls=controls))
    assert cue.value(controls) == 1


def test_bad_pedals():
    with pytest.raises(TypeError, match="tempo"):
        keep(120, "enter")
    for bad in (0, 1.5, -4, True):
        with pytest.raises(ValueError, match="beats"):
            keep(tempo(120), "enter", beats=bad)
