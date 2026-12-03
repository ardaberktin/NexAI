"""Compare the local, minute-precision times supplied by calendar and task providers."""

from datetime import datetime


def timed(stamp):
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.strptime(stamp, "%Y-%m-%d %H:%M")
    except ValueError:
        # Date-only and all-day items do not supply a clock time.
        return None


def deadline_overlaps(events, tasks):
    if not isinstance(events, list) or not isinstance(tasks, list):
        return []
    meetings = []
    for event in events:
        start, end = timed(event.get("start")), timed(event.get("end"))
        if start and end and start < end:
            meetings.append((start, end, event))
    overlaps = []
    for task in tasks:
        due = timed(task.get("due"))
        if due is None:
            continue
        during = [{"title": event["title"], "start": event["start"], "end": event["end"]}
                  for start, end, event in meetings if start <= due < end]
        if during:
            overlaps.append({"task": task["title"], "due": task["due"], "meetings_in_progress_at_deadline": during})
    return overlaps
