"""Account-owned coordinators. Capture starts only on an explicit, unlocked device request."""

import os
import sqlite3
import threading
from importlib.util import find_spec
from time import time

from ..privacy import faces
from ..privacy.private_voice import overlaps
from ..privacy.state import AccessDenied
from . import linux, motion, sessions, video
from .inference import Frame, Observer, normalized
from .resources import Resources
from .storage import require_encrypted


def require_ready(store):
    require_encrypted(store)
    if not find_spec("PIL") or not find_spec("cryptography"):
        raise ValueError("Install the Nex camera requirements in the server environment.")


class Cameras:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.observer = Observer(app)
        self.lock = threading.Lock()
        self.running = {}
        self.resources = Resources()
        self.presence_times = {}

    def inventory(self, owner):
        status = self.observer.status
        try:
            require_ready(self.store)
        except ValueError as error:
            status = str(error)
        items = []
        now = time()
        suspended = overlaps(self.store.privacy, now, now)
        with self.lock:
            for source, (_, name) in (linux.devices() if owner else {}).items():
                camera = self.running.get(source)
                item = {"source": source, "name": name, "mode": "off"}
                if camera and not camera.stop.is_set() and not suspended:
                    item.update(mode=camera.session["mode"], preview=camera.preview)
                items.append(item)
        with self.store.privacy.transaction() as db:
            enrolled = db.execute("SELECT 1 FROM owner_face").fetchone() is not None
        usage = self.resources.sample() if owner else {}
        return video.policy(self.store) | usage | {
            "items": items, "status": status, "latency_ms": self.observer.latency, "presence_enabled": enrolled,
        }

    def select(self, client, data):
        source = data.get("source")
        remote = isinstance(source, str) and bool(sessions.LINUX.fullmatch(source))
        if remote and not client.account.owner:
            raise AccessDenied("Only the host owner can control a server camera.")
        if data.get("mode") != "off":
            require_ready(self.store)
            now = time()
            if overlaps(self.store.privacy, now, now):
                raise AccessDenied("Camera capture is paused for a private conversation.")
            if remote:
                node, name = linux.devices().get(source, (None, None))
                if not node or not os.access(node, os.R_OK | os.W_OK):
                    raise ValueError("Grant the Nex service access to this V4L2 camera.")
                data = data | {"name": name}
        with self.lock:
            existing = self.running.get(source) if remote else None
            if (existing and data.get("mode") != "off" and not existing.stop.is_set()
                    and existing.session["device"] != client.id):
                raise ValueError("Stop the other device’s camera session first.")
            controller = existing.session["device"] if existing and data.get("mode") == "off" and not data.get("session") else client.id
            sid = sessions.change(self.store, controller, data)
            if existing and (not data.get("session") or
                             (existing.session["id"] == sid and existing.session["device"] == client.id)):
                existing.end()
                self.running.pop(source, None)
            if data.get("mode") == "off":
                self.observer.cancel(sid)
            elif remote:
                session = sessions.authorized(self.store, client.id, sid)
                camera = linux.Capture(self.observer, session, node)
                self.running[source] = camera
                threading.Thread(target=camera.run, name="linux-camera", daemon=True).start()
        return {"ok": True, "session": sid}

    def frame(self, client, data, raw, *, presence=False):
        require_encrypted(self.store)
        stamp = sessions.observed(data.get("observed"))
        row = sessions.authorized(self.store, client.id, data.get("session"), source=data.get("source"),
                                  start=stamp.timestamp())
        if sessions.LINUX.fullmatch(row["source"]):
            raise AccessDenied("Camera source mismatch.")
        measurements = None if presence else motion.validated(data.get("motion"))
        earliest = stamp.timestamp() - (motion.LOOKBACK if measurements else 0)
        if overlaps(self.store.privacy, min(earliest, time()), max(time(), stamp.timestamp())):
            return {"ok": True, "discarded": True}
        if presence:
            with self.lock:
                now = time()
                self.presence_times = {sid: t for sid, t in self.presence_times.items() if t > now - 1}
                if row["id"] in self.presence_times:
                    return {"ok": True, "discarded": True}
                self.presence_times[row["id"]] = now
            faces.observe(self.store, row["source"], normalized(raw))
        else:
            self.observer.submit(Frame(client.role, row, stamp, normalized(raw), measurements))
        return {"ok": True, "latency_ms": self.observer.latency}

    def maintain(self, ending):
        while not ending.is_set():
            with self.observer.lock:
                self.observer.motion.trim()
            try:
                video.policy(self.store)
                with self.store.connect() as db:
                    db.execute("DELETE FROM camera_sessions WHERE expires<?", (time() - 720 * 3600 - 300,))
            except (OSError, sqlite3.Error):
                self.observer.status = "Camera storage maintenance failed."
            ending.wait(60)
        with self.lock:
            for camera in self.running.values():
                camera.end()
