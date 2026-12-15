"""Exercise the model's current observation capability through Chat and both voice paths."""

import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.activities.current import current_evidence
from nex.activities.jobs import ActivityJobs
from nex.activities.observations import camera_context, record_camera
from nex.activities.recognition import Observation
from nex.conversation.plan import Plan
from nex.live.private_reply import context
from nex.live.public_reply import public_reply
from nex.privacy import public, requests
from nex.recall_dates import time_key
from nex.store import Store
from nex.vision import sessions
from nex.workspace_features import update

ROUTE = '{"capabilities":["current_activity"],"language":"en"}'
NOTICE = "Open Nex to review the pending private request."
ANSWER = "The notebook and typing suggest you are working at a desk."


class CurrentActivityChatTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.token = unlock(self.store)
        self.assistant = Mock(store=self.store, settings=None)
        self.at = datetime.now(UTC) - timedelta(seconds=25)
        self.generated = model([], goal_intent=ROUTE, approval_notice=NOTICE, compose=ANSWER)
        self.assistant.generate_conversation = self.generated

    def camera(self, offset, detail):
        record_camera(self.store, identifier=str(uuid4()), device="mac", source="front", seconds=1,
                      observed=self.at + timedelta(seconds=offset),
                      activities=[{"category": "study", "confidence": "likely", "detail": detail}])

    def clip(self, offset, sounds):
        identifier = str(uuid4())
        self.store.save_recording(identifier, "iphone", time_key(self.at + timedelta(seconds=offset)),
                                  6, "ambient", False, "en", b"fixture")
        jobs = ActivityJobs(self.store)
        jobs.save_sounds(jobs.next(audio=True), sounds)
        jobs.save(jobs.next(), Observation("computer", "sound", sounds[0]))
        return identifier

    def chat(self, text, identifier):
        with patch("nex.conversation.sync.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.at
            return public.chat(self.assistant, identifier, "mac", text, "en", "UTC",
                               session=self.token, agent_loop=True)

    def writer(self):
        return json.loads(self.generated.call_args.args[0][-1]["content"])

    def test_current_tool_uses_authorized_camera_and_microphone_at_question_time_once(self):
        self.camera(-3, "Open notebook")
        self.camera(1, "Future frame")
        self.clip(-14, ["Clicks"])
        latest = self.clip(-8, ["Typing", "Keyboard"])
        self.clip(-1, ["Future audio"])
        for query in ("What am I doing right now?", "Can you tell what I'm up to from there?"):
            with self.subTest(query=query):
                self.generated.reset_mock()
                identifier = str(uuid4())
                result = self.chat(query, identifier)
                self.assertEqual(self.chat(query, identifier), result)
                self.assertEqual((result["engine"], result["text"]), ("private_request", ""))
                self.assertEqual(self.generated.call_count, 2)
                route = self.generated.call_args_list[0].args[0]
                self.assertIn("current_activity", route[0]["content"])
                self.assertEqual(json.loads(route[1]["content"])["latest_message"], query)
                self.assertNotIn("notebook", str(route))
                data = self.writer()
                self.assertEqual(data["question"], query)
                self.assertNotIn("camera_modes_at_request", data["tools"]["activities"])
                observations = {item["basis"]: item for item in data["tools"]["activities"]["observations"]}
                camera, audio = observations["Camera"], observations["Room audio"]
                self.assertEqual((camera["text"], camera["seconds_before_request"]), ("Open notebook", 3))
                self.assertEqual((audio["device"], audio["sounds"]), ("iphone", ["Typing", "Keyboard"]))
                self.assertNotIn("Future", str(data))
                inbox = requests.inbox(self.store.privacy)["items"][0]
                self.assertEqual((inbox["answer"], inbox["asked_at"]), (ANSWER, time_key(self.at)))
                self.assertIn(latest, inbox["sources"])

    def test_live_and_recorded_hand_off_before_any_sensor_read_and_only_speak_the_notice(self):
        self.camera(-4, "Visible notebook")
        self.camera(2, "Later activity")
        emit = Mock()
        dialogue = Mock(memory=self.store, complete=AsyncMock(
            side_effect=lambda _, messages, *args, **kwargs: self.generated(messages, *args, **kwargs)))
        voice = SimpleNamespace(id=str(uuid4()), device="iphone", text="What can you see me doing?",
                                language="en", zone="UTC", started=self.at, journal=None, speaker="recognized")
        recorded_id = str(uuid4())
        with patch("nex.conversation.tools.current_evidence", wraps=current_evidence) as read:
            live = asyncio.run(public_reply(dialogue, voice, (), emit))
            recorded = public.answer(self.assistant, self.store.privacy, recorded_id, "mac",
                                     "Can you hear what I'm doing?", "en", "UTC", spoken=True,
                                     asked_at=self.at.isoformat(), emit=emit)
            read.assert_not_called()
            for result in (live, recorded):
                self.assertEqual((result["text"], result["approval_notice"]), ("", NOTICE))
            self.assertEqual([call.args for call in emit.call_args_list], [(NOTICE, "en")] * 2)
            self.assertNotIn("notebook", str(self.generated.call_args_list))
            for identifier in (voice.id, recorded_id):
                requests.resolve(self.store.privacy, "mac", self.token, identifier, self.assistant, None)
                self.assertIn("Visible notebook", str(self.writer()["tools"]))
                self.assertNotIn("Later activity", str(self.writer()))
            self.assertEqual(read.call_count, 2)
        with self.store.connect() as db:
            self.assertFalse(db.execute("SELECT 1 FROM memory WHERE kind IN ('question','answer')").fetchone())

    def test_waits_for_inflight_observation_only_when_needed(self):
        self.store.camera_observer = observer = Mock()

        def ready(at, timeout):
            self.assertEqual((at, timeout), (self.at, 3))
            self.camera(-2, "Just processed")

        observer.wait_for_sample.side_effect = ready
        for _ in range(2):
            data, _ = current_evidence(self.store, self.at)
            self.assertEqual(data["observations"][0]["text"], "Just processed")
        observer.wait_for_sample.assert_called_once()

    def test_older_approved_request_uses_model_for_missing_scope(self):
        self.camera(-4, "Open notebook")
        query, identifier = "What is going on here?", str(uuid4())
        requests.queue(self.store.privacy, identifier, "mac", query, "en", "UTC", asked_at=self.at.isoformat(),
                       plan=Plan(({"name": "activities"},)))
        call = {"id": "scope", "function": {"name": "current_activity", "arguments": "{}"}}
        self.generated.side_effect = [json.dumps({"tool_calls": [call]}), ANSWER]
        requests.resolve(self.store.privacy, "mac", self.token, identifier, self.assistant, None)
        prompt = self.generated.call_args_list[0].args[0]
        self.assertEqual(json.loads(prompt[-1]["content"])["question"], query)
        self.assertIn("Open notebook", str(self.writer()["tools"]))

    def test_active_recording_without_fresh_evidence_is_not_a_sighting(self):
        self.camera(-91, "Stale frame")
        self.generated = self.assistant.generate_conversation = model(
            [], goal_intent=ROUTE, compose="There is no recent observation I can use.")
        with patch("nex.vision.storage.encrypted", return_value=True), \
                patch("nex.vision.sessions.time", return_value=self.at.timestamp() - 5):
            sessions.change(self.store, "mac", {"source": "a" * 64, "mode": "record", "name": "Private name"})
        self.chat("What is visible in the room?", str(uuid4()))
        data = self.writer()["tools"]["activities"]
        self.assertEqual(data["status"], "no_recent_observation")
        self.assertEqual(data["observations"], [])
        self.assertEqual(data["camera_modes_at_request"], ["record"])
        self.assertNotIn("Private name", str(data))

    def test_disabled_feature_and_other_intents_never_read_current_sensors(self):
        self.camera(-3, "Private observation")
        self.store.camera_observer = observer = Mock()
        update(self.store, "activities", False)
        with patch("nex.conversation.tools.current_evidence") as read:
            self.chat("What's happening near me?", str(uuid4()))
            self.assertIn("unavailable", self.writer()["tools"]["activities"])
            update(self.store, "activities", True)
            self.generated = self.assistant.generate_conversation = model(
                [], goal_intent='{"capabilities":["answer"],"language":"en"}', compose="Model explanation.")
            self.chat("How do cameras work?", str(uuid4()))
            read.assert_not_called()
        observer.wait_for_sample.assert_not_called()
        self.assertNotIn("Private observation", str(self.generated.call_args_list))

    def test_camera_context_excludes_audio_still_being_recorded_at_capture(self):
        self.clip(-10, ["Past sound"])
        self.clip(-1, ["Future sound"])
        self.assertEqual([row["sounds"] for row in camera_context(self.store, self.at)["room"]], [["Past sound"]])

    def test_reclassification_keeps_the_latest_sounds_without_reusing_an_invalidated_label(self):
        self.clip(-14, ["Clicks"])
        latest = self.clip(-8, ["Footsteps"])
        with self.store.connect() as db:
            db.execute("UPDATE activity_clips SET category=NULL WHERE recording_id=?", (latest,))
        current, sources = current_evidence(self.store, self.at)
        item, = current["observations"]
        self.assertEqual(sources, [latest])
        self.assertEqual((item["sounds"], item["category"]), (["Footsteps"], "unknown"))
        self.assertNotIn("Clicks", str(item))

    def test_ephemeral_voice_only_uses_activity_completed_before_the_utterance(self):
        self.camera(-4, "Notebook")
        self.camera(12, "Later frame")
        self.clip(-1, ["Later audio"])
        activity = context(self.store, "What did I just do?", "UTC", self.at)["activities"]
        self.assertEqual(activity["observed_seconds_last_12h"], 1)
        self.assertEqual([item["evidence"] for item in activity["recent_observations"]], ["Notebook"])
