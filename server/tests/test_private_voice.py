import asyncio
import base64
import hashlib
import importlib.util
import json
import unittest
from datetime import UTC, datetime
from time import monotonic, time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from nex.live.private_reply import answer
from nex.privacy import faces, private_voice
from nex.privacy.state import AccessDenied
from test_hosted_accounts import AUDIO, HostedAccountFixture, signature

PREFIX = "privacy/private-voice/"


class PrivateConversationTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        self.state = self.store.privacy
        login = self.register_device("mac")
        self.token = login["token"]
        self.client = self.accounts.authenticate(self.token)
        self.session = self.unlock(login)
        self.launch = str(uuid4())

    def change(self, all_devices=False, status=200, **options):
        return self.request("PUT", PREFIX + "settings", self.token, workspace=self.session, status=status,
                            body={"policy": private_voice.DEFAULTS | options, "all": all_devices})

    def open(self, *, proof=False, launch=None, status=200):
        launch = launch or self.launch
        body = {"launch": launch}
        if proof:
            challenge = self.request("POST", "privacy/challenge", self.token,
                                     body={"purpose": "private_voice", "subject": launch})
            body.update(signature(self.key, challenge))
        return self.request("POST", PREFIX + "open", self.token, body=body, status=status)

    def test_settings_bound_to_current_devices_and_unlocked_workspace(self):
        other = self.register_device("iphone")
        initial = self.request("GET", PREFIX + "settings", self.token, workspace=self.session)
        self.assertEqual(initial, private_voice.DEFAULTS)
        self.assertTrue(initial["people"] and initial["speakers"])
        self.request("PUT", PREFIX + "settings", self.token, body={"policy": initial}, status=403)
        self.change(frequency="never")
        self.assertTrue(self.request("POST", PREFIX + "open", other["token"],
                                     body={"launch": self.launch})["authentication"])
        self.change(all_devices=True, frequency="never", face=True)
        other_open = self.request("POST", PREFIX + "open", other["token"], body={"launch": self.launch})
        self.assertTrue(other_open["policy"]["face"])
        self.request("GET", "privacy/inbox", other["token"], workspace=other_open["ticket"], status=403)
        self.change(frequency="bad", status=400)
        self.change(seconds=-1, status=400)
        self.change(remember="false", status=400)

    def test_single_use_scope_and_authentication_frequency(self):
        other = self.accounts.authenticate(self.register_device("iphone")["token"])
        for mode in ("always", "timed", "manual", "never"):
            with self.subTest(mode=mode):
                self.change(frequency=mode)
                prompt = self.open()
                self.assertEqual(prompt["authentication"], mode != "never")
                ticket = self.open(proof=mode != "never")["ticket"]
                with self.assertRaises(AccessDenied):
                    private_voice.begin(self.state, other, ticket)
                grant = private_voice.begin(self.state, self.client, ticket)
                with self.assertRaises(AccessDenied):
                    private_voice.begin(self.state, self.client, ticket)
                grant.check()
                grant.close()
                self.assertEqual(self.open()["authentication"], mode == "always")
                self.request("POST", PREFIX + "lock", self.token, body={})
                self.assertEqual(self.open()["authentication"], mode != "never")
                self.request("GET", "privacy/session", self.token, workspace=self.session)

    def test_connection_independent_timers_launch_and_manual_lock(self):
        for remember in (False, True):
            self.change(frequency="manual", remember=remember)
            self.open(proof=True)
            self.assertEqual(self.open(launch=str(uuid4()))["authentication"], not remember)
        for activity in (False, True):
            self.change(seconds=37, inactivity=activity)
            start = time()
            with patch("nex.privacy.private_voice.time", return_value=start) as clock:
                ticket = self.open(proof=True)["ticket"]
                grant = private_voice.begin(self.state, self.client, ticket)
                for second in range(5, 36, 5):
                    clock.return_value = start + second
                    grant.check(interaction=second == 20)
                clock.return_value = start + 38
                self.assertEqual(self.open()["authentication"], not activity)
        self.change(frequency="manual")
        grant = private_voice.begin(self.state, self.client, self.open(proof=True)["ticket"])
        self.request("POST", PREFIX + "lock", self.token, body={})
        with self.assertRaises(AccessDenied):
            grant.check()

    def test_overlapping_audio_and_delayed_watch_upload_never_reach_archive(self):
        self.change(frequency="never")
        grant = private_voice.begin(self.state, self.client, self.open()["ticket"])
        phone = self.register_device("iphone")
        self.assertTrue(self.request("GET", PREFIX + "pause", phone["token"])["pause"])
        start = datetime.now(UTC).isoformat()
        grant.close()
        self.assertFalse(private_voice.overlaps(self.state, time() - 120, time() - 100))
        for path, token in (("recordings/", self.token), ("watch/recordings/", phone["token"])):
            identifier = str(uuid4())
            receipt = self.request("PUT", path + identifier, token, body=AUDIO, headers={
                "Content-Type": "audio/mp4", "X-Nex-Started": start,
                "X-Nex-Duration": "1.0", "X-Nex-Mode": "ambient",
            })
            self.assertTrue(receipt["discarded"])
            self.assertIsNone(self.store.recording(identifier))
        self.assertEqual(list(self.store.audio.glob("*.m4a")), [])
        self.assertEqual(self.store.search(""), [])

    def test_owner_face_requires_enrollment_proof_and_encrypted_storage(self):
        raw = b"synthetic camera"
        subject = "enroll-" + hashlib.sha256(raw).hexdigest()
        challenge = self.request("POST", "privacy/challenge", self.token, workspace=self.session,
                                 body={"purpose": "face", "subject": subject})
        body = {"action": "enroll", "jpeg": base64.b64encode(raw).decode(), **signature(self.key, challenge)}
        self.request("POST", PREFIX + "face", self.token, body=body, workspace=self.session, status=400)
        vector = np.array([1.0, 0.0], dtype="<f4")
        with (patch("nex.vision.storage.require_encrypted"), patch.object(faces, "available", return_value=True),
              patch.object(faces, "extract", return_value=(1, vector))):
            self.request("POST", PREFIX + "face", self.token, body=body, status=403)
            self.request("POST", PREFIX + "face", self.token, body=body, workspace=self.session)
            self.request("POST", PREFIX + "face", self.token, body=body, workspace=self.session, status=403)
            with self.state.transaction() as db:
                data = db.execute("SELECT template FROM owner_face").fetchone()[0]
                self.assertNotIn(raw, data)
                self.assertNotIn(vector.tobytes(), data)
            self.assertTrue(faces.observe(self.store, "test", raw)["recognized"])
            with patch.object(faces, "extract", return_value=(2, None)):
                self.assertFalse(faces.observe(self.store, "test", raw)["recognized"])
            with patch.object(self.store, "face_key", faces.key("test", "other")):
                self.assertIsNone(faces.observe(self.store, "test", raw))
            challenge = self.request("POST", "privacy/challenge", self.token, workspace=self.session,
                                     body={"purpose": "face", "subject": "delete"})
            self.request("POST", PREFIX + "face", self.token, body={"action": "delete", **signature(self.key, challenge)},
                         workspace=self.session)
            self.assertIsNone(faces.observe(self.store, "test", raw))


@unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech environment")
class PrivateVoiceSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_independent_face_voice_bystander_device_and_headphone_checks(self):
        from nex.live.private_session import accepts_audio, accepts_presence

        voices = Mock()
        device = {"locked": False, "headphones": True, "jpeg": "dGVzdA=="}
        with patch.object(faces, "check", return_value={"count": 1, "recognized": True}) as check:
            for face in (False, True):
                for people in (False, True):
                    settings = private_voice.DEFAULTS | {"face": face, "people": people, "headphones": True}
                    check.return_value = {"count": 1, "recognized": True}
                    self.assertTrue(await accepts_presence(settings, None, device))
                    for denied in ({"locked": True}, {"headphones": False}):
                        self.assertFalse(await accepts_presence(settings, None, device | denied))
                    check.return_value = {"count": 2, "recognized": False}
                    self.assertEqual(await accepts_presence(settings, None, device), not face and not people)
                    self.assertEqual(await accepts_presence(settings, None, {"locked": False, "headphones": True}),
                                     not face and not people)
        for voice in (False, True):
            for speakers in (False, True):
                settings = private_voice.DEFAULTS | {"voice": voice, "speakers": speakers}
                voices.identify.return_value = "unverified"
                voices.vector.return_value = None
                self.assertEqual(accepts_audio(settings, voices, b""), not voice and not speakers)
                voices.identify.return_value = "recognized"
                voices.vector.return_value = [1.0]
                self.assertTrue(accepts_audio(settings, voices, b"test"))

    async def test_presence_loss_cancels_pending_reply_and_signals_player_stop(self):
        from nex.live.private_session import PrivateSession

        socket = SimpleNamespace(send_json=AsyncMock(), send_bytes=AsyncMock())
        state, grant = Mock(), Mock()
        state.speech.listen.return_value.vad.num_frames_required.return_value = 512
        grant.settings = private_voice.DEFAULTS | {"speakers": False}
        session = PrivateSession(socket, state, grant, "en", ZoneInfo("UTC"))
        session.expires = monotonic() + 3
        session.ever_ready = True
        ready = asyncio.Event()

        async def pending(*_):
            ready.set()
            await asyncio.Event().wait()

        with patch("nex.live.private_session.answer", side_effect=pending):
            await session.finished("turn", datetime.now(UTC), 1, b"audio", "What did I just do?")
            await asyncio.wait_for(ready.wait(), timeout=5)
            task = session.pending
            await session.pause()
            self.assertTrue(task.cancelled())
            self.assertEqual(socket.send_json.await_args.args[0], {"kind": "paused"})
            socket.send_bytes.assert_not_awaited()
            self.assertEqual(session.history, [])
            with self.assertRaises(AccessDenied):
                await session.send_audio(b"late")

    async def test_model_evidence_and_isolation(self):
        from nex.live.private_session import PrivateSession

        socket = SimpleNamespace(send_json=AsyncMock(), send_bytes=AsyncMock())
        dialogue, speech, grant = Mock(), Mock(), Mock()
        dialogue.mac = None
        grant.settings = private_voice.DEFAULTS | {"speakers": False}
        speech.listen.return_value.vad.num_frames_required.return_value = 512
        speech.speak.side_effect = lambda *_: iter([b"test"])
        dialogue.complete = AsyncMock(return_value=json.dumps({"speak": True, "language": "en", "text": "Fixture"}))
        state = SimpleNamespace(dialogue=dialogue, speech=speech, voices=Mock())
        session = PrivateSession(socket, state, grant, "auto", ZoneInfo("UTC"))
        session.expires = monotonic() + 100
        with patch("nex.live.private_reply.context", return_value={"activity": "studying"}):
            for question in ("How long have I studied?", "How much time did that take?"):
                await session.respond(datetime.now(UTC), b"audio", question)
                data = json.loads(dialogue.complete.await_args.args[1][1]["content"])
                self.assertEqual(data["request"], question)
                self.assertEqual(data["evidence"]["activity"], "studying")
            self.assertEqual(data["conversation"][0]["response"], "Fixture")
            dialogue.complete.return_value = ""
            with self.assertRaises(ValueError):
                await answer(dialogue, "What next?", [], "auto", ZoneInfo("UTC"), datetime.now(UTC))
        self.assertEqual(socket.send_bytes.await_count, 2)
        self.assertEqual(dialogue.memory.mock_calls, [])
        for event in socket.send_json.await_args_list:
            self.assertEqual(set(event.args[0]), {"kind"})
