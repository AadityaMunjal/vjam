"""Records the animations in the README.

    uv run python docs/record.py            # all of them
    uv run python docs/record.py loom       # one

Each demo plays a sketch with key presses, hand movements and saves at set times, as a
performer would, and draws what they did so you can follow it. The hands are made-up
movements, not a camera. They are saved as animated WebP, which plays like a GIF on GitHub at
a fraction of the size: GIF can't compress visuals that change everywhere at once.
"""
import math
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.media import find_font
from vjam.runner import Live

ROOT = Path(__file__).resolve().parent.parent
RATE = 60  # play at 60 fps, as live, since feedback depends on it
BLEND = 0.4  # seconds at the end that fade back to the beginning, so the loop doesn't jump
FINE = 3  # markers are drawn this much larger, then shrunk for smoothness

INK, PAPER, DIM, BACK = (20, 20, 24), (245, 245, 245), (125, 125, 135), (22, 22, 27)
RED, BLUE = (255, 79, 94), (64, 153, 235)
LABELS = {"space": "space", "right": "→", "left": "←", "shift+0": "shift 0"}


def font(name, size):
    try:
        return ImageFont.truetype(find_font(name), size)
    except (OSError, ValueError):
        return ImageFont.load_default(size)


@dataclass
class Demo:
    sketch: str
    seconds: float
    draw: object  # adds the markers: (image, stage) -> image
    keys: list = field(default_factory=list)  # (time, key, seconds held). A friend's is (2, key)
    hands: dict = field(default_factory=dict)  # side -> [(time, x, y, pinch)]
    edits: list = field(default_factory=list)  # (time, old line, new line)
    start: float = 0  # skip this much
    width: int = 512  # these go side by side
    every: int = 4  # keep every 4th frame: 15 a second
    colours: int = 0  # for flat pictures: keep this many, exactly, which is sharper and smaller
    quality: int = 60  # for the rest


@dataclass
class Stage:
    """What the markers can show about the moment."""
    demo: Demo
    engine: Engine
    controls: Controls
    now: float = 0
    pressed: dict = field(default_factory=dict)  # key: when it was let go (infinity while held)
    saved: list = field(default_factory=list)  # when each edit was saved


# ---- markers ----
def painter(width, height):
    """A transparent layer to draw on in ordinary pixels, and a way to put it on a picture."""
    layer = Image.new("RGBA", (width * FINE, height * FINE))

    def onto(image, y=0):
        small = layer.resize((width, height), Image.Resampling.LANCZOS)
        whole = Image.new("RGBA", image.size)
        whole.paste(small, (0, y))
        return Image.alpha_composite(image.convert("RGBA"), whole).convert("RGB")
    return ImageDraw.Draw(layer), onto


def big(*values):
    return [v * FINE for v in values]


def write(draw, x, y, text, size=17, fill=PAPER, anchor="lm", face="Arial Bold"):
    draw.text(big(x, y), text, font=font(face, size * FINE), fill=fill, anchor=anchor)
    return draw.textlength(text, font=font(face, size * FINE)) / FINE


def keycap(draw, x, y, label, fill=PAPER, ink=INK, outline=None, alpha=1.0, h=34):
    """Draw one key and return its width."""
    size = h * 0.5
    w = max(h, draw.textlength(label, font=font("Arial Bold", size * FINE)) / FINE + 20)
    see = (round(255 * alpha),)
    draw.rounded_rectangle(big(x, y, x + w, y + h), radius=7 * FINE, width=2 * FINE,
                           fill=(*fill, *see), outline=(*(outline or fill), *see))
    write(draw, x + w / 2, y + h / 2, label, size, (*ink, *see), "mm")
    return w


STRIP = 56


def below(image, height=STRIP):
    """Make room for a strip under the picture."""
    taller = Image.new("RGB", (image.width, image.height + height), BACK)
    taller.paste(image)
    return taller


def keycaps(image, stage):
    """The keys held or just let go, in the bottom-left corner, fading out."""
    draw, onto = painter(*image.size)
    x = 12
    for k, up in list(stage.pressed.items()):
        alpha = min(1.0, 1 - (stage.now - up - 0.4) / 0.3)
        if alpha <= 0:
            del stage.pressed[k]
            continue
        x += keycap(draw, x, image.height - 46, LABELS.get(k, k.upper()), alpha=alpha) + 6
    return onto(image)


def hand(draw, x, y, side, pinch, size=30):
    """An open hand, whose finger and thumb come together in a pinch. x, y is what's followed."""
    flip = 1 if side == "left" else -1  # thumbs point inwards, as in a mirror

    def at(px, py):
        return big(x + px * flip * size, y - py * size)

    def mixed(a, b):
        return at(*(p + (q - p) * pinch for p, q in zip(a, b)))
    meet = (0.75, 0.75)
    fingers = [[at(-0.42, 0.1), mixed((-0.72, 0.85), (-0.55, 0.65))],
               [at(-0.15, 0.2), mixed((-0.25, 1.2), (-0.12, 1.0))],
               [at(0.12, 0.2), mixed((0.2, 1.25), (0.3, 1.1))],
               [at(0.38, 0.1), mixed((0.55, 0.7), (0.72, 0.95)), mixed((0.68, 1.05), meet)],
               [at(0.2, -0.45), mixed((0.75, -0.1), (0.7, 0.15)), mixed((1.05, 0.25), meet)]]
    for grow, colour in ((0.12, (*INK, 255)), (0, (*PAPER, 255))):
        r = 0.55 + grow
        draw.rounded_rectangle((*at(-flip * r, 0.4 + grow), *at(flip * r, -0.65 - grow)),
                               radius=0.42 * size * FINE, fill=colour)
        wide = (0.27 + grow * 2) * size * FINE
        for points in fingers:
            draw.line([tuple(p) for p in points], fill=colour, width=round(wide), joint="curve")
            for px, py in points:
                draw.ellipse([v + s * wide / 2 for s in (-1, 1) for v in (px, py)], fill=colour)


def hand_markers(image, stage):
    draw, onto = painter(*image.size)
    for side in stage.controls.in_view:
        x, y, _, pinch, _ = stage.controls.hands[side]
        hand(draw, (x + 1) / 2 * image.width, (1 - y) / 2 * image.height, side, pinch)
    return onto(image)


def stretched(image, stage):
    """Both hands, and what the sketch makes of them."""
    picture = hand_markers(image, stage)
    draw, onto = painter(image.width, STRIP)
    (left, _), (right, _) = stage.controls.hand("left"), stage.controls.hand("right")
    dx, dy = right[0] - left[0], right[1] - left[1]
    gap, tilt = min(math.hypot(dx, dy) / 2, 1), math.atan2(dy, dx)
    dark, bright, y = (52, 52, 62), (255, 84, 58), STRIP / 2
    write(draw, 14, y, "hands.gap", 16, DIM, face="Menlo")
    for right, colour in ((214, dark), (114 + max(100 * gap, 14), bright)):
        draw.rounded_rectangle(big(114, y - 7, right, y + 7), radius=7 * FINE, fill=colour)
    write(draw, 224, y, f"{gap:.2f}", 16, face="Menlo")
    write(draw, 290, y, "hands.tilt", 16, DIM, face="Menlo")
    cx, r = 414, 16
    draw.ellipse(big(cx - r, y - r, cx + r, y + r), fill=dark)
    ex, ey = r * math.cos(tilt), -r * math.sin(tilt)
    draw.line(big(cx - ex, y - ey, cx + ex, y + ey), fill=bright, width=5 * FINE)
    write(draw, 440, y, f"{round(tilt / math.tau, 2) + 0.0:+.2f}", 16, face="Menlo")
    return onto(below(picture), image.height)


def two_players(image, stage):
    """Whose key is whose: yours on the left, your friend's on the right."""
    draw, onto = painter(image.width, STRIP)

    def side(player, colour, x):
        for name in "jkl":
            k = name if player == 1 else (2, name)
            lit = stage.now - stage.pressed.get(k, -9) < 0.25
            fill = colour if lit else tuple(c // 5 + 16 for c in colour)
            x += keycap(draw, x, 10, name.upper(), fill, INK if lit else colour, colour, h=36) + 6
    write(draw, 14, STRIP / 2, "you", 18, RED)
    side(1, RED, 56)
    write(draw, 498, STRIP / 2, "your friend", 18, BLUE, "rm")
    side(2, BLUE, 262)
    return onto(below(image), image.height)


THREADS = {"a": (255, 138, 31), "s": (255, 225, 201), "d": (226, 88, 160), "f": (54, 195, 180)}


def looped(image, stage):
    """The four beats of the loop: outlines are hits you play, and solid ones repeat."""
    draw, onto = painter(image.width, STRIP)
    pedal = stage.controls.memory["keep", "key:l"][0]
    beats = pedal.at
    repeated = {source[-1] for source, _ in pedal.fired}
    for name in repeated:
        stage.pressed["loop", name] = stage.now
    x = 12
    for name in (*THREADS, "l"):
        lit = stage.now - stage.pressed.get(name, -9) < 0.15
        again = stage.now - stage.pressed.get(("loop", name), -9) < 0.15
        colour = THREADS.get(name, PAPER)
        fill = PAPER if lit else colour if again else (46, 46, 55)
        x += keycap(draw, x, 11, "L keep" if name == "l" else name.upper(), fill,
                    INK if lit or again else colour) + (10 if name == "f" else 5)
    left, wide, top = 264, 140, 8
    draw.rounded_rectangle(big(left, top, left + wide, top + 40), radius=5 * FINE,
                           fill=(40, 40, 48))
    for i in range(1, 4):
        bar = left + wide * i / 4
        draw.line(big(bar, top, bar, top + 40), fill=(66, 66, 78), width=FINE)

    def block(note, solid):
        row, colour = list(THREADS).index(note.source[-1]), THREADS[note.source[-1]]
        bx, by = left + note.start / 4 % 1 * wide, top + 3 + row * 9
        draw.rounded_rectangle(big(bx, by, bx + 13, by + 7), radius=2 * FINE, outline=colour,
                               width=2 * FINE, fill=colour if solid else None)
    for note in pedal.notes:
        if note.source[-1] in THREADS and not note.kept and beats - note.start < 4:
            block(note, False)
    for _, layer in pedal.layers:
        for note in layer:
            block(note, True)
    at = left + beats / 4 % 1 * wide
    draw.line(big(at, top - 3, at, top + 43), fill=PAPER, width=2 * FINE)
    for y, text, fill in ((18, "you play", None), (38, "repeating", PAPER)):
        draw.rounded_rectangle(big(414, y - 4, 427, y + 4), radius=2 * FINE, outline=PAPER,
                               width=2 * FINE, fill=fill)
        write(draw, 433, y, text, 14)
    return onto(below(image), image.height)


TYPING = 1.0  # seconds it takes to change a line before saving it


def edited(image, stage):
    """The line of code being changed, and the beats until the picture gets there."""
    draw, onto = painter(image.width, STRIP)
    line, typing, landing = stage.demo.edits[0][1], False, stage.engine.program.glide
    for when, old, new in stage.demo.edits:
        done = (stage.now - when) / TYPING + 1
        if done < 0:
            break
        # Rub out the old number, type the new one, then wait a moment before saving.
        same = next(i for i, (a, b) in enumerate(zip(old + " ", new + " ")) if a != b)
        rub, add = len(old) - same, len(new) - same
        step = int(min(done / 0.75, 1) * (rub + add))
        line, typing = old[:len(old) - step] if step < rub else new[:same + step - rub], done < 1
    name, rest = line.split(" = ")
    x, y = 14, STRIP / 2
    for text, colour in ((name, (130, 200, 255)), (" = ", DIM), (rest, (255, 200, 110))):
        x += write(draw, x, y, text, 25, colour, face="Menlo")
    if typing or stage.now % 1 < 0.5:
        draw.rectangle(big(x + 2, y - 15, x + 4, y + 15), fill=PAPER)
    since = min((stage.now - s for s in stage.saved if stage.now >= s), default=9)
    if since < 0.7:
        keycap(draw, 200, 12, "cmd S", h=32)
    if landing and landing[1].span:
        start, end = landing[1].span
        beats = stage.controls.memory["tempo", "key:space", 0][0][0]
        write(draw, 350, y, "landing", 16, DIM, "rm")
        first = math.ceil(start)
        for i in range(first, round(end) + 1):  # one for each beat, and a ring on the bar line
            cx, r = 364 + (i - first) * 16, 8 if i == round(end) else 5
            draw.ellipse(big(cx - r, y - r, cx + r, y + r), width=2 * FINE, outline=(255, 200, 110),
                         fill=(255, 200, 110) if beats >= i - 0.05 else None)
    return onto(below(image), image.height)


# ---- what gets played ----
DEMOS = {
    "hands": Demo("examples/hands.py", 11, hand_markers, width=640, colours=18, hands={
        "right": [(0.5, 0.75, -1.4, 0), (1.1, 0.5, -0.35, 0), (1.9, -0.15, 0.4, 0),
                  (2.8, -0.5, -0.1, 0), (3.6, 0.05, -0.55, 0), (4.4, 0.5, 0.05, 0),
                  (4.7, 0.52, 0.1, 1), (6.2, 0.52, 0.1, 1), (6.5, 0.5, 0.12, 0),
                  (7.4, 0.1, 0.55, 0), (8.4, 0.7, 0.5, 0), (9.2, 0.35, -0.3, 0),
                  (10.0, 0.8, -1.4, 0)],
        "left": [(3.0, -0.8, -1.4, 0), (3.8, -0.6, -0.2, 0), (4.6, -0.62, 0.45, 0),
                 (5.4, -0.2, 0.2, 0), (6.2, -0.55, -0.35, 0), (6.6, -0.55, -0.4, 1),
                 (7.8, -0.55, -0.4, 1), (8.1, -0.5, -0.35, 0), (9.0, -0.1, 0.15, 0),
                 (9.8, -0.65, 0.35, 0), (10.6, -0.8, -1.4, 0)]}),
    "duet": Demo("examples/duet.py", 8.8, two_players, [
        (0.55, "j", 0.1), (1.1, (2, "j"), 0.1), (1.65, "k", 0.1), (2.75, (2, "k"), 0.1),
        (3.85, "l", 0.1), (4.95, (2, "l"), 0.1), (6.05, "k", 0.1), (6.05, (2, "l"), 0.1),
        (7.15, "l", 0.1), (7.15, (2, "k"), 0.1)], every=5, colours=12),
    "loom": Demo("examples/loom.py", 14, looped, every=5, colours=40, keys=[
        (1.0, "a", 0.08), (1.5, "a", 0.08), (1.75, "s", 0.08), (2.0, "s", 0.08), (2.5, "a", 0.08),
        (3.05, "l", 0.1),
        (5.0, "f", 0.08), (5.25, "d", 0.08), (5.75, "f", 0.08), (6.0, "d", 0.08), (6.5, "f", 0.08),
        (7.05, "l", 0.1)]),
    "hours": Demo("examples/hours.py", 13.6, edited, quality=85, edits=[
        (1.8, "hour = 6.5", "hour = 17.5"), (7.8, "hour = 17.5", "hour = 24")]),
    "rubber": Demo("examples/rubber.py", 10, stretched, start=0.6, colours=20, hands={
        "left": [(0, -0.3, 0, 0), (1.2, -0.25, 0.05, 0), (2.2, -0.8, 0, 0),
                 (3.2, -0.75, -0.45, 0), (4.4, -0.7, 0.45, 0), (5.2, -0.22, 0.1, 0),
                 (6.0, -0.75, 0.1, 0), (7.2, -0.8, -0.35, 0), (8.4, -0.35, 0.5, 0),
                 (9.6, -0.4, 0.05, 0), (10.6, -0.3, 0, 0)],
        "right": [(0, 0.3, 0, 0), (1.2, 0.25, 0.05, 0), (2.2, 0.8, 0, 0),
                  (3.2, 0.75, 0.45, 0), (4.4, 0.72, -0.4, 0), (5.2, 0.28, 0, 0),
                  (6.0, 0.8, 0, 0), (7.2, 0.45, 0.5, 0), (8.4, 0.75, -0.3, 0),
                  (9.6, 0.35, 0, 0), (10.6, 0.3, 0, 0)]}),
    "words": Demo("examples/words.py", 6.6, keycaps, keys=[
        (0.8, "a", 0), (2.0, "right", 0), (3.0, "s", 0), (4.2, "right", 0), (5.4, "s", 0)]),
    # Not dots: their grain changes every frame, which no format compresses.
    "looks": Demo("examples/words.py", 5.8, keycaps, keys=[
        (0.8, "9", 0), (2.0, "9", 0), (2.6, "0", 0), (3.6, "0", 0), (4.8, "shift+0", 0)]),
}


def along(path, now):
    """Where a hand is at a time: a smooth curve through the points, or None before and after."""
    if not path[0][0] <= now <= path[-1][0]:
        return None
    i = max(i for i, p in enumerate(path[:-1]) if p[0] <= now)
    a, b = path[i], path[i + 1]
    before, after = path[max(i - 1, 0)], path[min(i + 2, len(path) - 1)]
    span, k = b[0] - a[0], (now - a[0]) / (b[0] - a[0])

    def curve(n):
        enter = (b[n] - before[n]) / (b[0] - before[0]) * span
        leave = (after[n] - a[n]) / (after[0] - a[0]) * span
        return ((2 * k**3 - 3 * k**2 + 1) * a[n] + (k**3 - 2 * k**2 + k) * enter
                + (3 * k**2 - 2 * k**3) * b[n] + (k**3 - k**2) * leave)
    pinch = a[3] + (b[3] - a[3]) * k * k * (3 - 2 * k)
    return curve(1), curve(2), pinch


def play(demo):
    """Yield the frames of a demo as images, with the markers drawn on."""
    height = demo.width * 9 // 16
    events = sorted([(t, 1, k) for t, k, _ in demo.keys] +
                    [(t + held, 2, k) for t, k, held in demo.keys], key=lambda e: e[:2])
    edits = list(demo.edits)
    engine, controls = Engine(), Controls()
    engine.resize(demo.width * 2, height * 2)  # drawn at twice the size, then shrunk
    stage = Stage(demo, engine, controls)
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / Path(demo.sketch).name  # a copy, since some demos edit it
        file.write_text((ROOT / demo.sketch).read_text())
        live = Live(file, engine)
        if not live.load():
            raise SystemExit(1)
        for i in range(round((demo.start + demo.seconds) * RATE)):
            now = stage.now = i / RATE
            while events and events[0][0] <= now:
                _, up, k = events.pop(0)
                source = ("key", *k) if isinstance(k, tuple) else ("key", k)
                (controls.press if up == 1 else controls.release)(source)
                stage.pressed[k] = float("inf") if up == 1 else now
            if edits and edits[0][0] <= now:
                _, old, new = edits.pop(0)
                source = file.read_text()
                assert source.count(old) == 1, f"{old!r} should be in {demo.sketch} once"
                file.write_text(source.replace(old, new))
                live.load()
                stage.saved.append(now)
            for side, path in demo.hands.items():
                at = along(path, now)
                seen = at and abs(at[0]) < 1.1 and abs(at[1]) < 1.15
                if i % 2 == 0 and seen:  # a camera's 30 pictures a second
                    controls.queue.append((("hand", side, *at[:2], 0.5, at[2], 1 - at[2]), 1.0))
                elif side in controls.in_view and not seen:
                    controls.queue.append((("hand", side), 0.0))
            controls.begin_frame()
            frame = Frame(now, 1 / RATE, i, controls=controls, offline=True)
            if now < demo.start or i % demo.every:
                engine.draw(frame)
                continue
            image = Image.fromarray(engine.read(frame)[..., :3])
            yield demo.draw(image.resize((demo.width, height), Image.Resampling.LANCZOS), stage)
    engine.close()


def limited(images, count):
    """The same pictures in only a few colours, without dithering."""
    some = images[::max(len(images) // 8, 1)]
    w, h = images[0].size
    together = Image.new("RGB", (w, h * len(some)))
    for i, image in enumerate(some):
        together.paste(image, (0, i * h))
    palette = together.quantize(count - 1, kmeans=2)
    palette.putpalette([*palette.getpalette()[:(count - 1) * 3], *PAPER])  # for the markers
    return [x.quantize(palette=palette, dither=Image.Dither.NONE).convert("RGB") for x in images]


def record(name):
    demo, output = DEMOS[name], ROOT / "docs" / f"{name}.webp"
    images = list(play(demo))
    fade = round(BLEND * RATE / demo.every)
    for i in range(1, fade):
        images[i - fade] = Image.blend(images[i - fade], images[0], i / fade)
    if demo.colours:
        images = limited(images, demo.colours)
    # Saving only what changed since the last frame leaves blocky marks in smooth pictures.
    how = {"lossless": True} if demo.colours else {"quality": demo.quality, "kmax": 1}
    images[0].save(output, save_all=True, append_images=images[1:], loop=0, method=4,
                   duration=round(1000 * demo.every / RATE), **how)
    print(f"{output.relative_to(ROOT)}: {output.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    for name in sys.argv[1:] or DEMOS:
        record(name)
