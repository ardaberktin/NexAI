"""Bound fresh observations for display and authorized model use."""

from datetime import UTC, datetime

from ..recall_dates import time_key
from ..workspace_features import require, revision
from .recall import FRESH, recent_periods

MAX_OBSERVATIONS = 8


def current_snapshot(store, at=None):
    anchor = at or datetime.now(UTC)
    fields = ("started", "ended", "device", "category", "title", "confidence")
    items = []
    for period in recent_periods(store, anchor, None):
        item = {key: period[key] for key in fields}
        if "track" in period:
            item["sensor"] = period["id"]
        if item["category"] == "speech" or (item["category"] == "unknown" and period["sounds"]):
            # Give Chat a display category for audible evidence with no identified activity.
            item["category"] = "sound"
        items.append(item)
    return {"items": items, "as_of": time_key(anchor), "fresh_for": int(FRESH.total_seconds())}


def _ordered(periods):
    """Represent every modality before using the remaining budget on concurrent activities."""
    groups, additional = {}, []
    for period in sorted(periods, key=lambda item: item["ended"], reverse=True):
        source = period["basis"] if "track" in period else "Recording"
        if source in groups:
            additional.append(period)
        else:
            groups[source] = period
    return [*groups.values(), *additional][:MAX_OBSERVATIONS]


def _observation(period, at):
    item = {key: period[key] for key in ("device", "basis", "category", "confidence", "title")}
    item["seconds_before_request"] = round((at - datetime.fromisoformat(period["ended"])).total_seconds(), 1)
    if detail := period["detail"]:
        item["text"] = detail[:240]
    if sounds := period["sounds"]:
        item["sounds"] = sounds[:6]
    return item


def _camera_modes(store, at):
    """A recording lease is evidence of capture authorization only, never a visual observation."""
    stamp = at.timestamp()
    with store.connect() as db:
        require(db, "activities")
        rows = db.execute(
            """SELECT DISTINCT mode FROM camera_sessions WHERE epoch=? AND started<=? AND expires>?
               AND (stopped IS NULL OR stopped>?) ORDER BY mode""",
            (revision(db, "activities"), stamp, stamp, stamp),
        )
        return [row["mode"] for row in rows]


def current_evidence(store, at, *, exclude=None, category=None):
    periods = recent_periods(store, at, exclude)
    observer = getattr(store, "camera_observer", None)
    modes = _camera_modes(store, at)

    def hand_observations():
        if observer and modes and category in (None, "other"):
            return observer.recent_motion(at)[:2]
        return []

    motion = hand_observations()
    recent_scene = any(
        period["basis"] == "Camera" and period["category"] != "unknown"
        and (at - datetime.fromisoformat(period["ended"])).total_seconds() < 5 for period in periods
    )
    pending = False
    if observer and not motion and not recent_scene:
        # Join only an already-authorized capture made before the question.
        pending = observer.wait_for_sample(at, timeout=3)
        periods = recent_periods(store, at, exclude)
        motion = hand_observations()
    if category:
        periods = [period for period in periods if period["category"] == category]
    selected = _ordered(periods)[:MAX_OBSERVATIONS - len(motion)]
    data = {
        "mode": "current",
        "status": "ok" if selected or motion else "no_recent_observation",
        "observations": [*motion, *(_observation(period, at) for period in selected)],
    }
    if pending and modes:
        data["camera_analysis"] = "pending"
    if modes and not any(item["basis"] == "Camera" for item in data["observations"]):
        data["camera_modes_at_request"] = modes
    if category:
        data["category_filter"] = category
    return data, [period["id"] for period in selected]
