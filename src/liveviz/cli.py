from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _size(text):
    try:
        w, h = (int(v) for v in text.lower().split("x"))
        if w < 1 or h < 1:
            raise ValueError
        return w, h
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} should look like 1280x720") from None


def _watch_midi():
    import time

    from .controls import Controls, MidiInput
    controls = Controls()
    midi = MidiInput(controls, echo=True)
    print("Hit a pad or turn a knob. Ctrl+C to stop.")
    try:
        while True:
            midi.poll()
            controls.begin_frame()
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        midi.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="liveviz", description="Live visuals as Python code.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="show a sketch and reload it whenever you save")
    run.add_argument("sketch", type=Path)
    run.add_argument("--size", type=_size, default=(1280, 720))
    run.add_argument("--scale", type=float, default=1.0,
                     help="render resolution; lower is faster (0.5 is half)")
    run.add_argument("--device", help="audio input: a name or number from `liveviz devices`")
    run.add_argument("--fullscreen", action="store_true")
    run.add_argument("--display", type=int, metavar="N",
                     help="go fullscreen on display N, such as a projector (1 is the main one)")
    run.add_argument("--presenter", action="store_true",
                     help="also open a window with your scenes and controls (cmd+P); "
                          "comes with --display 2 and up")
    run.add_argument("--seconds", type=float, help="close after this long")

    ren = sub.add_parser("render", help="save a sketch as a video or .png")
    ren.add_argument("sketch", type=Path)
    ren.add_argument("output", type=Path)
    ren.add_argument("--seconds", type=float, help="default: 5, or the length of --audio")
    ren.add_argument("--size", type=_size, default=(1280, 720))
    ren.add_argument("--fps", type=int, default=60)
    ren.add_argument("--audio", type=Path, help="song to react to and include")

    sub.add_parser("devices", help="list audio devices")
    sub.add_parser("midi", help="print MIDI messages, to find note and knob numbers")
    args = parser.parse_args(argv)

    if args.command == "devices":
        import sounddevice
        print(sounddevice.query_devices())
        return
    if args.command == "midi":
        _watch_midi()
        return
    if not args.sketch.is_file():
        sys.exit(f"liveviz: no such sketch: {args.sketch}")

    from . import runner
    if args.command == "run":
        device = int(args.device) if args.device and args.device.isdigit() else args.device
        runner.run_live(args.sketch, args.size, args.scale, device, args.fullscreen, args.seconds,
                        args.display, args.presenter)
    else:
        runner.render(args.sketch, args.output, args.seconds, args.size, args.fps, args.audio)
        print(f"liveviz: wrote {args.output}")
