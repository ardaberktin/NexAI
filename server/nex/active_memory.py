"""Hybrid Active Memory: unlimited structured facts with bilingual FTS5 + vector recall."""

import hashlib
import logging
from datetime import UTC, datetime
from functools import cached_property
from uuid import uuid4

from .memory_encoder import staged_encoder
from .memory_search import HASH_MODEL, bilingual_hash_vector, pack_vector, rank_facts
from .personal_files import FACT, LEARNED, PersonalFiles, safe_line
from .store import excerpt, normalized

LOG = logging.getLogger(__name__)
VALID_CATEGORIES = frozenset({"fact", "preference", "project", "goal", "person", "note"})


def _stamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class ActiveMemory:
    """Structured memory store with bilingual hybrid retrieval and MEMORY.md mirroring."""

    def __init__(self, store, *, embed_fn=None):
        self.store = store
        self.embed_fn = embed_fn
        self.files = PersonalFiles(store.root)

    @cached_property
    def encoder(self):
        return staged_encoder(self.store) if self.embed_fn is None else None

    def _vector_for(self, text):
        if self.embed_fn is not None:
            try:
                vectors = self.embed_fn([text])
                if vectors and isinstance(vectors[0], list) and len(vectors[0]) >= 16:
                    return "neural", vectors[0]
            except Exception as exc:  # noqa: BLE001 - fall back to local hash vectors when embedder is offline.
                LOG.debug("Active memory neural embedding fallback (%s)", type(exc).__name__)
        return HASH_MODEL, bilingual_hash_vector(text)

    def upsert(self, key, content, *, category="fact", confidence=1.0, source_id="", expires_at=None,
               sync_markdown=True):
        display_key = safe_line(key, 60)
        clean_content = safe_line(content, 500)
        if not display_key or not clean_content:
            return None
        cat = category if category in VALID_CATEGORIES else "fact"
        fact_key = normalized(display_key)
        if source_id == "memory-import":
            display_key = excerpt(clean_content, 48).rstrip("…")
        stamp = _stamp()
        model_name, vec = self._vector_for(f"{display_key}: {clean_content}")
        blob = pack_vector(vec)
        semantic = self._encode([f"{display_key}: {clean_content}"])
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM memory_facts WHERE fact_key=?", (fact_key,)).fetchone()
            if existing:
                fact_id = existing["id"]
                db.execute(
                    """UPDATE memory_facts
                       SET display_key=?, category=?, content=?, confidence=?, source_id=?,
                           updated=?, expires_at=?, active=1
                       WHERE id=?""",
                    (display_key, cat, clean_content, float(confidence), source_id, stamp, expires_at, fact_id),
                )
            else:
                fact_id = str(uuid4())
                db.execute(
                    """INSERT INTO memory_facts(
                        id, fact_key, display_key, category, content, confidence,
                        source_id, created, updated, expires_at, active
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,1)""",
                    (fact_id, fact_key, display_key, cat, clean_content, float(confidence),
                     source_id, stamp, stamp, expires_at),
                )
            db.execute(
                "INSERT OR REPLACE INTO memory_vectors(fact_id, dim, model, vector) VALUES(?,?,?,?)",
                (fact_id, len(vec), model_name, blob),
            )
            db.execute("DELETE FROM memory_semantic_vectors WHERE fact_id=?", (fact_id,))
            if semantic:
                db.execute("INSERT INTO memory_semantic_vectors VALUES(?,?,?)",
                           (fact_id, self.encoder.model_id, pack_vector(semantic[0])))
        if sync_markdown:
            self._mirror_to_markdown(display_key, clean_content)
        return fact_id

    def _mirror_to_markdown(self, key, content):
        try:
            snapshot = self.files.read("memory")
            self.files.learn([(key[:35], content[:220])], snapshot["revision"])
        except (OSError, ValueError):
            pass

    def sync_from_markdown(self):
        """Ingest human-edited MEMORY.md entries into the structured active memory store."""
        try:
            markdown = self.files.read("memory")["markdown"]
        except (OSError, ValueError):
            return 0
        imported = 0
        self._remove_deleted_imports(markdown)
        current_section = ""
        for raw_line in markdown.splitlines():
            line = raw_line.strip()
            if line.startswith("## "):
                current_section = line[3:].strip()
                continue
            if not line.startswith("- "):
                continue
            if current_section == "Imported memories":
                text = line[2:].strip()
                key = self._import_key(text)
                if self.upsert(key, text, source_id="memory-import", sync_markdown=False):
                    imported += 1
                continue
            if match := FACT.fullmatch(line):
                key, text = match[1].strip(), match[2].strip()
                category = "fact" if current_section == LEARNED[3:] else "note"
            else:
                body = line[2:].strip()
                if not body:
                    continue
                key = excerpt(body, 36).rstrip("…")
                text = body
                category = "preference" if "prefer" in current_section.casefold() else "note"
            if self.upsert(key, text, category=category, source_id="memory.md", sync_markdown=False):
                imported += 1
        return imported

    @staticmethod
    def _import_key(text):
        return "Imported " + hashlib.sha256(normalized(text).encode()).hexdigest()[:24]

    def _remove_deleted_imports(self, markdown):
        current = {normalized(self._import_key(line[2:].strip()))
                   for line in markdown.splitlines() if line.startswith("- ")}
        with self.store.connect() as db:
            previous = db.execute("SELECT id,fact_key FROM memory_facts WHERE source_id='memory-import'").fetchall()
            db.executemany("DELETE FROM memory_facts WHERE id=? AND source_id='memory-import'",
                           [(row["id"],) for row in previous if row["fact_key"] not in current])

    def count(self):
        with self.store.connect() as db:
            row = db.execute("SELECT count(*) FROM memory_facts WHERE active=1").fetchone()
            return row[0] if row else 0

    def has_facts(self):
        with self.store.connect() as db:
            return db.execute("SELECT 1 FROM memory_facts WHERE active=1 LIMIT 1").fetchone() is not None

    def _encode(self, texts):
        if self.encoder:
            try:
                return self.encoder.encode(texts)
            except Exception as exc:  # noqa: BLE001 - a failed optional runtime cannot prevent saving or reading a fact
                LOG.warning("Local memory encoding failed (%s)", type(exc).__name__)
        return None

    def reindex_batch(self, anchor, size=16):
        """Index a small snapshot outside the write lock. Concurrently edited or removed facts are skipped."""
        with self.store.connect() as db:
            rows = db.execute("""SELECT f.id, f.display_key, f.content FROM memory_facts f
                                 LEFT JOIN memory_semantic_vectors s ON f.id=s.fact_id AND s.model=?
                                 WHERE s.fact_id IS NULL AND f.active=1 AND (f.expires_at IS NULL OR f.expires_at>?)
                                 ORDER BY f.updated DESC, f.rowid DESC LIMIT ?""",
                              (self.encoder.model_id, anchor, size)).fetchall()
        if not rows:
            return 0
        vectors = self._encode([f"{r['display_key']}: {r['content']}" for r in rows])
        if vectors:
            with self.store.connect() as db:
                db.executemany("""INSERT OR REPLACE INTO memory_semantic_vectors(fact_id, model, vector)
                                  SELECT id, ?, ? FROM memory_facts
                                  WHERE id=? AND display_key=? AND content=? AND active=1""",
                               [(self.encoder.model_id, pack_vector(vec), row['id'], row['display_key'], row['content'])
                                for row, vec in zip(rows, vectors, strict=True)])
            return len(rows)
        return 0

    def backfill(self, stop, enabled):
        """Resume an existing archive after startup. Short batches release SQLite before running inference."""
        while not stop.is_set():
            if enabled() and (not self.has_facts() or not self.encoder or not self.reindex_batch(_stamp())):
                return
            stop.wait(1)

    def recall(self, query, *, limit=6, include_now=False):
        anchor = _stamp()
        semantic = None
        if query.strip() and self.has_facts() and self.encoder and (encoded := self._encode([query])):
            self.reindex_batch(anchor)
            semantic = self.encoder.model_id, encoded[0]
        with self.store.connect() as db:
            db.execute("BEGIN")
            results = rank_facts(db, query, anchor, limit, self._vector_for(query), semantic)

        if not include_now:
            return results
        now_focus = ""
        try:
            with self.files.locked():
                now_doc = self.files.current(datetime.now(UTC))["markdown"].strip()
            if now_doc != "# Now":
                now_focus = excerpt(now_doc, 650)
        except (OSError, ValueError):
            pass
        return {"facts": results, "now": now_focus}

    def context_bundle(self, query, *, limit=5):
        """Compact active-memory snapshot ready for automatic turn or goal injection."""
        if not self.has_facts():
            self.sync_from_markdown()
        bundle = self.recall(query, limit=limit, include_now=True)
        if not bundle["facts"] and not bundle["now"]:
            return None
        return bundle
