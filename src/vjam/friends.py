"""Playing with friends: they open a page in their browser and play the same show.

It only touches the show the way a keyboard does, by queueing presses. The slow parts are on
other threads: one makes the pictures, and each friend has one for listening and one for sending.
"""
from __future__ import annotations

import io
import json
import logging
import re
import secrets
import socket
import sys
import threading
import time
from http import HTTPStatus
from pathlib import Path

from PIL import Image
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response
from websockets.sync.server import serve

from .controls import key_name

PORT = 8765
MOST = 8  # friends at once
EVERY = 0.03  # seconds between pictures, at least
HEIGHT = 360
PAGE = (Path(__file__).parent / "friend.html").read_text(encoding="utf-8")


class Friend:
    def __init__(self, player, connection):
        self.player, self.connection = player, connection
        self.held: set[tuple] = set()
        self.wake = threading.Event()  # there's something to send
        self.ready = True  # for another picture. One at a time, so a slow Wi-Fi can't fall behind
        self.gone = False


class Friends:
    def __init__(self, controls, title="", code=None, host="0.0.0.0", port=PORT):
        self.controls, self.title = controls, title
        self.code = (code or _new_code()).lower()
        self.friends: dict[int, Friend] = {}  # player number -> who. The host is player 1
        self.lock = threading.Lock()  # for `friends`
        self.guessing = threading.Lock()
        self.rehearsed = False
        self.last = 0.0
        self.showing = None  # (sheet, program) that `sheet` describes
        self.sheet: tuple = (0, None, [])  # (number, Sheet, [Scenes])
        self.state = ""
        self.picture: bytes | None = None
        self.photo = None  # (engine, texture) for the darkroom
        self.expose = threading.Event()
        self.closed = False
        quiet = logging.getLogger("vjam.friends")
        quiet.setLevel(logging.CRITICAL)  # browsers hang up all the time
        for self.port in range(port, port + 20):
            try:
                self.server = serve(self._play, host, self.port, process_request=self._answer,
                                    compression=None, max_size=2000,
                                    open_timeout=3, close_timeout=0.5,
                                    ping_interval=2, ping_timeout=4, logger=quiet)
                break
            except OSError as e:
                problem = e
        else:
            raise problem
        for work in (self.server.serve_forever, self._darkroom):
            threading.Thread(target=work, daemon=True).start()

    @property
    def address(self) -> str:
        """What a friend types into their browser."""
        return f"{local_ip()}:{self.port}/{self.code}"

    # ---- called by the show ----
    def show(self, engine, sheet):
        """Tell everyone what's going on. Call after each frame; it's cheap."""
        if not self.rehearsed:
            self.rehearsed = True
            # The first picture is slow, so take it now and not when a friend joins.
            _jpeg(engine.develop(engine.photo((64, 64))))
        with self.lock:
            friends = list(self.friends.values())
        now = time.perf_counter()
        if not friends or now - self.last < EVERY:
            return
        self.last = now
        if self.showing != (sheet, engine.program):
            self.showing = sheet, engine.program
            scenes = [p.scenes for p in engine.program.graph.passes if p.scenes]
            self.sheet = self.sheet[0] + 1, sheet, scenes
        number, _, scenes = self.sheet
        beats = bpm = None
        if sheet.tempos:
            beats, bpm, *_ = self.controls.memory.get(sheet.tempos[0], ((0, 0),))[0]
        w, h = engine.size
        state = json.dumps({"state": {
            "sheet": number, "cues": [cue.status(self.controls) for cue in sheet.cues],
            "scenes": [s.current for s in scenes], "beat": beats and int(beats) % 4,
            "bpm": bpm and round(bpm, 1), "shape": w / h, "players": len(friends) + 1}})
        changed, self.state = state != self.state, state
        if self.photo is None and any(f.ready for f in friends):
            # Rows of a multiple of 64 pixels are quicker to read back.
            wide = min(max(round(HEIGHT * w / h / 64), 1), 20) * 64
            self.photo = engine, engine.photo((wide, HEIGHT))
            self.expose.set()
        if changed:
            self._wake()

    def close(self):
        self.closed = True
        self.expose.set()
        self.server.shutdown()

    def _wake(self):
        with self.lock:
            for friend in self.friends.values():
                friend.wake.set()

    # ---- on their own threads ----
    def _darkroom(self):
        """Turn photos into JPEGs. Waiting for the graphics card here doesn't hold up the show."""
        warned = False
        while True:
            self.expose.wait()
            self.expose.clear()
            if self.closed:
                return
            try:
                engine, texture = self.photo
                self.picture = _jpeg(engine.develop(texture))
            except Exception as e:
                if not warned:
                    print(f"vjam: friends can't see the picture: {type(e).__name__}: {e}",
                          file=sys.stderr)
                warned = True
            self.photo = None
            self._wake()

    def _answer(self, connection, request):
        """Serve the page, or let a browser that has the code connect."""
        path = request.path.split("?")[0].strip("/").lower()
        if path == f"{self.code}/play":
            return None
        if path in ("", self.code):
            return _page("play" if path else "ask")
        if path != "favicon.ico":
            with self.guessing:  # one guess at a time, so trying every code would take days
                time.sleep(0.5)
        return _page("wrong", HTTPStatus.NOT_FOUND)

    def _play(self, connection):
        with self.lock:
            free = [n for n in range(2, MOST + 2) if n not in self.friends]
            if free:
                friend = self.friends[free[0]] = Friend(free[0], connection)
        if not free:
            connection.close(1013, "full")
            return
        threading.Thread(target=self._tell, args=(friend,), daemon=True).start()
        try:
            for message in connection:
                self._hear(friend, message)
        except ConnectionClosed:
            pass
        finally:
            friend.gone = True
            friend.wake.set()
            self._let_go(friend)  # or the glitch they were holding would never end
            with self.lock:
                del self.friends[friend.player]

    def _tell(self, friend):
        """Send whatever is new. Always the newest, however slow their connection is."""
        sheet, state, picture = 0, "", None
        send = friend.connection.send
        try:
            send(json.dumps({"hello": {"player": friend.player, "title": self.title}}))
            while not friend.gone:
                friend.wake.wait()
                friend.wake.clear()
                if self.sheet[0] != sheet:
                    now = self.sheet
                    sheet = now[0]
                    send(json.dumps({"sheet": _describe(*now, friend.player)}))
                if self.state != state:
                    state = self.state
                    send(state)
                if friend.ready and self.picture is not picture:
                    picture, friend.ready = self.picture, False
                    send(picture)
        except ConnectionClosed:
            pass

    def _hear(self, friend, message):
        """Do what they pressed. Anything that makes no sense is ignored."""
        try:
            (what, value), = json.loads(message).items()
            if what == "got":
                friend.ready = True
                friend.wake.set()
            elif what == "knob":
                channel, number, position = value
                if channel in range(1, 17) and number in range(128) and 0 <= position <= 1:
                    self.controls.knob(int(channel), int(number), float(position))
            elif what == "release" and value == "all":
                self._let_go(friend)
            elif what == "press":
                source = self._source(value, friend.player)
                if source not in friend.held:
                    friend.held.add(source)
                    self.controls.press(source)
            elif what == "release":
                source = self._source(value, friend.player)
                if source in friend.held:
                    friend.held.remove(source)
                    self.controls.release(source)
        except (ValueError, TypeError, AttributeError, IndexError, KeyError):
            pass

    def _source(self, value, player) -> tuple:
        kind, *rest = value
        if kind == "key" and isinstance(rest[0], str) and 0 < len(rest[0]) < 30:
            return "key", player, key_name(rest[0])
        if kind == "note" and rest[0] in range(1, 17) and rest[1] in range(128):
            return "note", int(rest[0]), int(rest[1])
        if kind == "scene":
            scenes = self.sheet[2][rest[0]]
            if rest[1] in range(len(scenes.nodes)):
                return "scene", scenes.name, int(rest[1])
        raise ValueError(value)

    def _let_go(self, friend):
        while friend.held:
            self.controls.release(friend.held.pop())


def _describe(number, sheet, scenes, player) -> dict:
    """The controls that one player can use, for their page."""
    def mine(sources, labels):
        """How to press it by clicking, and which keys to show."""
        usable = [(s, label) for s, label in zip(sources, labels)
                  if s[0] != "key" or s[1] in (None, player)]
        if not usable:
            return None, []
        kind, channel, name = usable[0][0]
        return ([kind, name] if kind == "key" else [kind, channel or 1, name],
                [s[2] if s[0] == "key" else label for s, label in usable])

    cues, shown = [], []
    for i, cue in enumerate(sheet.cues):
        press, keys = (None, cue.keys) if cue.is_hand else mine(cue.sources, cue.keys)
        if press or cue.is_hand:
            cues.append({"at": i, "press": press, "keys": keys, "what": cue.what or "unnamed",
                         "knob": cue.is_knob})
    for group, s in enumerate(scenes):
        for n, (trigger, title) in enumerate(zip(s.triggers, s.titles())):
            press, keys = mine([o.source for o in trigger.origins],
                               [o.label for o in trigger.origins])
            if press:
                shown.append({"group": group, "n": n, "keys": keys[:1],
                              "what": title or f"scene {n + 1}"})
    return {"number": number, "cues": cues, "scenes": shown}


def _jpeg(pixels) -> bytes:
    file, (h, w) = io.BytesIO(), pixels.shape[:2]
    Image.frombuffer("RGBX", (w, h), pixels, "raw", "RGBX", 0, 1).save(file, "JPEG", quality=75)
    return file.getvalue()


def _page(room, status=HTTPStatus.OK) -> Response:
    body = PAGE.replace('data-room=""', f'data-room="{room}"', 1).encode()
    return Response(status.value, status.phrase, Headers({
        "Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(body)),
        "Cache-Control": "no-store", "Connection": "close"}), body)


def _new_code() -> str:
    """Easy to read across a dark room: no l or 1, no o or 0."""
    return "".join(secrets.choice(s) for s in ("bdfghjkmnprstvwz", "23456789") * 2
                   + ("bdfghjkmnprstvwz",))


def valid_code(code) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,30}", code))


def local_ip() -> str:
    """This computer's address on the local network. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.254.254.254", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
