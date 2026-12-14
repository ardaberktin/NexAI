"""Format bounded read-only account answers with private, ephemeral evidence."""

from ..tool_dates import local_bounds
from .credentials import LABELS, Credentials
from .gmail_watch import detailed_inbox
from .google import calendar_events, gmail_messages
from .health import ReadFailure, checked_read, probe
from .intent import date_window
from .ticktick import ticktick_items


def prepare_account(root, intent, query, zone, reference=None):
    label = LABELS[intent.provider]
    if intent.blocked:
        return label, [], f"{label} read-only access"
    vault = Credentials(root)

    def read():
        if intent.access_check:
            probe(vault, intent.provider)
            access = "read_write" if intent.provider in vault.write_access() else "read_only"
            return [{"account": label, "status": "connected", "access": access}]
        if intent.provider == "gmail":
            return detailed_inbox(vault, intent) if intent.include_body else gmail_messages(vault, intent)
        start, end = (local_bounds(intent.date_selection, zone) if intent.date_selection
                      else date_window(query, zone, reference))
        if intent.provider == "calendar":
            return calendar_events(vault, start, end)
        return ticktick_items(vault, intent, start, end)

    try:
        rows = checked_read(vault, intent.provider, read)
    except ReadFailure as error:
        return label, [], str(error)
    return label, rows, ""
