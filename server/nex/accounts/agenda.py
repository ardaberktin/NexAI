"""Compose a dated agenda from independently available, read-only sources."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from ..recall_dates import time_key
from ..tool_dates import local_bounds
from ..workspace_features import enabled
from .agenda_timing import deadline_overlaps
from .intent import AccountIntent, date_window
from .read import prepare_account


def display_time(stamp, first_day):
    when = stamp.removeprefix(first_day).strip()
    return "all day" if when == "(all day)" else when


def agenda_evidence(store, query, zone, reference, *, limit=12, selection=None, exclude_goal=None):
    start, end = local_bounds(selection, zone) if selection else date_window(query, zone, reference)
    with store.connect() as db:
        scheduled = db.execute(
            """SELECT title,scheduled_at FROM goals WHERE interval_minutes=0 AND status='active'
               AND scheduled_at>=? AND scheduled_at<? AND id IS NOT ? ORDER BY scheduled_at, id LIMIT 20""",
            (time_key(start), time_key(end), exclude_goal),
        ).fetchall() if enabled(db, "goals") else []
    items = [(datetime.fromisoformat(row["scheduled_at"]).astimezone(start.tzinfo).strftime("%Y-%m-%d %H:%M"),
              "Nex goal", row["title"], "scheduled", "") for row in scheduled]
    unavailable = []
    unavailable_sources = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(prepare_account, store.root, AccountIntent(provider, False, date_selection=selection),
                             query, zone, reference)
                 for provider in ("calendar", "ticktick")]
        for provider, call in zip(("calendar", "ticktick"), calls, strict=True):
            label, rows, status = call.result()
            if status and not status.startswith("I found no matching items"):
                unavailable.append(status)
                unavailable_sources.append(provider)
            for row in rows:
                kind = "due" if row.get("due") else "start"
                items.append((row.get(kind) or "", label, row["title"], kind, row.get("end") or ""))
    date = start.strftime("%A, %B %d").replace(" 0", " ")
    last_day = end.date() - timedelta(days=1)
    if last_day > start.date():
        date += " through " + last_day.strftime("%A, %B %d").replace(" 0", " ")
    if len(unavailable) == 2 and all(message.startswith("Connect ") for message in unavailable):
        unavailable = ["Connect Google Calendar and TickTick in Settings to include events and tasks."]
    rows, events, tasks = [], [], []
    first_day = start.date().isoformat()
    for stamp, label, title, kind, end_stamp in sorted(items)[:limit]:
        item = {"time": display_time(stamp, first_day), "time_kind": kind, "source": label, "title": title}
        if end_stamp:
            item["end"] = display_time(end_stamp, first_day)
            if kind == "start":
                events.append({"title": title, "start": stamp, "end": end_stamp})
        if kind == "due":
            tasks.append({"title": title, "due": stamp})
        rows.append(item)
    result = {"date": date, "items": rows, "more": max(0, len(items) - limit), "unavailable": unavailable,
              "unavailable_sources": unavailable_sources}
    if overlaps := deadline_overlaps(events, tasks):
        result["deadline_overlaps"] = overlaps
    return result
