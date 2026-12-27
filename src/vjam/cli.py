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
    parser = argparse.ArgumentParser(prog="vjam", description="Live visuals as Python code.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="show a sketch and reload it whenever you save")
    run.add_argument("sketch", type=Path)
    run.add_argument("--size", type=_size, default=(1280, 720))
    run.add_argument("--scale", type=float, default=1.0,
                     help="render resolution; lower is faster (0.5 is half)")
    run.add_argument("--device", help="audio input: a name or number from `vjam devices`")
    run.add_argument("--fullscreen", action="store_true")
    run.add_argument("--display", type=int, metavar="N",
                     help="go fullscreen on display N, such as a projector (1 is the main one)")
    run.add_argument("--presenter", action="store_true",
                     help="also open a window with your scenes and controls (cmd+P); "
                          "comes with --display 2 and up")
    run.add_argument("--seconds", type=float, help="close after this long")
    run.add_argument("--take", metavar="NAME", help="record the show to NAME.take, sound included, "
                     "so `vjam render` can draw it again")
    run.add_argument("--friends", action="store_true",
                     help="let friends on the same Wi-Fi play too, from their browser")
    run.add_argument("--code", metavar="WORD",
                     help="what friends type to join, instead of a random code")

    run.add_argument("--camera", metavar="NAME", default="",
                     help="which camera watches your hands, such as iPhone (default: the built-in one)")

    ren = sub.add_parser("render", help="save a sketch or a take as a video or .png")
    ren.add_argument("sketch", type=Path, help="a sketch, or a .take recorded with `vjam run --take`")
    ren.add_argument("output", type=Path)
    ren.add_argument("--seconds", type=float, help="default: 5, or the length of --audio or the take")
    ren.add_argument("--size", type=_size, help="default: 1280x720, or the size of the take")
    ren.add_argument("--fps", type=int, default=60)
    ren.add_argument("--audio", type=Path, help="song to react to and include")
    ren.add_argument("--with", dest="new_code", type=Path, metavar="SKETCH",
                     help="for a take: play this sketch instead of the recorded code")

    sub.add_parser("devices", help="list audio devices")
    sub.add_parser("midi", help="print MIDI messages, to find note and knob numbers")
    look = sub.add_parser("hands", help="see how well the camera follows your hands")
    look.add_argument("--camera", metavar="NAME", default="")
    args = parser.parse_args(argv)

    if args.command == "devices":
        import sounddevice
        print(sounddevice.query_devices())
        return
    if args.command == "midi":
        _watch_midi()
        return
    if args.command == "hands":
        from .hands import check
        check(args.camera)
        return
    if not args.sketch.is_file():
        sys.exit(f"vjam: no such sketch: {args.sketch}")

    from . import runner
    if args.command == "run":
        if args.code is not None:
            from .friends import valid_code
            if not valid_code(args.code):
                sys.exit("vjam: --code can only have letters, numbers, - and _")
        device = int(args.device) if args.device and args.device.isdigit() else args.device
        runner.run_live(args.sketch, args.size, args.scale, device, args.fullscreen, args.seconds,
                        args.display, args.presenter, args.take, args.code or args.friends,
                        args.camera)
        return
    if args.sketch.suffix == ".take":
        from .takes import render_take
        if args.audio:
            sys.exit("vjam: a take already has its sound, so --audio can't be used with one")
        if args.new_code and not args.new_code.is_file():
            sys.exit(f"vjam: no such sketch: {args.new_code}")
        try:
            render_take(args.sketch, args.output, args.seconds, args.size, args.fps, args.new_code)
        except ValueError as e:
            sys.exit(f"vjam: {e}")
    else:
        if args.new_code:
            sys.exit("vjam: --with only works with a .take")
        runner.render(args.sketch, args.output, args.seconds, args.size or (1280, 720), args.fps,
                      args.audio)
    print(f"vjam: wrote {args.output}")
