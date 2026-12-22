"""Pictures that come from the CPU: video, images and text."""
from __future__ import annotations

import difflib
import queue
import sys
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import numpy as np

from .controls import to_trigger
from .nodes import Node
from .signals import to_signal

MAX_VIDEO = 1920  # wider or taller video is scaled down to keep decoding quick
MAX_TEXT = 1920
CACHED_TEXT = 96  # drawn pages to keep, about 2 MB each


class Media(Node):
    """A node backed by a texture that a player fills in.

    The player outlives the node: reloading a sketch finds it again by `key`, so saving
    doesn't restart videos.
    """
    kind = "media"
    look = None  # if two with the same key differ in this, a landing crossfades them

    def __init__(self, key, fit, sharp=False, grey=False):
        if fit not in ("cover", "contain"):
            raise ValueError(f"fit must be 'cover' or 'contain', not {fit!r}")
        size = "max" if fit == "cover" else "min"
        read = ("textureLoad({tex}, vec2i(clamp(uv, vec2f(0.0), vec2f(0.99999)) * d), 0)" if sharp
                else "textureSampleLevel({tex}, samp, uv, 0.0)")
        super().__init__("""
            let d = vec2f(textureDimensions({tex})); let a = d.x / d.y;
            let q = p / """ + size + """(U[0].x / U[0].y / a, 1.0);
            let uv = vec2f(q.x / a, -q.y) * 0.5 + 0.5;
            let k = step(abs(uv - 0.5), vec2f(0.5));
            return """ + read + (".rrrr" if grey else "") + " * k.x * k.y;")
        self.key = key

    def player(self):
        raise NotImplementedError


# ---- video ----
class Video(Media):
    def __init__(self, path, speed, restart, fit):
        super().__init__(("video", str(path), path.stat().st_mtime_ns), fit)
        self.path = path
        self.speed = to_signal(speed)
        self.restart = None if restart is None else to_trigger(restart, "video restart")

    def player(self):
        return VideoPlayer(self.path)


class VideoPlayer:
    """Decodes on its own thread, so a slow file can't stall the visuals."""

    def __init__(self, path):
        self.path = path
        self.frames: queue.Queue = queue.Queue(maxsize=8)
        self.generation = 0  # goes up on restart; older frames are thrown away
        self.clock = 0.0
        self.last = 0.0  # time of the newest frame taken from the queue
        self.next = None
        self.closed = False
        self.error = None
        self.thread = threading.Thread(target=self._decode, daemon=True)
        self.thread.start()

    def _put(self, item):
        while not self.closed and item[0] == self.generation:
            try:
                self.frames.put(item, timeout=0.05)
                return True
            except queue.Full:
                pass
        return False

    def _decode(self):
        import av
        try:
            with av.open(str(self.path)) as file:
                stream = file.streams.video[0]
                stream.codec_context.thread_type = "AUTO"
                step = 1 / float(stream.average_rate or 30)
                while not self.closed:
                    generation, offset = self.generation, 0.0
                    while not self.closed and generation == self.generation:
                        first, end = None, 0.0
                        for frame in file.decode(stream):
                            at = float(frame.time or 0.0)
                            first = at if first is None else first
                            end = at - first + step
                            scale = min(1, MAX_VIDEO / max(frame.width, frame.height))
                            image = frame.to_ndarray(
                                format="rgba", width=max(round(frame.width * scale), 1),
                                height=max(round(frame.height * scale), 1))
                            if not self._put((generation, offset + at - first, image)):
                                break
                        if first is None:
                            raise RuntimeError("no video frames")
                        offset += end
                        file.seek(0)
        except Exception as e:
            self.error = e

    def update(self, node, ctx, size, visible):
        """The new frame to show, or None to keep the current one."""
        speed = max(node.speed.eval(ctx), 0.0)
        if node.restart is not None and node.restart.presses(ctx):
            self.generation += 1
            self.clock, self.last, self.next = 0.0, 0.0, None
        elif visible:
            self.clock += ctx.dt * speed
        if not visible:
            return None
        image = None
        while True:
            if self.next is None:
                self.next = self._take(wait=ctx.offline)
                if self.next is None:
                    break
            if self.next[1] > self.clock + 1e-3:  # allow for rounding
                break
            image, self.next = self.next[2], None
        if self.error:
            error, self.error = self.error, None
            print(f"vjam: {self.path.name}: {error}", file=sys.stderr)
        if not ctx.offline and self.next is None:
            # The decoder is behind. Wait for it rather than skipping to catch up.
            self.clock = min(self.clock, self.last)
        return image

    def _take(self, wait):
        while True:
            try:
                item = self.frames.get(timeout=0.05) if wait else self.frames.get_nowait()
            except queue.Empty:
                if wait and self.thread.is_alive():
                    continue
                return None
            if item[0] == self.generation:
                self.last = item[1]
                return item

    def close(self):
        self.closed = True
        self.thread.join(timeout=1)


def video(path, speed=1.0, restart=None, fit="cover") -> Node:
    """A looping video. It pauses while its scene is hidden.

    `restart` is a key or note that jumps back to the start.
    """
    return Video(_find(path), speed, restart, fit)


# ---- images ----
class Image(Media):
    def __init__(self, source, fit, sharp):
        if isinstance(source, Path):
            key = ("image", str(source), source.stat().st_mtime_ns)
        else:
            key = ("image", source.size, source.mode, hash(source.tobytes()))
        super().__init__(key, fit, sharp)
        self.source = source

    def player(self):
        return ImagePlayer(self.source)


class ImagePlayer:
    def __init__(self, source):
        from PIL import Image as Pil
        with Pil.open(source) if isinstance(source, Path) else source.copy() as picture:
            picture.thumbnail((4096, 4096))
            self.pixels = np.array(picture.convert("RGBA"))
        alpha = self.pixels[..., 3:].astype(np.uint16)
        self.pixels[..., :3] = self.pixels[..., :3] * alpha // 255

    def update(self, node, ctx, size, visible):
        pixels, self.pixels = self.pixels, None
        return pixels

    def close(self):
        pass


def image(source, fit="cover", sharp=False) -> Node:
    """A picture, from a file, a Pillow image or a uint8 array.

    Use sharp=True to keep pixel art crisp.
    """
    from PIL import Image as Pil
    if isinstance(source, np.ndarray):
        source = Pil.fromarray(source)
    return Image(source if isinstance(source, Pil.Image) else _find(source), fit, sharp)


def _find(path) -> Path:
    from .runner import sketch_folder
    path = Path(path).expanduser()
    if not path.is_absolute():
        path = sketch_folder() / path
    if not path.is_file():
        raise FileNotFoundError(f"no such file: {path}")
    return path


# ---- text ----
class Text(Media):
    def __init__(self, pages, index, size, fonts, font_index, width):
        # Keyed by looks rather than words, so editing lyrics live reuses the texture.
        super().__init__(("text",), "cover", grey=True)
        self.pages, self.size, self.fonts, self.width = pages, size, fonts, width
        self.index, self.font_index = to_signal(index), to_signal(font_index)
        self.look = pages, size, fonts, width

    def player(self):
        return TextPlayer()


class TextPlayer:
    """Draws pages on its own thread, since a large one takes longer than a frame.

    The page being asked for always goes first. In between, it gets likely pages ready,
    nearest first, so that stepping through them is instant.
    """

    def __init__(self):
        self.shown = None
        self.ready: OrderedDict = OrderedDict()  # least recently used first
        self.wanted = None
        self.upcoming: list = []
        self.planned = None
        self.closed = False
        self.wake = threading.Condition()
        self.thread = None

    def update(self, node, ctx, size, visible):
        at = int(node.index.eval(ctx)) % len(node.pages)
        font = node.fonts[int(node.font_index.eval(ctx)) % len(node.fonts)]
        scale = min(1, MAX_TEXT / max(size))
        canvas = (max(round(size[0] * scale), 1), max(round(size[1] * scale), 1))
        look = (node.size, node.width, canvas)
        wanted = (node.pages[at], font, *look)
        if ctx.offline:
            if wanted == self.shown or not visible:
                return None
            self.shown = wanted
            return draw_text(*wanted)

        if self.thread is None:
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()
        plan = (at, node.pages, node.fonts, look)
        with self.wake:
            if plan != self.planned:
                self.planned = plan
                near = sorted(range(len(node.pages)),
                              key=lambda i: min((i - at) % len(node.pages),
                                                (at - i) % len(node.pages)))
                self.upcoming = [*((node.pages[i], node.fonts[0], *look) for i in near),
                                 *((node.pages[at], f, *look) for f in node.fonts[1:])
                                 ][:CACHED_TEXT // 2]
                self.wake.notify()
            if wanted not in self.ready:
                if wanted != self.wanted:
                    self.wanted = wanted
                    self.wake.notify()
                return None
            self.ready.move_to_end(wanted)
            if wanted == self.shown or not visible:
                return None
            self.shown = wanted
            return self.ready[wanted]

    def _urgent(self):
        return self.closed or (self.wanted is not None and self.wanted not in self.ready)

    def _work(self):
        while True:
            with self.wake:
                self.wake.wait_for(lambda: self._urgent() or self.upcoming)
                if self.closed:
                    return
                look = self.wanted if self._urgent() else self.upcoming.pop(0)
                if look in self.ready:
                    continue
            try:
                picture = draw_text(*look)
            except Exception as e:
                print(f"vjam: can't draw text: {e}", file=sys.stderr)
                picture = np.zeros((1, 1), np.uint8)
            with self.wake:
                self.ready[look] = picture
                while len(self.ready) > CACHED_TEXT:
                    self.ready.popitem(last=False)
                # Rest between pages nobody is waiting for, to leave time for drawing frames.
                self.wake.wait_for(self._urgent, timeout=0.02)

    def close(self):
        with self.wake:
            self.closed = True
            self.wake.notify()


def draw_text(page, font_path, size, width, canvas):
    """White text centred on a transparent canvas, wrapped, and shrunk if it won't fit."""
    from PIL import Image as Pil
    from PIL import ImageDraw, ImageFont

    def load(pixels):
        return (ImageFont.truetype(font_path, pixels) if font_path
                else ImageFont.load_default(pixels))

    w, h = canvas
    # Widths grow in step with font size, so measure once and do the fitting as arithmetic.
    ruler = load(100)
    space = ruler.getlength(" ") / 100
    lines = [[(word, ruler.getlength(word) / 100) for word in line.split()]
             for line in page.split("\n")]
    line_height = sum(ruler.getmetrics()) / 100 * 1.05
    pixels = max(size * h / 2, 4)
    while True:
        wrapped, widest = [], 0.0
        for line in lines:
            row, length = [], 0.0
            for word, word_length in line:
                if row and (length + space + word_length) * pixels > w * width:
                    wrapped.append(" ".join(row))
                    widest = max(widest, length)
                    row, length = [], 0.0
                length += word_length + (space if row else 0)
                row.append(word)
            wrapped.append(" ".join(row))
            widest = max(widest, length)
        if pixels <= 4 or (widest * pixels <= w * max(width, 0.01)
                           and len(wrapped) * line_height * pixels <= h * 0.98):
            break
        pixels = max(pixels * 0.96, 4)

    picture = Pil.new("L", canvas)
    draw = ImageDraw.Draw(picture)
    font, step = load(pixels), line_height * pixels
    for i, line in enumerate(wrapped):
        draw.text((w / 2, h / 2 + (i - (len(wrapped) - 1) / 2) * step), line,
                  fill=255, font=font, anchor="mm")
    return np.array(picture)


def text(words, index=0, size=0.3, font="Arial Black", font_index=0, width=0.9) -> Node:
    """White words on a transparent background.

    `words` is a string or a list of pages, and `index` picks the page (wrapping round).
    `size` is the letter height, where the screen is 2 tall. `font` may be a list too,
    picked by `font_index`.
    """
    pages = [words] if isinstance(words, str) else [str(x) for x in words]
    fonts = [font] if isinstance(font, str) or font is None else list(font)
    if not pages or not fonts:
        raise ValueError("text() needs at least one page and one font")
    return Text(pages, index, size, [f and find_font(f) for f in fonts], font_index, width)


def pages(words) -> list[str]:
    """Split a block of text into pages at the blank lines."""
    out, page = [], []
    for line in [*words.strip().splitlines(), ""]:
        if line.strip():
            page.append(line.strip())
        elif page:
            out.append("\n".join(page))
            page = []
    return out


@lru_cache
def _fonts() -> dict[str, str]:
    folders = ["/System/Library/Fonts", "/Library/Fonts", "~/Library/Fonts",
               "/usr/share/fonts", "~/.local/share/fonts", "C:/Windows/Fonts"]
    return {f.stem.lower(): str(f) for folder in folders
            for f in Path(folder).expanduser().rglob("*")
            if f.suffix.lower() in (".ttf", ".otf", ".ttc")}


def find_font(name) -> str:
    """A font file path, or the name of an installed font."""
    if Path(name).expanduser().is_file():
        return str(Path(name).expanduser())
    found = _fonts().get(name.lower())
    if found:
        return found
    if name == "Arial Black":  # the default, which only some systems have
        return ""
    close = difflib.get_close_matches(name.lower(), _fonts(), 3, 0.5)
    hint = f"; did you mean {' or '.join(close)}?" if close else ""
    raise ValueError(f"no font called {name!r}{hint}")
