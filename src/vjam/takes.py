"""Takes: a record of what caused a show, so it can be drawn again later, at any size.

A take holds each frame's timing and controls, the sound the show heard, and every version
of the code that played. It's an SQLite file, written on its own thread as the show goes
along, so a crash loses about a second.
"""
from __future__ import annotations

import json
import queue
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
import wave
from collections import defaultdict
from importlib.abc import Loader, MetaPathFinder
from importlib.util import spec_from_file_location
from pathlib import Path

import numpy as np

from .audio import AudioLevels, Tape
from .controls import Controls
from .engine import Engine, Frame
from .runner import encode, load_version

FORMAT = 1
TABLES = """
create table about (name text primary key, value);
create table code (frame integer, seed integer, path text, source text, helpers text);
create table frames (n integer primary key, clock real, time real, dt real, x real, y real,
                     down real, width integer, height integer, heard integer);
create table inputs (frame integer, source text, value real);
create table sound (samples blob);
"""
WRITE_EVERY = 0.5  # seconds


class Recorder:
    """Writes a take during a show. If the file can't be written, the show goes on without it."""

    def __init__(self, name, version):
        self.path = _unused(Path(name))
        self.queue: queue.SimpleQueue = queue.SimpleQueue()
        self.start = self.last = None  # clock of the first and newest frames
        self.n = 0
        self.failed = False
        try:
            db = sqlite3.connect(self.path, check_same_thread=False)
            db.executescript(TABLES)
        except sqlite3.Error as e:
            raise OSError(f"can't record to {self.path}: {e}") from None
        self.thread = threading.Thread(target=self._write, args=(db,), daemon=True)
        self.thread.start()
        self.about(format=FORMAT)
        self.code(*version)

    def _add(self, table, *values):
        if not self.failed:
            self.queue.put((f"insert into {table} values ({', '.join('?' * len(values))})", values))

    def _write(self, db):
        try:
            going = True
            while going:
                items = [self.queue.get()]
                time.sleep(WRITE_EVERY if items[0] else 0)
                while not self.queue.empty():
                    items.append(self.queue.get())
                going = None not in items
                with db:
                    for item in filter(None, items):
                        db.execute(*item)
        except sqlite3.Error as e:
            self.failed = True
            print(f"vjam: stopped recording {self.path.name}: {e}", file=sys.stderr)
        finally:
            db.close()

    def about(self, **facts):
        for fact in facts.items():
            self._add("about", *fact)

    def code(self, seed, path, source, helpers):
        """A version of the sketch, which plays from the next frame on."""
        self._add("code", self.n + 1, seed, str(path), source, json.dumps(helpers))

    def sound(self, samples: np.ndarray):
        """Called from the audio thread."""
        self._add("sound", samples.tobytes())

    def frame(self, now, frame: Frame, size, heard=None):
        """One frame, about to be drawn. `heard` is how much sound had come in by then."""
        self.start = now if self.start is None else self.start
        self.last, self.n = now, frame.frame
        for source, value in frame.controls.inputs:
            self._add("inputs", self.n, json.dumps(source), value)
        self._add("frames", self.n, now - self.start, frame.time, frame.dt, *frame.mouse,
                  *size, heard)

    def close(self):
        self.queue.put(None)
        self.thread.join()
        if not self.failed and self.start is not None:
            seconds = int(self.last - self.start)
            print(f"vjam: recorded {self.path} ({seconds // 60}:{seconds % 60:02}, "
                  f"{self.path.stat().st_size / 1e6:.0f} MB)")


def _unused(path) -> Path:
    """friday.take, or friday-2.take if there is one already. A gig can't be played again."""
    stem = path.name.removesuffix(".take")
    names = (f"{stem}{'' if n == 1 else f'-{n}'}.take" for n in range(1, sys.maxsize))
    return next(p for p in map(path.with_name, names) if not p.exists())


class Take:
    """A recorded show, for reading."""

    def __init__(self, path):
        path = Path(path)
        if not path.is_file():  # SQLite would make one
            raise FileNotFoundError(f"no such take: {path}")
        try:
            self.db = sqlite3.connect(path)
            self.about = dict(self.db.execute("select name, value from about"))
            self.count = self.db.execute("select count(*) from frames").fetchone()[0]
        except sqlite3.Error:
            raise ValueError(f"{path.name} isn't a take") from None
        if self.about.get("format", 0) > FORMAT:
            raise ValueError(f"{path.name} was recorded with a newer vjam")
        if not self.count:
            raise ValueError(f"{path.name} is empty")

    def clocks(self) -> list[float]:
        """When each frame was shown, in seconds from the first."""
        return [clock for clock, in self.db.execute("select clock from frames order by n")]

    def size(self) -> tuple[int, int]:
        """The size it was shown at for longest."""
        return self.db.execute("select width, height from frames group by width, height"
                               " order by count(*) desc").fetchone()

    def versions(self) -> list[tuple]:
        """Each version of the code: (first frame, seed, path, source, helpers)."""
        rows = self.db.execute("select * from code order by rowid")
        return [(*row, json.loads(helpers)) for *row, helpers in rows]

    def frames(self):
        """Each frame's (n, time, dt, mouse, heard, inputs)."""
        inputs = defaultdict(list)
        for n, source, value in self.db.execute("select * from inputs order by rowid"):
            inputs[n].append((_tuples(json.loads(source)), value))
        for n, now, dt, x, y, down, heard in self.db.execute(
                "select n, time, dt, x, y, down, heard from frames order by n"):
            yield n, now, dt, (x, y, down), heard, inputs[n]

    def sound(self) -> np.ndarray:
        rows = self.db.execute("select samples from sound order by rowid")
        return np.frombuffer(b"".join(samples for samples, in rows), np.int16)

    def soundtrack(self, seconds) -> np.ndarray | None:
        """The sound in step with the picture, exactly this long. None if there wasn't any."""
        sound, rate = self.sound(), self.about.get("rate")
        # Sound turns up in blocks, so go by the middle of many frames.
        starts = [clock - heard / rate for clock, heard in self.db.execute(
            "select clock, heard from frames where heard > 0 order by n limit 600")]
        if not len(sound) or not starts:
            return None
        track, start = np.zeros(round(seconds * rate), np.int16), round(statistics.median(starts) * rate)
        sound = sound[max(-start, 0):][:max(len(track) - max(start, 0), 0)]
        track[max(start, 0):][:len(sound)] = sound
        return track


def _tuples(x):
    return tuple(map(_tuples, x)) if isinstance(x, list) else x


class _Helpers(MetaPathFinder, Loader):
    """Imports a sketch's other files from a take, as they were at the time."""

    def __init__(self):
        self.files: dict[str, list[str]] = {}  # module name -> [path, source]

    def find_spec(self, name, path=None, target=None):
        if name not in self.files:
            return None
        file = Path(self.files[name][0])
        folders = [str(file.parent)] if file.name == "__init__.py" else None
        return spec_from_file_location(name, file, loader=self, submodule_search_locations=folders)

    def exec_module(self, module):
        path, source = self.files[module.__name__]
        exec(compile(source, path, "exec"), module.__dict__)


def replay(take: Take, size, sketch=None):
    """Draw every frame of a take again. Yields the engine and the frame after each one.

    `sketch` plays instead of the recorded code, with the same controls and sound.
    """
    engine, controls, helpers = Engine(), Controls(), _Helpers()
    engine.resize(*size)
    versions, tape = take.versions(), None
    if sketch is not None:
        path = Path(sketch).resolve()
        versions = [(1, versions[0][1], path, path.read_text(encoding="utf-8"), {})]
    sys.meta_path.insert(0, helpers)
    try:
        for n, now, dt, mouse, heard, inputs in take.frames():
            while versions and versions[0][0] <= n:
                _, seed, path, source, helpers.files = versions.pop(0)
                load_version(engine, path, source, seed)
            if heard is not None and tape is None:
                tape = Tape(take.sound(), take.about["rate"])
            controls.queue.extend(inputs)
            controls.begin_frame()
            levels = AudioLevels() if heard is None else tape.at(heard, dt)
            frame = Frame(now, dt, n, mouse, levels, controls, offline=True)
            engine.draw(frame)
            yield engine, frame
    finally:
        sys.meta_path.remove(helpers)
        engine.close()


def pacing(clocks, fps) -> list[int]:
    """How many frames of video each frame of the show should fill.

    Every frame of the show has to be drawn, since trails build on the one before, but they
    came at uneven times. The video only repeats or skips one when it's most of a frame out
    of step, so a show that ran at about `fps` stays as smooth as it was.
    """
    counts, done = [], 0
    for clock in clocks:
        behind = clock * fps - done
        if behind > 0.75 and counts:  # hold what was on screen during the gap
            counts[-1] += round(behind)
            done += round(behind)
        counts.append(0 if behind < -0.75 else 1)
        done += counts[-1]
    return counts


def render_take(path, output, seconds=None, size=None, fps=60, sketch=None):
    """Turn a take into a video with its sound, or a .png of the last frame."""
    take = Take(path)
    size = size or take.size()
    counts = pacing(take.clocks(), fps)
    total = sum(counts)
    if seconds is not None:
        total = min(total, max(round(seconds * fps), 1))

    def images():
        left = total
        for count, (engine, _) in zip(counts, replay(take, size, sketch)):
            image = engine.capture() if count else None
            for _ in range(min(count, left)):
                yield image
            left -= count
            if left <= 0:
                return

    with tempfile.TemporaryDirectory() as folder:
        audio, track = None, take.soundtrack(total / fps)
        if track is not None:
            audio = Path(folder) / "sound.wav"
            with wave.open(str(audio), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(take.about["rate"])
                file.writeframes(track.tobytes())
        encode(images(), output, total, size, fps, audio)
