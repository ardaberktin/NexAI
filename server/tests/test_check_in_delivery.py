"""Exercise the privacy route, claim arbitration and final audibility checks with disposable data."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.activities import coaching, playback
from nex.activities.observations import record_camera
from nex.privacy import private_voice, routes
from nex.store import Store
from nex.workspace_features import update


class CheckInDeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name, 0, 2**20)
        self.client = SimpleNamespace(id=str(uuid4()))
        self.api = SimpleNamespace(app=SimpleNamespace(store=self.store), client_identity=self.client,
                                   headers={}, privacy=self.store.privacy)
        self.session = self.enterContext(patch("nex.privacy.routes.require_session"))
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))
        self.anchor = datetime.now(UTC) - timedelta(seconds=5)
        self.policy = coaching.DEFAULTS | {"enabled": True, "spoken": True, "personal": True,
                                           "locked": True, "quiet": False}
        self.observe("break", self.anchor)

    def observe(self, kind, at=None):
        record_camera(self.store, identifier=str(uuid4()), device="mac", observed=at or datetime.now(UTC),
                      seconds=3, activities=[{"category": kind, "detail": "Synthetic activity"}] if kind else [])

    def evaluate(self, choice="speak", invitation='{"message":"Public"}'):
        coaching.settings(self.store, self.policy)
        generate = Mock(side_effect=[json.dumps({"decision": choice, "message": "Private", "habit": ""}), invitation])
        coaching.evaluate(self.store, generate, self.anchor)
        return generate

    def request(self, unlocked, token=None):
        path = "check-in" if token is None else "check-in/confirm"
        data = {"unlocked": unlocked} | ({"revalidate": True} if token is None else {"id": token})
        self.api.object = lambda _: data
        result = routes.route(self.api, "POST", path, "mac", ValueError)
        return result if token is None else result["authorized"]

    def test_display_cannot_trigger_speech_or_locked_delivery(self):
        generate = self.evaluate("display")
        generate.assert_called_once()
        self.assertFalse(self.request(False))
        self.assertEqual(self.request(True), {"message": "Private", "habit": None})
        self.session.assert_called_once()

    def test_forced_speech_with_speech_off_is_only_a_card(self):
        self.policy["spoken"] = False
        self.evaluate().assert_called_once()
        self.assertEqual(self.request(True), {"message": "Private", "habit": None})

    def test_no_public_generation_never_substitutes_private_text(self):
        self.evaluate(invitation=None)
        self.assertFalse(self.request(False))
        self.assertEqual(self.request(True), {"message": "Private", "habit": None})
        self.assertEqual(coaching.settings(self.store)["failure"], "model_unavailable")

    def test_public_notice_offers_no_read_aloud_even_as_personal_playback_fallback(self):
        for personal in (False, True):
            with self.subTest(personal=personal):
                self.policy["personal"] = personal
                generate = self.evaluate()
                messages = generate.call_args.args[0]
                self.assertEqual(json.loads(messages[-1]["content"]), {})
                self.assertIn("spoken statement", messages[0]["content"])
                self.assertIn("No questions, requests for permission", messages[0]["content"])
                self.assertIn("instructions to open or unlock", messages[0]["content"])
                self.assertNotIn("Private", str(messages))
                self.assertEqual(self.request(False)["prompt"], "Public")

    def test_lock_screen_confirmation_is_single_device_and_single_use(self):
        generate = self.evaluate()
        self.assertEqual(json.loads(generate.call_args.args[0][-1]["content"]), {})
        locked = self.request(False)
        self.assertEqual(set(locked), {"prompt", "invitation"})
        self.assertEqual(locked["prompt"], "Public")
        token = locked["invitation"]
        self.session.assert_not_called()
        self.assertFalse(self.request(True))
        self.assertFalse(self.request(True, token))
        self.assertFalse(playback.confirm(self.store, SimpleNamespace(id="other"), token, False))
        self.assertTrue(self.request(False, token))
        self.assertFalse(self.request(False, token))
        self.assertFalse(self.request(False))
        other = SimpleNamespace(id="other")
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True, client=other))
        self.session.reset_mock()
        self.assertEqual(self.request(True), {"message": "Private"})
        self.session.assert_called_once()
        self.assertFalse(self.request(True))
        with self.store.connect() as db:
            self.assertEqual(coaching.preferences(db)[1]["last_text"], "Private")

    def test_standalone_hold_expires_even_when_activity_stays_fresh(self):
        self.evaluate()
        self.assertTrue(self.request(False, self.request(False)["invitation"]))
        later = datetime.now(UTC) + timedelta(seconds=61)
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True, client=self.client, at=later))

    def test_unlock_after_activity_change_cannot_reveal_or_revive_the_card(self):
        self.evaluate()
        self.assertTrue(self.request(False, self.request(False)["invitation"]))
        self.observe("call")
        self.assertFalse(self.request(True))
        self.observe("break")
        self.assertFalse(self.request(True))

    def test_revoking_locked_delivery_cancels_a_held_card(self):
        self.evaluate()
        self.assertTrue(self.request(False, self.request(False)["invitation"]))
        coaching.settings(self.store, self.policy | {"locked": False})
        self.assertFalse(self.request(True))

    def test_disabling_activities_clears_a_held_card(self):
        self.evaluate()
        self.assertTrue(self.request(False, self.request(False)["invitation"]))
        update(self.store, "activities", False)
        self.assertFalse(self.request(True))
        update(self.store, "activities", True)
        self.assertFalse(self.request(True))

    def test_private_voice_blocks_reveal_after_a_locked_notice(self):
        self.evaluate()
        self.assertTrue(self.request(False, self.request(False)["invitation"]))
        private_voice.protect_speech(self.store.privacy)
        self.assertFalse(self.request(True))

    def test_abandoned_locked_offer_can_be_reclaimed_without_waiting_for_cooldown(self):
        self.evaluate()
        token = self.request(False)["invitation"]
        later = self.anchor + timedelta(seconds=40)
        self.assertFalse(playback.confirm(self.store, self.client, token, False, at=later))
        card = coaching.claim(self.store, "iphone", unlocked=True, at=later)
        self.assertEqual(card["message"], "Private")

    def test_activity_change_before_claim_discards_offer(self):
        self.evaluate()
        self.observe("call")
        self.assertFalse(self.request(True))
        self.observe("break")
        self.assertFalse(self.request(False))

    def test_activity_change_during_preparation_blocks_both_audio_paths(self):
        self.evaluate()
        item = self.request(True)
        self.observe("call")
        self.api.object = lambda _: {"id": item["speech"], "locked": False}
        with patch("nex.privacy.private_voice.may_speak", return_value=True) as may_speak:
            self.assertFalse(playback.authorize(self.api)["authorized"])
            may_speak.assert_not_called()
        self.assertFalse(self.request(True, item["invitation"]))

    def test_unknown_activity_blocks_public_playback(self):
        self.evaluate()
        token = self.request(False)["invitation"]
        self.observe(None)
        self.assertFalse(self.request(False, token))
        self.assertFalse(self.request(True))

    def test_speech_with_same_activity_rechecks_session_and_disallows_two_playbacks(self):
        self.evaluate()
        item = self.request(True)
        self.observe("break")
        self.assertTrue(self.request(True, item["invitation"]))
        self.assertEqual(self.session.call_count, 2)
        self.api.object = lambda _: {"id": item["speech"], "locked": False}
        self.assertFalse(playback.authorize(self.api)["authorized"])

    def test_expired_offer_cannot_be_claimed_with_fresh_evidence(self):
        self.evaluate()
        self.observe("break", self.anchor + timedelta(seconds=85))
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True, at=self.anchor + timedelta(seconds=90)))

    def test_late_claim_cannot_extend_either_playback_deadline(self):
        self.evaluate()
        self.observe("break", self.anchor + timedelta(seconds=85))
        item = coaching.claim(self.store, "mac", unlocked=True, client=self.client,
                              revalidate=True, at=self.anchor + timedelta(seconds=89))
        expired = self.anchor + timedelta(seconds=91)
        self.assertFalse(playback.confirm(self.store, self.client, item["invitation"], True, at=expired))
        self.api.object = lambda _: {"id": item["speech"], "locked": False}
        with patch("nex.activities.playback.datetime") as clock, patch("nex.privacy.private_voice.may_speak") as gate:
            clock.now.return_value = expired
            self.assertFalse(playback.authorize(self.api)["authorized"])
            gate.assert_not_called()

    def test_model_exception_leaves_status_without_a_fallback(self):
        coaching.settings(self.store, self.policy)
        coaching.evaluate(self.store, Mock(side_effect=TimeoutError()), self.anchor)
        self.assertEqual(coaching.settings(self.store)["failure"], "model_unavailable")
        self.assertFalse(self.request(True))

    def test_private_speech_renewal_stops_on_new_activity(self):
        self.evaluate()
        item = self.request(True)
        body = {"id": item["speech"], "locked": False, "headphones": True, "launch": str(uuid4())}
        self.api.object = lambda _: body
        with patch("nex.privacy.private_voice.may_speak", return_value=True):
            self.assertTrue(playback.authorize(self.api)["authorized"])
            self.assertFalse(self.request(True, item["invitation"]))
            self.observe("call")
            body["renew"] = True
            self.assertFalse(playback.authorize(self.api)["authorized"])

    def test_policy_change_or_private_voice_cancels_invitation(self):
        self.evaluate()
        token = self.request(False)["invitation"]
        coaching.settings(self.store, self.policy | {"enabled": False})
        self.assertFalse(self.request(False, token))
        self.evaluate()
        token = self.request(False)["invitation"]
        update(self.store, "activities", False)
        update(self.store, "activities", True)
        self.assertFalse(self.request(False, token))
        self.evaluate()
        token = self.request(False)["invitation"]
        private_voice.protect_speech(self.store.privacy)
        self.assertFalse(self.request(False, token))
