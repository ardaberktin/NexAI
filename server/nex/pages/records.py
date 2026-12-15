"""Directory, private document and idempotency projections. No content in receipts."""

import hashlib
import json
from uuid import UUID

from ..workspace_features import enabled, require
from ..workspace_schema import WorkspaceConflict, WorkspaceMissing
from .definition import encode, text

SUMMARY = "id,title,icon,updated,revision,draft_revision,version"
PAGE_SIZE = 40


def identifier(value):
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    raise ValueError("Use a valid Page or request ID.")


def fingerprint(*parts):
    return hashlib.sha256(encode(parts).encode()).hexdigest()


def replay(db, request_id, operation, signature):
    row = db.execute("SELECT * FROM page_requests WHERE id=?", (request_id,)).fetchone()
    if row and (row["fingerprint"] != signature or row["operation"] != operation):
        raise WorkspaceConflict("This request ID belongs to a different Page change.")
    return row["page_id"] if row else None


def record(db, request_id, page_id, operation, signature, *, draft=False):
    db.execute("INSERT INTO page_requests VALUES(?,?,?,?,?)", (request_id, page_id, draft, operation, signature))


def find(db, page_id, *, required=True):
    require(db, "pages")
    row = db.execute("SELECT * FROM pages WHERE id=?", (page_id,)).fetchone()
    if not row and (required or db.execute("SELECT 1 FROM retired_pages WHERE id=?", (page_id,)).fetchone()):
        raise WorkspaceMissing("This Page is no longer available.")
    return row


_SKIP_DRAFT = object()


def check_revision(row, revision, draft_revision=_SKIP_DRAFT):
    if type(revision) is not int or revision != (row["revision"] if row else 0):
        raise WorkspaceConflict("This Page has changed. Reload the latest version before saving.")
    if draft_revision is not _SKIP_DRAFT and (
        type(draft_revision) is not int or draft_revision != (row["draft_revision"] if row else 0)
    ):
        raise WorkspaceConflict("A newer draft exists. Reload before saving.")


def detail(row):
    data = json.loads(row["snapshot"])
    issues = []
    for name, value in data.items():
        if value["status"] != "ok":
            missing = ", ".join(value.get("unavailable_sources", []))
            suffix = f" ({missing})" if missing else ""
            issues.append(f"{name} · {value['status']}{suffix}")
    return {"summary": {key: row[key] for key in SUMMARY.split(",")},
            "pending_prompt": row["pending_prompt"],
            "document": json.loads(row["document"] or row["draft"]),
            "draft": json.loads(row["draft"]) if row["draft"] else None, "conversation": json.loads(row["conversation"]),
            "state_json": row["state"], "state_revision": row["state_revision"], "data_json": row["snapshot"],
            "data_revision": row["data_revision"], "refreshed": row["refreshed"], "issues": issues,
            "refreshing": row["refresh_id"] is not None, "can_restore": row["previous"] is not None}


class PageRecords:
    def __init__(self, store):
        self.store = store

    def list(self, query="", cursor=None, *, version=None):
        search = text(query, "search", 512).strip().casefold()
        with self.store.connect() as db:
            db.execute("BEGIN")
            require(db, "pages")
            current = db.execute("SELECT version FROM page_directory").fetchone()[0]
            if version == current and not cursor:
                return {"unchanged": True, "version": current, "items": []}
            before, key = "9999", ""
            if cursor:
                before, _, key = cursor.partition(",")
                key = identifier(key)
                text(before, "cursor", 48)
                before = before.replace("Z", "+00:00")
            rows = db.execute(
                f"SELECT {SUMMARY} FROM pages WHERE (updated,id)<(?,?) AND instr(search_title,?)>0 "
                "ORDER BY updated DESC,id DESC LIMIT ?", (before, key, search, PAGE_SIZE + 1),
            ).fetchall()
        result = {"items": [dict(row) for row in rows[:PAGE_SIZE]], "version": current}
        if len(rows) > PAGE_SIZE:
            last = rows[PAGE_SIZE - 1]
            stamp = last["updated"].replace("+00:00", "Z")
            result["next_cursor"] = f"{stamp},{last['id']}"
        return result

    def detail(self, page_id, *, version=None):
        with self.store.connect() as db:
            db.execute("BEGIN")
            require(db, "pages")
            if version is not None and db.execute(
                "SELECT 1 FROM pages WHERE id=? AND version=?", (page_id, version),
            ).fetchone():
                return {"version": version, "unchanged": True}
            return detail(find(db, page_id))

    def link(self, request_id, page_id, draft):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            find(db, page_id)
            signature = fingerprint(page_id, draft)
            if not replay(db, request_id, "link", signature):
                record(db, request_id, page_id, "link", signature, draft=draft)
        return self.receipt(request_id)

    def receipt(self, request_id):
        return self.receipts([request_id]).get(request_id)

    def receipts(self, request_ids):
        if not request_ids:
            return {}
        with self.store.connect() as db:
            if not enabled(db, "pages"):
                return {}
            keys = ",".join("?" for _ in request_ids)
            rows = db.execute(
                "SELECT r.id AS request,p.id,p.title,r.draft AND p.draft IS NOT NULL AS draft "
                f"FROM page_requests r JOIN pages p ON r.page_id=p.id WHERE r.id IN ({keys})", tuple(request_ids),
            ).fetchall()
        return {row["request"]: {"id": row["id"], "title": row["title"], "draft": bool(row["draft"])} for row in rows}
