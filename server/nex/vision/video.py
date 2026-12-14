"""Private replay storage. Leases and capture times bound delayed, idempotent retries."""

import hashlib
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from math import isfinite
from secrets import token_bytes
from shutil import disk_usage
from tempfile import NamedTemporaryFile
from time import time

from ..audio_files import sync_directory
from ..privacy.private_voice import overlaps
from ..store import ArchiveFull, RecordingConflict
from .sessions import authorized, identifier, observed
from .storage import require_encrypted

MAX_BYTES = 12 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS video(
    id TEXT PRIMARY KEY, sid TEXT NOT NULL, name TEXT NOT NULL, start REAL NOT NULL, duration REAL NOT NULL,
    digest BLOB NOT NULL, size INTEGER NOT NULL, sealed BLOB
);
CREATE INDEX IF NOT EXISTS video_time ON video(start);
"""


def key(directory):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    path = directory / "key"
    if not path.exists():
        with NamedTemporaryFile(dir=directory) as stream:
            stream.write(AESGCM.generate_key(bit_length=256))
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(stream.name, path)
            except FileExistsError:
                pass
            sync_directory(directory)
    return AESGCM(path.read_bytes())


@contextmanager
def vault(store):
    folder = store.root / "vision"
    folder.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(folder / "video.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def policy(store, update=None):
    with store.connect() as db:
        if update is not None:
            hours, quota = update.get("video_hours"), update.get("quota_mb")
            if type(hours) is not int or type(quota) is not int or not 1 <= hours <= 720 or not 64 <= quota <= 32768:
                raise ValueError("Select 1–720 hours and a quota of 64–32768 MB.")
            db.execute("UPDATE camera_policy SET video_hours=?,quota_mb=?", (hours, quota))
        options = dict(db.execute("SELECT video_hours,quota_mb FROM camera_policy").fetchone())
    size = 0
    if (store.root / "vision").exists():
        with vault(store) as db:
            size = trim(db, options)
            db.execute("PRAGMA incremental_vacuum(1024)").fetchall()
    return options | {"used_mb": (size + 1048575) // 1048576}


def trim(db, options):
    now = time()
    db.execute("DELETE FROM video WHERE start<?", (now - 720 * 3600 - 300,))
    db.execute("UPDATE video SET sealed=NULL,name='',size=0 WHERE sealed IS NOT NULL AND start<?",
               (now - options["video_hours"] * 3600,))
    size = db.execute("SELECT coalesce(sum(size),0) FROM video").fetchone()[0]
    if size > options["quota_mb"] * 1048576:
        for row in db.execute("SELECT id,size FROM video WHERE sealed IS NOT NULL ORDER BY start,id").fetchall():
            db.execute("UPDATE video SET sealed=NULL,name='',size=0 WHERE id=?", (row["id"],))
            size -= row["size"]
            if size <= options["quota_mb"] * 1048576:
                break
    return size


def associated(clip, sid, start, duration):
    return f"nex-video-v1|{clip}|{sid}|{start.hex()}|{duration.hex()}".encode()


def save(store, device, data, raw):
    require_encrypted(store)
    clip, sid = identifier(data.get("id")), identifier(data.get("session"))
    start = observed(data.get("observed")).timestamp()
    if type(data.get("duration")) not in (int, float) or not 0 < data["duration"] <= 90 or not isfinite(data["duration"]):
        raise ValueError("Invalid video duration.")
    duration = float(data["duration"])
    end = start + duration
    session = authorized(store, device, sid, source=data["source"], start=start, end=end)
    if not 12 <= len(raw) <= MAX_BYTES or raw[4:8] != b"ftyp":
        raise ValueError("Use an MP4 camera segment up to 12 MiB.")
    options = policy(store)
    if overlaps(store.privacy, start, end) or start < time() - options["video_hours"] * 3600:
        return {"ok": True, "discarded": True}
    aad = associated(clip, sid, start, duration)
    digest = hashlib.sha256(aad + raw).digest()
    with vault(store) as db:
        existing = db.execute("SELECT digest FROM video WHERE id=?", (clip,)).fetchone()
        if existing:
            if existing["digest"] != digest:
                raise RecordingConflict
            return {"ok": True}
        if disk_usage(store.root).free < store.archive.minimum_free + 3 * len(raw):
            raise ArchiveFull
        nonce = token_bytes(12)
        sealed = nonce + key(store.root / "vision").encrypt(nonce, raw, aad)
        db.execute("INSERT INTO video VALUES(?,?,?,?,?,?,?,?)",
                   (clip, sid, session["name"], start, duration, digest, len(sealed), sealed))
        trim(db, options)
    return {"ok": True}


def segments(store, query):
    lower = observed(query["from"]).timestamp() if query.get("from") else 0
    upper = observed(query["until"]).timestamp() if query.get("until") else time() + 5
    policy(store)
    if not (store.root / "vision").exists():
        return []
    with vault(store) as db:
        rows = db.execute("SELECT id,name,start,duration FROM video WHERE sealed IS NOT NULL "
                          "AND start<? AND start+duration>? ORDER BY start DESC LIMIT 200", (upper, lower))
        return [{"id": r["id"], "name": r["name"], "duration": r["duration"],
                 "observed": datetime.fromtimestamp(r["start"], UTC).isoformat(timespec="milliseconds")} for r in rows]


def access(store, clip, *, delete=False):
    clip = identifier(clip)
    policy(store)
    if not (store.root / "vision").exists():
        return None
    with vault(store) as db:
        if delete:
            db.execute("UPDATE video SET sealed=NULL,name='',size=0 WHERE id=?", (clip,))
            return {"ok": True}
        require_encrypted(store)
        row = db.execute("SELECT * FROM video WHERE id=? AND sealed IS NOT NULL", (clip,)).fetchone()
        if row:
            blob = row["sealed"]
            aad = associated(clip, row["sid"], row["start"], row["duration"])
            return key(store.root / "vision").decrypt(blob[:12], blob[12:], aad)
    return None
