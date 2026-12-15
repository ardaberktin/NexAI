"""Exercise a real activity claim, authenticated opening, live turns and their archive."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from nex.activities import coaching, playback
from nex.activities.observations import record_camera
from nex.live.check_in import LiveCheckIn
from nex.live.session import Session
from nex.live_memory import LiveMemory
from nex.privacy import private_voice
from nex.privacy.state import digest
from nex.store import Store
from nex.workspace_content import chat_history

PUBLIC = "A check-in card is ready."
PRIVATE = "Confidential activity details."
WRITTEN = '{"message":"Your card is at the top of Nex.","language":"en"}'


class LiveInvitationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(path, 0, 2**20)
        self.client = SimpleNamespace(id=str(uuid4()), role="mac")
        self.ws = SimpleNamespace(scope={"nex.client": self.client}, headers={"x-nex-workspace": "synthetic"},
                                  send_json=AsyncMock(), send_bytes=AsyncMock())
        with self.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO sessions VALUES(?,'mac',NULL)", (digest("synthetic"),))
            db.execute("INSERT INTO session_devices VALUES(?,?)", (digest("synthetic"), self.client.id))
        policy = coaching.DEFAULTS | {"enabled": True, "spoken": True, "locked": True, "quiet": False, "cooldown": 1}
        coaching.settings(self.store, policy)
        anchor = datetime.now(UTC) - timedelta(seconds=4)
        self.observe("break", anchor)
        generator = Mock(side_effect=[json.dumps({"decision": "speak", "message": PRIVATE}),
                                      json.dumps({"message": PUBLIC})])
        coaching.evaluate(self.store, generator, anchor)
        self.dialogue = Mock(memory=LiveMemory(path), classify=AsyncMock())
        self.state = SimpleNamespace(dialogue=self.dialogue, attention=SimpleNamespace(room=None, dialogue=self.dialogue))
        self.speech = Mock()
        self.speech.listen.return_value.vad.num_frames_required.return_value = 512
        self.speech.speak.side_effect = lambda *_: iter([bytes(24000)])

    def observe(self, category, at):
        record_camera(self.store, identifier=str(uuid4()), device="mac", observed=at, seconds=3,
                      activities=[{"category": category, "detail": PRIVATE}])

    def claim(self, unlocked):
        return coaching.claim(self.store, "mac", unlocked=unlocked, client=self.client, revalidate=True)

    def start(self, unlocked):
        return {"check_in": self.claim(unlocked)["invitation"], "check_in_unlocked": unlocked, "wake": False}

    async def open(self, unlocked=True):
        self.hello = self.start(unlocked)
        check_in = await LiveCheckIn.claim(self.ws, "mac", self.hello, self.state)
        verifier = SimpleNamespace(check=AsyncMock(side_effect=lambda audio, language, text: text))
        self.session = Session(self.ws, "mac", "auto", "UTC", False, self.speech, self.dialogue, verifier,
                               check_in=check_in, local_chime=True, archive_progress=True, playback_pause=True)
        self.speech.speak.assert_not_called()
        await self.session.receive_audio(bytes(1024))
        await self.session.playback
        self.assertEqual(self.session.input.position, 512)
        return self.session

    async def speak(self, words, *outputs):
        self.dialogue.classify.side_effect = outputs
        key = str(uuid4())
        await self.session.start_turn(key, 512)
        await self.session.pause_reply(words)
        await self.session.finish_turn(key, datetime.now(UTC), 32000, b"synthetic", words)
        if self.session.playback:
            await self.session.playback

    def kinds(self):
        return [call.args[0]["kind"] for call in self.ws.send_json.call_args_list]

    def card_context(self, words):
        messages = self.dialogue.classify.await_args.args[0]
        data = json.loads(messages[-1]["content"])
        self.assertEqual(data["invitation"], PUBLIC)
        self.assertEqual(data["reply"], words)
        self.assertNotIn(PRIVATE, str(messages))
        return data["delivery"]["card"]

    async def test_unlocked_short_reply_then_ordinary_question_with_history(self):
        session = await self.open()
        self.assertEqual(self.kinds(), ["check_in_start", "check_in_end"])
        self.speech.speak.assert_called_once_with(PUBLIC, "auto")
        self.assertFalse(playback.confirm(self.store, self.client, self.hello["check_in"], True))
        with self.assertRaises(ValueError):
            await LiveCheckIn.claim(self.ws, "mac", self.hello, self.state)
        await self.speak("Sure", "1", WRITTEN)
        self.assertEqual(self.card_context("Sure"), {"state": "visible", "position": "top of the Nex window"})
        self.assertIn("stop_audio", self.kinds())
        self.assertNotIn("chime", self.kinds())
        self.assertEqual(session.history[0]["text"], "Sure")
        self.assertEqual(session.history[1]["text"], json.loads(WRITTEN)["message"])
        self.dialogue.live_reply = AsyncMock(return_value=(
            {"engine": "local_model", "text": "Grounded result", "language": "en", "sources": []}, False))
        await self.speak("How far is the moon?", "4")
        turn, history, _ = self.dialogue.live_reply.await_args.args
        self.assertEqual(turn.text, "How far is the moon?")
        self.assertEqual(history, session.history[:2])
        self.assertEqual(len(chat_history(self.store)), 4)
        self.assertNotIn(PRIVATE, str(self.dialogue.mock_calls) + str(self.ws.send_json.mock_calls))
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM live_turn_results WHERE reply IS NOT NULL").fetchone()[0], 2)
        session.last_turn = session.audible_until = monotonic() - 21
        self.assertTrue(session.timed_out())

    async def test_silence_background_and_echo_never_publish_or_extend(self):
        session = await self.open(False)
        initial = session.last_turn
        with self.store.connect() as db:
            deadline = db.execute("SELECT card_until FROM activity_review").fetchone()[0]
        await self.speak(PUBLIC)
        await self.speak("card is ready")
        self.assertNotIn("pause_audio", self.kinds())
        self.dialogue.classify.assert_not_called()
        await self.speak("Josh, there's coffee", "0")
        self.assertIn("resume_audio", self.kinds())
        self.assertIn("progress", self.kinds())
        self.assertNotIn("turn", self.kinds())
        self.assertEqual(session.last_turn, initial)
        self.assertEqual(chat_history(self.store), [])
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT card_until FROM activity_review").fetchone()[0], deadline)
        session.last_turn = session.audible_until = monotonic() - 13
        self.assertTrue(session.timed_out())

    async def test_only_open_the_reply_window_after_sending_the_first_chunk(self):
        accepting = []

        async def send_chunk(data):
            self.assertIn("check_in_start", self.kinds())
            self.assertNotIn("check_in_end", self.kinds())
            accepting.append(self.session.check_in.started)

        self.ws.send_bytes.side_effect = send_chunk
        await self.open()
        self.assertEqual(accepting, [False, True, True])

    async def test_one_word_from_invitation_is_still_checked_as_a_possible_reply(self):
        from pipecat.audio.vad.vad_analyzer import VADState

        session = await self.open()
        self.dialogue.classify.side_effect = ["1", WRITTEN]
        session.listening.vad.analyze_audio = AsyncMock(return_value=VADState.SPEAKING)
        session.listening.feed.return_value = "rea"
        session.listening.finish.return_value = "Ready!"
        await session.receive_audio(bytes(6 * 1024))
        self.assertNotIn("pause_audio", self.kinds())
        await session.input.flush()
        await session.playback
        self.assertEqual(session.history[0]["text"], "Ready!")
        self.assertIn("stop_audio", self.kinds())

    async def test_accepting_while_locked_only_exposes_card_after_unlock_on_same_device(self):
        await self.open(False)
        await self.speak("Yeah, what's up?", "1", '{"message":"Unlock within a minute to view it.","language":"en"}')
        card = self.card_context("Yeah, what's up?")
        self.assertEqual(card["state"], "awaiting_workspace")
        self.assertEqual(card["expires_in_seconds"], 60)
        self.assertNotIn(PRIVATE, str(self.dialogue.mock_calls))
        self.assertFalse(self.claim(False))
        other = SimpleNamespace(id="other")
        self.assertFalse(coaching.claim(self.store, "mac", unlocked=True, client=other))
        self.assertEqual(self.claim(True), {"message": PRIVATE})
        self.assertFalse(self.claim(True))

    async def test_becoming_active_before_a_reply_reveals_card_once_even_with_late_acceptance(self):
        await self.open(False)
        self.assertFalse(self.claim(False))
        self.assertEqual(self.claim(True), {"message": PRIVATE})
        await self.speak("Show me", "1", WRITTEN)
        self.assertEqual(self.card_context("Show me"), {"state": "delivered", "position": "top of the Nex window"})
        self.assertFalse(self.claim(True))
        self.assertNotIn(PRIVATE, str(self.ws.send_json.mock_calls))

    async def test_declining_while_away_withdraws_card_before_unlock(self):
        await self.open(False)
        await self.speak("No thanks", "2", '{"message":"Understood.","language":"en"}')
        self.assertFalse(self.claim(True))

    async def test_deferring_while_away_withdraws_card_before_unlock(self):
        await self.open(False)
        await self.speak("Later please", "3", "0", '{"message":"Okay.","language":"en"}')
        self.assertFalse(self.claim(True))

    async def test_changed_activity_while_away_does_not_prompt_to_open_a_stale_card(self):
        await self.open(False)
        self.observe("call", datetime.now(UTC))
        await self.speak("Where can I see it?", "1", '{"message":"That card has expired.","language":"en"}')
        self.assertEqual(self.card_context("Where can I see it?"), {"state": "expired"})
        self.assertFalse(self.claim(True))

    async def test_decline_ends_session_even_with_more_mic_audio(self):
        session = await self.open()
        await self.speak("No thanks", "2", '{"message":"Understood.","language":"en"}')
        self.assertTrue(session.check_in.ending)
        await session.receive_audio(bytes(1024))
        self.assertEqual(self.kinds().count("turn"), 1)
        session.last_turn = session.audible_until = monotonic() - 1
        self.assertTrue(session.timed_out())

    async def test_delay_pauses_review_without_changing_preferences_or_forcing_speech(self):
        await self.open()
        before = coaching.settings(self.store)["settings"]
        await self.speak("Give me twenty more minutes", "3", "20", '{"message":"Sure.","language":"en"}')
        self.assertEqual(before, coaching.settings(self.store)["settings"])
        later = datetime.now(UTC) + timedelta(minutes=19)
        generate = Mock(return_value='{"decision":"silent"}')
        self.observe("work", later)
        coaching.evaluate(self.store, generate, later)
        generate.assert_not_called()
        self.observe("break", later + timedelta(minutes=2))
        coaching.evaluate(self.store, generate, later + timedelta(minutes=2))
        generate.assert_called_once()
        self.assertFalse(self.claim(True))

    async def test_wrong_device_invalid_session_mixed_modes_fail_before_playback(self):
        hello = self.start(True)
        for device, overrides in (("watch", {}), ("mac", {"wake": True}), ("mac", {"check_in_unlocked": False}),
                                  ("mac", {"attention_ticket": "other"}), ("mac", {"daybook_day": "2026-01-01"})):
            with self.assertRaises(ValueError):
                await LiveCheckIn.claim(self.ws, device, hello | overrides, self.state)
        self.ws.headers.clear()
        with self.assertRaises(ValueError):
            await LiveCheckIn.claim(self.ws, "mac", hello, self.state)
        self.ws.scope["nex.client"] = SimpleNamespace(id="other", role="mac")
        self.ws.headers["x-nex-workspace"] = "synthetic"
        with self.assertRaises(ValueError):
            await LiveCheckIn.claim(self.ws, "mac", hello, self.state)

    async def test_activity_change_during_synthesis_sends_no_audio(self):
        def changed(*args):
            self.observe("call", datetime.now(UTC))
            return iter([bytes(512)])

        self.speech.speak.side_effect = changed
        session = await self.open()
        self.assertTrue(session.check_in.ending)
        self.ws.send_bytes.assert_not_awaited()

    async def test_private_suppression_stops_new_turn(self):
        await self.open()
        private_voice.protect_speech(self.store.privacy)
        await self.speak("Go on", "1")
        self.assertNotIn("turn", self.kinds())
        self.assertIn("check_in_unavailable", self.kinds())

    async def test_model_failure_is_status_without_invented_speech(self):
        await self.open()
        await self.speak("Please go on", "")
        self.assertNotIn("turn", self.kinds())
        self.assertIn("check_in_unavailable", self.kinds())
        self.speech.speak.assert_called_once()

    async def test_room_failure_during_recognition_still_blocks_the_check_in(self):
        from pipecat.audio.vad.vad_analyzer import VADState

        room = self.state.attention.room = Mock(busy=Mock(side_effect=RuntimeError()))
        session = await self.open()
        session.listening.vad.analyze_audio = AsyncMock(return_value=VADState.SPEAKING)
        session.listening.finish.return_value = "Sure"
        await session.receive_audio(bytes(1024))
        await session.input.flush()
        room.busy.assert_called_once_with(bytes(1024), b"")
        self.dialogue.classify.assert_not_called()
        self.assertNotIn("turn", self.kinds())
        self.assertIn("check_in_unavailable", self.kinds())
        self.assertIsNone(session.input.room_check)
