import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.activities import coaching, playback
from nex.activities.insights import private_context
from nex.activities.observations import record_camera
from nex.privacy import private_voice
from nex.recall_dates import time_key
from nex.store import Store
from nex.workspace_features import update


class ActivityCoachingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name), 0, 2**20)
        self.anchor = datetime.now(UTC)
        self.settings = coaching.DEFAULTS | {"enabled": True, "quiet": False, "address": "Owner"}
        self.generate = Mock(return_value=json.dumps({"decision": "speak", "message": "A synthetic check-in", "habit": "Water"}))
        self.observe(self.anchor)
        self.encrypted = self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))

    def observe(self, at):
        record_camera(self.store, identifier=str(uuid4()), device="mac", observed=at, seconds=10,
                      activities=[{"category": "study", "detail": "Pencil and notebook"}])

    def test_off_quiet_snooze_no_fresh_evidence_and_disabled_feature(self):
        coaching.evaluate(self.store, self.generate, self.anchor)
        for options in ({"quiet": True, "start": (self.anchor.hour - 1) % 24, "end": (self.anchor.hour + 1) % 24},
                        {"snooze": time_key(self.anchor + timedelta(hours=2))}):
            coaching.settings(self.store, self.settings | options)
            coaching.evaluate(self.store, self.generate, self.anchor)
        coaching.settings(self.store, self.settings)
        coaching.evaluate(self.store, self.generate, self.anchor + timedelta(hours=3))
        update(self.store, "activities", False)
        coaching.evaluate(self.store, self.generate, self.anchor)
        self.generate.assert_not_called()

    def test_one_device_receives_check_in_no_habit_write_and_cooldown(self):
        coaching.settings(self.store, self.settings)
        coaching.evaluate(self.store, self.generate, self.anchor)
        evidence = json.loads(self.generate.call_args.args[0][-1]["content"])
        self.assertEqual(evidence["preferences"]["address"], "Owner")
        self.assertEqual(evidence["recent_observations"][0]["evidence"], "Pencil and notebook")
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda d: coaching.claim(self.store, d, unlocked=True, at=self.anchor),
                                   ["mac", "iphone"]))
        self.assertEqual([c for c in claims if c], [{"message": "A synthetic check-in", "habit": "Water"}])
        context = private_context(self.store, "UTC", self.anchor)
        self.assertFalse(context["confirmed_habits"])
        self.assertEqual(context["last_check_in"]["message"], "A synthetic check-in")
        later = self.anchor + timedelta(minutes=6)
        self.observe(later)
        coaching.evaluate(self.store, self.generate, later)
        self.generate.assert_called_once()

    def test_locked_device_never_receives_personal_content(self):
        coaching.settings(self.store, self.settings | {"device": "iphone", "spoken": True, "locked": True, "personal": True})
        self.generate.side_effect = [self.generate.return_value, '{"message":"Synthetic invitation"}']
        coaching.evaluate(self.store, self.generate, self.anchor)
        self.assertEqual(json.loads(self.generate.call_args.args[0][-1]["content"]), {})
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True))
        self.assertEqual(coaching.claim(self.store, "iphone", unlocked=False), {"prompt": "Synthetic invitation"})
        self.assertFalse(coaching.claim(self.store, "iphone", unlocked=True))

    def test_policy_change_during_inference_cannot_publish(self):
        coaching.settings(self.store, self.settings)

        def cancel(*_):
            coaching.settings(self.store, coaching.DEFAULTS.copy())
            return self.generate.return_value

        coaching.evaluate(self.store, cancel, self.anchor)
        coaching.settings(self.store, self.settings)
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True))

    def test_silence_and_generation_error_never_deliver(self):
        coaching.settings(self.store, self.settings)
        for index, raw in enumerate((None, '{"decision":"silent"}', '{"engage":"yes","message":"invalid"}')):
            self.generate.return_value = raw
            at = self.anchor + timedelta(minutes=index * 6)
            self.observe(at)
            coaching.evaluate(self.store, self.generate, at)
            self.assertFalse(coaching.claim(self.store, "iphone", unlocked=True, at=at))
        self.assertEqual(self.generate.call_count, 3)
        self.assertEqual(coaching.settings(self.store)["failure"], "model_unavailable")

    def test_personal_playback_bound_to_client_policy_and_capture_protection(self):
        coaching.settings(self.store, self.settings | {"spoken": True, "personal": True})
        coaching.evaluate(self.store, self.generate, self.anchor)
        client = SimpleNamespace(id=str(uuid4()))
        claim = coaching.claim(self.store, "mac", unlocked=True, client=client)
        data = {"id": claim["speech"], "headphones": True, "launch": str(uuid4()), "locked": False}
        api = SimpleNamespace(app=SimpleNamespace(store=self.store), privacy=self.store.privacy,
                              client_identity=SimpleNamespace(id="other"), object=lambda _: data)
        self.assertFalse(playback.authorize(api)["authorized"])
        private_voice.configure(self.store.privacy, [client.id], private_voice.DEFAULTS | {
            "frequency": "never", "people": False, "speakers": False, "headphones": True,
        })
        api.client_identity = client
        self.assertTrue(playback.authorize(api)["authorized"])
        self.assertFalse(playback.authorize(api)["authorized"])
        self.assertTrue(private_voice.overlaps(self.store.privacy, self.anchor.timestamp(), self.anchor.timestamp() + 5))
        data["renew"] = True
        self.assertTrue(playback.authorize(api)["authorized"])
        data["headphones"] = False
        self.assertFalse(playback.authorize(api)["authorized"])

    def test_unencrypted_storage_refuses_inference(self):
        self.encrypted.return_value = False
        coaching.settings(self.store, self.settings)
        with self.assertRaises(ValueError):
            coaching.evaluate(self.store, self.generate, self.anchor)
        self.generate.assert_not_called()
