import asyncio
import importlib.util
import unittest
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock


@unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech virtual environment")
class LiveInterruptionTests(unittest.IsolatedAsyncioTestCase):
    def make_session(self, *, gate=None, enabled=True):
        from pipecat.audio.vad.vad_analyzer import VADState

        from nex.live.session import Session

        self.socket = SimpleNamespace(send_json=AsyncMock(), send_bytes=AsyncMock())
        self.dialogue = Mock()
        self.result = {"text": "First, rinse the rice.", "engine": "local_model", "language": "en", "sources": []}
        self.dialogue.live_reply = AsyncMock(return_value=(self.result, False))
        self.verifier = SimpleNamespace(check=AsyncMock(side_effect=lambda audio, language, text: text))
        speech = Mock()
        self.listener = speech.listen.return_value
        self.listener.vad.num_frames_required.return_value = 512
        self.listener.vad.analyze_audio = AsyncMock(return_value=VADState.SPEAKING)
        self.listener.feed.return_value = ""
        self.listener.finish.return_value = "What was the first step?"
        speech.speak.side_effect = lambda *_: iter([bytes(480_000)])
        self.session = Session(self.socket, "mac", "en", "UTC", False, speech, self.dialogue,
                               self.verifier, gate=gate, local_chime=True, playback_pause=enabled)
        return self.session

    def events(self):
        return [call.args[0]["kind"] for call in self.socket.send_json.await_args_list]

    async def queued_reply(self, **options):
        session = self.make_session(**options)
        await session.begin_with_question("How do I cook rice?")
        await session.playback
        await session.send_audio(bytes(480_000))
        self.socket.send_json.reset_mock()
        return session

    async def test_pause_before_recognition_then_replace_queued_speech_once(self):
        for words in ("Stop there. What was the first step?", "Could you repeat that opening step?"):
            with self.subTest(words=words):
                session = await self.queued_reply()
                self.listener.finish.return_value = words
                await session.input.receive(bytes(1024))
                self.assertEqual(self.events(), [])
                await session.input.receive(bytes(1024 * 8))
                self.assertEqual(self.events(), ["pause_audio"])
                self.verifier.check.assert_not_awaited()
                self.dialogue.memory.save_result.assert_not_called()
                await session.input.flush()
                await session.playback
                self.assertEqual(self.events(), ["pause_audio", "stop_audio", "turn", "chime",
                                                 "turn_end", "speaker", "reply"])
                self.assertEqual(self.socket.send_json.await_args_list[2].args[0]["start"], 0)
                self.verifier.check.assert_awaited_once_with(bytes(1024 * 9), "en", words)
                turn, history, _ = self.dialogue.live_reply.await_args.args
                self.assertEqual(turn.text, words)
                self.assertEqual(history[-1]["text"], self.result["text"])
                self.assertEqual(self.dialogue.live_reply.await_count, 2)

    async def test_rejected_room_speech_resumes_queue_and_preserves_remaining_time(self):
        gate = SimpleNamespace(resolve=AsyncMock(return_value=""))
        session = await self.queued_reply(gate=gate)
        self.listener.finish.return_value = "Pass the rice to her."
        await session.input.receive(bytes(1024 * 5))
        self.assertEqual(self.events(), ["pause_audio"])
        session.paused_at -= 3
        previous_end = session.audible_until
        await session.input.flush()
        self.assertEqual(self.events(), ["pause_audio", "resume_audio", "progress"])
        self.assertGreaterEqual(session.audible_until, previous_end + 3)
        gate.resolve.assert_awaited_once()
        self.dialogue.live_reply.assert_awaited_once()
        self.dialogue.memory.save_result.assert_not_called()

    async def spoken_reply(self, gate=None):
        session = self.make_session(gate=gate)

        async def speak(turn, history, emit, **options):
            emit(self.result["text"], "en")
            return self.result | {"text": self.result["text"] + " Extra written detail."}, False

        self.dialogue.live_reply.side_effect = speak
        await session.begin_with_question("How do I cook rice?")
        await session.playback
        self.dialogue.live_reply.side_effect = None
        self.socket.send_json.reset_mock()
        return session

    async def test_playback_fragments_cannot_pause_or_open_a_turn_even_when_verification_lags(self):
        for automatic in (False, True):
            gate = SimpleNamespace(resolve=AsyncMock()) if automatic else None
            session = await self.spoken_reply(gate)
            await session.input.receive(bytes(1024 * 5))
            self.listener.feed.return_value = "Rinse the ri"
            self.listener.finish.return_value = "Rinse the RICE!"
            await session.input.receive(bytes(1024 * 4))
            self.assertEqual(self.events(), [])
            session.audible_until = monotonic() - 2
            await session.input.flush()
            self.assertEqual(self.events(), ["progress"])
            self.dialogue.memory.save_result.assert_not_called()
            self.dialogue.live_reply.assert_awaited_once()
            if gate:
                gate.resolve.assert_not_awaited()

    async def test_distinct_speech_after_matching_partial_still_interrupts(self):
        session = await self.spoken_reply()
        self.listener.feed.return_value = "First"
        await session.input.receive(bytes(1024 * 5))
        self.assertEqual(self.events(), [])
        self.listener.finish.return_value = self.listener.feed.return_value = "First, how much water?"
        await session.input.receive(bytes(1024 * 2))
        self.assertEqual(self.events(), ["pause_audio"])
        await session.input.flush()
        await session.playback
        self.assertIn("stop_audio", self.events())
        self.assertEqual(self.dialogue.live_reply.await_args.args[0].text, "First, how much water?")

    async def test_unfinished_echo_with_no_verified_words_leaves_the_next_interruption_available(self):
        session = await self.spoken_reply()
        self.listener.feed.return_value = "the"
        self.listener.finish.return_value = "..."
        await session.input.receive(bytes(1024 * 5))
        await session.input.flush()
        self.assertEqual(self.events(), ["progress"])
        self.listener.feed.return_value = self.listener.finish.return_value = "Wait!"
        await session.input.receive(bytes(1024 * 5))
        self.assertEqual(self.events(), ["progress", "pause_audio"])
        await session.input.flush()
        await session.playback
        self.assertEqual(self.dialogue.live_reply.await_args.args[0].text, "Wait!")

    async def test_only_recently_spoken_output_can_be_echo(self):
        for seconds, words, rejected in (
            (0.1, "First, rinse the rice.", True),
            (1, "First, rinse the rice.", False),
            (0, "Extra written detail.", False),
        ):
            session = await self.spoken_reply()
            session.audible_until = monotonic() - seconds
            self.listener.finish.return_value = words
            await session.input.receive(bytes(1024))
            await session.input.flush()
            await session.playback
            self.assertEqual("turn" in self.events(), not rejected)

    async def test_short_noise_idle_and_legacy_clients_never_pause(self):
        for enabled, audible, frames in ((True, True, 2), (True, False, 6), (False, True, 6)):
            with self.subTest(enabled=enabled, audible=audible, frames=frames):
                session = await self.queued_reply(enabled=enabled, gate=SimpleNamespace(resolve=AsyncMock(return_value="")))
                if not audible:
                    session.audible_until = monotonic() - 1
                await session.input.receive(bytes(1024 * frames))
                await session.input.flush()
                self.assertEqual(self.events(), ["progress"])

    async def test_speech_in_flight_is_held_until_verification_or_discarded(self):
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                await self.check_stream(accepted)

    async def test_interrupted_public_writer_keeps_sent_context_only_in_the_call(self):
        for public in (True, False):
            with self.subTest(public=public):
                await self.check_history(public)

    async def test_disconnect_during_speaker_check_keeps_the_accepted_question_private(self):
        from nex.privacy.requests import inbox
        from nex.store import Store

        session = self.make_session()
        store = self.dialogue.memory = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        started = asyncio.Event()

        async def send(event):
            if event["kind"] == "speaker":
                started.set()
                await asyncio.Event().wait()

        self.socket.send_json.side_effect = send
        await session.begin_with_question("What do you notice nearby?")
        await asyncio.wait_for(started.wait(), 2)
        await session.interrupt()
        self.dialogue.live_reply.assert_not_awaited()
        [item] = inbox(store.privacy, failures=True)["items"]
        self.assertEqual(item["question"], "What do you notice nearby?")
        self.assertEqual(item["failure_code"], "routing_failed")
        self.assertIsNone(item["answer"])
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memory").fetchone()[0], 0)

    async def test_unexpected_response_failure_is_an_operational_event(self):
        session = self.make_session()
        self.dialogue.live_reply.side_effect = RuntimeError("Synthetic model details")
        with self.assertLogs("nex.live.session", level="WARNING") as captured:
            await session.begin_with_question("Can you hear that?")
            await session.playback
        self.assertNotIn("Synthetic model details", str(captured.output))
        event = self.socket.send_json.await_args.args[0]
        self.assertEqual((event["kind"], event["reply"]["engine"], event["reply"]["text"]),
                         ("reply", "reply_failed", ""))
        self.socket.send_bytes.assert_not_awaited()

    async def check_history(self, public):
        session = self.make_session()
        sent = asyncio.Event()

        async def stream(turn, history, emit, **options):
            turn.streaming_public = public
            emit("First, rinse the rice.", "en")
            await asyncio.Event().wait()

        self.socket.send_bytes.side_effect = lambda _: sent.set()
        self.dialogue.live_reply.side_effect = stream
        await session.begin_with_question("How do I cook rice?")
        await asyncio.wait_for(sent.wait(), 2)
        await session.input.receive(bytes(1024 * 6))
        self.dialogue.live_reply.side_effect = None
        await session.input.flush()
        await session.playback
        history = self.dialogue.live_reply.await_args.args[1]
        expected = ["How do I cook rice?", "First, rinse the rice."] if public else []
        self.assertEqual([row["text"] for row in history], expected)
        self.dialogue.memory.save_turn_reply.assert_called_once()
        self.assertEqual(self.dialogue.memory.save_turn_reply.call_args.args[0].text, self.listener.finish.return_value)

    async def check_stream(self, accepted):
        session = self.make_session()
        sent, release, generated = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def stream(turn, history, emit, **options):
            emit("First.", "en")
            await release.wait()
            emit("Second.", "en")
            generated.set()
            return self.result, False

        async def received(_data):
            sent.set()

        self.socket.send_bytes.side_effect = received
        self.dialogue.live_reply.side_effect = stream
        await session.begin_with_question("Tell me about lunch.")
        old = session.playback
        async with asyncio.timeout(3):
            await sent.wait()
            self.socket.send_json.reset_mock()
            self.listener.feed.return_value = "Another speaker"
            await session.input.receive(bytes(1024 * 6))
            self.assertEqual(self.events(), ["pause_audio"])
            release.set()
            await generated.wait()
            self.dialogue.live_reply.side_effect = None
            self.socket.send_bytes.assert_awaited_once()
            if not accepted:
                self.listener.finish.return_value = "..."
            await session.input.flush()
            await session.playback
        if accepted:
            self.assertTrue(old.cancelled())
            self.socket.send_bytes.assert_awaited_once()
            self.assertIn("stop_audio", self.events())
            self.assertNotIn("resume_audio", self.events())
        else:
            self.assertIs(old, session.playback)
            self.assertEqual(self.socket.send_bytes.await_count, 2)
            self.assertEqual(self.events(), ["pause_audio", "resume_audio", "progress", "reply"])
