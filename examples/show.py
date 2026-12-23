"""A small set to play from a keyboard, a MIDI controller, or both.

  1 2 3      scenes (left/right steps through them)
  j k        flash white, flash colour
  l          loop the last four beats of flashes and glitches (again to add, hold to clear)
  space      tap along with the music to set the tempo
  q          glitch while held
  w          words on/off

To use your own controller, run `uv run vjam midi`, hit its pads and turn its knobs,
and put the numbers it prints below.
"""
from vjam import *

beat = tempo(120, tap=key("space") | note(40))
keep(beat, key("l") | note(41), beats=4)
flash = (key("j") | note(36)).hit(0.4)
colour = (key("k") | note(37)).hit(0.6)
glitch = key("q") | note(38)
amount = cc(21, start=0.3)  # a knob, resting at 0.3 until you touch it
brightness = cc(22, start=1.0)

tunnel = polygon(4, radius=0.15 + beat.pulse * 0.25).rotate(beat.bar)
tunnel = feedback(tunnel - polygon(4, radius=0.12).rotate(beat.bar),
                  zoom=1.03, rotate=0.004, hue=0.01, fade=0.97)
tunnel = tunnel.tint("hotpink")

cells = voronoi(3 + amount * 8).palette("neon", shift=beat.bar).kaleido(6)

stripes = osc(6, speed=beat.bpm / 120, offset=0.08).displace(color_noise(2), amount)

stage = scenes({
    key("1") | note(44): tunnel,
    key("2") | note(45): cells,
    key("3") | note(46): stripes,
}, fade=0.4, next="right", prev="left")

words = text(["TAP", "SPACE", "TO THE", "BEAT"], index=beat.beats, size=0.7)
stage = stage.mix(stage.diff(words), key("w").toggle())

out((stage + flash + color("crimson") * colour).glitch(glitch) * brightness)
