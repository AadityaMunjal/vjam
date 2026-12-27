"""Finds hands in the camera's picture, using Apple's Vision framework.

Runs as its own program, started by hands.py, because macOS kills whatever opens the camera
without permission. That mustn't be the show. It prints a line of JSON for every picture and
stops when its input closes. The pictures are never saved or sent anywhere.
"""
import json
import math
import sys
import threading
import time

REACH = 0.8  # how much of the picture counts, so that you can get to the edges comfortably
JOINTS = {"wrist": "Wrist", "thumb": "ThumbTip", "index": "IndexTip", "middle": "MiddleTip",
          "ring": "RingTip", "little": "LittleTip", "index_base": "IndexMCP",
          "middle_base": "MiddleMCP", "little_base": "LittleMCP"}


def say(**what):
    try:
        print(json.dumps(what), flush=True)
    except (BrokenPipeError, ValueError):  # the show has ended
        pass


def measure(points, width, height):
    """[x, y, near, pinch, open] from where the joints are, or None if too few were found.

    Points are 0..1 across the picture with y up, as the camera sees it. x comes out mirrored,
    so moving right goes right. Pinch and open are None if those fingers are hidden.
    """
    at = {name: (x * width, y * height) for name, (x, y) in points.items()}

    def apart(a, b):
        return math.dist(at[a], at[b])

    def scale(value, low, high):
        return round(min(max((value - low) / (high - low), 0.0), 1.0), 3)
    if not {"wrist", "index_base", "middle_base", "little_base"} <= set(at):
        return None
    # Tilting a hand shortens it one way or the other, but rarely both.
    size = max(apart("wrist", "middle_base"), 1.2 * apart("index_base", "little_base"))
    if size <= 0:
        return None
    palm = [sum(at[k][i] for k in ("wrist", "index_base", "little_base")) / 3 for i in (0, 1)]
    x, y = (min(max((2 * p / whole - 1) / REACH, -1.0), 1.0)
            for p, whole in zip(palm, (width, height)))
    tips = [apart(f, "wrist") / size for f in ("index", "middle", "ring", "little") if f in at]
    return [round(-x, 3), round(y, 3), scale(size / height, 0.08, 0.35),
            scale(-apart("thumb", "index") / size, -0.6, -0.25) if {"thumb", "index"} <= set(at)
            else None,
            scale(sum(tips) / len(tips), 0.8, 1.6) if len(tips) > 1 else None]


class Finder:
    def __init__(self):
        import objc
        import Vision
        self.objc, self.vision = objc, Vision
        self.request = Vision.VNDetectHumanHandPoseRequest.alloc().init()
        self.request.setMaximumHandCount_(2)
        self.joints = {name: getattr(Vision, f"VNHumanHandPoseObservationJointName{joint}")
                       for name, joint in JOINTS.items()}

    def find(self, handler, width, height):
        with self.objc.autorelease_pool():
            start = time.perf_counter()
            done, error = handler.performRequests_error_([self.request], None)
            if not done:
                raise RuntimeError(str(error))
            hands = []
            for seen in self.request.results() or ():
                points, _ = seen.recognizedPointsForJointsGroupName_error_(
                    self.vision.VNHumanHandPoseObservationJointsGroupNameAll, None)
                points = {name: points[key] for name, key in self.joints.items() if key in points}
                hands.append(measure({name: (p.x(), p.y()) for name, p in points.items()
                                      if p.confidence() > 0.3}, width, height))
            say(hands=[h for h in hands if h], ms=round((time.perf_counter() - start) * 1000, 1))


def cameras():
    import AVFoundation as av
    found = list(av.AVCaptureDevice.devicesWithMediaType_(av.AVMediaTypeVideo))
    # An iPhone nearby counts as a camera, and shouldn't be picked unless asked for.
    return sorted(found, key=lambda d: d.deviceType() != av.AVCaptureDeviceTypeBuiltInWideAngleCamera)


def allowed() -> bool:
    import AVFoundation as av
    status = av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeVideo)
    if status != av.AVAuthorizationStatusNotDetermined:
        return status == av.AVAuthorizationStatusAuthorized
    say(status="waiting for you to allow the camera")
    answer, answered = [False], threading.Event()

    def hear(yes):
        answer[0] = bool(yes)
        answered.set()
    av.AVCaptureDevice.requestAccessForMediaType_completionHandler_(av.AVMediaTypeVideo, hear)
    answered.wait()
    return answer[0]


def receiver(finder, arrived):
    """The object that the camera hands its pictures to, on a thread of its own."""
    import objc
    import Vision
    from CoreMedia import CMSampleBufferGetImageBuffer
    from Foundation import NSObject
    from Quartz import CVPixelBufferGetHeight, CVPixelBufferGetWidth

    class Pictures(NSObject, protocols=[
            objc.protocolNamed("AVCaptureVideoDataOutputSampleBufferDelegate")]):
        def captureOutput_didOutputSampleBuffer_fromConnection_(self, output, sample, connection):
            arrived()
            try:
                pixels = CMSampleBufferGetImageBuffer(sample)
                finder.find(Vision.VNImageRequestHandler.alloc()
                            .initWithCVPixelBuffer_options_(pixels, None),
                            CVPixelBufferGetWidth(pixels), CVPixelBufferGetHeight(pixels))
            except Exception as e:
                say(problem=f"{type(e).__name__}: {e}")
    return Pictures.alloc().init()


def watch(name):
    """Look for hands in the live camera until the show ends."""
    import AVFoundation as av
    from dispatch import DISPATCH_QUEUE_SERIAL, dispatch_queue_create
    if not allowed():
        raise PermissionError
    found = cameras()
    device = next((d for d in found if name.lower() in str(d.localizedName()).lower()), None)
    if device is None:
        names = ", ".join(str(d.localizedName()) for d in found) or "none"
        raise LookupError(f"no camera called {name!r}. Connected: {names}" if name
                          else "no camera connected")
    last = [time.monotonic()]

    def arrived():
        last[0] = time.monotonic()
    source, error = av.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)
    if source is None:
        raise RuntimeError(str(error.localizedDescription()))
    session, output = av.AVCaptureSession.alloc().init(), av.AVCaptureVideoDataOutput.alloc().init()
    if session.canSetSessionPreset_(av.AVCaptureSessionPreset1280x720):
        session.setSessionPreset_(av.AVCaptureSessionPreset1280x720)
    pictures = receiver(Finder(), arrived)
    output.setAlwaysDiscardsLateVideoFrames_(True)
    output.setSampleBufferDelegate_queue_(
        pictures, dispatch_queue_create(b"vjam.hands", DISPATCH_QUEUE_SERIAL))
    session.addInput_(source)
    session.addOutput_(output)
    session.startRunning()
    say(camera=str(device.localizedName()))
    try:
        while not ended.wait(0.5):
            if time.monotonic() - last[0] > 5:
                raise RuntimeError("the camera stopped sending pictures")
    finally:
        session.stopRunning()


def flick(folder):
    """Look for hands in the pictures in a folder, over and over, for the tests."""
    from pathlib import Path

    import Quartz
    import Vision
    from Foundation import NSURL
    finder, files = Finder(), sorted(Path(folder).iterdir())
    say(camera=f"pictures in {Path(folder).name}")
    n = 0
    while not ended.wait(1 / 30):
        url = NSURL.fileURLWithPath_(str(files[n % len(files)]))
        picture = Quartz.CGImageSourceCreateImageAtIndex(
            Quartz.CGImageSourceCreateWithURL(url, None), 0, None)
        finder.find(Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(picture, None),
                    Quartz.CGImageGetWidth(picture), Quartz.CGImageGetHeight(picture))
        n += 1


ended = threading.Event()


def main(kind, name):
    def listen():
        sys.stdin.read()  # until the show closes it, or is gone
        ended.set()
    threading.Thread(target=listen, daemon=True).start()
    try:
        {"--camera": watch, "--pictures": flick}[kind](name)
    except ImportError:
        say(problem="hands need some extra packages: pip install 'vjam[hands]'"
            if sys.platform == "darwin" else "hands only work on a Mac so far")
    except PermissionError:
        say(problem="allow the camera in System Settings > Privacy & Security, "
                    "for your terminal app")
    except Exception as e:
        say(problem=str(e) or type(e).__name__)
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
