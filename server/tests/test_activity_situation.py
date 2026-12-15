import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from nex.activities import history
from nex.activities.jobs import ActivityJobs
from nex.activities.observations import record_camera, save_samples
from nex.activities.recognition import Observation
from nex.activities.situation import current
from nex.recall_dates import time_key
from nex.store import Store
from nex.workspace_features import update


class ActivitySituationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name), 0, 2**20)
        self.at = datetime(2026, 1, 1, 12, tzinfo=UTC)

    def read(self, offset=0):
        with self.store.connect() as db:
            return current(db, self.at + timedelta(seconds=offset))

    def observe(self, offset, *categories, source="front", device="mac", **fields):
        record_camera(
            self.store, identifier=str(uuid4()), device=device, source=source,
            observed=self.at + timedelta(seconds=offset), seconds=5,
            activities=[{"category": c, "detail": "Notebook", **fields} for c in categories],
        )

    def clip(self, offset, seconds, category, basis="sound"):
        identifier = str(uuid4())
        started = time_key(self.at + timedelta(seconds=offset))
        self.store.save_recording(identifier, "mac", started, seconds, "ambient", False, "en", b"fixture")
        if category:
            jobs = ActivityJobs(self.store)
            jobs.save(jobs.next(), Observation(category, basis, "Acoustic cue"))
        return identifier

    def test_unclear_or_nearby_speech_cannot_revive_previous_activity(self):
        self.observe(-600, "study")
        self.observe(-5)
        self.assertIsNone(self.read())
        self.observe(0, "study")
        self.assertIsNotNone(self.read())
        self.observe(5, "speech")
        self.assertIsNone(self.read(5))
        self.observe(10, "study")
        self.observe(15)
        self.assertIsNone(self.read(15))

    def test_latest_per_source_retains_simultaneous_and_conflicting_evidence(self):
        self.observe(-20, "work")
        self.observe(-10, "study", "eating")
        self.observe(-8, "exercise", source="rear")
        self.observe(-7, "call", device="iphone")
        self.observe(-2, source="rear")
        self.clip(-6, 5, "speech", "speech")
        situation = self.read()
        self.assertEqual(situation.observed, time_key(self.at - timedelta(seconds=7)))
        self.assertCountEqual([item["category"] for item in situation.observations],
                              ["unknown", "study", "eating", "call", "speech"])
        self.assertEqual(situation.observations[0]["confidence"], "Unclear")
        self.assertNotIn("front", json.dumps(situation.observations))

    def test_screen_and_camera_with_empty_source_are_independent_of_microphone(self):
        self.observe(-2, "study", source="")
        save_samples(self.store, "screen:1", "mac", "screen", "Screen only", self.at, 1,
                     [("work", "Working", "Editor", "Visible on Mac")])
        self.clip(-10, 10, "media", "device")
        self.assertCountEqual([item["basis"] for item in self.read().observations],
                              ["Camera", "Screen only", "Device playback"])
        update(self.store, "activities", False)
        self.assertIsNone(self.read())

    def test_freshness_is_inclusive_by_capture_end_and_excludes_unfinished_clips(self):
        self.clip(-160, 65, "gaming")
        self.clip(-30, 31, "study", "speech")
        self.clip(-5, 5, None)
        self.observe(2, "work")
        self.assertEqual([item["category"] for item in self.read().observations], ["gaming"])
        self.assertEqual([item["category"] for item in self.read(1).observations], ["study"])
        self.assertIsNone(self.read(98))

    def test_clip_replacements_and_corrections_share_one_device_track(self):
        first = self.clip(-40, 10, "gaming")
        self.clip(-25, 10, "media", "device")
        history.edit(self.store, {"ids": [first], "action": "correct", "category": "study"})
        self.assertEqual([item["category"] for item in self.read().observations], ["media"])
        newest = self.clip(-12, 10, "unknown")
        self.assertIsNone(self.read())
        history.edit(self.store, {"ids": [newest], "action": "correct", "category": "study"})
        self.assertEqual([item["confidence"] for item in self.read().observations], ["Corrected"])

    def test_key_ignores_order_duplicate_items_timestamps_and_detail(self):
        self.observe(-12, "study", "eating")
        original = self.read()
        self.observe(-2, "eating", "study", "study", detail="a" * 260)
        fresh = self.read()
        self.assertEqual(fresh.key, original.key)
        self.assertGreater(fresh.observed, original.observed)
        self.assertEqual(len(fresh.observations), 2)
        self.assertEqual(fresh.observations[0]["evidence"], "a" * 180)
        self.observe(0, "study", "eating", confidence="observed")
        self.assertNotEqual(self.read().key, original.key)

    def test_key_tracks_classification_and_distinct_custom_titles(self):
        self.observe(-10, "other", title="Playing guitar")
        initial = self.read().key
        self.observe(-5, "other", title="Playing GUITAR")
        self.assertEqual(initial, self.read().key)
        self.observe(-2, "other", title="Playing piano")
        changed = self.read().key
        self.assertNotEqual(initial, changed)
        self.observe(0, "music")
        self.assertNotEqual(changed, self.read().key)

    def test_key_changes_with_source_and_basis_even_for_same_activity(self):
        self.observe(-96, "study", source="front")
        first = self.read(-1)
        self.observe(0, "study", source="rear")
        self.assertNotEqual(first.key, self.read().key)
        self.clip(100, 10, "media", "device")
        playback = self.read(110)
        self.clip(110, 10, "media", "speech")
        self.assertNotEqual(playback.key, self.read(120).key)

    def test_prompt_budget_keeps_clear_evidence_among_many_uncertain_tracks(self):
        self.observe(-95, "study")
        for index in range(11):
            self.observe(0, source=f"camera-{index}")
        result = self.read()
        self.assertEqual(len(result.observations), 10)
        self.assertIn("study", [item["category"] for item in result.observations])
        self.assertIsNone(self.read(1))
