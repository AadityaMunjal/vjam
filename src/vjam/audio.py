"""Audio analysis, shared by the live microphone and offline rendering."""
from __future__ import annotations

import math
import subprocess
import sys
from dataclasses import dataclass, field

import numpy as np

WINDOW = 2048
BINS = 64
WAVE = 128


@dataclass
class AudioLevels:
    bass: float = 0.0
    mid: float = 0.0
    high: float = 0.0
    level: float = 0.0
    beat: float = 0.0
    spectrum: np.ndarray = field(default_factory=lambda: np.zeros(BINS, np.float32))
    waveform: np.ndarray = field(default_factory=lambda: np.zeros(WAVE, np.float32))


class Analyzer:
    """Turns raw samples into AudioLevels, adjusting to how loud the input is."""

    def __init__(self, rate):
        self.rate = rate
        self.levels = AudioLevels()
        self.window = np.hanning(WINDOW).astype(np.float32)
        self.freqs = np.fft.rfftfreq(WINDOW, 1 / rate)
        edges = np.geomspace(40, min(12000, rate / 2), BINS + 1)
        lo = np.searchsorted(self.freqs, edges[:-1])
        hi = np.maximum(np.searchsorted(self.freqs, edges[1:]), lo + 1)
        self.slices = [(min(a, WINDOW // 2), b) for a, b in zip(lo, hi)]
        self.bands = {name: (self.freqs >= a) & (self.freqs < b) for name, (a, b) in
                      dict(bass=(30, 180), mid=(180, 2500), high=(2500, 12000)).items()}
        self.peaks: dict[str, float] = {}
        self.bass_average = 0.0
        self.since_beat = 1.0

    def _normalize(self, name, value, dt, floor):
        # Divide by a slowly falling peak. The floor keeps silence silent.
        peak = max(value, self.peaks.get(name, 0.0) * math.exp(-dt / 8), floor)
        self.peaks[name] = peak
        return value / peak

    def process(self, samples, dt) -> AudioLevels:
        """`samples` is the latest WINDOW mono samples, -1..1."""
        out = self.levels
        mag = np.abs(np.fft.rfft(samples * self.window)) / (WINDOW / 4)
        release = math.exp(-dt / 0.12)
        raw = {name: float(np.sqrt(np.sum(mag[m] ** 2))) for name, m in self.bands.items()}
        for name, value in raw.items():
            v = self._normalize(name, value, dt, 0.01)
            setattr(out, name, max(v, getattr(out, name) * release))
        rms = float(np.sqrt(np.mean(samples ** 2)))
        out.level = max(self._normalize("level", rms, dt, 0.01), out.level * release)

        bins = np.array([mag[a:b].max() for a, b in self.slices], np.float32)
        bins = np.sqrt(bins / self._peak_bins(bins, dt))
        out.spectrum = np.maximum(bins, out.spectrum * release)

        # A beat is bass jumping well above its recent average.
        self.since_beat += dt
        if raw["bass"] > max(self.bass_average * 1.5, 0.01) and self.since_beat > 0.2:
            out.beat = 1.0
            self.since_beat = 0.0
        else:
            out.beat *= math.exp(-dt / 0.15)
        self.bass_average += (raw["bass"] - self.bass_average) * (1 - math.exp(-dt / 0.4))

        wave = samples[-WAVE * 8:].reshape(WAVE, 8).mean(axis=1)
        peak = max(float(np.abs(wave).max()), 0.02)
        self.peaks["wave"] = max(peak, self.peaks.get("wave", 0) * math.exp(-dt / 4))
        out.waveform = (wave / self.peaks["wave"]).astype(np.float32)
        return out

    def _peak_bins(self, bins, dt):
        self.peaks["bins"] = max(float(bins.max()),
                                 self.peaks.get("bins", 0) * math.exp(-dt / 8), 0.003)
        return self.peaks["bins"]


class LiveInput:
    """Listens to an input device. Falls back to silence if it can't be opened."""

    def __init__(self, device=None, record=None):
        self.now = np.zeros(WINDOW, np.int16), 0  # the newest samples, and how many so far
        self.heard = 0  # how many had arrived at the last update
        self.record = record  # called with each block of samples, for takes
        self.stream = None
        self.name = ""  # empty if nothing could be opened
        self.analyzer = Analyzer(44100)
        try:
            import sounddevice as sd
            info = sd.query_devices(device, "input")
            rate = int(info["default_samplerate"])
            self.analyzer = Analyzer(rate)
            self.stream = sd.InputStream(
                device=device, channels=min(2, info["max_input_channels"]),
                samplerate=rate, blocksize=256, callback=self._callback)
            self.stream.start()
            self.name = info["name"]
            print(f"vjam: listening to {info['name']}")
        except Exception as e:
            print(f"vjam: no audio input ({e}); audio signals will stay at 0", file=sys.stderr)

    def _callback(self, data, frames, time_info, status):
        # 16 bits, which is what takes keep, so a replay hears exactly the same.
        block = np.round(np.clip(data.mean(axis=1), -1, 1) * 32767).astype(np.int16)
        ring, count = self.now
        # Replaced in one step, so the drawing thread never sees a half-written ring.
        self.now = np.concatenate([ring, block])[-WINDOW:], count + len(block)
        if self.record:
            self.record(block)

    def update(self, dt) -> AudioLevels:
        ring, self.heard = self.now
        return self.analyzer.process(_floats(ring), dt)

    def close(self):
        if self.stream:
            self.stream.close()


def _floats(samples) -> np.ndarray:
    return samples.astype(np.float32) / 32767


class Tape:
    """What a LiveInput heard, played back to the same analysis."""

    def __init__(self, samples, rate):
        self.samples = np.concatenate([np.zeros(WINDOW, np.int16), samples])
        self.analyzer = Analyzer(rate)

    def at(self, heard, dt) -> AudioLevels:
        """The levels as they were after `heard` samples."""
        chunk = self.samples[heard:heard + WINDOW]
        return self.analyzer.process(_floats(np.pad(chunk, (0, WINDOW - len(chunk)))), dt)


class FileInput:
    """Reads a song through ffmpeg, for rendering in step with the video."""

    def __init__(self, path, rate=44100):
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1",
             "-ar", str(rate), "-"], capture_output=True)
        if result.returncode:
            raise RuntimeError(f"couldn't read {path}: {result.stderr.decode().strip()}")
        samples = np.frombuffer(result.stdout, np.float32)
        self.duration = len(samples) / rate
        self.rate = rate
        self.samples = np.concatenate([np.zeros(WINDOW, np.float32), samples])
        self.analyzer = Analyzer(rate)

    def at(self, time, dt) -> AudioLevels:
        start = int(time * self.rate)
        chunk = self.samples[start:start + WINDOW]
        return self.analyzer.process(np.pad(chunk, (0, WINDOW - len(chunk))), dt)
