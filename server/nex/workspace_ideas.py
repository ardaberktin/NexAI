"""Suggest editable Chat drafts and goals from authorized workspace context."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from .accounts.credentials import Credentials
from .active_memory import ActiveMemory
from .feed import current_prompt, stamp
from .idea_generation import MAX_IDEAS, IdeasUnavailable, generate_cards
from .news_sources import DEFAULT_TOPICS
from .personal_files import safe_line
from .workspace_features import enabled, require


class WorkspaceIdeas:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def read(db):
        return db.execute("SELECT items, pending_id, failed FROM workspace_ideas WHERE singleton=1").fetchone()

    @staticmethod
    def snapshot(row):
        return {"items": json.loads(row["items"]), "pending": row["pending_id"] is not None,
                "failed": bool(row["failed"])}

    def overview(self):
        with self.store.connect() as db:
            db.execute("BEGIN")
            require(db, "ideas")
            row = self.read(db)
        return self.snapshot(row) if row is not None else self.enqueue(refresh=False)

    def enqueue(self, *, refresh=True):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "ideas")
            db.execute("""INSERT INTO workspace_ideas(singleton, pending_id) VALUES(1, ?)
                          ON CONFLICT(singleton) DO UPDATE SET pending_id=excluded.pending_id, failed=0
                          WHERE workspace_ideas.pending_id IS NULL AND ?""", (uuid4().hex, refresh))
            return self.snapshot(self.read(db))

    def run(self, generate):
        with self.store.connect() as db:
            job = self.read(db)
        if job is None or job["pending_id"] is None:
            return

        def generate_if_current(messages, tokens):
            # A disabled feature must not send its old context back for a repair.
            with self.store.connect() as db:
                current = self.read(db)
            if current is None or current["pending_id"] != job["pending_id"] or generate is None:
                raise IdeasUnavailable("job_unavailable")
            return generate(messages, tokens)

        try:
            previous = json.loads(job["items"])
            items = json.dumps(ideas(self.store, generate_if_current, previous=previous), ensure_ascii=False)
        except IdeasUnavailable:
            items = None
        # A feature switch can clear the snapshot while the model is generating.
        with self.store.connect() as db:
            db.execute("""UPDATE workspace_ideas SET items=COALESCE(?, items), pending_id=NULL, failed=?
                          WHERE singleton=1 AND pending_id=?""", (items, items is None, job["pending_id"]))


def feed_context(db):
    data = {"feed_interests": "", "saved_stories": [], "recent_headlines": []}
    if not enabled(db, "feed"):
        return data
    settings = db.execute("SELECT topics, instructions, prompt FROM feed_settings").fetchone()
    if settings and (settings["prompt"] or settings["instructions"] or
                     json.loads(settings["topics"]) != list(DEFAULT_TOPICS)):
        data["feed_interests"] = safe_line(current_prompt(settings), 350)
    saved = db.execute("SELECT story FROM feed_saved ORDER BY saved DESC LIMIT 3")
    for row in saved:
        story = json.loads(row["story"])
        data["saved_stories"].append({key: safe_line(story.get(key), 240) for key in ("title", "summary")})
    cutoff = stamp(datetime.now(UTC) - timedelta(days=2))
    edition = db.execute("SELECT stories FROM feed_editions WHERE generated>=? ORDER BY day DESC LIMIT 1",
                         (cutoff,)).fetchone()
    if edition:
        data["recent_headlines"] = [safe_line(story.get("title"), 160) for story in json.loads(edition["stories"])[:3]]
    return data


def context(store):
    with store.connect() as db:
        db.execute("BEGIN")
        goals_on = enabled(db, "goals")
        active = []
        if goals_on:
            goals = db.execute("SELECT prompt FROM goals WHERE status='active' ORDER BY updated DESC, id LIMIT 5")
            active = [text for row in goals if (text := safe_line(row["prompt"], 200))]
        data = feed_context(db) | {"active_goals": active, "goals_available": goals_on,
                                   "daybook_available": enabled(db, "daybook")}
    data["connected_accounts"] = [name for name, state in Credentials(store.root).status().items()
                                  if state == "connected"]
    memory = ActiveMemory(store)
    bundle = memory.context_bundle(" ".join(active), limit=4)
    if active:
        # Goal similarity alone can miss a newly started, unrelated project.
        recent = memory.recall("", limit=2)
        if recent:
            bundle = bundle or {"facts": [], "now": ""}
            bundle["facts"].extend(fact for fact in recent if fact not in bundle["facts"])
    if bundle:
        data["active_memory"] = bundle
    return data


def ideas(store, generate, *, previous=()):
    data = context(store)
    if previous:
        data["previous_titles"] = [safe_line(item.get("title"), 100) for item in previous[:MAX_IDEAS]]
    return generate_cards(generate, data)
