"""Camera authorization leases. A delayed upload can only cover its original recording window."""

import re
from datetime import UTC, datetime
from time import time
from uuid import UUID, uuid4

from ..privacy.state import AccessDenied
from ..workspace_features import require, revision
from .storage import require_encrypted

SCHEMA = """
CREATE TABLE IF NOT EXISTS camera_sessions(
    id TEXT PRIMARY KEY, device TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL,
    mode TEXT NOT NULL, started REAL NOT NULL, expires REAL NOT NULL, stopped REAL, epoch INT NOT NULL
);
CREATE INDEX IF NOT EXISTS camera_session_device ON camera_sessions(device, source, expires);
CREATE TABLE IF NOT EXISTS camera_policy(
    id INTEGER PRIMARY KEY CHECK(id=1), video_hours INTEGER NOT NULL, quota_mb INTEGER NOT NULL
);
INSERT OR IGNORE INTO camera_policy VALUES(1,24,2048);
"""
LINUX = re.compile(r"linux:video[0-9]{1,4}")


def identifier(value):
    if isinstance(value, str) and len(value) == 36 and str(UUID(value)) == value.lower():
        return value.lower()
    raise ValueError("Invalid camera identifier.")


def observed(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or not 2000 <= stamp.year <= 2100:
        raise ValueError("Use a camera timestamp with a time zone.")
    return stamp.astimezone(UTC)


def lease(source):
    return 45 if LINUX.fullmatch(source) else 120


def change(store, device, data):
    source, name, mode = data.get("source"), data.get("name"), data.get("mode")
    if not isinstance(source, str) or not (re.fullmatch("[a-f0-9]{64}", source) or LINUX.fullmatch(source)):
        raise ValueError("Select an available camera.")
    if mode not in ("off", "observe", "record"):
        raise ValueError("Choose a camera recording mode.")
    if mode != "off":
        require_encrypted(store)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 128 or not name.isprintable():
            raise ValueError("Invalid camera name.")
    sid = identifier(data["session"]) if data.get("session") else str(uuid4())
    now = time()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if mode == "off" and data.get("session"):
            db.execute("UPDATE camera_sessions SET stopped=? WHERE device=? AND source=? AND id=? AND stopped IS NULL",
                       (now, device, source, sid))
            return sid
        db.execute("UPDATE camera_sessions SET stopped=? WHERE device=? AND source=? AND stopped IS NULL",
                   (now, device, source))
        if mode == "off":
            return sid
        require(db, "activities")
        count = db.execute("SELECT count(*) FROM camera_sessions WHERE stopped IS NULL AND expires>?", (now,)).fetchone()
        if count[0] >= 12:
            raise ValueError("Stop another camera before starting this one.")
        sid = str(uuid4())
        db.execute("INSERT INTO camera_sessions VALUES(?,?,?,?,?,?,?,NULL,?)",
                   (sid, device, source, name.strip(), mode, now, now + lease(source), revision(db, "activities")))
    return sid


def authorized(store, device, sid, *, source=None, start=None, end=None, renew=False):
    now = time()
    with store.connect() as db:
        if renew:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM camera_sessions WHERE device=? AND id=?", (device, identifier(sid))).fetchone()
        if not row or (source is not None and source != row["source"]) or revision(db, "activities") != row["epoch"]:
            raise AccessDenied("Start a new camera session.")
        until = min(row["expires"], row["stopped"] or row["expires"])
        if end is not None:
            if row["mode"] != "record" or start < row["started"] - 5 or end > min(now, until) + 5:
                raise AccessDenied("The video is outside its authorized recording session.")
        elif until <= now or (start is not None and not max(row["started"] - 5, now - 90) <= start <= now + 5):
            raise AccessDenied("The camera session has ended or the frame is stale.")
        if renew:
            db.execute("UPDATE camera_sessions SET expires=? WHERE id=?", (now + lease(row["source"]), sid))
        return dict(row)
