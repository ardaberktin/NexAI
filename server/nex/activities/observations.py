"""Short, attributed observations independent of any microphone recording."""

import json
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from ..daybook_schedule import schedule_recordings
from ..personal_files import safe_line
from ..recall_dates import time_key
from ..workspace_features import enabled
from .recognition import CLASSIFIER_CATEGORIES, TITLES


def camera_context(store, observed):
    """Only bounded evidence available at the time of capture reaches local inference."""
    with store.connect() as db:
        db.execute("BEGIN")
        if not enabled(db, "activities"):
            return {}
        end = time_key(observed)
        bounds = (time_key(observed - timedelta(seconds=95)), end)
        screen = db.execute(
            "SELECT summary FROM activity_screen_samples WHERE observed BETWEEN ? AND ? "
            "ORDER BY observed DESC LIMIT 1", bounds,
        ).fetchone()
        devices = db.execute(
            "SELECT device,summary,max(observed) FROM activity_device_samples WHERE observed BETWEEN ? AND ? "
            "GROUP BY device", bounds,
        )
        clips = db.execute(
            """SELECT a.started,r.transcript,a.audio_context,a.sounds,a.category,a.title,a.device_context
               FROM recordings r JOIN activity_clips a ON a.recording_id=r.id
               WHERE r.started BETWEEN ? AND ? AND julianday(r.started)+r.duration/86400.0<=julianday(?)
               ORDER BY r.started DESC LIMIT 4""", (*bounds, end),
        )
        prior = db.execute(
            "SELECT ended,category,title,confidence FROM activity_samples WHERE ended BETWEEN ? AND ? "
            "ORDER BY ended DESC LIMIT 6", bounds,
        )
        return {
            "screen": screen["summary"] if screen else None,
            "devices": {row["device"]: json.loads(row["summary"]) for row in devices if row["summary"]},
            "room": [{
                "started": row["started"], "speech": (row["transcript"] or "")[:300],
                "sounds": json.loads(row["sounds"] or "[]")[:8],
                "speaker_profile": json.loads(row["audio_context"] or "null"),
                "playback": json.loads(row["device_context"] or "null"),
                "inferred": row["title"] or row["category"],
            } for row in clips],
            "previous": [dict(row) for row in prior],
        }


def _observation(item):
    if not isinstance(item, dict) or item.get("category") not in CLASSIFIER_CATEGORIES:
        raise ValueError("Choose a recognized category.")
    category = item["category"]
    title = safe_line(item.get("title"), 60) if category == "other" else TITLES[category]
    detail = safe_line(item.get("detail"), 320)
    confidence = item.get("confidence", "possible")
    if not title or not detail or confidence not in ("possible", "likely", "observed"):
        raise ValueError("Incomplete observation.")
    return category, title, detail, "Unclear" if category == "unknown" else confidence.capitalize()


def record_camera(store, *, identifier, device, observed, seconds, activities, source=""):
    if device not in ("mac", "iphone", "server") or not observed.tzinfo or not 0.01 <= seconds <= 65:
        raise ValueError("Invalid camera observation window.")
    if not isinstance(activities, list) or len(activities) > 6:
        raise ValueError("Expected up to six camera observations.")
    rows = [_observation(item) for item in activities]
    if not rows:
        rows.append(("unknown", TITLES["unknown"], "", "Unclear"))
    return save_samples(store, identifier, device, source, "Camera", observed, seconds, rows)


def save_samples(store, identifier, device, source, basis, observed, seconds, rows, *, screen=None):
    start, end = time_key(observed - timedelta(seconds=seconds)), time_key(observed)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not enabled(db, "activities"):
            return False
        if screen is not None and not db.execute(
            "SELECT 1 FROM activity_screen_samples WHERE observed=? AND summary=?", (end, screen)
        ).fetchone():
            return False
        marker = db.execute("INSERT OR IGNORE INTO activity_received VALUES(?,?)", (identifier, end))
        if not marker.rowcount:
            return False
        for index, row in enumerate(rows):
            key = str(uuid5(NAMESPACE_URL, f"nex:activity:{identifier}:{index}"))
            db.execute("INSERT INTO activity_samples VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                       (key, device, source[:128], basis, start, end, *row))
        if rows:
            schedule_recordings(db, [{"started": start, "duration": seconds, "time_zone": "UTC"}])
    return True


def samples(store, bounds, *, exclude=None, as_of=None):
    lower, upper = bounds
    limit = datetime.fromisoformat(upper) + timedelta(seconds=65)
    latest = min(as_of, limit) if as_of else limit
    with store.connect() as db:
        if not enabled(db, "activities"):
            return
        rows = db.execute(
            """SELECT * FROM activity_samples WHERE ended>? AND ended<=? AND started<?
               AND id<>? ORDER BY started,id""",
            (lower, time_key(latest), upper, exclude or ""),
        )
        for row in rows:
            item = dict(row)
            item["started"], item["ended"] = max(lower, row["started"]), min(upper, row["ended"])
            item["track"] = item.pop("source")
            item["sounds"] = []
            yield item
