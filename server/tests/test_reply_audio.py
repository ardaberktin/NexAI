"""Check when speech becomes playable and what an interrupted listener actually received."""

import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, Mock

from nex.live.reply_audio import ReplyAudio, english_phrases

OPENING = "The card is already visible at the top of the Nex app."


class ReplyAudioTests(unittest.IsolatedAsyncioTestCase):
    def test_keep_short_answers_and_measurements_together(self):
        for text in ("The answer is four.", "Uninterrupted" * 8):
            self.assertEqual(english_phrases(text), (text,))
        text = "The temperature is about 21.5 degrees Celsius today."
        self.assertIn("21.5 degrees", " | ".join(english_phrases(text)))

    async def test_first_phrase_is_playable_while_the_rest_is_rendering(self):
        loop = asyncio.get_running_loop()
        waiting, release = asyncio.Event(), threading.Event()
        finished = asyncio.Event()
        speech, send, drained = Mock(), AsyncMock(), AsyncMock(side_effect=finished.set)

        def render(text, language):
            if text == "at the top of the Nex app.":
                loop.call_soon_threadsafe(waiting.set)
                release.wait(3)
            yield text.encode()

        speech.speak = render
        output = ReplyAudio(speech, send)
        output.enqueue(OPENING, "en")
        task = asyncio.create_task(output.play(drained))
        try:
            await asyncio.wait_for(waiting.wait(), 2)
            send.assert_awaited_once_with(b"The card is already visible")
            self.assertEqual(output.sent, ["The card is already visible"])
            drained.assert_not_awaited()
            release.set()
            await asyncio.wait_for(finished.wait(), 2)
            output.finish()
            await task
            self.assertEqual(" ".join(output.sent), OPENING)
            self.assertEqual(send.await_count, 2)
            drained.assert_awaited_once()
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_cancellation_during_send_never_records_the_unsent_tail(self):
        tail = asyncio.Event()
        speech = Mock()
        speech.speak.side_effect = lambda text, _: iter([text.encode()])

        async def send(data):
            if data.startswith(b"at the top"):
                tail.set()
                await asyncio.Event().wait()

        output = ReplyAudio(speech, send)
        output.enqueue(OPENING, "en")
        output.finish()
        task = asyncio.create_task(output.play())
        try:
            await asyncio.wait_for(tail.wait(), 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(output.sent, ["The card is already visible"])

    async def test_natively_streamed_voice_keeps_one_phrase_and_all_buffers(self):
        speech, send = Mock(), AsyncMock()
        speech.speak.return_value = iter([b"first", b"second"])
        output = ReplyAudio(speech, send)
        output.enqueue(OPENING, "tr")
        output.finish()
        await output.play()
        speech.speak.assert_called_once_with(OPENING, "tr")
        self.assertEqual(send.await_count, 2)
        self.assertEqual(output.sent, [OPENING])
