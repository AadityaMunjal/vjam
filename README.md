# vjam

[![PyPI](https://img.shields.io/pypi/v/vjam)](https://pypi.org/project/vjam/)

Live visuals as Python code. Chain nodes together, save the file, and the window updates
without restarting.

![Marbled paint in red, teal, navy and cream, pulled into long swirls by two moving hands. Where a hand pinches, rings of colour spread out](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/hands.webp)

*[`examples/hands.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hands.py):
paint that you push around with your hands in front of the camera. The hands drawn here are
simulated movements, not filmed, and [playing with your hands](#playing-with-your-hands) is still
experimental.*

```python
from vjam import *

dots = circle(0.06).move(0.6).kaleido(5).rotate(speed=0.1)
trail = feedback(dots, zoom=1.015, hue=0.004, fade=0.98)
out(trail.bloom(audio.bass))
```

Save that as `sketch.py`, then:

```sh
pip install vjam        # or: uv tool install vjam
vjam run sketch.py
```

To try the examples, clone this repo and run `uv run vjam run examples/hello.py`.
It needs a GPU (Metal, Vulkan or DirectX), and has only been tested on macOS so far.

Python only describes the picture. It is compiled to shaders that run on the GPU.
If a save has a mistake in it, the error is printed and the last working version keeps playing.
It also keeps playing while a new version compiles, so saving doesn't freeze the picture.

Shortcuts use cmd or ctrl, so every plain key is free to play: `cmd+F` fullscreen,
`cmd+P` presenter view, `cmd+S` screenshot, `cmd+Q` quit.

## Gallery

Small sets to play and take apart. Each lists its controls at the top of the file.

| [`duet.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/duet.py) | [`loom.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/loom.py) |
|---|---|
| ![Red and blue halftone suns, stripes and ripples printed on cream paper, turning dark where they overlap. Below, two sets of J K L keys light up, one red and one blue](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/duet.webp) | ![Woven cloth in orange, pink, purple and teal growing upwards, with a zigzag mark for each key pressed. Below, the four beats that repeat](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/loom.webp) |
| **[A friend plays too](#playing-with-friends).** You print in red, and they print in blue from their phone. | **[Keep what you just played](#keeping-what-you-just-played).** Every hit weaves a mark. Tap `l` and the last four beats repeat. |

| [`hours.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hours.py) | [`rubber.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/rubber.py) |
|---|---|
| ![Layered mountains going from sunrise through day and sunset to a moonlit night, as the number in a line of code is changed](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/hours.webp) | ![Red words stretched and tilted between two hands, sending out black and white stripes. Below, meters for the gap and tilt of the hands](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/rubber.webp) |
| **[Saves that glide](#gliding-saves).** Change the hour and save. The sun travels there and arrives on a bar line. | **[Both hands](#playing-with-your-hands).** Hold a word by its ends, then stretch and turn it. Simulated movements here too. |

`duet.py` needs `--friends`, and the ones with hands need
[a few extra packages](#playing-with-your-hands). Shorter examples to start from:
[`hello.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hello.py),
[`trails.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/trails.py),
[`audio.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/audio.py) and
[`custom_shader.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/custom_shader.py).

You can also [record what you play](#takes) and render it later, at any size. A take holds your
keys, the sound and the code instead of a video:

```sh
vjam run examples/loom.py --take friday
vjam render friday.take friday.mp4 --size 3840x2160
```

## Playing live

```python
flash = (key("j") | note(36)).hit(0.4)          # keyboard or MIDI pad
beat = tempo(120, tap="space")                  # tap along to set the tempo

stage = scenes({
    "1": video("loop.mp4", restart="r"),
    "2": noise(cc(21).range(1, 10)),            # a knob
    key("3") | note(38): circle(0.3 + beat.pulse * 0.2),
}, fade=0.5, next="right", prev="left")

out((stage + flash).glitch(key("q")))
```

Put lyrics or a logo on top with `overlay`. Press `a` for words over the visuals, or `s` for
visuals inside the words. The same key again takes them off.

```python
words = text(pages(LYRICS), index=counter("right", "left"))
show = stage.overlay(words, over="a", inside="s")
```

![Lyrics appearing over the visuals, then the visuals showing only inside the letters](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/words.webp)

Effects over everything go at the end. They do nothing at 0, so keep them all in the chain
and switch them with keys:

```python
show = show.screens(counter("0", reset="shift+0", start=1, high=8))
show = show.film(key("9").toggle()).dots(key("8").toggle())
```

![Old film switched on and off, then a wall of 4 and 9 TVs](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/looks.webp)

Both are in [`examples/words.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/words.py).

[`examples/show.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/show.py) is a small set
to start from, with scenes, flashes and words. A bigger one can be split into files that the
sketch imports; saving any of them updates the show.

### Gliding saves

A save normally cuts to the new version. Add `landing()` anywhere in the sketch and it glides
there instead, arriving on a bar line:

```python
beat = tempo(120, tap="space")
landing(beat, bars=4, now="enter")
```

Changed numbers glide to their new values, and speeds ease across. Anything else crossfades,
with both versions playing until the new one has taken over. Saving again on the way starts from
what's on screen.

The `now` key finishes it at once, and `landing(3)` takes three seconds instead of counting bars.
The version you save decides how it arrives, so take the line out for a hard cut.
[`examples/hours.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hours.py) is one to try it on.

### Keeping what you just played

`keep()` is a loop pedal that works backwards. Play something good, tap the key, and the last
four beats repeat:

```python
beat = tempo(120, tap="space")
keep(beat, "l", beats=4)
```

Tap it again to add what you've played since, and hold it to clear everything. You can tap up to
three quarters of a beat late and still catch the whole phrase. Loops follow the tempo and carry
on through a save.

Only what fades or lets go by itself repeats: hits, held keys and `.rise()`. Scenes, toggles,
counters and knobs never do, so a loop doesn't undo what you do next.
In [`examples/loom.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/loom.py) you can
see a loop as a repeating pattern.

### Playing with friends

```sh
vjam run examples/duet.py --friends
```

This prints an address like `192.168.1.5:8765/k7m2p`, which the presenter view shows too. Friends
on the same Wi-Fi open it in any browser, on a laptop or a phone, with nothing to install. They see
the live picture, the scenes and the controls, and play with their keyboard or by tapping.

Everyone shares the same keys, unless you say whose they are:

```python
flash = key("j").hit()                          # anyone
glitch = key("q", player=2)                     # your first friend
stage = scenes({key("1", player=1): tunnel, key("2", player=1): cells})  # only you
```

You are player 1. `key("j", player=1)` and `key("j", player=2)` can do different things.

- `--code fish` picks the last part of the address, so it stays the same if you restart.
- The first time, macOS may ask whether Python can accept connections. Allow it, and try this
  before the show.
- Wi-Fi in venues often stops computers from reaching each other. A phone's hotspot works.
- Anyone with the address can play. It isn't encrypted, so don't pick a password of yours as the code.
- Takes record what your friends play too.

### Playing with your hands

Hold your hands up to the camera and move them to change the picture. This needs a Mac and a few
extra packages.

**This is experimental:** it's been tested on photos and drawn hands, but not yet in a live show.
Try it in the room you'll play in, and keep a key ready for anything that matters.

```sh
pip install 'vjam[hands]'
vjam hands                      # shows what the camera sees; try this first
vjam run examples/hands.py      # from a clone of this repo
```

```python
h = hand("right")                                    # or "left", or hand() for either
stage = stage.kaleido(h.x.range(2, 12)).zoom(1 + h.pinch * 0.5)
stage = stage + circle(0.1).move(h.x * 1.78, h.y)    # follows your hand (1.78 is 16:9)
stage = stage.zoom(1 + hands.gap).rotate(hands.tilt)
size = h.drag("y", start=0.3)                        # only moves while you pinch
```

| | |
|---|---|
| `.x` `.y` | where it is, from -1 to 1; stays there when your hand leaves. `.range(2, 12)` goes from one side of the picture to the other |
| `.pinch` `.open` | 0 to 1; a fist is pinched and not open |
| `.near` `.speed` | 0 to 1: close to the camera, waving fast |
| `.seen` | 1 while it's in view |
| `.drag("y", start=0.5)` | 0 to 1; pinch to take hold, let go to leave it there. Saving keeps it |
| `hands.gap` `hands.tilt` | how far apart both hands are, and how far you've turned them |

- The presenter view marks your hands on the live picture, where only you can see them. The rings
  grow as you come closer and fill up as you pinch. A lost hand leaves a ring that fades: near the
  edge you moved out of view, elsewhere the camera couldn't make it out.
- The camera only turns on for sketches that use hands. Pictures are never saved or sent anywhere.
- The first time, macOS asks whether your terminal can use the camera. If you said no, change it in
  System Settings > Privacy & Security > Camera and restart the terminal.
- In a dark room, put a small lamp on your hands and check with `vjam hands`. An iPhone may see
  better than the built-in camera: `--camera iPhone`.
- The camera is slower than a key, so use hands for sweeps and keys for hits.
- Takes record the movements as numbers, so a replay needs no camera.

### Presenter view

Press `cmd+P`, or start with `--presenter`. It opens by itself with `--display 2`, so the show is
on the projector and this is on your laptop. It has the live picture, every scene, every key, pad
and knob with its current state, MIDI devices and the last message, sound levels and tempo.

You can play from it: the keyboard works in either window, and you can click scenes and controls
or drag knobs. If a save has a mistake, it says what and where.

Names come from your code. To choose your own:

```python
key("j", "pink flash").hit()
cc(21, title="cell size")
scenes({"1": video("a.mp4").label("star loop")})
```

### Controls

| | |
|---|---|
| `key("q")`, `note(36)` | 1 (or the velocity) while held; join with <code>&#124;</code> |
| `key("q", player=2)` | the same, but only for [one player](#playing-with-friends) |
| `.hit(decay)` | jumps up when pressed, then fades |
| `.toggle()` | on/off |
| `.rise(seconds)` | builds up while held |
| `cc(21, start=0.5)` | knob or fader, 0 to 1 |
| `hand("right").x`, `hands.gap` | [your hands](#playing-with-your-hands), seen by the camera |
| `counter("right", "left")` | counts up and down; takes `reset`, `low` and `high` |
| `radio("a", "s", off=True)` | which was pressed last: 1, 2... or 0 for off |
| `tempo(120, tap="space")` | `.pulse` `.phase` `.bar` `.beats` `.bpm` |
| `keep(beat, "l", beats=4)` | loops the hits and holds you just played; hold to clear |
| `rand(lo, hi, rate)` | jumps to a new random value |

- Shift makes a different key: `key("shift+0")`.
- You get a warning when one key is used for two things in different places. If you meant it,
  say so with `key("0", shared=True)`.
- Only the scene on screen is drawn, so a set can have as many as you like.
- Saving keeps your scene, toggles, knobs, loops, tempo and video position. Anything moving
  carries on from where it is, even if you change its speed.
- Run `vjam midi` and hit things to find their numbers. Controllers can be plugged in or
  swapped while running.
- `vjam run show.py --display 2` goes fullscreen on a projector.
- Keys only reach the show while its window is focused. MIDI works either way.

## Nodes

Positions are centred: y runs from -1 to 1 (up), and x is wider to match the window.
Angles, rotation speeds and hues are in turns, so `0.25` is a quarter turn.

| | |
|---|---|
| Sources | `noise` `color_noise` `voronoi` `osc` `circle` `ring` `polygon` `rect` `gradient` `color` `solid` `spectrum` `waveform` `video` `image` `text` `shader` |
| Position | `.zoom` `.rotate` `.move` `.scroll` `.tile` `.mirror` `.kaleido` `.pixelate` `.swirl` `.displace` `.rgb_shift` `.glitch` |
| Colour | `.hue` `.saturate` `.brightness` `.contrast` `.gamma` `.invert` `.threshold` `.posterize` `.tint` `.palette` |
| Combine | `+ - * /` `.mix` `.lighten` `.darken` `.diff` `.screen` `.mask` `.over` `.overlay` |
| Whole picture | `.screens` (wall of TVs) `.film` `.dots` `.vhs` |
| Effects | `.blur` `.bloom` `.feedback` `.buffer` `.shader` |

Most parameters accept a number, a signal, or another node (its brightness is used at each
pixel). Speeds accept numbers and signals only.

For full control of a feedback loop, pass a function that changes the previous frame:

```python
feedback(src, lambda last: last.zoom(1.02).displace(color_noise(2), 0.01) * 0.97)
```

## Signals

Numbers that change over time:

- `t`: seconds since the start. `t * 0.1` is a speed, so it can be edited without a jump
- `lfo(freq, lo, hi, shape)`, `sin(...)`, `cos(...)`
- `audio.bass`, `.mid`, `.high`, `.level`, `.beat`
- `mouse.x`, `.y`, `.down`
- `signal(lambda t: ...)` for anything else

They support arithmetic, plus `.smooth(seconds)`, `.range(lo, hi)`, `.clamp(lo, hi)` and
`.integrate()`.

## Audio

Audio signals listen to the default input, so macOS will ask to let your terminal use the
microphone. If it is denied, the signals stay at 0. To react to sound playing on the computer,
install a loopback device such as BlackHole and pass it with `--device`
(`vjam devices` lists them).

## Rendering

```sh
vjam render sketch.py out.mp4 --audio song.mp3   # needs ffmpeg
vjam render sketch.py still.png --seconds 3
```

If the live window is slow, `--scale 0.5` renders at half resolution, and
`.buffer(height=360)` does the same for one heavy node.

### Takes

Record a show as you play it, then turn it into a video later, at any size:

```sh
vjam run show.py --take friday
vjam render friday.take gig.mp4 --size 3840x2160
vjam render friday.take fixed.mp4 --with show.py    # Friday's playing, today's code
```

A take isn't a video. It holds what caused the show: every key, pad, knob and mouse move, the
sound it heard, and each version of the code you saved. Rendering draws every frame again from
that, and adds the sound.

- It's written as you play, so a crash costs you about a second. An existing take is never
  replaced: the next one is `friday-2.take`.
- Sound takes about 5 MB a minute, and is only recorded if the sketch listens to it.
- Videos, pictures and fonts aren't copied in, so keep them where they were. A video can be
  slightly out of step with the original if it stuttered on the night.
- Rendering runs the code inside, so only open takes from people you trust.

The animations in this README come from `uv run python docs/record.py`, which plays the
examples with key presses, hand movements and saves at set times.

## Tests

```sh
uv run pytest
```
