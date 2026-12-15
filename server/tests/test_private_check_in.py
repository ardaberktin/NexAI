"""Temporary personal check-ins never enter ordinary voice, Chat or recordings."""

import asyncio
import importlib.util
import json
import unittest
from datetime import UTC, datetime, timedelta
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nex.activities import coaching
from nex.activities.observations import record_camera
from nex.live.access import LiveAccess
from nex.privacy import check_in_voice, private_voice
from nex.privacy.state import AccessDenied
from test_hosted_accounts import AUDIO, HostedAccountFixture

BASE = "privacy/private-voice/"


class PrivateCheckInTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        login = self.register_device("mac")
        self.token, self.workspace = login["token"], self.unlock(login)
        self.client = self.accounts.authenticate(self.token)
        self.phone = self.register_device("iphone")["token"]
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))
        private_voice.configure(self.store.privacy, [self.client.id], private_voice.DEFAULTS | {
            "frequency": "never", "people": False, "speakers": False, "headphones": True,
        })
        policy = coaching.DEFAULTS | {"enabled": True, "spoken": True, "personal": True, "quiet": False}
        coaching.settings(self.store, policy)
        at = datetime.now(UTC) - timedelta(seconds=5)
        record_camera(self.store, identifier=str(uuid4()), device="mac", observed=at, seconds=3,
                      activities=[{"category": "break", "detail": "Synthetic activity"}])
        model = Mock(side_effect=['{"decision":"speak","message":"Private fixture","habit":""}',
                                  '{"message":"General fixture"}'])
        coaching.evaluate(self.store, model, at)
        card = self.post("privacy/check-in", {"unlocked": True, "revalidate": True})
        self.body = {"id": card["speech"], "launch": str(uuid4()), "headphones": True, "locked": False}
        self.assertTrue(self.post("workspace/activity-speech", self.body)["authorized"])

    def post(self, path, body, status=200):
        return self.request("POST", path, self.token, body=body, workspace=self.workspace, status=status)

    def pause(self):
        return self.request("GET", BASE + "pause", self.phone, headers={"X-Nex-Check-In": "1"})

    def grant(self):
        reply = self.post(BASE + "check-in", self.body)
        return check_in_voice.begin(self.store, self.client, reply["ticket"])

    def test_ticket_bound_to_speech_workspace_owner_and_one_connection(self):
        self.request("POST", BASE + "check-in", self.token, body=self.body, status=403)
        for change in ({"id": str(uuid4())}, {"locked": True}):
            self.post(BASE + "check-in", self.body | change, status=403)
        ticket = self.post(BASE + "check-in", self.body)["ticket"]
        self.post(BASE + "check-in", self.body, status=403)
        with self.assertRaises(AccessDenied):
            check_in_voice.begin(self.store, self.accounts.authenticate(self.phone), ticket)
        with self.assertRaises(AccessDenied):
            private_voice.begin(self.store.privacy, self.client, ticket)
        grant = check_in_voice.begin(self.store, self.client, ticket)
        with self.assertRaises(AccessDenied):
            check_in_voice.begin(self.store, self.client, ticket)
        self.post("privacy/lock", {})
        with self.assertRaises(AccessDenied):
            grant.check()

    def test_private_lock_revokes_reply(self):
        grant = self.grant()
        self.post(BASE + "lock", {})
        with self.assertRaises(AccessDenied):
            grant.check()

    def test_playback_policy_rechecked_before_ticket(self):
        self.post(BASE + "check-in", self.body | {"headphones": False}, status=403)
        self.post(BASE + "check-in", self.body, status=403)

    def test_remote_recorder_protected_until_guard_ends_and_upload_discarded(self):
        self.assertEqual(self.request("GET", BASE + "pause", self.phone), {"pause": True})
        initial = self.pause()
        self.assertTrue(initial["pause"])
        self.assertIn("checkIn", initial)
        grant = self.grant()
        grant.playback_finished = True
        start = datetime.now(UTC).isoformat()
        grant.close()
        self.assertEqual(initial, self.pause())
        self.assertFalse(self.post("workspace/activity-speech", self.body | {"renew": True})["authorized"])
        with patch("nex.privacy.check_in_voice.time", return_value=time() + 5):
            self.assertEqual(self.pause(), initial | {"pause": False})
        receipt = self.request("PUT", "recordings/" + str(uuid4()), self.phone, body=AUDIO, headers={
            "Content-Type": "audio/mp4", "X-Nex-Started": start, "X-Nex-Duration": "1.0", "X-Nex-Mode": "ambient"})
        self.assertTrue(receipt["discarded"])

    def test_failed_handoff_leaves_original_guard_but_manual_session_cancels_return(self):
        grant = self.grant()
        grant.close()
        with patch("nex.privacy.check_in_voice.time", return_value=time() + 15):
            self.assertTrue(self.pause()["pause"])
        ticket = self.post(BASE + "open", {"launch": self.body["launch"]})["ticket"]
        private_voice.begin(self.store.privacy, self.client, ticket).close()
        self.assertEqual(self.pause(), {"pause": True})
        with patch("nex.privacy.check_in_voice.time", return_value=time() + 60):
            self.assertEqual(self.pause(), {"pause": False})

    def test_reply_does_not_mint_or_renew_manual_authorization(self):
        grant = self.grant()
        grant.check(interaction=True)
        with self.store.privacy.transaction() as db:
            self.assertIsNone(db.execute("SELECT * FROM private_voice_grants").fetchone())
        with patch("nex.privacy.check_in_voice.time", return_value=grant.deadline + 1), self.assertRaises(AccessDenied):
            grant.check()

    @unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech environment")
    def test_natural_replies_share_private_context_only_after_playback_and_end_on_silence(self):
        from nex.live.private_session import install_private_voice

        app = FastAPI()
        voice = Mock()
        voice.listen.return_value.prime_vad = AsyncMock()
        voice.listen.return_value.smart.cleanup = AsyncMock()
        voice.listen.return_value.vad.cleanup = AsyncMock()
        voice.speak.side_effect = lambda *_: iter([b"synthetic reply"])
        dialogue = Mock(memory=self.store, mac=None)
        dialogue.complete = AsyncMock(return_value='{"speak":true,"language":"en","text":"Fixture"}')
        state = SimpleNamespace(active=asyncio.Lock(), dialogue=dialogue, speech=voice, voices=Mock())
        host = SimpleNamespace(accounts=self.accounts, workspace=AsyncMock(return_value=state))
        app.add_middleware(LiveAccess, workspaces=lambda: host, loopback=True)
        install_private_voice(app)

        class Endpoint:
            def __init__(self, listener, started, finished, progress):
                self.started, self.finished = started, finished

            async def receive(self, raw):
                await self.started("turn", 0)
                await self.finished("turn", datetime.now(UTC), len(raw), raw, raw.decode())

        ticket = self.post(BASE + "check-in", self.body)["ticket"]
        self.enterContext(patch("nex.live.private_session.TurnAudio", Endpoint))
        self.enterContext(patch("nex.live.private_session.CHECK_IN_SILENCE", 0.25))
        client = self.enterContext(TestClient(app))
        with client.websocket_connect("/v2/private-live", headers={"Authorization": "Bearer " + self.token}) as ws:
            ws.send_json({"language": "auto", "zone": "UTC", "check_in_ticket": ticket})
            self.assertEqual(ws.receive_json()["kind"], "private_ready")
            ws.send_json({"kind": "presence", "locked": False, "headphones": True})
            self.assertEqual(ws.receive_json()["kind"], "listening")
            ws.send_bytes(b"playback echo")
            ws.send_json({"kind": "check_in_finished"})
            for question in ("Sounds good", "What did I do before that?"):
                ws.send_bytes(question.encode())
                self.assertEqual(ws.receive_json()["kind"], "turn")
                self.assertEqual(ws.receive_json()["kind"], "thinking")
                self.assertEqual(ws.receive_bytes(), b"synthetic reply")
                self.assertEqual(ws.receive_json()["kind"], "listening")
                data = json.loads(dialogue.complete.await_args.args[1][1]["content"])
                self.assertEqual(data["request"], question)
                self.assertEqual(data["conversation"][0], {"response": "Private fixture"})
                self.assertEqual(data["evidence"]["activities"]["last_check_in"]["message"], "Private fixture")
            self.assertEqual(ws.receive_json()["kind"], "check_in_ended")
        self.assertEqual(dialogue.complete.await_count, 2)
        self.assertEqual(self.store.search(""), [])
