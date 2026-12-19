# liveviz

Live visuals as Python code. Chain nodes together, save the file, and the window updates
without restarting.

```python
from liveviz import *

dots = circle(0.06).move(0.6).kaleido(5).rotate(speed=0.1)
trail = feedback(dots, zoom=1.015, hue=0.004, fade=0.98)
out(trail.bloom(audio.bass))
```

```sh
uv sync
uv run liveviz run examples/hello.py
```

Python only describes the picture. It is compiled to shaders that run on the GPU.
If a save has a mistake in it, the error is printed and the last working version keeps playing.

Keys: `f` fullscreen, `s` screenshot, `esc` quit.

## Nodes

Positions are centred: y runs from -1 to 1 (up), and x is wider to match the window.
Angles, rotation speeds and hues are in turns, so `0.25` is a quarter turn.

| | |
|---|---|
| Sources | `noise` `color_noise` `voronoi` `osc` `circle` `ring` `polygon` `rect` `gradient` `solid` `spectrum` `waveform` `shader` |
| Position | `.zoom` `.rotate` `.move` `.scroll` `.tile` `.mirror` `.kaleido` `.pixelate` `.swirl` `.displace` `.rgb_shift` |
| Colour | `.hue` `.saturate` `.brightness` `.contrast` `.gamma` `.invert` `.threshold` `.posterize` `.tint` `.palette` |
| Combine | `+ - * /` `.mix` `.lighten` `.darken` `.diff` `.screen` `.mask` `.over` |
| Effects | `.blur` `.bloom` `.feedback` `.buffer` `.shader` |

Most parameters accept a number, a signal, or another node (its brightness is used at each
pixel). Speeds accept numbers and signals only.

For full control of a feedback loop, pass a function that changes the previous frame:

```python
feedback(src, lambda last: last.zoom(1.02).displace(color_noise(2), 0.01) * 0.97)
```

## Signals

Numbers that change over time:

- `t`: seconds since the start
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
(`liveviz devices` lists them).

## Rendering

```sh
uv run liveviz render sketch.py out.mp4 --audio song.mp3   # needs ffmpeg
uv run liveviz render sketch.py still.png --seconds 3
```

If the live window is slow, `--scale 0.5` renders at half resolution.

## Tests

```sh
uv run pytest
```
