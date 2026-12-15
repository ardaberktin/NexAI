"""Versioned drafts and explicit saves. Refreshes and app state never replace code."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from ..goal_schedule import following_run
from ..recall_dates import time_key
from ..workspace_features import require
from ..workspace_schema import WorkspaceConflict
from .definition import MAX_STATE, decode, encode, text, validate
from .records import (
    PageRecords,
    check_revision,
    detail,
    find,
    fingerprint,
    identifier,
    record,
    replay,
)


def _directory_changed(db):
    db.execute("UPDATE page_directory SET version=version+1")


def _retire_actions(db, page_id):
    db.execute("DELETE FROM page_actions WHERE page_id=?", (page_id,))


def _drop(db, page_id):
    _retire_actions(db, page_id)
    db.execute("DELETE FROM pages WHERE id=?", (page_id,))
    # Only content-free request fingerprints remain to block delayed retries.
    db.execute("INSERT INTO retired_pages VALUES(?)", (page_id,))


def _draft(db, row, doc, history, now, pending_prompt=""):
    if row["document"] is None:
        db.execute("UPDATE pages SET title=?,search_title=?,icon=? WHERE id=?",
                   (doc["title"], doc["title"].casefold(), doc["icon"], row["id"]))
    db.execute("UPDATE pages SET draft=?,draft_counter=draft_counter+1,draft_revision=draft_counter+1,"
               "updated=?,version=version+1,conversation=?,pending_prompt=COALESCE(?,pending_prompt) WHERE id=?",
               (encode(doc), now, encode(history[-20:]) if history is not None else row["conversation"],
                pending_prompt, row["id"]))


def _save(db, row, doc, anchor):
    old = json.loads(row["document"]) if row["document"] else {}
    zone, interval = doc["time_zone"], doc["frequency_minutes"]
    has_data = doc["bindings_json"] != "[]"
    same = doc["bindings_json"] == old.get("bindings_json") and zone == old.get("time_zone")
    now = time_key(anchor)
    start = now if interval and has_data else None
    if start and same and interval == old.get("frequency_minutes"):
        start = row["scheduled_at"] or now
    due = following_run(start, interval, zone, anchor)
    db.execute(
        """UPDATE pages SET title=?,search_title=?,icon=?,updated=?,version=version+1,revision=revision+1,
           previous=document,document=?,draft=NULL,draft_revision=0,conversation='[]',pending_prompt='',
           scheduled_at=?,next_run=?,
           snapshot=?,refreshed=?,data_revision=data_revision+?,refresh_id=?,requested=?,lease_until=NULL WHERE id=?""",
        (doc["title"], doc["title"].casefold(), doc["icon"], now, encode(doc), start, due,
         row["snapshot"] if same else "{}", row["refreshed"] if same else None, int(not same),
         str(uuid4()) if has_data else None, now if has_data else None, row["id"]),
    )
    _retire_actions(db, row["id"])


def _create(db, page_id, doc, now):
    db.execute("INSERT INTO pages(id,title,search_title,icon,updated) VALUES(?,?,?,?,?)",
               (page_id, doc["title"], doc["title"].casefold(), doc["icon"], now))
    return find(db, page_id)


class Pages(PageRecords):
    def write(self, page_id, document, revision, draft_revision, *, request_id,
              conversation=None, prompt="", save=False, signature=None, pending_prompt=None):
        doc = validate(document)
        if save and not (doc["html"] + doc["javascript"]).strip():
            raise ValueError("Add HTML or JavaScript to the Page before saving.")
        page_id = identifier(page_id)
        operation = "save" if save else "draft"
        # Older editors omit the composer field. Only explicit changes replace its contents.
        if pending_prompt is not None:
            text(pending_prompt, "Page description", 8000)
        if signature is None:
            signature = fingerprint(page_id, doc, revision, draft_revision, prompt)
            if pending_prompt is not None:
                signature = fingerprint(signature, pending_prompt)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = find(db, page_id, required=False)
            if target := replay(db, request_id, operation, signature):
                return detail(find(db, target))
            check_revision(row, revision, draft_revision)
            anchor = datetime.now(UTC)
            row = row or _create(db, page_id, doc, time_key(anchor))
            if save:
                _save(db, row, doc, anchor)
            else:
                _draft(db, row, doc, conversation, time_key(anchor), pending_prompt)
            record(db, request_id, page_id, operation, signature, draft=not save)
            _directory_changed(db)
            return detail(find(db, page_id))

    def change(self, page_id, operation, revision, draft_revision, request_id):
        if operation not in ("delete", "discard", "duplicate", "restore", "refresh"):
            raise ValueError("Unknown Page operation.")
        signature = fingerprint(page_id, revision, draft_revision)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "pages")
            if target := replay(db, request_id, operation, signature):
                return {"ok": True} if operation in ("delete", "discard") else detail(find(db, target))
            row = find(db, page_id)
            check_revision(row, revision, draft_revision)
            now = time_key(datetime.now(UTC))
            if operation == "delete" or (operation == "discard" and not row["revision"]):
                _drop(db, page_id)
            elif operation == "discard":
                db.execute("UPDATE pages SET draft=NULL,draft_revision=0,conversation='[]',pending_prompt='',"
                           "version=version+1 WHERE id=?", (page_id,))
            elif operation == "duplicate":
                doc = json.loads(row["document"] or row["draft"])
                doc.update(title=doc["title"][:93] + " (copy)", frequency_minutes=0)
                page_id = str(uuid4())
                _draft(db, _create(db, page_id, doc, now), doc, [], now)
                db.execute("UPDATE pages SET state=? WHERE id=?", (row["state"], page_id))
            elif operation == "restore" and row["previous"]:
                _draft(db, row, json.loads(row["previous"]), [], now)
            elif operation == "refresh":
                self._enqueue(db, row, now)
            else:
                raise ValueError("Unavailable Page operation.")
            record(db, request_id, page_id, operation, signature, draft=operation in ("duplicate", "restore"))
            if operation != "refresh":
                _directory_changed(db)
            return {"ok": True} if operation in ("delete", "discard") else detail(find(db, page_id))

    @staticmethod
    def _enqueue(db, row, now):
        if not row["document"]:
            raise ValueError("Save the Page before refreshing.")
        if not row["refresh_id"] and json.loads(row["document"])["bindings_json"] != "[]":
            db.execute("UPDATE pages SET refresh_id=?,requested=?,version=version+1 WHERE id=?",
                       (str(uuid4()), now, row["id"]))

    def refresh(self, page_id, revision):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = find(db, page_id)
            check_revision(row, revision)
            self._enqueue(db, row, time_key(datetime.now(UTC)))
            return detail(find(db, page_id))

    def save_state(self, page_id, revision, state_revision, raw):
        value = encode(decode(raw, MAX_STATE))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = find(db, page_id)
            check_revision(row, revision)
            if not row["revision"]:
                raise ValueError("Drafts have temporary state.")
            if type(state_revision) is not int or row["state_revision"] != state_revision:
                if row["state"] == value:
                    return {"state_revision": row["state_revision"]}
                raise WorkspaceConflict("Page state changed on another device. Reload to continue.")
            db.execute("UPDATE pages SET state=?,state_revision=state_revision+1,version=version+1 WHERE id=?",
                       (value, page_id))
            return {"state_revision": state_revision + 1}
