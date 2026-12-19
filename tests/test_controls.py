import time

import pytest

from liveviz import cc, counter, key, note, radio, tempo
from liveviz.controls import Controls, MidiInput
from liveviz.engine import Frame


class Player:
    """Plays keys and notes, one frame at a time."""

    def __init__(self, dt=1 / 60):
        self.controls, self.time, self.dt = Controls(), 0.0, dt

    def frame(self, *press, release=()):
        for p in press:
            self.controls.press(("key", p) if isinstance(p, str) else p)
        for r in release:
            self.controls.release(("key", r))
        self.controls.begin_frame()
        self.time += self.dt
        return Frame(time=self.time, dt=self.dt, controls=self.controls)


def test_held_key():
    p, q = Player(), key("q")
    assert [q.eval(p.frame()), q.eval(p.frame("q")), q.eval(p.frame()),
            q.eval(p.frame(release="q"))] == [0, 1, 1, 0]


def test_tap_shorter_than_a_frame_still_counts():
    p = Player()
    assert key("q").eval(p.frame("q", release="q")) == 1


def test_hit_fades_and_retriggers():
    p, j = Player(dt=0.1), key("j").hit(0.3)
    assert j.eval(p.frame("j")) == 1
    later = [j.eval(p.frame()) for _ in range(3)]
    assert later == sorted(later, reverse=True) and later[-1] < 0.06
    assert j.eval(p.frame("j")) == 1


def test_toggle_survives_reload_and_is_shared():
    p = Player()
    a, b = key("a").toggle(), key("a").toggle()
    f = p.frame("a")
    assert a.eval(f) == b.eval(f) == 1
    f = p.frame()
    assert key("a").toggle().eval(f) == 1  # a reloaded sketch makes new objects
    assert a.eval(p.frame("a")) == 0


def test_counter():
    p, n = Player(), counter("right", "left")
    assert [n.eval(p.frame(*k)) for k in (["right"], ["right", "right"], ["left"])] == [1, 3, 2]


def test_counter_limits_and_reset():
    p, n = Player(), counter("0", reset="shift+0", start=1, high=3)
    assert [n.eval(p.frame(k)) for k in ("0", "0", "0", "0", "shift+0")] == [2, 3, 3, 3, 1]


def test_rise_builds_while_held():
    p, r = Player(dt=0.5), key("7").rise(2, start=0.6)
    assert [r.eval(p.frame("7"))] + [r.eval(p.frame()) for _ in range(4)] == \
        pytest.approx([0.7, 0.8, 0.9, 1, 1])
    assert r.eval(p.frame(release="7")) == 0


def test_radio():
    p, n = Player(), radio("a", "s", off=True)
    assert [n.eval(p.frame(*k)) for k in ("", "a", "s", "s", "x")] == [0, 1, 2, 0, 0]


def test_key_or_note_with_velocity():
    p, j = Player(), key("j") | note(36)
    hit = j.hit()
    assert hit.eval(p.frame("j")) == 1
    p.controls.press(("note", 10, 36), 0.5)
    assert j.eval(p.frame(release="j")) == 0.5
    assert note(36, channel=1).eval(p.frame()) == 0


def test_tap_tempo():
    p, clock = Player(dt=0.01), tempo(100, tap="space")
    for i in range(151):
        f = p.frame(*(["space"] if i % 50 == 0 else []))
        bpm, phase = clock.bpm.eval(f), clock.phase.eval(f)
    assert bpm == pytest.approx(120) and phase == 0
    for _ in range(25):
        f = p.frame()
        phase = clock.phase.eval(f)
    assert phase == pytest.approx(0.5, abs=0.01)


def test_bad_numbers():
    with pytest.raises(ValueError, match="0 to 127"):
        note(200)
    with pytest.raises(ValueError, match="1 to 16"):
        cc(1, channel=0)


def test_real_midi_port():
    """Plug in a virtual controller, play it, and unplug it."""
    import mido
    controls, knob, pad = Controls(), cc(21, start=0.5, smooth=0), note(36)
    midi = MidiInput(controls)

    def frame():
        controls.begin_frame()
        return Frame(controls=controls)

    assert knob.eval(frame()) == 0.5
    try:
        port = mido.open_output("liveviz test", virtual=True)
    except Exception as e:
        pytest.skip(f"no virtual MIDI here: {e}")
    midi.poll()
    assert any("liveviz test" in name for name in midi.ports)
    port.send(mido.Message("note_on", note=36, velocity=127))
    port.send(mido.Message("control_change", control=21, value=127))
    time.sleep(0.2)
    f = frame()
    assert pad.eval(f) == 1 and knob.eval(f) == pytest.approx(1)
    port.close()
    midi.close()
