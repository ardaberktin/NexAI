"""Read the latest activity on each independent track in the caller's transaction."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from sqlite3 import Connection

from ..recall_dates import time_key
from ..workspace_features import enabled
from .recognition import TITLES
from .schema import interval
from .timeline import BASIS_NAMES, confidence

FRESH = timedelta(seconds=95)
MAX_CLIP = timedelta(seconds=65)
MAX_OBSERVATIONS = 10


@dataclass(frozen=True)
class Situation:
    key: str
    observed: str
    observations: list[dict[str, str]]


def _observation(row, ended, basis, certainty):
    category = row["category"]
    # Hearing nearby speech alone does not identify the owner's activity.
    if category in ("unknown", "speech"):
        certainty = "Unclear"
    return {
        "device": row["device"], "basis": basis, "category": category,
        "title": row["title"] or TITLES[category], "confidence": certainty,
        "started": row["started"], "ended": ended, "evidence": (row["detail"] or "")[:180],
    }


def _fresh(db, at):
    lower, upper = time_key(at - FRESH), time_key(at)
    samples = db.execute(
        """SELECT device,source,basis,started,ended,category,title,detail,confidence
           FROM activity_samples WHERE ended BETWEEN ? AND ?""", (lower, upper),
    )
    for row in samples:
        track = row["device"], row["basis"], row["source"]
        yield track, _observation(row, row["ended"], row["basis"], row["confidence"])

    # Limit the indexed start range, then check the actual end including clips crossing the cutoff.
    clips = db.execute(
        """SELECT r.device,r.duration,a.started,a.category,a.basis,a.title,a.detail
           FROM activity_clips a JOIN recordings r ON r.id=a.recording_id
           WHERE a.started BETWEEN ? AND ? AND a.category IS NOT NULL""",
        (time_key(at - FRESH - MAX_CLIP), upper),
    )
    for row in clips:
        _, end = interval(row)
        ended = time_key(end)
        if lower <= ended <= upper:
            # A microphone can change evidence basis. Corrections are samples on this same track.
            track = row["device"], "Recording", ""
            basis = row["basis"]
            yield track, _observation(row, ended, BASIS_NAMES[basis], confidence(row["category"], basis))


def _latest(db, at):
    newest, groups = {}, {}
    for track, item in _fresh(db, at):
        ended = item["ended"]
        if track not in newest or ended > newest[track]:
            newest[track] = ended
            groups[track] = {}
        elif ended < newest[track]:
            continue
        # One capture may report multiple concurrent activities, or repeat a classification.
        title = " ".join(item["title"].casefold().split())
        identity = (*track, item["basis"], item["category"], title, item["confidence"])
        groups[track][identity] = item
    return {key: item for group in groups.values() for key, item in group.items()}


def current(db: Connection, at: datetime) -> Situation | None:
    if not enabled(db, "activities"):
        return None
    latest = _latest(db, at.astimezone(UTC))
    observations = sorted(latest.values(), key=lambda item: item["ended"], reverse=True)
    clear = next((item for item in observations if item["confidence"] != "Unclear"), None)
    if clear is None:
        return None
    # Include all tracks in the digest, regardless of ordering or the model's evidence budget.
    key = hashlib.sha256(json.dumps(sorted(latest)).encode()).hexdigest()
    prompt = observations[:MAX_OBSERVATIONS]
    if clear not in prompt:
        prompt[-1] = clear
    return Situation(key, clear["ended"], prompt)
