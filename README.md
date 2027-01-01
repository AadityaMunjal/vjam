# vjam

[![PyPI](https://img.shields.io/pypi/v/vjam)](https://pypi.org/project/vjam/)

vjam is a Python library for VJing. You write a short Python file that chains together shapes,
videos, text and effects. Then you perform it with your keyboard, a MIDI controller or your hands
in front of a camera. It can also react to the music by itself.

You can edit the file during the show, and each save changes the picture without stopping it.

![Marbled paint in red, teal, navy and cream, pulled into long swirls by two moving hands. Where a hand pinches, rings of colour spread out](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/hands.webp)

*In [`examples/hands.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hands.py)
you push paint around with your hands in front of the camera. The hand movements shown here are
simulated, and [playing with your hands](#playing-with-your-hands) is still experimental.*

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
vjam needs a GPU with Metal, Vulkan or DirectX. It has only been tested on macOS so far.

Your Python code only describes the picture. vjam compiles that description to shaders, which
run on the GPU. If a save has a mistake in it, vjam prints the error and keeps playing the last
working version. The old version also keeps playing while a new one compiles, so saving doesn't
freeze the picture.

Shortcuts use cmd or ctrl, so your sketch can use every plain key. `cmd+F` goes fullscreen,
`cmd+P` opens the presenter view, `cmd+S` takes a screenshot and `cmd+Q` quits.

## Gallery

These are small sets to play and change. Each file lists its controls at the top.

| [`duet.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/duet.py) | [`loom.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/loom.py) |
|---|---|
| ![Red and blue halftone suns, stripes and ripples printed on cream paper, turning dark where they overlap. Below, two sets of J K L keys light up, one red and one blue](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/duet.webp) | ![Woven cloth in orange, pink, purple and teal growing upwards, with a zigzag mark for each key pressed. Below, the four beats that repeat](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/loom.webp) |
| **[A friend plays too](#playing-with-friends).** You print in red, and they print in blue from their phone. | **[Keep what you just played](#keeping-what-you-just-played).** Every hit adds a mark to the cloth. Tap `l` and the last four beats repeat. |

| [`hours.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hours.py) | [`rubber.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/rubber.py) |
|---|---|
| ![Layered mountains going from sunrise through day and sunset to a moonlit night, as the number in a line of code is changed](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/hours.webp) | ![Red words stretched and tilted between two hands, sending out black and white stripes. Below, meters for the gap and tilt of the hands](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/rubber.webp) |
| **[Saves that glide](#gliding-saves).** Change the hour and save. The sun moves to its new place and gets there on a bar line. | **[Both hands](#playing-with-your-hands).** Hold a word by its ends, then stretch and turn it. The movements are simulated here too. |

`duet.py` needs `--friends`. `hands.py` and `rubber.py` need
[a few extra packages](#playing-with-your-hands). For shorter examples to start from, see
[`hello.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hello.py),
[`trails.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/trails.py),
[`audio.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/audio.py) and
[`custom_shader.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/custom_shader.py).

A [take](#takes) records your keys, the sound and the code instead of a video. You can render
it later at any size:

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

`overlay` puts lyrics or a logo on top. In this example, `a` shows the words over the visuals
and `s` shows the visuals inside the words. Press the same key again to take them off:

```python
words = text(pages(LYRICS), index=counter("right", "left"))
show = stage.overlay(words, over="a", inside="s")
```

![Lyrics appearing over the visuals, then the visuals showing only inside the letters](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/words.webp)

Put effects that cover the whole picture at the end of the chain. They do nothing at 0, so you
can leave them all in and switch them with keys:

```python
show = show.screens(counter("0", reset="shift+0", start=1, high=8))
show = show.film(key("9").toggle()).dots(key("8").toggle())
```

![Old film switched on and off, then a wall of 4 and 9 TVs](https://raw.githubusercontent.com/AadityaMunjal/vjam/master/docs/looks.webp)

Both snippets are from [`examples/words.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/words.py).

[`examples/show.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/show.py) is a small set
to start from, with scenes, flashes and words. You can split a bigger set into files that the
sketch imports. Saving any of them updates the show.

### Gliding saves

A save normally cuts to the new version. With `landing()` anywhere in the sketch, the show glides
to it instead. The picture changes gradually, and the change finishes on a bar line:

```python
beat = tempo(120, tap="space")
landing(beat, bars=4, now="enter")
```

If you only changed numbers, each one moves gradually to its new value, and so do speeds. After
any other change, the new version fades in over the old one, and both play until the fade ends.
If you save again during a glide, the next glide starts from what's on screen.

The `now` key finishes the glide at once. `landing(3)` takes three seconds instead of counting
bars. The version you save decides how the show changes, so remove the line for a hard cut.
You can try it with [`examples/hours.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/hours.py).

### Keeping what you just played

`keep()` loops something you have already played. Tap its key after a phrase you like, and the
last four beats repeat:

```python
beat = tempo(120, tap="space")
keep(beat, "l", beats=4)
```

Tap it again to add what you've played since, or hold it to clear its loops. You can tap up to
three quarters of a beat late and still catch the whole phrase. Loops follow the tempo and keep
playing when you save.

Only hits, held keys and `.rise()` repeat, because they fade or end by themselves. Scenes,
toggles, counters and knobs never repeat, so a loop doesn't undo what you do next.
[`examples/loom.py`](https://github.com/AadityaMunjal/vjam/blob/master/examples/loom.py) draws
each loop as a repeating pattern.

### Playing with friends

```sh
vjam run examples/duet.py --friends
```

This prints an address like `192.168.1.5:8765/k7m2p`, which the presenter view shows too. Friends
on the same Wi-Fi can open it in any browser, on a laptop or a phone, without installing anything.
They see the live picture, the scenes and the controls. They play with their keyboard or by tapping.

Everyone shares the same keys unless you say whose they are:

```python
flash = key("j").hit()                          # anyone
glitch = key("q", player=2)                     # your first friend
stage = scenes({key("1", player=1): tunnel, key("2", player=1): cells})  # only you
```

You are player 1. `key("j", player=1)` and `key("j", player=2)` can do different things.

- `--code fish` sets the last part of the address, so that part stays the same if you restart.
- The first time, macOS may ask whether Python can accept connections. Allow it, and try this
  before the show.
- Wi-Fi in venues often stops computers from reaching each other. A phone's hotspot works.
- Anyone with the address can play. The connection isn't encrypted, so don't use one of your
  passwords as the code.
- Takes also record what your friends play.

### Playing with your hands

Hold your hands up to the camera and move them to change the picture. This needs a Mac and a few
extra packages.

**This is experimental.** It has been tested on photos and drawn hands, but not yet in a live show.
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
| `.x` `.y` | where your hand is, from -1 to 1. It keeps the last value when your hand leaves. `.range(2, 12)` gives 2 at one side of the picture and 12 at the other |
| `.pinch` `.open` | 0 to 1. A fist counts as pinched and not open |
| `.near` `.speed` | 0 to 1. `.near` rises as your hand gets closer to the camera, `.speed` as it moves faster |
| `.seen` | 1 while your hand is in view |
| `.drag("y", start=0.5)` | 0 to 1. Pinch to take hold, and let go to leave the value there. Saving keeps it |
| `hands.gap` `hands.tilt` | how far apart your hands are, and how far you've turned them |

- The presenter view draws a ring around each hand on the live picture. The audience doesn't see
  the rings. A ring grows as your hand comes closer and fills up as you pinch.
- When the camera loses a hand, its ring fades out. If the ring is at the edge, your hand moved
  out of view. If it's anywhere else, the camera couldn't make your hand out.
- The camera only turns on for sketches that use hands. vjam never saves the camera's pictures or
  sends them anywhere.
- The first time, macOS asks whether your terminal can use the camera. If you said no, change it in
  System Settings > Privacy & Security > Camera and restart the terminal.
- In a dark room, put a small lamp on your hands and check with `vjam hands`. An iPhone may see
  better than the built-in camera. To use one, pass `--camera iPhone`.
- The camera reacts more slowly than a key, so use hands for gradual changes and keys for hits.
- Takes record the movements as numbers, so a replay needs no camera.

### Presenter view

Press `cmd+P`, or start with `--presenter`. With `--display 2` it opens by itself, so the show is
on the projector and the presenter view is on your laptop. It shows:

- the live picture and every scene
- every key, pad and knob with its current state
- MIDI devices and the last message
- sound levels and tempo

You can also play from it. The keyboard works in either window, and you can click scenes and
controls or drag knobs. If a save has a mistake, the presenter view says what it is and where.

vjam names the controls from your code. To choose the names yourself:

```python
key("j", "pink flash").hit()
cc(21, title="cell size")
scenes({"1": video("a.mp4").label("star loop")})
```

### Controls

| | |
|---|---|
| `key("q")`, `note(36)` | 1 while held, or the velocity for a note. Join them with <code>&#124;</code> |
| `key("q", player=2)` | the same, but only for [one player](#playing-with-friends) |
| `.hit(decay)` | jumps up when pressed, then fades |
| `.toggle()` | on/off |
| `.rise(seconds)` | builds up while held |
| `cc(21, start=0.5)` | knob or fader, 0 to 1 |
| `hand("right").x`, `hands.gap` | [your hands](#playing-with-your-hands), seen by the camera |
| `counter("right", "left")` | counts up and down. Takes `reset`, `low` and `high` |
| `radio("a", "s", off=True)` | which was pressed last: 1, 2... or 0 for off |
| `tempo(120, tap="space")` | `.pulse` `.phase` `.bar` `.beats` `.bpm` |
| `keep(beat, "l", beats=4)` | loops the hits and holds you just played. Hold the key to clear |
| `rand(lo, hi, rate)` | jumps to a new random value |

- Shift makes a different key: `key("shift+0")`.
- vjam warns you when a sketch uses one key for two things in different places. If you meant it,
  write `key("0", shared=True)`.
- Only the scene on screen is drawn, so a set can have as many scenes as you like.
- Saving keeps your scene, toggles, knobs, loops, tempo and video position. Anything moving
  carries on from where it is, even if you change its speed.
- To find the numbers of your pads and knobs, run `vjam midi` and press or turn them.
  You can plug in or swap controllers during a show.
- `vjam run show.py --display 2` goes fullscreen on a projector.
- Keys only reach the show while one of its windows is focused. MIDI works either way.

## Nodes

Positions are centred. y runs from -1 at the bottom to 1 at the top, and x is wider to match the
window. Angles, rotation speeds and hues are in turns, so `0.25` is a quarter turn.

| | |
|---|---|
| Sources | `noise` `color_noise` `voronoi` `osc` `circle` `ring` `polygon` `rect` `gradient` `color` `solid` `spectrum` `waveform` `video` `image` `text` `shader` |
| Position | `.zoom` `.rotate` `.move` `.scroll` `.tile` `.mirror` `.kaleido` `.pixelate` `.swirl` `.displace` `.rgb_shift` `.glitch` |
| Colour | `.hue` `.saturate` `.brightness` `.contrast` `.gamma` `.invert` `.threshold` `.posterize` `.tint` `.palette` |
| Combine | `+ - * /` `.mix` `.lighten` `.darken` `.diff` `.screen` `.mask` `.over` `.overlay` |
| Whole picture | `.screens` (wall of TVs) `.film` `.dots` `.vhs` |
| Effects | `.blur` `.bloom` `.feedback` `.buffer` `.shader` |

Most parameters accept a number, a signal or another node. For a node, vjam uses its brightness at
each pixel. Speeds accept numbers and signals only.

For full control of a feedback loop, pass a function that changes the previous frame:

```python
feedback(src, lambda last: last.zoom(1.02).displace(color_noise(2), 0.01) * 0.97)
```

## Signals

Signals are numbers that change over time:

- `t`: seconds since the start. `t * 0.1` is a speed, so you can edit it without a jump
- `lfo(freq, lo, hi, shape)`, `sin(...)`, `cos(...)`
- `audio.bass`, `.mid`, `.high`, `.level`, `.beat`
- `mouse.x`, `.y`, `.down`
- `signal(lambda t: ...)` for anything else

They support arithmetic, plus `.smooth(seconds)`, `.range(lo, hi)`, `.clamp(lo, hi)` and
`.integrate()`.

## Audio

Audio signals listen to the default input, so macOS will ask whether your terminal can use the
microphone. If you say no, the signals stay at 0. To react to sound playing on the computer,
install a loopback device such as BlackHole and pass it with `--device`. `vjam devices` lists
the devices you have.

## Rendering

```sh
vjam render sketch.py out.mp4 --audio song.mp3   # needs ffmpeg
vjam render sketch.py still.png --seconds 3
```

If the live window is slow, `--scale 0.5` draws everything at half resolution.
`.buffer(height=360)` lowers the resolution of a single slow node.

### Takes

Record a show as you play it, then turn it into a video later, at any size:

```sh
vjam run show.py --take friday
vjam render friday.take gig.mp4 --size 3840x2160
vjam render friday.take fixed.mp4 --with show.py    # Friday's playing, today's code
```

A take holds every key, pad, knob, mouse and hand movement, the sound the sketch heard, and each
version of the code you saved. Rendering draws every frame again from these and adds the sound.

- vjam writes the take as you play, so a crash loses about a second. It never replaces an existing
  take. The next one is `friday-2.take`.
- Sound takes about 5 MB a minute. vjam only records it if the sketch listens to it.
- A take doesn't include your videos, pictures and fonts, so keep them where they were. If a video
  stuttered during the show, it can be slightly out of step in the render.
- Rendering a take runs the code inside it, so only open takes from people you trust.

The animations in this README come from `uv run python docs/record.py`, which plays the
examples with key presses, hand movements and saves at set times.

## Tests

```sh
uv run pytest
```
