import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.activities import coaching
from nex.activities.observations import record_camera
from nex.goals import Goals
from nex.privacy import private_voice
from nex.recall_dates import time_key
from nex.store import Store


def decision(choice, message=""):
    return json.dumps({"decision": choice, "message": message, "habit": ""})


class CheckInReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name, 0, 2**20)
        self.start = datetime(2026, 1, 8, 15, 59, 59, tzinfo=UTC)
        self.policy = coaching.DEFAULTS | {"enabled": True, "quiet": False}
        coaching.settings(self.store, self.policy)
        self.generate = Mock(return_value=decision("silent"))
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))

    def at(self, seconds):
        return self.start + timedelta(seconds=seconds)

    def observe(self, seconds, activity, *, device="mac", detail="Notebook"):
        record_camera(self.store, identifier=str(uuid4()), device=device, observed=self.at(seconds), seconds=5,
                      activities=[{"category": activity, "detail": detail}] if activity else [])

    def evaluate(self, seconds):
        coaching.evaluate(self.store, self.generate, self.at(seconds))

    def context(self):
        messages = self.generate.call_args.args[0]
        return json.loads(messages[-1]["content"])

    def claim(self, seconds):
        return coaching.claim(self.store, "mac", unlocked=True, at=self.at(seconds))

    def test_burst_uses_latest_activity_from_both_devices_before_normal_interval(self):
        self.observe(0, "study")
        self.evaluate(0)
        self.observe(2, "work")
        self.evaluate(3)
        self.observe(5, "break")
        self.observe(6, "call", device="iphone")
        self.evaluate(7)
        self.generate.assert_called_once()
        self.evaluate(8)
        self.assertEqual(self.generate.call_count, 2)
        now = {item["device"]: item["category"] for item in self.context()["current_activity"]}
        self.assertEqual(now, {"mac": "break", "iphone": "call"})
        self.assertFalse(self.claim(8))

    def test_ongoing_activity_requires_new_evidence_even_across_restart(self):
        coaching.settings(self.store, self.policy | {"interval": 1})
        self.observe(0, "study")
        self.evaluate(0)
        self.store = Store(self.store.root, 0, 2**20)
        self.evaluate(60)
        self.generate.assert_called_once()
        self.observe(61, "study", detail="New page")
        self.evaluate(61)
        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(self.context()["current_activity"][0]["evidence"], "New page")
        self.observe(80, "study", detail="Another page")
        self.evaluate(80)
        self.assertEqual(self.generate.call_count, 2)

    def test_wait_revisits_on_fresh_evidence_and_sooner_on_transition(self):
        self.generate.side_effect = [decision("wait"), decision("wait"), decision("display", "New opportunity")]
        self.observe(0, "work")
        self.evaluate(0)
        self.evaluate(45)
        self.generate.assert_called_once()
        self.assertFalse(self.claim(45))
        self.observe(46, "work")
        self.evaluate(46)
        self.assertEqual(self.generate.call_count, 2)
        self.observe(55, "break")
        self.evaluate(55)
        self.assertEqual(self.claim(55)["message"], "New opportunity")

    def test_uncertain_evidence_and_protected_speech_do_not_consume_first_review(self):
        self.observe(-600, "work")
        self.observe(0, None)
        self.evaluate(0)
        self.observe(1, "speech")
        self.evaluate(1)
        with patch("nex.privacy.private_voice.time", return_value=self.at(5).timestamp()):
            private_voice.protect_speech(self.store.privacy, seconds=10)
        self.observe(5, "study")
        self.evaluate(5)
        self.generate.assert_not_called()
        self.assertIsNone(coaching.settings(self.store)["checked"])
        self.evaluate(16)
        self.generate.assert_called_once()
        self.assertEqual([item["category"] for item in self.context()["current_activity"]], ["study"])

    def test_unclaimed_result_cannot_survive_a_changed_activity(self):
        self.generate.side_effect = [decision("display", "Old suggestion"), decision("silent")]
        self.observe(0, "study")
        self.evaluate(0)
        self.observe(10, "call", device="iphone")
        self.evaluate(10)
        self.assertEqual(self.generate.call_count, 2)
        self.assertFalse(self.claim(10))

    def test_late_observation_during_generation_blocks_obsolete_result(self):
        def delayed(*_):
            self.observe(8, "call")
            return decision("display", "Stale suggestion")

        self.observe(0, "study")
        self.generate.side_effect = delayed
        self.evaluate(10)
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT pending FROM activity_policy").fetchone()[0])
        self.generate.side_effect = None
        self.evaluate(12)
        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(self.context()["current_activity"][0]["category"], "call")

    def test_updated_caption_during_generation_does_not_cancel_same_activity(self):
        def delayed(*_):
            self.observe(8, "study", detail="Notes in the margin")
            return decision("display", "Still relevant")

        self.observe(0, "study")
        self.generate.side_effect = delayed
        self.evaluate(10)
        self.assertEqual(self.claim(10)["message"], "Still relevant")

    def test_activity_change_before_claim_discards_pending_without_cooldown(self):
        self.generate.side_effect = [decision("display", "Earlier"), decision("display", "Updated")]
        self.observe(0, "study")
        self.evaluate(0)
        self.observe(12, "break")
        self.assertFalse(self.claim(12))
        self.evaluate(13)
        self.assertEqual(self.claim(13)["message"], "Updated")

    def test_slow_review_cannot_overwrite_newer_review(self):
        def delayed(*_):
            self.observe(10, "break")
            newer = Mock(return_value=decision("display", "Current suggestion"))
            coaching.evaluate(self.store, newer, self.at(10))
            return decision("display", "Superseded suggestion")

        self.observe(0, "work")
        self.generate.side_effect = delayed
        self.evaluate(0)
        self.assertEqual(self.claim(11)["message"], "Current suggestion")

    def test_overnight_quiet_hours_and_updated_preferences(self):
        policy = self.policy | {"quiet": True, "zone": "America/Vancouver"}
        coaching.settings(self.store, policy)
        self.observe(0, "study")
        self.evaluate(0)  # 07:59:59 local time
        self.generate.assert_not_called()
        self.evaluate(1)
        self.generate.assert_called_once()
        coaching.settings(self.store, policy | {"interests": "Exam preparation"})
        self.evaluate(2)
        self.assertEqual(self.context()["preferences"]["interests"], "Exam preparation")

    def test_conversation_paraphrases_and_goal_reach_decision_with_current_evidence(self):
        goal = {"prompt": "Prepare for the geometry test", "zone": "UTC", "frequency_minutes": 0}
        Goals(self.store).save(str(uuid4()), goal, self.at(-60))
        requests = ["Give me some quiet while I read.", "Can you hold off until I close the book?"]
        for index, request in enumerate(requests):
            identifier = str(uuid4())
            with self.store.connect() as db:
                stamp = time_key(self.at(index * 10 - 1))
                self.store.add_memory(db, "q-" + identifier, stamp, "question", "iphone", request)
                self.store.add_memory(db, "a-" + identifier, stamp, "answer", "iphone", "Synthetic reply")
            self.observe(index * 10, ("reading", "study")[index])
            self.evaluate(index * 10)
            context = self.context()
            self.assertEqual(context["conversation"][-2]["text"], request)
            self.assertEqual(context["current_activity"][0]["evidence"], "Notebook")
            self.assertIn(goal["prompt"], context["active_goals"])
            self.assertFalse(self.claim(index * 10))

    def test_missing_or_invalid_decisions_back_off_without_fallback_delivery(self):
        self.observe(0, "work")
        self.generate.side_effect = [None, decision("other", "Invalid"), decision("speak"), decision("silent")]
        for at in (0, 30, 60):
            self.evaluate(at)
            self.assertFalse(self.claim(at))
            self.assertEqual(coaching.settings(self.store)["failure"], "model_unavailable")
            self.evaluate(at + 29)
            self.assertEqual(self.generate.call_count, at // 30 + 1)
        self.evaluate(90)
        self.assertEqual(self.generate.call_count, 4)
        self.assertIsNone(coaching.settings(self.store)["failure"])

    def test_interrupted_generation_recovers_only_after_reservation_timeout(self):
        self.observe(0, "work")
        with patch("nex.activities.check_in_review.publish"):
            self.evaluate(0)
        self.store = Store(self.store.root, 0, 2**20)
        self.observe(85, "work")
        self.evaluate(89)
        self.generate.assert_called_once()
        self.evaluate(90)
        self.assertEqual(self.generate.call_count, 2)

    def test_old_pending_message_without_activity_identity_is_never_claimed_after_upgrade(self):
        self.observe(0, "study")
        with self.store.connect() as db:
            db.execute("DROP TABLE activity_review")
            db.execute("UPDATE activity_policy SET pending=?,last_check=?,expires=?",
                       ("Legacy suggestion", time_key(self.start), time_key(self.at(90))))
        self.store = Store(self.store.root, 0, 2**20)
        self.assertFalse(self.claim(1))
        self.evaluate(2)
        self.generate.assert_called_once()
