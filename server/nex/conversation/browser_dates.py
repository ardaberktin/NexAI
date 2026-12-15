"""Calendar landmarks for resolving relative ranges from the original device clock."""

from datetime import datetime, timedelta


def calendar_context(local_time):
    today = datetime.fromisoformat(local_time).date()
    monday = today - timedelta(days=today.weekday())
    return {
        "today": today.isoformat(),
        "tomorrow": (today + timedelta(days=1)).isoformat(),
        "this_monday": monday.isoformat(),
        "next_monday": (monday + timedelta(days=7)).isoformat(),
        "next_sunday": (monday + timedelta(days=13)).isoformat(),
        "following_monday": (monday + timedelta(days=14)).isoformat(),
    }
