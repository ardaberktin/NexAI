"""Calendar landmarks for resolving relative ranges from the original device clock."""

from datetime import date, datetime, timedelta

from ..calendar_dates import date_mentions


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


def consistent_dates(request, checkin, checkout):
    """Validate the proposed window against explicit calendar dates without choosing a period."""
    start, end = date.fromisoformat(checkin), date.fromisoformat(checkout)
    for year, month, day in date_mentions(request):
        for y in range(start.year, end.year + 1):
            try:
                if start <= date(year or y, month, day) <= end:
                    break
            except ValueError:
                continue
        else:
            return False
    return True
