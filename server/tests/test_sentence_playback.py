import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import httpx

from conversation_fixtures import model
from nex.live.dialogue import Dialogue, Turn
from nex.live.sentence_playback import SentencePlayback
from nex.store import Store


class SentencePlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def test_mac_can_take_over_only_before_the_first_answer_delta(self):
        await self.check_takeover("")
        await self.check_takeover("First sentence. More")

    async def check_takeover(self, prefix):
        store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**20)
        dialogue = Dialogue(store, "/unused", "/unused-mac")
        self.addAsyncCleanup(dialogue.close)
        plan = model([], compose="unused")
        writers, spoken = [], []

        async def complete(client, messages, tokens, *, temperature, on_delta=None):
            if on_delta is None:
                return plan(messages)
            writers.append(client)
            if client is dialogue.local:
                if prefix:
                    await on_delta(prefix)
                raise httpx.ReadError("writer unavailable")
            await on_delta("From the paired Mac.")
            return "From the paired Mac."

        dialogue.complete = complete
        turn = Turn(str(uuid4()), "iphone", "Explain a rainbow.", "en", "UTC", datetime.now(UTC))
        reply = dialogue.live_reply(turn, [], lambda text, _: spoken.append(text))
        if prefix:
            with self.assertRaises(httpx.ReadError):
                await reply
            self.assertEqual(writers, [dialogue.local])
            self.assertEqual(spoken, ["First sentence."])
        else:
            result, _ = await reply
            self.assertEqual(writers, [dialogue.local, dialogue.mac])
            self.assertEqual(spoken, [result["text"]])

    async def test_truncated_stream_does_not_commit_a_partial_reply(self):
        dialogue = Dialogue(None, "/unused", None)
        self.addAsyncCleanup(dialogue.close)
        await dialogue.local.aclose()

        def respond(request):
            if request.url.path.endswith("/input_tokens"):
                return httpx.Response(200, json={"input_tokens": 50})
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Still writing"}}]}\n\n',
                                  headers={"content-type": "text/event-stream"})

        dialogue.local = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(respond))
        speak = Mock()
        with self.assertRaises(ValueError):
            await dialogue.complete(dialogue.local, [{"role": "user", "content": "Tell me more."}], 100,
                                    on_delta=SentencePlayback(speak).writer([], "en"))
        speak.assert_not_called()

    async def test_only_stable_sentences_are_spoken_before_completion(self):
        spoken = []
        voice = SentencePlayback(lambda text, _: spoken.append(text))
        write = voice.writer([], "en")
        await write("About 3.")
        await write("14 [1].")
        self.assertFalse(spoken)
        await write(" You can also")
        self.assertEqual(spoken, ["About 3.14."])
        await write(" use a fraction.\n\n```python\nprint(3.14)\n```")
        voice.finish({"language": "en", "text": voice.raw})
        self.assertEqual("".join(spoken).strip(), "About 3.14. You can also use a fraction.")

    async def test_rejected_repeated_answer_cannot_be_heard(self):
        spoken = Mock()
        voice = SentencePlayback(spoken)
        previous = "The previous reply. It must be revised before it can be released."
        write = voice.writer([{"role": "assistant", "content": previous}], "en")
        await write(previous)
        spoken.assert_not_called()
        voice.finish({"language": "en", "text": "A revised answer."})
        spoken.assert_called_once_with("A revised answer.", "en")

    async def test_public_writer_streams_before_model_finishes_without_replaying_the_first_sentence(self):
        first, resume = asyncio.Event(), asyncio.Event()
        spoken = []
        requests = []
        generate = model([], compose="unused")

        class Sentences(httpx.AsyncByteStream):
            async def __aiter__(self):
                for content in ("The first sentence. ", "The second sentence."):
                    data = {"choices": [{"delta": {"content": content}}]}
                    yield f"data: {json.dumps(data)}\n\n".encode()
                    await resume.wait()
                yield b"data: [DONE]\n\n"

        def respond(request):
            if request.url.path.endswith("/input_tokens"):
                return httpx.Response(200, json={"input_tokens": 50})
            payload = json.loads(request.content)
            requests.append(payload)
            if payload["stream"]:
                return httpx.Response(200, stream=Sentences(), headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={"choices": [{"message": {"content": generate(payload["messages"])}}]})

        def speak(text, language):
            spoken.append((text.strip(), language))
            first.set()

        store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**20)
        dialogue = Dialogue(store, "/unused", None)
        await dialogue.local.aclose()
        dialogue.local = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(respond))
        self.addAsyncCleanup(dialogue.close)
        turn = Turn(str(uuid4()), "iphone", "Explain a rainbow.", "en", "UTC", datetime.now(UTC))
        pending = asyncio.create_task(dialogue.live_reply(turn, [], speak))
        try:
            await asyncio.wait_for(first.wait(), 2)
            self.assertTrue(turn.streaming_public)
            self.assertFalse(pending.done())
            self.assertEqual(spoken, [("The first sentence.", "en")])
        finally:
            resume.set()
            result, _ = await pending
        self.assertEqual(result["text"], "The first sentence. The second sentence.")
        self.assertEqual(spoken, [("The first sentence.", "en"), ("The second sentence.", "en")])
        self.assertEqual(sum(item["stream"] for item in requests), 1)
        self.assertIn(turn.text, str(requests[-1]["messages"]))
