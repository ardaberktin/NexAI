"""Capture only locally enumerated V4L2 nodes, without audio or a network namespace route."""

import base64
import io
import os
import select
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time
from uuid import uuid4

from ..models import ModelError
from ..privacy import faces
from ..privacy.private_voice import overlaps
from ..privacy.state import AccessDenied
from ..store import ArchiveFull
from . import video
from .inference import Frame
from .sessions import LINUX, authorized
from .storage import require_encrypted


def devices():
    result = {}
    for folder in Path("/sys/class/video4linux").glob("video*"):
        path = Path("/dev") / folder.name
        source = "linux:" + folder.name
        if not LINUX.fullmatch(source) or path.is_symlink() or not path.is_char_device():
            continue
        try:
            if (folder / "index").read_text().strip() != "0":
                continue
            name = (folder / "name").read_text().strip()[:100]
        except OSError:
            continue
        result[source] = (str(path), f"{name} ({folder.name})")
    return result


def stream_frames(stream, stop):
    buffer = bytearray()
    last = monotonic()
    while not stop.is_set():
        if not select.select([stream], [], [], 0.25)[0]:
            if monotonic() - last > 8:
                raise TimeoutError
            continue
        chunk = os.read(stream.fileno(), 65536)
        if not chunk:
            raise OSError("The camera disconnected.")
        buffer.extend(chunk)
        while (end := buffer.find(b"\xff\xd9")) >= 0:
            last = monotonic()
            yield bytes(buffer[:end + 2])
            del buffer[:end + 2]
        if len(buffer) > 384_000:
            raise ValueError("Camera frame too large.")


class Motion:
    def __init__(self):
        self.last = float("-inf")
        self.previous = None
        self.moving = False

    def sample(self, jpeg, stamp):
        from PIL import Image
        with Image.open(io.BytesIO(jpeg), formats=["JPEG"]) as image:
            grid = image.convert("L").resize((24, 16)).tobytes()
        if self.previous:
            changes = sum(abs(a - b) >= 18 for a, b in zip(grid, self.previous, strict=True))
            self.moving |= changes * 12 >= len(grid)
        self.previous = grid
        if stamp - self.last < (8 if self.moving else 45):
            return False
        self.last, self.moving = stamp, False
        return True


def encode(command, frames, duration):
    rate = len(frames) / max(0.1, duration)
    return subprocess.run([
        *command, "-f", "image2pipe", "-framerate", f"{rate:.3f}", "-c:v", "mjpeg", "-i", "pipe:0",
        "-an", "-c:v", "mpeg4", "-q:v", "4", "-pix_fmt", "yuv420p", "-threads", "1",
        "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1",
    ], input=b"".join(frames), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=8).stdout


class Capture:
    def __init__(self, observer, session, node):
        self.observer, self.session, self.node = observer, session, node
        self.source = session["source"]
        self.store = observer.store
        self.stop = threading.Event()
        self.motion = Motion()
        self.preview = None
        self.process = None
        self.frames = []
        self.last_check = 0
        self.start = 0

    def end(self):
        self.stop.set()
        self.preview = None
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass

    def inspect(self, frame, stamp):
        if stamp - self.last_check < 1:
            return
        device = self.session["device"]
        require_encrypted(self.store)
        authorized(self.store, device, self.session["id"])
        if not self.store.hosted_accounts.device_active(device):
            raise AccessDenied("Camera controller signed out.")
        self.last_check = stamp
        self.preview = base64.b64encode(frame).decode("ascii")
        if self.motion.sample(frame, stamp):
            self.observer.submit(Frame("server", self.session, datetime.fromtimestamp(stamp, UTC), frame))
        else:
            faces.observe(self.store, self.source, frame)

    def flush(self, command, stamp):
        if len(self.frames) < 2:
            return
        duration = stamp - self.start
        if not 0 < duration <= 25 or overlaps(self.store.privacy, self.start, stamp):
            self.frames.clear()
            return
        raw = encode(command, self.frames, duration)
        self.frames.clear()
        video.save(self.store, self.session["device"], {
            "id": str(uuid4()), "session": self.session["id"], "source": self.source,
            "observed": datetime.fromtimestamp(self.start, UTC).isoformat(), "duration": duration,
        }, raw)

    def record(self, command, encoder):
        mode = self.session["mode"]
        fps = 8 if mode == "record" else 2
        args = [*command, "-f", "v4l2", "-i", self.node, "-an", "-vf",
                f"fps={fps},scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v", "mjpeg", "-q:v", "5", "-threads", "1", "-f", "image2pipe", "pipe:1"]
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            self.process = proc
            try:
                for frame in stream_frames(proc.stdout, self.stop):
                    stamp = time()
                    if self.stop.is_set():
                        break
                    if overlaps(self.store.privacy, stamp, stamp):
                        self.preview = None
                        self.frames.clear()
                        self.end()
                        return
                    self.inspect(frame, stamp)
                    if mode == "record":
                        if not self.frames:
                            self.start = stamp
                        self.frames.append(frame)
                        if stamp - self.start >= 10 or len(self.frames) >= 90:
                            self.flush(encoder, stamp)
            finally:
                self.preview = None
                if proc.poll() is None:
                    proc.kill()
                self.flush(encoder, time())

    def run(self):
        engines = self.observer.app.engines
        try:
            with TemporaryDirectory(dir=engines.runtime) as work:
                binary = engines.asset(engines.settings.read()["ffmpeg"])
                command = engines.sandbox(work) + ["--", binary, "-nostdin", "-loglevel", "error"]
                # Bind just this node for the capture process. The encoder has no physical devices.
                capture = engines.sandbox(work) + ["--dev-bind", self.node, self.node, "--", binary,
                                                   "-nostdin", "-loglevel", "error"]
                self.record(capture, command)
        except ArchiveFull:
            self.observer.status = "Server camera stopped. The archive reserve has been reached."
        except (OSError, ModelError, ValueError, AccessDenied, subprocess.SubprocessError):
            if not self.stop.is_set():
                self.observer.status = "Server camera unavailable. Check the device, permissions and FFmpeg."
        finally:
            self.end()
            self.frames.clear()
