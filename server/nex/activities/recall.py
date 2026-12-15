"""Choose bounded activity evidence for ordinary conversation and explicit recall."""

import re
from datetime import UTC, datetime, time, timedelta

from ..conversation_intent import words
from ..recall_dates import recall_dates, time_key, time_zone
from ..store import normalized, query_terms
from ..tool_dates import clock_bounds, date_selection, local_bounds
from ..workspace_features import is_enabled
from .insights import confirmed_passages, durations
from .observations import samples
from .timeline import activity_passage, clipped_rows, public_clip, timeline

ACTION = (r"(?:doing|do|done|watch(?:ing|ed)?|play(?:ing|ed)?|scroll(?:ing|ed)?|us(?:e|ing|ed)|"
          r"listen(?:ing|ed)?|work(?:ing|ed)? on|spend(?:ing)?|spent|on (?:my |the )?"
          r"(?:phone|ps5|playstation|tiktok|instagram|computer))")
PERSONAL_ACTIVITY = re.compile(
    rf"\b(?:am|was|were|did|have|had|are) (?:i|we) (?:been |just |last |currently |still |actually )?{ACTION}\b|"
    rf"\b(?:what|when|which|how long|how much time|whether)\b.{{0,48}}\b(?:i|we) "
    rf"(?:(?:have been |was |were |am |usually ){ACTION}|watched|played|used|spent|did)\b|"
    r"\b(?:my activities|my activity|my screen time|my day look like|how i spent my|what i got up to|"
    r"ne yapiyorum|ne yapiyordum|ne yaptim|ne izliyordum|ne oynuyordum)\b"
)
PAST = re.compile(r"\b(?:did|was|were|had|have|earlier|before|last|ago|history|spent|yaptim|yapiyordum)\b")
FRESH = timedelta(seconds=90)
AT_TIME = re.compile(r"\bat (\d{1,2})(?::([0-5]\d))?\s*(am|pm)\b|\bat ([01]?\d|2[0-3]):([0-5]\d)\b")
TOPICS = {"tiktok": "tiktok", "instagram": "instagram", "ps5": "ps5", "playstation": "ps5",
          "movie": "movie", "show": "show", "phone": "phone", "game": "gaming", "music": "music"}
CURRENT_QUESTION = re.compile(
    r"(?:(?:hey )?nex )?(?:what (?:am i|are we)|(?:can you tell what|what do you think) "
    r"(?:i am|i m|we are|we re)) (?:currently )?doing(?: (?:right )?now| at the moment)?(?: nex)?"
)


def current_question(query):
    return bool(CURRENT_QUESTION.fullmatch(words(query)))


def activity_question(query):
    return current_question(query) or bool(PERSONAL_ACTIVITY.search(normalized(query)))


def _recent_samples(store, anchor, exclude):
    # Keep each source ID and its evidence together. The history timeline folds
    # adjacent clips and may retain the first clip's sounds across that span.
    bounds = time_key(anchor - FRESH), time_key(anchor)
    for row, start, end in clipped_rows(store, bounds, exclude, anchor):
        if row["category"] is None:
            if row["sounds"] is None:
                continue
            # A new transcript can invalidate a label before reclassification finishes.
            row = dict(row, category="unknown", basis="sound", title=None, detail="")
        yield public_clip(row, time_key(start), time_key(end))
    yield from samples(store, bounds, exclude=exclude, as_of=anchor)


def recent_periods(store, anchor, exclude):
    # Each microphone is one stream. Cameras can see multiple simultaneous activities.
    latest = {}
    for item in _recent_samples(store, anchor, exclude):
        # Owner corrections of microphone clips are stored as samples on the same track.
        key = item["device"], item.get("basis") if "track" in item else "Recording", item.get("track", "")
        group = latest.setdefault(key, [])
        if not group or item["ended"] > group[0]["ended"]:
            latest[key] = [item]
        elif item["ended"] == group[0]["ended"]:
            group.append(item)
    return [item for group in latest.values() for item in group]


def evidence_for_periods(periods, query, zone, limit=5):
    terms = query_terms(query)

    def rank(period):
        title = normalized(period["title"] + " " + period["category"])
        detail = normalized(period["detail"])
        return (sum(2 * (term in title) + (term in detail) for term in terms),
                period["category"] != "unknown", period["ended"])

    chosen = sorted(periods, key=rank, reverse=True)[:limit]
    return [activity_passage(period, zone) for period in sorted(chosen, key=lambda p: p["started"])]


def historical_window(store, query, anchor):
    topic = next((category for word, category in TOPICS.items() if re.search(rf"\b{word}\b", query)), None)
    if topic and "last" in query:
        with store.connect() as db:
            row = db.execute("SELECT started FROM activity_clips WHERE category=? AND started<? "
                             "ORDER BY started DESC LIMIT 1", (topic, time_key(anchor))).fetchone()
        if row:
            last = datetime.fromisoformat(row["started"])
            return time_key(last - timedelta(minutes=20)), time_key(min(last + timedelta(seconds=65), anchor))
    return time_key(anchor - timedelta(days=1)), time_key(anchor)


def selected_activity(store, tool, zone, anchor, exclude):
    mode = tool.get("mode", "range" if tool.get("date") or date_selection(tool) else "current")
    category = tool.get("category")
    query = tool.get("query", "")
    tz = time_zone(zone)
    if mode == "current":
        periods = recent_periods(store, anchor, exclude)
    else:
        selection = date_selection(tool)
        if selection is None and tool.get("date"):
            selection = date_selection({"start_date": tool["date"]})
        bounds = clock_bounds(tool, zone) or (local_bounds(selection, zone) if selection else None)
        if bounds is None and mode == "latest" and category:
            with store.connect() as db:
                row = db.execute(
                    "SELECT started FROM activity_clips WHERE category=? AND started<? AND recording_id<>? "
                    "UNION ALL SELECT started FROM activity_samples WHERE category=? AND ended<=? AND id<>? "
                    "ORDER BY started DESC LIMIT 1", (category, time_key(anchor), exclude or "") * 2,
                ).fetchone()
            if row is None:
                return []
            last = datetime.fromisoformat(row["started"])
            bounds = last - timedelta(minutes=20), last + timedelta(seconds=65)
        start, end = bounds or (anchor - timedelta(days=1), anchor)
        if start >= anchor:
            return []
        window = time_key(start), time_key(min(end, anchor))
        periods = timeline(store, window, exclude=exclude, as_of=anchor)["items"]
    if category:
        periods = [period for period in periods if period["category"] == category]
    if mode == "current":
        return evidence_for_periods(periods, query, tz)
    entries = confirmed_passages(store, window, tz, limit=3) if not category else []
    if mode == "latest":
        latest = max(periods, key=lambda period: period["ended"], default=None)
        if entries and (not latest or entries[0]["started"] > latest["ended"]):
            return entries[:1]
        return [activity_passage(latest, tz)] if latest else []
    _, totals = durations((p["title"], datetime.fromisoformat(p["started"]), datetime.fromisoformat(p["ended"]))
                          for p in periods)
    selected = evidence_for_periods(periods, query, tz, limit=5)
    titles = {p["id"]: p["title"] for p in periods}
    for item in selected:
        item["text"] += f" Estimated total in requested window: {totals[titles[item['id']]]} seconds across devices."
    return selected + entries


def activity_evidence(store, query, zone, asked_at=None, *, exclude=None, scope=None):
    if not is_enabled(store, "activities"):
        return []
    anchor = asked_at or datetime.now(UTC)
    tz = time_zone(zone)
    explicit = activity_question(query)
    if explicit and scope is None:
        scope = recall_dates(query, zone, anchor)
    clean = normalized(query)
    history = explicit and bool(PAST.search(clean))
    clock = AT_TIME.search(clean) if explicit else None
    if scope:
        bounds = scope.bounds[0], min(scope.bounds[1], time_key(anchor))
    elif explicit and "last night" in clean:
        midnight = datetime.combine(anchor.astimezone(tz).date(), time(), tz)
        bounds = time_key(midnight - timedelta(hours=6)), time_key(min(anchor, midnight + timedelta(hours=5)))
    elif history:
        bounds = historical_window(store, clean, anchor)
    elif not clock:
        return evidence_for_periods(recent_periods(store, anchor, exclude), query, tz)
    if clock:
        if clock[3] and not 1 <= int(clock[1]) <= 12:
            return []
        hour = int(clock[4]) if clock[4] else int(clock[1]) % 12 + (12 if clock[3] == "pm" else 0)
        day = datetime.fromisoformat(scope.local_dates[0]).date() if scope else anchor.astimezone(tz).date()
        at = datetime.combine(day, time(hour, int(clock[2] or clock[5] or 0)), tz)
        if not scope and at > anchor and history:
            at -= timedelta(days=1)
        bounds = time_key(at), time_key(min(at + timedelta(minutes=1), anchor))
    if bounds[0] >= bounds[1]:
        return []
    periods = timeline(store, bounds, exclude=exclude, as_of=anchor)["items"]
    return evidence_for_periods(periods, query, tz)
