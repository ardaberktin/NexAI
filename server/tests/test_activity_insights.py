import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

from conversation_fixtures import model
from nex.activities import food, history
from nex.activities.current import current_snapshot
from nex.activities.insights import dashboard, private_context
from nex.activities.jobs import ActivityJobs, record_device_context, record_screen
from nex.activities.observations import camera_context, record_camera
from nex.activities.recall import selected_activity
from nex.activities.recognition import Observation
from nex.activities.screen_recognition import recognize_screen
from nex.activities.timeline import timeline
from nex.assistant import Assistant
from nex.daybook import Daybook, DayContext
from nex.daybook_briefing import Briefings
from nex.recall_dates import time_key
from nex.settings import Settings
from nex.store import Store
from nex.workspace_features import update


class ActivityInsightTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name), 0, 2**20)
        self.end = datetime.now(UTC).replace(microsecond=0)
        self.day = DayContext.parse(self.end.date().isoformat(), "UTC")

    def observe(self, seconds=30, *, categories=("study",), camera="front", identifier=None, offset=0):
        return record_camera(
            self.store, identifier=identifier or str(uuid4()), source=camera, device="mac",
            observed=self.end + timedelta(seconds=offset), seconds=seconds,
            activities=[{"category": c, "detail": "notebook and reference material", "confidence": "likely"}
                        for c in categories],
        )

    def test_multiple_activities_and_overlapping_camera_and_microphone_time(self):
        self.end = datetime.fromisoformat(self.day.bounds[0]) + timedelta(hours=12)
        self.observe(categories=("study", "eating"))
        self.observe(seconds=45, camera="rear")
        key = str(uuid4())
        self.store.save_recording(key, "mac", time_key(self.end - timedelta(seconds=60)), 30,
                                  "ambient", False, "en", b"fixture")
        jobs = ActivityJobs(self.store)
        jobs.save(jobs.next(), Observation("study", "speech", "reading"))
        self.assertEqual({p["category"] for p in current_snapshot(self.store, self.end)["items"]}, {"study", "eating"})
        result = dashboard(self.store, self.day, 1)
        self.assertEqual(result["coverage"], 60)
        self.assertEqual([s["seconds"] for s in result["totals"]], [60, 30])
        selected = selected_activity(self.store, {"mode": "range", "category": "study"}, "UTC", self.end, None)
        self.assertTrue(all("60 seconds" in e["text"] for e in selected))
        self.assertTrue(any("Camera" in e["text"] for e in selected))
        self.observe(camera="front", categories=(), offset=5)
        self.assertNotIn("eating", [p["category"] for p in current_snapshot(
            self.store, self.end + timedelta(seconds=5))["items"]])

    def test_week_boundary_and_adjacent_spans(self):
        self.day = DayContext.parse("2026-11-01", "America/Vancouver")
        self.end = datetime.fromisoformat(self.day.bounds[0]) + timedelta(seconds=20)
        self.observe(seconds=60)
        self.observe(offset=40, seconds=40)
        self.observe(offset=80, seconds=20)
        result = dashboard(self.store, self.day, 1)
        self.assertEqual((result["coverage"], result["previous"]), (80, 40))
        self.assertEqual(dashboard(self.store, self.day, 7)["coverage"], 120)
        periods = timeline(self.store, self.day.bounds)["items"]
        self.assertEqual([p["count"] for p in periods], [2, 1])
        self.assertEqual(len(timeline(self.store, self.day.bounds, source=periods[0]["id"])["items"]), 2)

    def test_cross_sensor_context_captures_playback_and_speaker_without_future_leak(self):
        recording = str(uuid4())
        self.store.save_recording(recording, "iphone", time_key(self.end - timedelta(seconds=12)), 10,
                                  "ambient", False, "en", b"fixture")
        jobs = ActivityJobs(self.store)
        jobs.save_sounds(jobs.next(audio=True), ["Television"], audio_context={"owner_speaking": False})
        record_device_context(self.store, "mac", self.end, "Player", True)
        record_screen(self.store, self.end, "Paused presentation")
        record_screen(self.store, self.end + timedelta(seconds=2), "A future caption")
        payload = camera_context(self.store, self.end)
        self.assertEqual(payload["screen"], "Paused presentation")
        self.assertEqual(payload["room"][0]["sounds"], ["Television"])
        self.assertIs(payload["room"][0]["speaker_profile"]["owner_speaking"], False)
        self.assertIs(payload["devices"]["mac"]["media_playing"], True)
        update(self.store, "activities", False)
        self.assertFalse(self.observe())
        self.assertEqual(camera_context(self.store, self.end), {})
        self.assertEqual(private_context(self.store, "UTC"), {})

    def test_screen_only_has_bounded_history_and_stop_marker(self):
        record_screen(self.store, self.end, "Visible reference notes")
        generate = Mock(return_value=json.dumps({"category": "study", "screen_state": "active", "evidence": "screen"}))
        with patch("nex.vision.storage.encrypted", return_value=True):
            recognize_screen(self.store, generate, self.end)
            recognize_screen(self.store, generate, self.end)
            record_screen(self.store, self.end + timedelta(seconds=1), None)
            recognize_screen(self.store, generate, self.end + timedelta(seconds=2))
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(current_snapshot(self.store, self.end)["items"][0]["category"], "study")

    def test_replay_cannot_restore_deleted_sample_and_summaries_are_cleared(self):
        self.end = datetime.fromisoformat(self.day.bounds[0]) + timedelta(hours=12)
        identifier = str(uuid4())
        self.assertTrue(self.observe(identifier=identifier))
        report = Briefings(self.store, None)
        item = Daybook(self.store).overview(self.day)["activities"][0]
        report.save_batch("test", {"summary": "obsolete"})
        with self.store.connect() as db:
            db.execute("UPDATE daybook_reports SET briefing='{}'")
            prior = db.execute("SELECT day,zone,version FROM daybook_reports").fetchone()
        data = {"ids": [item["id"]], "category": "exercise", "action": "correct"}
        history.edit(self.store, data)
        revised = Daybook(self.store).overview(self.day)
        self.assertIsNone(revised["briefing"])
        report.save_batch("test", {"summary": "late, obsolete result"}, prior)
        self.assertIsNone(report.cached("test"))
        self.assertEqual(revised["activities"][0]["confidence"], "Corrected")
        history.edit(self.store, data | {"action": "delete"})
        self.assertFalse(self.observe(identifier=identifier))
        self.assertEqual(dashboard(self.store, self.day, 1)["coverage"], 0)

    def test_food_staging_serving_confirmation_and_retention(self):
        archive = self.store.root / "food.zip"
        with ZipFile(archive, "w") as data:
            data.writestr("test/food.csv", "fdc_id,description\n2,Synthetic grain\n")
            data.writestr("test/food_nutrient.csv", "fdc_id,nutrient_id,amount\n2,1008,120\n")
        with self.assertRaises(ValueError):
            food.stage(archive, "0" * 64, self.store.root)
        food.stage(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), self.store.root)
        self.assertEqual(food.search(self.store, "grain")["items"][0]["kcal"], 120)
        entry = {"title": "Meal", "food": 2, "grams": 75, "started": time_key(self.end),
                 "id": str(uuid4()), "kcal": 999}
        with self.assertRaises(ValueError):
            history.save_habit(self.store, entry)
        self.observe()
        for _ in range(2):
            history.save_habit(self.store, entry | {"confirmed": True})
        with self.store.connect() as db:
            history.expire(db, self.end + timedelta(days=91), 90)
        summary = dashboard(self.store, self.day, 1)
        self.assertEqual(summary["coverage"], 0)
        self.assertEqual(len(summary["habits"]), 1)
        self.assertEqual(summary["habits"][0]["kcal"], 90)
        self.assertIn("90 kcal", Briefings(self.store, None).inputs(self.day)[1][0]["text"])
        history.delete_habit(self.store, entry)
        self.assertFalse(dashboard(self.store, self.day, 1)["habits"])
        with self.assertRaises(ValueError):
            history.save_habit(self.store, entry | {"confirmed": True})

    def test_private_chat_uses_model_on_paraphrases_with_camera_only(self):
        self.observe()
        for question in ("What was I doing a moment ago?", "Can you see what I am up to?"):
            engines = Mock()
            engines.generate = model(lambda _: [{"name": "activities", "mode": "current"}],
                                     compose="Synthetic evidence response.")
            assistant = Assistant(self.store, engines, Settings(self.store.root))
            result = assistant.answer(question, "en", zone="UTC", asked_at=self.end)
            evidence = engines.generate.call_args.args[0][-1]["content"]
            self.assertIn("notebook and reference material", evidence)
            self.assertIn(question, evidence)
            self.assertEqual(result["text"], "Synthetic evidence response.")
