"""Search filters and plain-text match spans for the unlocked Archive."""

import unicodedata
from datetime import date

from .daybook import DayContext
from .passages import TOKEN
from .store import normalized, search_terms


def archive_results(store, query):
    value = query.get("q", "").strip()[:600]
    kind = query.get("kind") or None
    if kind and kind not in {"recording", "note", "question", "answer", "gap"}:
        raise ValueError("Choose a valid Archive type.")
    bounds = None
    if query.get("day"):
        day = date.fromisoformat(query["day"]).isoformat()
        bounds = DayContext.parse(day, query.get("time_zone", "UTC")).bounds

    items = store.search(value, kind=kind, bounds=bounds)
    terms = tuple(search_terms(value))
    if terms:
        for item in items:
            item["preview"] = match_preview(item["text"], terms)
    return items


def match_preview(text, terms):
    """Start near the first hit so small screens show it even in long transcripts."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    spans = []
    cursor, end = 0, len(text)
    for word in TOKEN.finditer(text):
        if word.start() >= end:
            break
        if not normalized(word.group()).startswith(terms):
            continue
        if not spans:
            cursor = max(0, word.start() - 30)
            end = min(len(text), word.start() + 240)
        prefix = "…" if not spans and cursor else ""
        if cursor < word.start():
            spans.append({"text": prefix + text[cursor:word.start()], "matched": False})
        cursor = min(word.end(), end)
        spans.append({"text": text[word.start():cursor], "matched": True})
    if not spans:
        end = min(len(text), 240)
    if cursor < end or end < len(text):
        spans.append({"text": text[cursor:end] + ("…" if end < len(text) else ""), "matched": False})
    return spans
