"""Check private voice from a signed-in device through the private listening socket."""

import asyncio
import importlib.util
import json
import unittest
from datetime import UTC, datetime
from threading import Lock
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nex.live.access import LiveAccess
from nex.live.private_reply import context
from nex.live.voice_profiles import SAMPLE_BYTES, VoiceProfiles
from nex.privacy import private_voice
from test_hosted_accounts import HostedAccountFixture


@unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech environment")
class PrivateLiveTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        self.login = self.register_device("mac")
        self.device = self.accounts.authenticate(self.login["token"])
        self.launch = str(uuid4())

    def test_owner_voice_with_another_speaker_blocks_playback(self):
        from nex.live.private_session import accepts_audio

        room = Mock(lock=Lock())
        segments = room.speakers.process.return_value.sort_by_start_time
        owner = SimpleNamespace(speaker=0, start=0, end=2)
        segments.return_value = [owner]
        room.has_media.return_value = False
        room.voice.return_value = np.array([1., 0.])
        voices = VoiceProfiles(self.store.privacy, room, "fixture")
        sample = bytes(SAMPLE_BYTES)
        template = voices.enrollment(sample * 3)
        with self.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO voices VALUES(?,?)", ("mac", template))
        options = private_voice.DEFAULTS | {"voice": True}
        self.assertTrue(accepts_audio(options, voices, sample))
        segments.return_value = [owner, SimpleNamespace(speaker=1, start=1.6, end=3.5)]
        self.assertFalse(accepts_audio(options, voices, sample))
        self.assertFalse(accepts_audio(options | {"voice": False}, voices, sample))
        segments.return_value = [owner]
        room.voice.return_value = np.array([0., 1.])
        self.assertFalse(accepts_audio(options, voices, sample))

    def test_separate_speaker_turns_do_not_share_a_private_conversation(self):
        from nex.live.private_session import ConversationSpeaker, accepts_audio

        speaker = ConversationSpeaker()
        voices = Mock()
        voices.vector.side_effect = [np.array([1., 0.]), np.array([0., 1.]), np.array([1., 0.])]
        results = [accepts_audio(private_voice.DEFAULTS, voices, b"fixture", speaker) for _ in range(3)]
        self.assertEqual(results, [True, False, True])
        voices.identify.assert_not_called()

    def test_private_history_sources_are_read_only(self):
        with self.store.connect() as db:
            self.store.add_memory(db, "n-" + str(uuid4()), datetime.now(UTC).isoformat(),
                                  "note", "mac", "Fixture chess lesson Monday")
        data = context(self.store, "chess lesson", "UTC")
        self.assertEqual(data["archive"][0]["text"], "Fixture chess lesson Monday")
        self.assertIn("confirmed_habits", data["activities"])
        self.assertEqual(len(self.store.search("")), 1)

    def test_personal_check_in_lock_and_suppression(self):
        state = self.store.privacy
        private_voice.configure(state, [self.device.id], private_voice.DEFAULTS |
                                {"frequency": "never", "people": False, "speakers": False, "headphones": True})
        args = {"launch": self.launch, "locked": False, "headphones": True}
        self.assertTrue(private_voice.may_speak(state, self.device, **args))
        self.assertFalse(private_voice.may_speak(state, self.device, **(args | {"locked": True})))
        self.assertFalse(private_voice.may_speak(state, self.device, **(args | {"headphones": False})))
        private_voice.protect_speech(state)
        self.assertFalse(private_voice.may_speak(state, self.device, **args))
        self.assertTrue(private_voice.may_speak(state, self.device, **args, protected=True))
        self.request("POST", "privacy/private-voice/lock", self.login["token"], body={})
        self.assertFalse(private_voice.may_speak(state, self.device, **args, protected=True))

    def test_live_disconnect_and_reconnect_with_same_grant_and_no_saved_turn(self):
        from nex.live.private_session import install_private_voice

        app = FastAPI()
        voice = Mock()
        voice.listen.return_value.prime_vad = AsyncMock()
        voice.listen.return_value.smart.cleanup = AsyncMock()
        voice.listen.return_value.vad.cleanup = AsyncMock()
        dialogue = Mock(memory=self.store, mac=None)
        dialogue.complete = AsyncMock(return_value=json.dumps({"speak": True, "language": "en", "text": "Fixture"}))
        voice.speak.side_effect = lambda *_: iter([b"synthetic reply"])
        state = SimpleNamespace(active=asyncio.Lock(), dialogue=dialogue, speech=voice, voices=Mock())
        host = SimpleNamespace(accounts=self.accounts, workspace=AsyncMock(return_value=state))
        app.add_middleware(LiveAccess, workspaces=lambda: host, loopback=True)
        install_private_voice(app)
        client = self.enterContext(TestClient(app))
        headers = {"Authorization": "Bearer " + self.login["token"]}
        path = "/v2/private-live"
        private_voice.configure(self.store.privacy, [self.device.id], private_voice.DEFAULTS |
                                {"frequency": "never", "people": False, "speakers": False})
        welcome = {"language": "en", "zone": "UTC"}

        class Endpoint:
            def __init__(self, listener, started, finished, progress):
                self.started, self.finished = started, finished

            async def receive(self, raw):
                await self.started("question", 0)
                await self.finished("question", datetime.now(UTC), len(raw), raw, "What's on my calendar?")

        with patch("nex.live.private_session.TurnAudio", Endpoint):
            for _ in range(2):
                auth = self.request("POST", "privacy/private-voice/open", self.login["token"], body={"launch": self.launch})
                with client.websocket_connect(path, headers=headers) as socket:
                    socket.send_json(welcome | {"ticket": auth["ticket"]})
                    self.assertEqual(socket.receive_json()["kind"], "private_ready")
                    socket.send_json({"kind": "presence", "locked": False})
                    self.assertEqual(socket.receive_json()["kind"], "listening")
                    socket.send_bytes(b"synthetic")
                    self.assertEqual(socket.receive_json()["kind"], "turn")
                    self.assertEqual(socket.receive_json()["kind"], "thinking")
                    self.assertEqual(socket.receive_bytes(), b"synthetic reply")
                    self.assertEqual(socket.receive_json()["kind"], "listening")
                    socket.send_json({"kind": "presence", "locked": True})
                    self.assertEqual(socket.receive_json()["kind"], "paused")
                    socket.send_json({"kind": "presence", "locked": False})
                    self.assertEqual(socket.receive_json()["kind"], "listening")
                self.assertEqual(json.loads(dialogue.complete.await_args.args[1][1]["content"])["conversation"], [])
                self.assertEqual(self.store.search(""), [])
            with client.websocket_connect(path, headers=headers) as socket:
                socket.send_json(welcome | {"ticket": auth["ticket"]})
                with self.assertRaises(WebSocketDisconnect):
                    socket.receive_json()
