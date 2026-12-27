"""Loads sketches, and shows them live or renders them to a file."""
from __future__ import annotations

import os
import random
import re
import struct
import subprocess
import sys
import threading
import time
import traceback
import zlib
from pathlib import Path

import numpy as np

from .controls import Controls, clashes, forget, landings
from .cues import Sheet, build_sheet
from .engine import Engine, Frame
from .nodes import Node
from .signals import phases

_collecting: list | None = None  # set while a sketch is being loaded
_folder = Path()


def sketch_folder() -> Path:
    """Where relative media paths start from."""
    if _collecting is None and getattr(sys.modules.get("__main__"), "__file__", None):
        return Path(sys.modules["__main__"].__file__).resolve().parent
    return _folder


def out(node):
    """Show a node on screen. If called more than once, the last call wins."""
    if not isinstance(node, Node):
        raise TypeError(f"out() needs a node, got {type(node).__name__}")
    if _collecting is not None:
        _collecting.append(node)
        return
    # Reached when the sketch is started directly, as `python sketch.py`.
    path = getattr(sys.modules.get("__main__"), "__file__", None)
    if path is None:
        raise RuntimeError("out() needs a sketch file; run it with: vjam run sketch.py")
    run_live(path)
    sys.exit()


def load_sketch(path, source=None) -> Node:
    """Execute a sketch file and return the node it passed to out().

    `source` is what to run if it isn't what's in the file now.
    """
    global _collecting, _folder
    path = Path(path).resolve()
    if source is None:
        source = path.read_text(encoding="utf-8")
    code = compile(source, str(path), "exec")
    folder = str(path.parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    _collecting, _folder = [], path.parent
    forget()
    try:
        names = {"__name__": "__main__", "__file__": str(path)}
        exec(code, names)
        if not _collecting:
            raise RuntimeError(f"{path.name} never called out(), so there's nothing to show")
        for name, value in names.items():
            if isinstance(value, Node) and value.title is None:
                value.title = name.replace("_", " ")
        return _collecting[-1]
    finally:
        _collecting = None


def _helpers() -> dict[str, str]:
    """Modules the sketch imported from its own folder: name -> file."""
    # Compared as text, since there are over a thousand modules and this runs during the show.
    found, folder = {}, os.path.join(_folder, "")
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if (file and file.startswith(folder) and name != "__main__"
                and name.split(".")[0] != "vjam" and "site-packages" not in file):
            found[name] = file
    return found


def _sources() -> dict[str, tuple[str, str]]:
    """The code of each of those modules: name -> (file, source)."""
    found = {}
    for name, file in _helpers().items():
        try:
            found[name] = file, Path(file).read_text(encoding="utf-8")
        except (OSError, ValueError):  # just deleted, or not Python source
            pass
    return found


def _luck():
    return random.getstate(), np.random.get_state()


def _set_luck(luck):
    random.setstate(luck[0])
    np.random.set_state(luck[1])


class Version:
    """A sketch that has been run, but isn't playing yet.

    The seed makes random choices repeatable, both in the sketch and while it plays.
    """

    def __init__(self, path, source, seed):
        for name in _helpers():
            del sys.modules[name]  # so edits to them are picked up too
        before = _luck()
        random.seed(seed)
        np.random.seed(seed)
        try:
            self.root = load_sketch(path, source)
            self.luck = _luck()  # where to go on from once it plays
        finally:
            _set_luck(before)  # the version on screen is still using it
        self.phases, self.landing = list(phases), landings[-1] if landings else None
        self.code = seed, path, source, _sources()  # what a take keeps
        self.thread: threading.Thread | None = None  # compiling its shaders
        self.problem: Exception | None = None  # why they wouldn't

    def compile(self, engine, passes):
        def work():
            try:
                for p in passes:
                    engine.pipeline(p)
            except Exception as e:
                self.problem = e
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def play(self, engine):
        """Swap it into the engine. If that fails, everything stays as it was."""
        if self.problem:
            raise self.problem
        engine.load(self.root, self.phases, self.landing)
        _set_luck(self.luck)


def _summary(error) -> str:
    """One line saying what went wrong and where in the sketch."""
    if isinstance(error, SyntaxError):
        return f"{error.msg} ({Path(error.filename or '').name} line {error.lineno})"
    shader = re.search(r"Shader .*?error: (.+)\n.*\n.*\n *\d+ │ *(.+)", str(error))
    if shader:
        return f"{shader[1]}, in the shader line: {shader[2]}"
    where = [f for f in traceback.extract_tb(error.__traceback__)
             if Path(f.filename).is_relative_to(_folder)]
    text = (str(error).strip().splitlines() or [type(error).__name__])[0]
    return text + (f" ({Path(where[-1].filename).name} line {where[-1].lineno})" if where else "")


class Live:
    """Reloads a sketch whenever it or a file it imports changes.

    If the new version is broken, the last one that worked keeps playing. It also does while
    new shaders compile, since that takes long enough to see.
    """

    def __init__(self, path, engine):
        self.path = Path(path).resolve()
        self.engine = engine
        self.warned: list[str] = []
        self.sheet = Sheet()
        self.error: str | None = None  # what's wrong with the newest save, if anything
        self.seen = {self.path: self._stat(self.path)}
        self.saves = 0
        self.pending: Version | None = None  # waiting for its shaders
        self.version: tuple = ()  # what's playing: seed, path, source and imported files
        self.recorder = None  # told about each new version, if there is one

    @staticmethod
    def _stat(file):
        try:
            s = os.stat(file)
            return s.st_mtime_ns, s.st_size
        except OSError:  # some editors briefly remove the file while saving
            return None

    def load(self, wait=True) -> bool:
        """Run the sketch and swap it in. False if it's broken.

        Without `wait`, it may have to compile first, and finish() swaps it in after that.
        """
        self.saves += 1
        start = time.perf_counter()
        sys.dont_write_bytecode = True  # cached bytecode can miss two quick saves
        seed = random.SystemRandom().getrandbits(32)
        try:
            version = Version(self.path, self.path.read_text(encoding="utf-8"), seed)
            version.start, version.number = start, self.saves
            version.sheet, version.clashes = build_sheet(), clashes()
            missing = [] if wait else self.engine.missing(version.root)
        except (Exception, SystemExit) as e:
            return self._failed(e)
        finally:
            for file in map(Path, _helpers().values()):
                self.seen.setdefault(file, self._stat(file))
        self.pending = None  # overtaken, if there was one
        if not missing:
            return self._swap(version)
        self.pending = version
        version.compile(self.engine, missing)
        return True

    def _failed(self, error) -> bool:
        traceback.print_exception(error)
        self.error = _summary(error)
        return False

    def _swap(self, version) -> bool:
        try:
            version.play(self.engine)
        except Exception as e:
            return self._failed(e)
        print(f"vjam: loaded {self.path.name} in "
              f"{(time.perf_counter() - version.start) * 1000:.0f} ms")
        if version.number == self.saves:  # a newer save may be broken
            self.error = None
        self.version, self.sheet = version.code, version.sheet
        if self.recorder:
            self.recorder.code(*self.version)
        for message in version.clashes:
            if message not in self.warned:  # once, not on every save
                print(f"vjam: key {message}. If that's on purpose, use shared=True",
                      file=sys.stderr)
        self.warned = version.clashes
        return True

    def finish(self):
        """Swap in a version whose shaders are ready. Cheap enough to call every frame."""
        if self.pending and not self.pending.thread.is_alive():
            version, self.pending = self.pending, None
            if not self._swap(version):
                self._still_showing()

    def wait(self):
        """Until any shaders have compiled."""
        if self.pending:
            self.pending.thread.join()

    @staticmethod
    def _still_showing():
        print("vjam: still showing the last working version", file=sys.stderr)

    def poll(self):
        # Noted before loading, so a save that lands during a load isn't missed.
        now = {file: self._stat(file) for file in self.seen}
        if now == self.seen or now[self.path] is None:
            return
        self.seen = now
        if not self.load(wait=False):
            self._still_showing()


def run_live(path, size=(1280, 720), scale=1.0, device=None, fullscreen=False, seconds=None,
             display=None, presenter=False, take=None, friends=False,
             camera=None):
    """`friends` lets others play from their browser. It can be the code they'll need to type."""
    import glfw
    import wgpu
    from rendercanvas.glfw import RenderCanvas, loop

    from .audio import AudioLevels, LiveInput
    from .controls import MidiInput, key_name
    from .hands import Camera, watched
    from .presenter import Presenter, Status

    engine = Engine()
    live = Live(path, engine)
    if not live.load():
        raise SystemExit(1)

    recorder = None
    if take:
        from .takes import Recorder
        try:
            recorder = live.recorder = Recorder(take, live.version)
        except OSError as e:
            raise SystemExit(f"vjam: {e}") from None
        print(f"vjam: recording {recorder.path}")
    controls = Controls()
    room = None
    if friends:
        from .friends import Friends
        try:
            room = Friends(controls, Path(path).name, friends if friends is not True else None)
        except OSError as e:
            print(f"vjam: friends can't join: {e}", file=sys.stderr)
        else:
            print("vjam: friends can't join until this computer is on a network"
                  if room.address.startswith("127.") else
                  f"vjam: friends on the same Wi-Fi can play at http://{room.address}")
    midi = MidiInput(controls)
    canvas = RenderCanvas(size=size, title=f"vjam: {Path(path).name}",
                          update_mode="continuous", max_fps=60)
    context = canvas.get_context("wgpu")
    # Avoid sRGB formats: they would brighten colours a second time.
    fmt = context.get_preferred_format(engine.device.adapter).removesuffix("-srgb")
    context.configure(device=engine.device, format=fmt)

    state = dict(audio=None, mouse=(0.0, 0.0, 0.0), frame=0, last=time.perf_counter(),
                 time=0.0, polled=0.0, windowed=None, save=False, fps=60.0,
                 levels=None, desk=None, camera=None)

    def draw():
        try:
            target, hidden = context.get_current_texture().create_view(), None
        except wgpu.DrawCancelled as e:
            # The window is covered, perhaps by the presenter. Keep playing regardless.
            target, hidden = None, e
        now = time.perf_counter()
        dt = min(now - state["last"], 0.1)  # don't leap ahead after a stall
        state["last"] = now
        state["time"] += dt
        state["frame"] += 1
        engine.previewing = bool(state["desk"]) and not state["desk"].get_closed()
        live.finish()
        if now - state["polled"] > 0.1:
            state["polled"] = now
            live.poll()
            midi.poll()
            if watched(live.sheet) != bool(state["camera"]):
                if state["camera"]:  # so that its light goes out
                    threading.Thread(target=state["camera"].close, daemon=True).start()
                state["camera"] = None if state["camera"] else Camera(controls, camera)
        controls.begin_frame()
        if engine.program.graph.needs_audio and state["audio"] is None:
            state["audio"] = LiveInput(device, recorder and recorder.sound)
            if recorder:
                recorder.about(rate=state["audio"].analyzer.rate)
        levels = state["audio"].update(dt) if state["audio"] else AudioLevels()
        state["levels"] = levels if engine.program.graph.needs_audio else None
        state["fps"] += (1 / max(dt, 1e-3) - state["fps"]) * 0.05
        w, h = canvas.get_physical_size()
        engine.resize(w * scale, h * scale)
        frame = Frame(state["time"], dt, state["frame"], state["mouse"], levels, controls)
        if recorder:
            recorder.frame(now, frame, engine.size, state["audio"] and state["audio"].heard)
        engine.draw(frame, target, fmt)
        if room:
            try:
                room.show(engine, live.sheet)
            except Exception as e:  # the show matters more
                engine.program.warn(f"friends: {type(e).__name__}: {e}")
        if state["save"]:
            state["save"] = False
            name = f"screenshot-{time.strftime('%Y%m%d-%H%M%S')}.png"
            write_png(name, engine.capture())
            print(f"vjam: saved {name}")
        if seconds is not None and state["time"] >= seconds:
            print(f"vjam: drew {state['frame']} frames in {state['time']:.1f} s")
            close()
        if hidden:
            raise hidden  # tells the window there's nothing to put on screen

    def close():
        if state["desk"]:
            state["desk"].close()
        canvas.close()

    def toggle_presenter():
        if state["desk"] and not state["desk"].get_closed():
            state["desk"].close()
            state["desk"] = None
            return
        # Never waits for the screen, so it can't slow the show down.
        desk = RenderCanvas(size=(1280, 800), title="vjam presenter", vsync=False,
                            update_mode="continuous", max_fps=30)
        desk_context = desk.get_context("wgpu")
        desk_context.configure(device=engine.device, format=fmt)
        view = Presenter(engine, controls, fmt)
        state["desk"] = desk

        def draw_desk():
            if canvas.get_closed():  # the show is over
                desk.close()
                return
            if not state["frame"]:
                return
            target = desk_context.get_current_texture().create_view()  # raises if covered
            typing = any(glfw.get_window_attrib(c._window, glfw.FOCUSED)
                         for c in (canvas, desk) if not c.get_closed())
            status = Status(Path(path).name, state["time"], state["fps"], live.error, live.sheet,
                            state["levels"], state["audio"].name if state["audio"] else "",
                            sorted(midi.ports), midi.last, typing,
                            room and (len(room.friends), room.address),
                            state["camera"].status if state["camera"] else "")
            try:
                view.draw(status, target, *desk.get_logical_size(), desk.get_pixel_ratio())
            except Exception as e:  # the show matters more than this window
                engine.program.warn(f"presenter: {type(e).__name__}: {e}")

        desk.add_event_handler(key, "key_down", "key_up")
        desk.add_event_handler(lambda e: view.pointer(e["event_type"], e["x"], e["y"]),
                               "pointer_down", "pointer_move", "pointer_up")
        desk.request_draw(draw_desk)

    def toggle_fullscreen():
        window = canvas._window
        if state["windowed"]:
            x, y, w, h = state["windowed"]
            glfw.set_window_monitor(window, None, x, y, w, h, 0)
            glfw.set_input_mode(window, glfw.CURSOR, glfw.CURSOR_NORMAL)
            state["windowed"] = None
        else:
            monitors = glfw.get_monitors()
            monitor = monitors[display - 1] if display else monitors[0]
            state["windowed"] = (*glfw.get_window_pos(window), *glfw.get_window_size(window))
            mode = glfw.get_video_mode(monitor)
            # Stay up on the projector while you click around on the laptop.
            glfw.set_window_attrib(window, glfw.AUTO_ICONIFY, False)
            glfw.set_window_monitor(window, monitor, 0, 0, mode.size.width, mode.size.height,
                                    mode.refresh_rate)
            glfw.set_input_mode(window, glfw.CURSOR, glfw.CURSOR_HIDDEN)

    def pointer(e):
        w, h = canvas.get_logical_size()
        down = state["mouse"][2]
        if e["event_type"] != "pointer_move":
            down = float(e["event_type"] == "pointer_down")
        state["mouse"] = (e["x"] / max(w, 1) * 2 - 1, 1 - e["y"] / max(h, 1) * 2, down)

    def key(e):
        name = key_name(e["key"])
        if e["event_type"] == "key_up":
            # Shift may have been let go first, so release both.
            controls.release(("key", name))
            controls.release(("key", f"shift+{name}"))
        elif {"Meta", "Control"} & set(e["modifiers"]):
            # Shortcuts need cmd or ctrl, which leaves every plain key free to play.
            if name == "f":
                toggle_fullscreen()
            elif name == "s":
                state["save"] = True
            elif name == "p":
                toggle_presenter()
            elif name == "q":
                close()
        elif "Shift" in e["modifiers"] and name != "shift":
            controls.press(("key", f"shift+{name}"))
        else:
            controls.press(("key", name))

    canvas.add_event_handler(pointer, "pointer_move", "pointer_down", "pointer_up")
    canvas.add_event_handler(key, "key_down", "key_up")
    if display and not 1 <= display <= len(glfw.get_monitors()):
        names = [f"{i}: {glfw.get_monitor_name(m).decode()}"
                 for i, m in enumerate(glfw.get_monitors(), 1)]
        raise SystemExit(f"vjam: no display {display}. Connected: {', '.join(names)}")
    canvas.request_draw(draw)
    if presenter or (display or 1) > 1:
        toggle_presenter()
    if fullscreen or display:
        toggle_fullscreen()
    print("vjam: edit and save to update. "
          "Cmd or ctrl with: P presenter view, F fullscreen, S screenshot, Q quit")
    try:
        loop.run()
    finally:
        midi.close()
        if state["camera"]:
            state["camera"].close()
        if room:
            room.close()
        live.wait()
        engine.close()
        if state["audio"]:
            state["audio"].close()
        if recorder:
            recorder.close()


def frames(path, size, fps, count, audio=None):
    """Yield `count` frames of a sketch as arrays, at an exact frame rate."""
    from .audio import AudioLevels

    engine = Engine()
    engine.resize(*size)
    engine.load(load_sketch(path))
    controls = Controls()
    try:
        for i in range(count):
            levels = audio.at(i / fps, 1 / fps) if audio else AudioLevels()
            yield engine.read(Frame(i / fps, 1 / fps, i, audio=levels, controls=controls,
                                    offline=True))
    finally:
        engine.close()


def render(path, output, seconds=None, size=(1280, 720), fps=60, audio=None):
    """Render to .png (the last frame) or to a video (needs ffmpeg)."""
    from .audio import FileInput

    source = FileInput(audio) if audio else None
    if seconds is None:
        seconds = source.duration if source else 5.0
    count = max(round(seconds * fps), 1)
    encode(frames(path, size, fps, count, source), output, count, size, fps, audio)


def encode(images, output, count, size, fps, audio=None):
    """Write images to .png (the last one) or to a video, along with a sound file."""
    if str(output).lower().endswith(".png"):
        for image in images:
            pass
        write_png(output, image)
        return
    w, h = size
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
               "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
    if audio:
        command += ["-i", str(audio), "-map", "0:v", "-map", "1:a", "-shortest"]
    command += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p", str(output)]
    first = next(images)  # load the sketch before ffmpeg touches the output file
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        process.stdin.write(first.tobytes())
        for i, image in enumerate(images, 2):
            process.stdin.write(image.tobytes())
            if i % fps == 0:
                print(f"\rvjam: {i}/{count} frames", end="", flush=True)
        print()
    except BrokenPipeError:
        pass  # ffmpeg has already printed why it stopped
    finally:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        code = process.wait()
    if code:
        raise RuntimeError("ffmpeg failed")


def write_png(path, image):
    h, w, _ = image.shape

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    rows = b"".join(b"\0" + row.tobytes() for row in image)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
