import hashlib
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nex.active_memory import ActiveMemory
from nex.memory_encoder import staged_encoder
from nex.stage_memory_model import stage
from nex.store import Store


class MemoryIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root, 0, 2**24)
        self.memory = ActiveMemory(self.store)
        self.memory.encoder = None

    def test_old_exact_hit_survives_recent_window_and_expired_matches(self):
        self.memory.upsert("North prism", "The prism is violet.", sync_markdown=False)
        with self.store.connect() as db:
            db.execute("UPDATE memory_facts SET updated='2000'")
            db.executemany("""INSERT INTO memory_facts(id,fact_key,display_key,content,created,updated,expires_at)
                              VALUES(?,?,?,?,'2020','2020',?)""",
                           ((str(i), str(i), str(i), "North prism" if i < 30 else "Packing slip",
                             "2001" if i < 30 else None) for i in range(650)))
        for query in ("North prism", "violet"):
            self.assertEqual(self.memory.recall(query, limit=1)[0]["key"], "North prism")
        self.assertEqual([r["key"] for r in self.memory.recall("", limit=2)], ["649", "648"])

    def test_old_archive_resumes_reindex_and_edits_clear_stale_vectors(self):
        identifier = self.memory.upsert("Card", "Blue folder", sync_markdown=False)
        self.memory.encoder = Mock(model_id="revision-1", encode=Mock(return_value=[[1.0, 0.0]]))
        self.assertEqual(self.memory.reindex_batch("2020"), 1)
        self.assertEqual(self.memory.reindex_batch("2020"), 0)
        self.memory.encoder.model_id = "revision-2"
        self.assertEqual(self.memory.reindex_batch("2020"), 1)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT model FROM memory_semantic_vectors").fetchone()[0], "revision-2")
        self.memory.encoder = None
        self.assertEqual(self.memory.upsert("Card", "Red folder", sync_markdown=False), identifier)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memory_semantic_vectors").fetchone()[0], 0)
        self.assertEqual(self.memory.recall("Red folder")[0]["content"], "Red folder")

    def test_concurrent_edit_during_backfill_never_commits_old_content(self):
        self.memory.upsert("Card", "Old folder", sync_markdown=False)
        other = ActiveMemory(self.store)
        other.encoder = None

        def encode(texts, **_):
            self.assertIn("Old folder", texts[0])
            other.upsert("Card", "New folder", sync_markdown=False)
            return [[0.0, 1.0]]

        self.memory.encoder = Mock(model_id="revision", encode=encode)
        self.memory.reindex_batch("2020")
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memory_semantic_vectors").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT content FROM memory_facts").fetchone()[0], "New folder")

    def test_repeated_imports_cannot_fill_the_semantic_candidate_window(self):
        def encode(texts, *, query=False):
            return [[0.96, 0.28] if text.endswith("distinct fact") else [1.0, 0.0] for text in texts]

        self.memory.encoder = Mock(model_id="test-revision", encode=encode)
        self.memory.upsert("Older", "distinct fact", sync_markdown=False)
        for index in range(36):
            self.memory.upsert(f"Copy {index}", "same observation", sync_markdown=False)
        hits = self.memory.recall("unrelated query tokens", limit=4)
        self.assertEqual({row["content"] for row in hits[:2]}, {"distinct fact", "same observation"})
        self.assertEqual(len(hits), 4)
        self.assertEqual(self.memory.count(), 37)

    def test_staged_assets_are_local_verified_and_shared_without_sharing_facts(self):
        folder = self.root / "bad-model"
        with patch.dict(os.environ, NEX_MEMORY_MODEL_DIR=str(folder)), patch("socket.create_connection", side_effect=AssertionError):
            self.assertIsNone(staged_encoder(self.store))
            folder.mkdir()
            (folder / "model.onnx").write_bytes(b"corrupt")
            with self.assertLogs("nex.memory_encoder", level="WARNING"):
                self.assertIsNone(staged_encoder(self.store))
        member = Store(self.root / "member", 0, 2**24)
        member.model_assets = self.store.root / "assets"
        self.memory.upsert("Personal", "owner only", sync_markdown=False)
        self.assertEqual(ActiveMemory(member).recall("owner only"), [])

    def test_offline_staging_publishes_only_complete_files_and_can_be_retried_concurrently(self):
        source, assets = self.root / "source", self.root / "assets"
        source.mkdir()
        fixture = {"model.onnx": b"graph", "tokenizer.json": b"tokens"}
        digests = {key: hashlib.sha256(value).hexdigest() for key, value in fixture.items()}
        for key, value in fixture.items():
            (source / key).write_bytes(value)
        (source / "model.onnx").write_bytes(b"incomplete")
        with patch.dict("nex.memory_encoder.ASSETS", digests), patch("nex.stage_memory_model.urlopen", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                stage(assets, source)
            self.assertEqual(list(assets.iterdir()), [])
            (source / "model.onnx").write_bytes(fixture["model.onnx"])
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = pool.map(lambda _: stage(assets, source), range(2))
        self.assertEqual(first, second)
        self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()}, fixture)
