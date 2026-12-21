"""Records the animations in the README.

    uv run python docs/record.py            # all of them
    uv run python docs/record.py show       # one

Each demo plays a sketch with key presses at set times, as a performer would, and draws the
keys in the corner so you can see what each one did. They are saved as animated WebP, which
plays like a GIF on GitHub at a fraction of the size: GIF can't compress visuals that change
everywhere at once.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from vjam.controls import Controls
from vjam.engine import Engine, Frame
from vjam.media import find_font
from vjam.runner import load_sketch

ROOT = Path(__file__).resolve().parent.parent
RATE, EVERY = 60, 3  # play at 60 fps, as live (feedback depends on it); keep every 3rd frame

# name: sketch, (start, end) in seconds, width, [(time, key, seconds held)]
DEMOS = {
    "show": ("examples/show.py", (0, 10), 640, [
        (0.6, "space", 0), (1.1, "space", 0), (1.6, "space", 0), (2.1, "space", 0),
        (2.6, "j", 0), (3.2, "k", 0), (3.8, "2", 0), (4.6, "j", 0), (5.1, "q", 0.7),
        (6.1, "3", 0), (6.7, "w", 0), (7.6, "k", 0), (8.2, "right", 0), (8.8, "w", 0),
        (9.3, "j", 0),
    ]),
    "words": ("examples/words.py", (0, 6.6), 640, [
        (0.8, "a", 0), (2.0, "right", 0), (3.0, "s", 0), (4.2, "right", 0), (5.4, "s", 0),
    ]),
    # Not dots: their grain changes every frame, which no format compresses.
    "looks": ("examples/words.py", (0, 5.8), 640, [
        (0.8, "9", 0), (2.0, "9", 0), (2.6, "0", 0), (3.6, "0", 0), (4.8, "shift+0", 0),
    ]),
    "hello": ("examples/hello.py", (0, 4), 320, []),
    "trails": ("examples/trails.py", (3, 7), 320, []),  # starts once the trails have grown
    "shader": ("examples/custom_shader.py", (0, 4), 320, []),
}

LABELS = {"space": "space", "right": "→", "left": "←", "shift+0": "shift 0"}
try:
    FONT = ImageFont.truetype(find_font("Arial Bold"), 15)
except (OSError, ValueError):
    FONT = ImageFont.load_default(15)


def keycaps(image, shown, now):
    """Draw the keys held or just let go in the bottom-left corner, fading out."""
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    x, y, h = 12, image.height - 40, 28
    for k, up in list(shown.items()):
        alpha = min(1.0, 1 - (now - up - 0.4) / 0.3)
        if alpha <= 0:
            del shown[k]
            continue
        label = LABELS.get(k, k.upper())
        w = max(h, draw.textlength(label, font=FONT) + 18)
        draw.rounded_rectangle((x, y, x + w, y + h), radius=6, width=1,
                               fill=(240, 240, 240, round(225 * alpha)),
                               outline=(0, 0, 0, round(140 * alpha)))
        draw.text((x + w / 2, y + h / 2), label, font=FONT, anchor="mm",
                  fill=(20, 20, 20, round(255 * alpha)))
        x += w + 6
    return Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB")


def play(sketch, span, width, presses):
    """Yield the frames of a demo as images, with the keys drawn on."""
    start, end = span
    height = width * 9 // 16
    events = sorted([(t, 0, k) for t, k, _ in presses] +
                    [(t + held, 1, k) for t, k, held in presses])
    shown = {}  # key: when it was let go (infinity while held)
    engine = Engine()
    engine.resize(width * 2, height * 2)  # drawn at twice the size, then shrunk for smoothness
    engine.load(load_sketch(ROOT / sketch))
    controls = Controls()
    try:
        for i in range(round(end * RATE)):
            now = i / RATE
            while events and events[0][0] <= now:
                _, up, k = events.pop(0)
                if up:
                    controls.release(("key", k))
                    shown[k] = now
                else:
                    controls.press(("key", k))
                    shown[k] = float("inf")
            controls.begin_frame()
            frame = Frame(now, 1 / RATE, i, controls=controls, offline=True)
            if now < start or i % EVERY:
                engine.draw(frame)
                continue
            image = Image.fromarray(engine.read(frame)[..., :3])
            yield keycaps(image.resize((width, height), Image.Resampling.LANCZOS), shown, now)
    finally:
        engine.close()


def record(name, sketch, span, width, presses):
    output = ROOT / "docs" / f"{name}.webp"
    first, *rest = play(sketch, span, width, presses)
    first.save(output, save_all=True, append_images=rest, duration=1000 * EVERY // RATE, loop=0,
               quality=70, method=4)
    print(f"{output.relative_to(ROOT)}: {output.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    for name in sys.argv[1:] or DEMOS:
        record(name, *DEMOS[name])
