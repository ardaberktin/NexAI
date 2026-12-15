import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from nex.archive_search import archive_results
from nex.store import Store


class ArchiveSearchTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(root), 0, 1_048_576)

    def add(self, kind, started, text):
        with self.store.connect() as db:
            self.store.add_memory(db, str(uuid4()), started, kind, "mac", text)

    def test_filters_apply_before_limit_and_follow_local_daylight_saving_time(self):
        # The spring transition in Vancouver has 23 hours.
        self.add("note", "2025-03-09T07:59:59.999+00:00", "Earlier coffee")
        self.add("note", "2025-03-09T08:00:00.000+00:00", "Morning coffee")
        self.add("note", "2025-03-10T06:59:59.999+00:00", "Evening coffee")
        self.add("note", "2025-03-10T07:00:00.000+00:00", "Later coffee")
        for _ in range(30):
            self.add("recording", "2025-03-10T06:59:59.999+00:00", "Other coffee")
        for query in ("", "coffee"):
            results = archive_results(self.store, {
                "q": query, "day": "2025-03-09", "time_zone": "America/Vancouver", "kind": "note",
            })
            self.assertEqual([item["text"] for item in results], ["Evening coffee", "Morning coffee"])
        utc = archive_results(self.store, {"day": "2025-03-09", "kind": "note"})
        self.assertEqual([item["text"] for item in utc], ["Morning coffee", "Earlier coffee"])
        self.assertNotIn("preview", utc[0])

    def test_highlights_follow_fts_prefixes_without_changing_the_source(self):
        text = "A long transcript.\n" * 50 + "Library <tag> Café cafes decaf. " + "More words. " * 100
        self.add("recording", "2025-03-09T07:59:59.999+00:00", text)
        item, = archive_results(self.store, {"q": "the libraries cafe"})
        self.assertEqual(item["text"], text)
        preview = item["preview"]
        self.assertEqual([run["text"] for run in preview if run["matched"]], ["Library", "Café", "cafes"])
        self.assertIn("<tag>", "".join(run["text"] for run in preview))
        self.assertTrue(preview[0]["text"].startswith("…"))
        self.assertTrue(preview[-1]["text"].endswith("…"))

    def test_bad_filters_are_rejected(self):
        for query in ({"kind": "web"}, {"day": "invalid"}, {"day": "2025-03-09", "time_zone": "invalid"}):
            with self.subTest(query=query), self.assertRaises(ValueError):
                archive_results(self.store, query)
