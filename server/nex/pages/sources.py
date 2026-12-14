"""Get a page of records directly from existing, authorized workspace readers."""

import json
from dataclasses import dataclass

from ..activities.timeline import timeline
from ..daybook import Daybook, DayContext
from ..personal_files import DEFAULTS, PersonalFiles
from ..recall_dates import time_key
from ..tool_dates import absolute_day
from ..workspace_features import is_enabled, require_enabled
from .definition import encode


@dataclass(frozen=True)
class Read:
    store: object
    binding: dict
    zone: str
    anchor: object
    generate: object
    scheduled: bool

    @property
    def name(self):
        return self.binding["source"]

    @property
    def query(self):
        return self.binding.get("query", "").strip()

    @property
    def day(self):
        return absolute_day(self.binding.get("date", "today"), self.zone, self.anchor)

    @property
    def offset(self):
        return self.binding.get("offset", 0)

    @property
    def limit(self):
        return self.binding.get("limit", 100)

    def dataset(self, rows, *, exhaustive=True, extra=None, sliced=False, total=None):
        """Never turn a provider's top matches into a count of the whole source."""
        if not sliced:
            total = len(rows) if exhaustive else None
            rows = rows[self.offset:]
        selected = rows[:self.limit]
        more = len(rows) > self.limit
        sources = [item.get("url") or item.get("id") for item in selected if isinstance(item, dict)]
        return {"items": selected, "total": total, "offset": self.offset, "has_more": more,
                "sources": [s for s in sources if isinstance(s, str)], "updated": time_key(self.anchor),
                "complete": exhaustive and not more and not self.offset, "status": "ok", **(extra or {})}

    def matching(self, rows):
        if not self.query:
            return rows
        return [row for row in rows if self.query.casefold() in encode(row).casefold()]

    def sql(self, query, args=()):
        with self.store.connect() as db:
            db.execute("BEGIN")
            count = db.execute(f"SELECT count(*) FROM ({query})", args).fetchone()[0]
            rows = db.execute(query + " LIMIT ? OFFSET ?", (*args, self.limit + 1, self.offset))
            return self.dataset([dict(row) for row in rows], sliced=True, total=count)


def journal(read):
    context = DayContext.parse(read.day, read.zone)
    if read.name == "activities":
        result = timeline(read.store, context.bounds)
        return read.dataset(read.matching(result["items"]), extra={"pending": result["pending"]},
                            exhaustive=not result["pending"])
    if read.name == "archive":
        rows = read.store.search(read.query, limit=read.limit + 1, offset=read.offset, evidence_only=True,
                                 bounds=context.bounds if "date" in read.binding else None)
        return read.dataset(rows, sliced=True)
    book = Daybook(read.store)
    recordings = book.recordings(context, pending=True)
    rows = [group.public() for group in book.conversations(context, recordings)]
    pending = sum(row["state"] in ("queued", "processing", "awaiting_transcription") for row in recordings)
    return read.dataset(read.matching(rows), extra={"day": read.day, "briefing": book.briefing(context),
                                                   "pending": pending}, exhaustive=not pending)


def memory(read):
    if "file" in read.binding:
        files = PersonalFiles(read.store.root)
        name = read.binding["file"]
        with files.locked():
            content = files.read(name)["markdown"] if files.path(name).exists() else DEFAULTS[name]
        if name == "now":
            content = files.fresh_context(content, read.anchor)
        return read.dataset([{"content": content}])
    return read.sql(
        "SELECT id,display_key,category,content,updated FROM memory_facts WHERE active=1 "
        "AND (expires_at IS NULL OR expires_at>?) AND instr(lower(display_key||' '||content),lower(?))>0 "
        "ORDER BY updated DESC,id", (time_key(read.anchor), read.query),
    )


def feed(read):
    sql = "SELECT day,stories FROM feed_editions WHERE day" + ("=?" if "date" in read.binding else "<=?")
    with read.store.connect() as db:
        row = db.execute(sql + " ORDER BY day DESC LIMIT 1", (read.day,)).fetchone()
    if not row:
        raise ValueError("No saved edition.")
    return read.dataset(read.matching(json.loads(row["stories"])), extra={"day": row["day"]})


def files(read):
    from ..workspace_content import artifacts

    hidden = {name for name in ("goals", "feed") if not is_enabled(read.store, name)}
    rows = [row for row in artifacts(read.store) if not (
        (row.get("goal_id") and "goals" in hidden) or (row["kind"] == "feed" and "feed" in hidden)
    )]
    return read.dataset(read.matching(rows), exhaustive=False)


def goals(read):
    return read.sql(
        "SELECT id,title,prompt,status,next_run,latest FROM goals "
        "WHERE instr(lower(title||' '||prompt),lower(?))>0 ORDER BY updated DESC,id", (read.query,),
    )


LOCAL = {"daybook": journal, "activities": journal, "archive": journal, "memory": memory,
         "goals": goals, "files": files, "feed": feed}


def fetch(read):
    if read.name in {"daybook", "activities", "goals", "feed"}:
        require_enabled(read.store, read.name)
    if handler := LOCAL.get(read.name):
        return handler(read)
    from .providers import provider_data

    return provider_data(read)
