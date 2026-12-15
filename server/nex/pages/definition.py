"""Validate the data contract shared by generated and hand-written Pages."""

import json
import re
from datetime import date

from ..accounts.write_tools import ACTIONS
from ..goal_schedule import FREQUENCIES
from ..mcp.tool import is_alias
from ..recall_dates import time_zone
from ..tool_dates import RELATIVE_DAY

KIB = 1024
MAX_STATE = 256 * KIB
MAX_DATA = 2048 * KIB
MAX_SOURCE = 128 * KIB
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
WRITE_TOOLS = {entry.tool.name: alias for alias, entry in ACTIONS.items()}
FIELDS = {"title", "icon", "html", "css", "javascript", "bindings_json", "actions_json",
          "frequency_minutes", "time_zone"}
SOURCES = {
    "daybook": "Conversations with id, started, ended, count, preview and device. Also dataset.briefing.",
    "activities": "Periods with id, started, ended, category, title, confidence, count and detail.",
    "memory": "Active facts with id, display_key, category, content, updated. Explicit file returns one content row.",
    "archive": "Authorized recordings and main dialogue with id, kind, started, text.",
    "goals": "Saved goals with id, title, prompt, status, next_run, latest.",
    "files": "Workspace files with id, title, kind, date, text when available. No binary downloads.",
    "feed": "Saved news edition with title, summary, source, url and published.",
    "weather": "Weather intervals with hours_covered, low_celsius, high_celsius and prevailing_conditions.",
    "web": "Public research or dated news with title, url, excerpt and number. Cite the exact sources.",
    "gmail": "Inbox results with subject, sender, sent_at, preview, body. Supports unread and priority.",
    "calendar": "Google Calendar with title, start, end, calendar and location.",
    "agenda": "Combined agenda with title, time, time_kind and source.",
    "ticktick": "TickTick tasks with title, priority and due.",
}


def encode(value):
    try:
        result = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        result.encode()
        return result
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Use valid, finite JSON values.") from None


def decode(raw, maximum):
    if not isinstance(raw, str) or len(raw.encode()) > maximum:
        raise ValueError(f"Expected JSON of at most {maximum} bytes.")
    try:
        value = json.loads(raw)
        if len(encode(value).encode()) > maximum:
            raise ValueError
        return value
    except (RecursionError, ValueError):
        raise ValueError("Use valid, finite JSON values.") from None


def text(value, field, limit):
    if not isinstance(value, str) or "\0" in value or len(value.encode()) > limit:
        raise ValueError(f"Use up to {limit} bytes for {field}.")
    return value


def _check_binding(item):
    source = item.get("source")
    if not isinstance(source, str) or (source not in SOURCES and not is_alias(source)):
        raise ValueError("Choose an existing Page data source.")
    fields = {"id", "source", "offset", "limit"}
    if is_alias(source):
        fields.add("arguments")
        if not isinstance(item.get("arguments", {}), dict) or len(encode(item.get("arguments", {})).encode()) > 16000:
            raise ValueError("Provide a bounded object for connected source arguments.")
    else:
        fields.add("query")
        text(item.get("query", ""), "source query", 1000)
    if source in {"web", "daybook", "activities", "archive", "calendar", "ticktick", "agenda", "feed"}:
        fields.add("date")
        day = item.get("date", "today")
        if not isinstance(day, str) or (day not in RELATIVE_DAY and date.fromisoformat(day).isoformat() != day):
            raise ValueError("Choose a relative day or YYYY-MM-DD.")
    if source == "memory":
        fields.add("file")
        if item.get("file", "memory") not in ("memory", "now", "soul"):
            raise ValueError("Choose memory, now or soul.")
    if source == "gmail":
        fields.update(("priority", "unread"))
        if any(type(item.get(flag, False)) is not bool for flag in ("priority", "unread")):
            raise ValueError("Use true or false for mail filters.")
    if item.keys() - fields:
        raise ValueError(f"Unsupported fields for {source}.")
    for field, low, high in (("offset", 0, 100000), ("limit", 1, 200)):
        if field in item and (type(item[field]) is not int or not low <= item[field] <= high):
            raise ValueError(f"Choose {field} from {low} to {high}.")


def declarations(raw, *, actions=False):
    items = decode(raw, 32 * KIB)
    if not isinstance(items, list) or len(items) > 12:
        raise ValueError("Provide an array of at most 12 declarations.")
    seen = set()
    for item in items:
        key = item.get("id") if isinstance(item, dict) else None
        if not isinstance(key, str) or not NAME.fullmatch(key) or key in seen:
            raise ValueError("Use unique IDs with a lowercase letter followed by up to 39 letters, digits or underscores.")
        seen.add(key)
        if actions:
            tool = item.get("tool")
            if (set(item) != {"id", "tool"} or not isinstance(tool, str)
                    or (tool not in WRITE_TOOLS and not is_alias(tool))):
                raise ValueError(
                    "A Page action needs only id and tool for a connected write. "
                    "For local controls, omit the action and use nex.saveState in JavaScript."
                )
        else:
            _check_binding(item)
    return items


def validate(document):
    if not isinstance(document, dict) or document.keys() - FIELDS:
        raise ValueError("Provide only the fields of a Page document.")
    title = text(document.get("title"), "title", 400).strip()
    icon = document.get("icon", "doc")
    if not 1 <= len(title) <= 100 or not title.isprintable():
        raise ValueError("Give the Page a title of 1–100 printable characters.")
    if not isinstance(icon, str) or not re.fullmatch(r"[a-zA-Z0-9.\-]{1,64}", icon):
        raise ValueError("Choose an SF Symbol for the Page icon.")
    frequency = document.get("frequency_minutes", 0)
    if type(frequency) is not int or frequency not in FREQUENCIES:
        raise ValueError("Choose a supported refresh frequency.")
    zone = time_zone(document.get("time_zone", "UTC")).key
    sources = {key: text(document.get(key, ""), key, MAX_SOURCE) for key in ("html", "css", "javascript")}
    return dict(sources, title=title, icon=icon, time_zone=zone, frequency_minutes=frequency,
                bindings_json=encode(declarations(document.get("bindings_json", "[]"))),
                actions_json=encode(declarations(document.get("actions_json", "[]"), actions=True)))
