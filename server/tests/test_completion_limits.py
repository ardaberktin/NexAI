import asyncio
import importlib.util
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import httpx

from nex.assistant import Assistant
from nex.conversation.tools import Evidence
from nex.live.daybook_socket import daybook_socket
from nex.live.dialogue import Dialogue, Turn
from nex.live.sentence_playback import SentencePlayback
from nex.live_memory import LiveMemory
from nex.model_context import INPUT_TOKENS_PATH, ModelMessages
from nex.models import Engines, ModelError
from nex.store import Store


def completion(text, reason="stop"):
    return {"choices": [{"message": {"content": text}, "finish_reason": reason}]}


def stream(text, reason):
    chunk = {"choices": [{"delta": {"content": text}}]}
    end = {"choices": [{"delta": {}, "finish_reason": reason}]}
    body = f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


class CompletionLimitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        self.store = Store(self.root, 0, 2**20)
        self.dialogue = Dialogue(LiveMemory(self.root), "/unused", None)
        await self.dialogue.local.aclose()
        self.dialogue.local = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(self.respond))
        self.addAsyncCleanup(self.dialogue.close)
        self.requests = []
        self.responses = []
        self.messages = [{"role": "user", "content": "Describe a cloud."}]

    def respond(self, request):
        if request.url.path == INPUT_TOKENS_PATH:
            return httpx.Response(200, json={"input_tokens": 100})
        self.requests.append(json.loads(request.content))
        response = self.responses.pop(0)
        return response if isinstance(response, httpx.Response) else httpx.Response(200, json=response)

    async def test_live_weather_retries_only_the_writer_and_speaks_only_the_finished_answer(self):
        for question in ("How's the weather like outside?", "Is it chilly out there?"):
            self.requests.clear()
            answer = "It is cool and damp at six degrees."
            self.responses = [
                completion('{"capabilities":["weather_here_now"],"language":"en"}'),
                completion("It is cool and damp at", "length"), completion(answer),
            ]
            turn = Turn(str(uuid4()), "mac", question, "en", "UTC", datetime.now(UTC))
            history = [{"kind": "question", "text": "How was yesterday?"},
                       {"kind": "answer", "text": "It was sunny."}]
            weather = {"latest_reading": {"temperature_celsius": 6}}
            speak = Mock()
            with patch("nex.conversation.reply.fetch", return_value=Evidence(weather, engine="weather")) as fetch:
                result, _ = await self.dialogue.live_reply(turn, history, speak)
            fetch.assert_called_once()
            speak.assert_called_once_with(answer, "en")
            self.assertEqual(result["text"], answer)
            route, first, retry = self.requests
            self.assertIn(question, route["messages"][1]["content"])
            evidence = json.loads(first["messages"][1]["content"])
            self.assertEqual(evidence["tools"]["weather"], weather)
            self.assertEqual(evidence["history"][-1]["content"], "It was sunny.")
            self.assertGreater(retry["max_tokens"], first["max_tokens"])
            self.assertTrue(first["stream"])
            self.assertEqual(retry, first | {"max_tokens": retry["max_tokens"], "stream": False})

    async def test_stream_retry_can_only_extend_the_already_delivered_prefix(self):
        prefix = "Water condenses. It forms"
        answer = prefix + " droplets."
        self.responses = [stream(prefix, "length"), completion(answer)]
        speech = []
        playback = SentencePlayback(lambda text, _: speech.append(text))
        text = await self.dialogue.complete(self.dialogue.local, self.messages, 64, on_delta=playback.writer([], "en"))
        playback.finish({"text": text, "language": "en"})
        self.assertEqual(text, answer)
        self.assertEqual(speech, ["Water condenses."])
        self.assertEqual(playback.raw, answer)
        self.assertEqual([body["stream"] for body in self.requests], [True, False])

        self.responses = [stream(prefix, "length"), completion("A different opening.")]
        emit = AsyncMock()
        with self.assertRaises(ValueError):
            await self.dialogue.complete(self.dialogue.local, self.messages, 64, on_delta=emit)
        emit.assert_awaited_once_with(prefix)

    @unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech virtual environment")
    async def test_exhausted_live_writer_reports_status_without_speaking_or_saving_fragments(self):
        from nex.live.session import Session

        self.responses = [
            completion('{"capabilities":["weather_here_now"],"language":"en"}'),
            completion("It is", "length"), completion("It is raining and", "length"),
        ]
        socket = SimpleNamespace(send_json=AsyncMock(), send_bytes=AsyncMock())
        speech = Mock()
        speech.listen.return_value.vad.num_frames_required.return_value = 512
        session = Session(socket, "iphone", "en", "UTC", False, speech, self.dialogue, Mock(), local_chime=True)
        with patch("nex.conversation.reply.fetch", return_value=Evidence({"rain": True}, engine="weather")) as fetch:
            await session.begin_with_question("Do I need an umbrella outside?")
            await session.playback
        fetch.assert_called_once()
        status = socket.send_json.await_args.args[0]["reply"]
        self.assertEqual((status["engine"], status["text"]), ("model_unavailable", ""))
        speech.speak.assert_not_called()
        with self.store.connect() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT kind FROM memory")], ["question"])

    async def test_relay_that_returns_json_for_a_stream_must_still_finish(self):
        self.responses = [completion("almost", "length"), completion("A complete reply")]
        emit = AsyncMock()
        result = await self.dialogue.complete(self.dialogue.local, self.messages, 64, on_delta=emit)
        self.assertEqual(result, "A complete reply")
        emit.assert_awaited_once_with(result)

    async def test_repeated_limit_cannot_be_resurrected_by_the_archive_bridge(self):
        path = self.root / "bridge.sock"
        engines = Engines(None, self.root / "runtime", live_socket=path)
        self.responses = [stream("An unfinished", "length"), completion("An unfinished reply.", "length")]
        chunks = []
        async with daybook_socket(path, self.dialogue):
            result = await asyncio.to_thread(engines.generate_warm, self.messages, 64, on_text=chunks.append)
        self.assertIsNone(result)
        self.assertEqual(chunks, ["An unfinished"])
        self.assertEqual(len(self.requests), 2)

    async def test_bridge_eof_without_a_final_packet_is_a_failure(self):
        path = self.root / "bridge.sock"

        async def partial(reader, writer):
            await reader.readline()
            writer.write(b'{"delta":"fragment"}\n')
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        engines = Engines(None, self.root / "runtime", live_socket=path)
        async with await asyncio.start_unix_server(partial, path=path):
            result = await asyncio.to_thread(engines.generate_warm, self.messages, 64, on_text=Mock())
        self.assertIsNone(result)

    async def test_retry_respects_the_original_context_and_reasoning_budget(self):
        self.dialogue.local_context = 210
        self.responses = [completion("partial", "length"), completion("Complete")]
        messages = ModelMessages(self.messages, thinking=True)
        self.assertEqual(await self.dialogue.complete(self.dialogue.local, messages, 80), "Complete")
        self.assertEqual(self.requests[1], self.requests[0] | {"max_tokens": 102})

    async def test_full_context_rejects_a_fragment_without_dropping_evidence(self):
        self.dialogue.local_context = 188
        self.responses = [completion("partial", "length")]
        with self.assertRaises(ValueError):
            await self.dialogue.complete(self.dialogue.local, self.messages, 80)
        self.assertEqual(len(self.requests), 1)

    async def test_one_token_classifier_can_intentionally_use_its_entire_budget(self):
        self.responses = [completion("1", "length")]
        self.assertEqual(await self.dialogue.classify(self.messages, limit=1), "1")
        self.assertEqual(len(self.requests), 1)

    def test_direct_backend_keeps_only_the_complete_retry(self):
        engines = Engines(SimpleNamespace(path=self.root / "settings"), self.root / "runtime")
        engines.route = Mock(return_value="server")
        engines.ensure_model = Mock()
        for reason in ("stop", "length"):
            engines.request = Mock(side_effect=[
                {"input_tokens": 100}, completion("fragment", "length"),
                {"input_tokens": 100}, completion("Full response", reason),
            ])
            if reason == "stop":
                self.assertEqual(engines.generate(self.messages, 64, {"context_size": 1024}), "Full response")
            else:
                with self.assertRaises(ModelError):
                    engines.generate(self.messages, 64, {"context_size": 1024})
            self.assertEqual(engines.request.call_count, 4)

    def test_failed_direct_stream_cannot_restart_on_the_warm_model_after_speech(self):
        def interrupted(*args, on_text, **kwargs):
            on_text("First sentence. More")
            raise ModelError("Incomplete response")

        engines = Mock()
        engines.generate.side_effect = interrupted
        engines.managed_live.return_value = False
        speak = Mock()
        assistant = Assistant(self.store, engines, None)
        result = assistant.generate_conversation(self.messages, {}, "en", 64, speak, use_warm=True)
        self.assertIsNone(result)
        speak.assert_called_once_with("First sentence.", "en")
        engines.generate_warm.assert_not_called()
