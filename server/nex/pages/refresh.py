"""Durable, coalesced read jobs. Never hold a SQLite writer while waiting for a provider."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..goal_schedule import following_run
from ..recall_dates import time_key
from ..workspace_features import FeatureDisabled, enabled, revision
from .definition import MAX_DATA, encode
from .sources import Read, fetch


def _unavailable(previous=None):
    if previous and previous.get("updated"):
        return previous | {"status": "stale", "complete": False}
    return {"items": [], "sources": [], "total": None, "offset": 0, "complete": False,
            "updated": None, "has_more": False, "status": "unavailable"}


def _bounded(result, budget):
    if result.get("pending") or result.get("unavailable_sources"):
        result.update(status="partial", complete=False)
    if len(encode(result).encode()) <= budget:
        return result
    # Retain a usable prefix and a continuation offset even for large records.
    rows, references = result["items"], result["sources"]
    result.update(status="partial", complete=False, has_more=True)
    low, high = 0, len(rows)
    while low < high:
        count = (low + high + 1) // 2
        result.update(items=rows[:count], sources=references[:count])
        if len(encode(result).encode()) <= budget:
            low = count
        else:
            high = count - 1
    if not low:
        raise ValueError("The source exceeds its snapshot budget.")
    return result | {"items": rows[:low], "sources": references[:low]}


def _current(db, job):
    return (revision(db, "pages") == job["epoch"]
            and (not job["scheduled"] or revision(db, "goals") == job["goals"])
            and db.execute("SELECT 1 FROM pages WHERE id=? AND revision=? AND refresh_id=?",
                           (job["id"], job["revision"], job["refresh_id"])).fetchone())


class PageRefresh:
    def __init__(self, store, generate):
        self.store = store
        self.generate = generate

    def _claim(self, anchor):
        now = time_key(anchor)
        with self.store.connect() as db:
            if not enabled(db, "pages"):
                return None
            due = """SELECT id FROM pages WHERE (lease_until IS NULL OR lease_until<=?)
                     AND (requested IS NOT NULL OR (next_run<=? AND ?))
                     ORDER BY coalesce(requested,next_run),id LIMIT 1"""
            if not db.execute(due, (now, now, enabled(db, "goals"))).fetchone():
                return None
            db.execute("BEGIN IMMEDIATE")
            epoch, goals = revision(db, "pages"), revision(db, "goals")
            row = db.execute(
                f"SELECT id,revision,document,snapshot,scheduled_at,requested,refreshed FROM pages WHERE id=({due})",
                (now, now, goals is not None),
            ).fetchone()
            if not row or epoch is None:
                return None
            token = str(uuid4())
            until = time_key(anchor + timedelta(minutes=15))
            db.execute("UPDATE pages SET refresh_id=?,lease_until=?,version=version+1 WHERE id=?",
                       (token, until, row["id"]))
            return dict(row, refresh_id=token, epoch=epoch, goals=goals, scheduled=row["requested"] is None)

    def run(self, anchor=None):
        anchor = anchor or datetime.now(UTC)
        if not (job := self._claim(anchor)):
            return False
        # A save can commit between sampling the clock and claiming its initial refresh.
        # A pre-save timestamp would make following_run schedule the initial refresh again.
        if job["requested"]:
            anchor = max(anchor, datetime.fromisoformat(job["requested"]))
        doc = json.loads(job["document"])
        bindings = json.loads(doc["bindings_json"])
        previous = json.loads(job["snapshot"])
        result = {}
        budget = (MAX_DATA - 1024) // max(1, len(bindings))
        for binding in bindings:
            with self.store.connect() as db:
                if not _current(db, job):
                    return False
            key = binding["id"]
            read = Read(self.store, binding, doc["time_zone"], anchor, self.generate, job["scheduled"])
            try:
                result[key] = _bounded(fetch(read), budget)
            except FeatureDisabled:
                result[key] = _unavailable()
            except Exception:  # noqa: BLE001 - isolate each reader, never publish provider diagnostics or credentials.
                result[key] = _unavailable(previous.get(key))
        return self._publish(job, anchor, doc, result)

    def _publish(self, job, anchor, doc, result):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not _current(db, job):
                return False
            succeeded = any(data["status"] in ("ok", "partial") for data in result.values())
            due = following_run(job["scheduled_at"], doc["frequency_minutes"], doc["time_zone"], anchor)
            db.execute(
                """UPDATE pages SET snapshot=?,refreshed=?,version=version+1,data_revision=data_revision+1,
                   next_run=?,refresh_id=NULL,requested=NULL,lease_until=NULL WHERE id=?""",
                (encode(result), time_key(anchor) if succeeded else job["refreshed"], due, job["id"]),
            )
        return True
