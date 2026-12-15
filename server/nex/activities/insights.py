"""Unions of observed time, local calendar comparisons and bounded private context."""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta

from ..recall_dates import time_key, time_zone
from ..workspace_features import enabled, require
from .recognition import TITLES
from .timeline import timeline


def _span(db, bounds, *, as_of=None):
    lower, upper = map(datetime.fromisoformat, bounds)
    rows = db.execute(
        """SELECT a.started,r.duration,NULL AS ended,a.category,a.title
           FROM recordings r JOIN activity_clips a ON r.id=a.recording_id
           WHERE r.started>=? AND r.started<? AND a.category IS NOT NULL
           UNION ALL SELECT started,NULL,ended,category,title FROM activity_samples
           WHERE ended>? AND ended<=? AND started<? ORDER BY started""",
        (time_key(lower - timedelta(seconds=65)), bounds[1], bounds[0],
         time_key(upper + timedelta(seconds=65)), bounds[1]),
    )
    for row in rows:
        start = datetime.fromisoformat(row["started"])
        end = datetime.fromisoformat(row["ended"]) if row["ended"] else start + timedelta(seconds=row["duration"])
        if end > lower and (as_of is None or end <= as_of):
            title = TITLES.get(row["category"]) if row["category"] != "other" else row["title"]
            yield title or "Activity", max(lower, start), min(upper, end)


def durations(intervals):
    """A minute on two simultaneous cameras is one minute. Distinct activities may overlap."""
    seen, totals = {}, defaultdict(float)
    for title, start, end in intervals:
        for key in (None, title):
            cursor = seen.get(key, start)
            totals[key] += max(0, (end - max(start, cursor)).total_seconds())
            seen[key] = max(cursor, end)
    coverage = totals.pop(None, 0)
    return round(coverage), {title: round(seconds) for title, seconds in totals.items()}


def habits(db, bounds, limit=200):
    return [dict(row) for row in db.execute(
        "SELECT * FROM activity_habits WHERE started>=? AND started<? ORDER BY started DESC LIMIT ?",
        (*bounds, limit),
    )]


def confirmed_passages(store, bounds, zone, *, source=None, limit=100):
    with store.connect() as db:
        if not enabled(db, "activities"):
            return []
        items = habits(db, bounds, limit)
    result = []
    for item in items:
        if source and source != item["id"]:
            continue
        stamp = datetime.fromisoformat(item["started"]).astimezone(zone)
        detail = item["detail"]
        if item["food"]:
            detail += f" {item['food']} ({item['grams']:g} g, estimated {item['kcal']:g} kcal)"
        result.append({"id": item["id"], "started": item["started"], "kind": "confirmed_habit",
                       "text": f"{stamp:%Y-%m-%d %H:%M %Z} · Confirmed {item['title']}. {detail}".strip()})
    return result


def dashboard(store, context, days):
    if days not in (1, 7):
        raise ValueError("Select a day or a week.")
    zone = time_zone(context.zone)
    after = datetime.combine(datetime.fromisoformat(context.day).date(), time(), zone) + timedelta(days=1)
    start = after - timedelta(days=days)
    bounds = time_key(start), time_key(after)
    prior = time_key(start - timedelta(days=days)), time_key(start)
    with store.connect() as db:
        db.execute("BEGIN")
        require(db, "activities")
        coverage, current = durations(_span(db, bounds))
        previous, earlier = durations(_span(db, prior))
        entries = habits(db, bounds)
    titles = sorted(current.keys() | earlier.keys(), key=lambda key: (-current.get(key, 0), key))
    return {
        "coverage": coverage, "previous": previous, "habits": entries,
        "totals": [{"title": title, "seconds": current.get(title, 0), "previous": earlier.get(title, 0)}
                   for title in titles],
    }


def private_context(store, zone, at=None):
    """For the dedicated local conversation and coaching models, without tool permissions."""
    at = at or datetime.now(UTC)
    tz = time_zone(zone)
    bounds = (time_key(at - timedelta(hours=12)), time_key(at))
    with store.connect() as db:
        db.execute("BEGIN")
        if not enabled(db, "activities"):
            return {}
        coverage, totals = durations(_span(db, bounds, as_of=at))
        previous = db.execute("SELECT last_delivery,last_text,revision FROM activity_policy").fetchone()
        revision = previous["revision"]
    periods = timeline(store, (time_key(at - timedelta(minutes=15)), time_key(at)), as_of=at)["items"]
    recent = sorted(periods, key=lambda item: item["ended"], reverse=True)[:10]
    observations = [{**{k: p[k] for k in ("title", "basis", "confidence")},
                     "started": p["started"], "ended": p["ended"], "evidence": p["detail"][:180]} for p in recent]
    context = {
        "local_time": at.astimezone(tz).isoformat(timespec="seconds"),
        "observed_seconds_last_12h": coverage,
        "estimated_seconds_per_activity_last_12h": dict(sorted(totals.items(), key=lambda x: -x[1])[:15]),
        "recent_observations": observations,
        "confirmed_habits": [p["text"] for p in confirmed_passages(store, bounds, tz, limit=8)],
    }
    if previous["last_text"] and bounds[0] <= previous["last_delivery"] <= bounds[1]:
        context["last_check_in"] = {"time": previous["last_delivery"], "message": previous["last_text"]}
    with store.connect() as db:
        if not enabled(db, "activities") or revision != db.execute("SELECT revision FROM activity_policy").fetchone()[0]:
            return {}
    return context
