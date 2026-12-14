"""Keep interactive generation separate from queued archive work."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic

import httpx

from ..conversation.public_dialogue import SPOKEN, VOICE_OPENING
from ..conversation.routing_prompt import CHAT_ROUTE, VOICE_ROUTE
from ..daybook import DayContext
from ..goal_writing import model_messages
from ..model_context import (
    DEFAULT_CONTEXT,
    INPUT_TOKENS_PATH,
    ContextBudget,
    completion_text,
    context_size,
    input_tokens,
    log_completion,
    response_options,
    selected_thinking,
    thinking_options,
)
from ..model_output import CompletionLimit, CompletionStream
from .chat_writer import INTERRUPTED, PendingChat, finish_when_idle, until_voice
from .public_reply import public_reply
from .voice_priority import VoicePriority
from .weather_location import Coordinates


@dataclass
class Turn:
    id: str
    device: str
    text: str
    language: str
    zone: str
    started: datetime
    journal: DayContext | None = None
    archived: bool = True
    speaker: str = "unverified"
    coordinates: Coordinates | None = None
    location_requested: bool = False
    thinking_mode: str = "off"
    streaming_public: bool = False
    speech_ready: asyncio.Event = field(default_factory=asyncio.Event)


def reply(text, language, sources=(), engine="local_model"):
    return {"text": text, "language": language, "sources": list(sources), "engine": engine}


QWEN_THINKING_TOKENS = 256


class Dialogue:
    def __init__(self, memory, local_socket, mac_socket, *, local_model_id=None, priority=None):
        self.memory = memory
        self.local = self.client(local_socket)
        self.mac = self.client(mac_socket) if mac_socket else None
        self.local_model_id = local_model_id
        self.local_context = DEFAULT_CONTEXT
        self.pending_chat = PendingChat()
        self.background_slot = asyncio.Lock()
        self.priority_waiters = 0
        self.priority_done = asyncio.Event()
        self.priority_done.set()
        self.priority = priority or VoicePriority()
        self.priority_token = object()
        self.idle = self.priority.idle
        self.become_busy = self.priority.busy
        self.voice_busy = False
        self.classifiers = 0

    @staticmethod
    def client(path):
        return httpx.AsyncClient(base_url="http://localhost", timeout=httpx.Timeout(120, connect=0.6),
                                 transport=httpx.AsyncHTTPTransport(uds=str(path)))

    async def close(self):
        self.priority.update(self.priority_token, False)
        await self.pending_chat.close()
        await self.local.aclose()
        if self.mac:
            await self.mac.aclose()

    async def wait_ready(self):
        for _ in range(120):
            try:
                await self.health(self.local)
                try:
                    props = await self.local.get("/props", timeout=2)
                    if props.is_success:
                        self.local_context = context_size(props.json(), DEFAULT_CONTEXT)
                except (httpx.HTTPError, ValueError):
                    pass
                # Prime only the static instruction prefix. No account, request or
                # generated answer is loaded or retained by the application.
                if self.local_model_id and self.local_model_id() == "qwen-3.5-4b" and self.local_context >= 4096:
                    for instructions in (SPOKEN + VOICE_OPENING, VOICE_ROUTE, CHAT_ROUTE):
                        await self.complete(self.local, model_messages(instructions, {}), 1, immediate=True)
                else:
                    await self.complete(self.local, [{"role": "user", "content": "Say ready."}], 4, immediate=True)
                return
            except httpx.HTTPError:
                await asyncio.sleep(0.5)
        raise RuntimeError("The Excalibur voice model failed to warm up")

    @staticmethod
    async def health(client):
        result = await client.get("/health", timeout=0.75)
        result.raise_for_status()

    def enter(self):
        self.voice_busy = True
        self.update_priority()

    def leave(self):
        self.voice_busy = False
        self.update_priority()

    def update_priority(self):
        self.priority.update(self.priority_token, self.voice_busy or self.classifiers > 0)

    @staticmethod
    def request(messages, limit, *, stream=False, thinking=False, reasoning_effort=None):
        result = {"messages": messages, "max_tokens": limit, "temperature": 0.4, "stream": stream} | response_options(messages)
        result.update(thinking_options(messages, limit, disable=not thinking))
        if reasoning_effort in {"low", "medium", "high"} and thinking:
            result["reasoning_effort"] = reasoning_effort
        return result

    async def completion_options(self, client, messages, limit, *, temperature, thinking, reasoning_effort,
                                 stream=False, immediate=False):
        qwen = client is self.local and self.local_model_id and self.local_model_id() == "qwen-3.5-4b"
        thinking = False if immediate else selected_thinking(messages, thinking)
        use_thinking = (client is self.mac or bool(qwen)) if thinking is None else thinking
        options = self.request(messages, limit, stream=stream, thinking=use_thinking, reasoning_effort=reasoning_effort)
        if temperature is not None:
            options["temperature"] = temperature
        if not qwen or not use_thinking:
            return await self.budget_completion(client, options)
        # Qwen shares its completion limit between reasoning, delimiters and the visible answer.
        options["chat_template_kwargs"] = {"enable_thinking": True}
        options["max_tokens"] += QWEN_THINKING_TOKENS + 8
        options = await self.budget_completion(client, options)
        options["reasoning_budget_tokens"] = max(0, min(QWEN_THINKING_TOKENS, options["max_tokens"] - limit - 8))
        return options

    async def complete(self, client, messages, limit, *, temperature=None, thinking=None, reasoning_effort=None,
                       immediate=False, on_delta=None):
        if getattr(messages, "tools", None):
            on_delta = None
        options = await self.completion_options(client, messages, limit, temperature=temperature, thinking=thinking,
                                                reasoning_effort=reasoning_effort, immediate=immediate,
                                                stream=on_delta is not None)
        stream = CompletionStream() if on_delta is not None else None
        try:
            if stream:
                return await self._stream(client, options, stream, on_delta)
            return await self._buffered(client, messages, options, immediate=immediate)
        except CompletionLimit:
            expanded = await self.budget_completion(client, options, retry=True)
            answer = await self._buffered(client, messages, expanded)
            if stream and (suffix := stream.remaining(answer)):
                await on_delta(suffix)
            return answer

    async def _buffered(self, client, messages, options, *, immediate=False):
        started = monotonic()
        response = await client.post("/v1/chat/completions", json=options)
        response.raise_for_status()
        payload = response.json()
        log_completion("mac" if client is self.mac else "live", started, payload)
        return completion_text(messages, payload, allow_length=immediate)

    async def stream_complete(self, client, messages, limit, on_delta, *, temperature=None, thinking=None,
                              reasoning_effort=None):
        return await self.complete(client, messages, limit, on_delta=on_delta, temperature=temperature,
                                   thinking=thinking, reasoning_effort=reasoning_effort)

    async def _stream(self, client, options, stream, on_delta):
        started = monotonic()
        async with client.stream("POST", "/v1/chat/completions", json=options,
                                 headers={"Accept": "text/event-stream"}) as response:
            response.raise_for_status()
            if response.headers.get("content-type", "").startswith("application/json"):
                # Some model relays only return complete messages.
                await response.aread()
                return completion_text(options["messages"], response.json())
            async for line in response.aiter_lines():
                if text := stream.read(line):
                    await on_delta(text)
                if stream.completed:
                    break
        log_completion("mac" if client is self.mac else "live", started, None)
        return stream.result()

    async def embed(self, texts):
        if not texts:
            return []
        clients = [client for client in (self.local, self.mac) if client is not None]
        for client in clients:
            try:
                response = await client.post("/v1/embeddings", json={"input": list(texts)}, timeout=6)
                if not response.is_success:
                    continue
                data = response.json().get("data", [])
                vectors = [item.get("embedding") for item in data if isinstance(item, dict)]
                if len(vectors) == len(texts) and all(isinstance(vec, list) and vec for vec in vectors):
                    return vectors
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
        return None

    async def budget_completion(self, client, options, *, retry=False):
        capacity = self.local_context
        if client is self.mac:
            try:
                props = await client.get("/props", timeout=2)
                capacity = context_size(props.json()) if props.is_success else DEFAULT_CONTEXT
            except (httpx.HTTPError, ValueError):
                pass
        budget = ContextBudget(options, capacity, retry=retry)
        for candidate in budget.candidates():
            try:
                response = await client.post(INPUT_TOKENS_PATH, json=candidate, timeout=2)
                count = input_tokens(response.json()) if response.is_success else None
            except (httpx.HTTPError, ValueError):
                count = None
            if fitted := budget.fit(candidate, count):
                return fitted
        return budget.remaining()

    async def classify(self, messages, *, limit=4, timeout=3.5):
        # A standby decision has a short deadline even while a Daybook job is generating.
        self.classifiers += 1
        self.update_priority()
        try:
            async with asyncio.timeout(timeout):
                return await self.complete(self.local, messages, limit, temperature=0, thinking=False, immediate=True)
        except (TimeoutError, httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            return ""
        finally:
            self.classifiers -= 1
            self.update_priority()

    async def live_reply(self, turn, history, emit, *, locate=None, read_clock=None):
        return await public_reply(self, turn, history, emit, locate, read_clock=read_clock), False

    async def background_text(self, messages, limit, *, temperature=None, thinking=None, reasoning_effort=None):
        self.priority.text_activity(1)
        self.priority_waiters += 1
        self.priority_done.clear()
        try:
            async with self.background_slot:
                return await self.complete_background(
                    messages, limit, temperature=temperature, thinking=thinking, reasoning_effort=reasoning_effort,
                )
        finally:
            self.priority.text_activity(-1)
            self.priority_waiters -= 1
            if self.priority_waiters == 0:
                self.priority_done.set()

    async def stream_background(self, messages, limit, on_delta, *, temperature=None, thinking=None,
                                reasoning_effort=None):
        self.priority.text_activity(1)
        self.priority_waiters += 1
        self.priority_done.clear()
        try:
            async with self.background_slot:
                sent = False

                async def forward(delta):
                    nonlocal sent
                    sent = True
                    await on_delta(delta)

                await self.idle.wait()
                for client in (self.local, self.mac):
                    if client is None or sent:
                        break
                    try:
                        options = {"temperature": temperature, "thinking": thinking, "reasoning_effort": reasoning_effort}
                        stream = self.stream_complete(client, messages, limit, forward, **options)
                        result = await until_voice(stream, self.become_busy)
                        if result is INTERRUPTED:
                            result = await finish_when_idle(self, client, messages, limit, **options)
                        if result:
                            return result
                    except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
                        continue
                return ""
        finally:
            self.priority.text_activity(-1)
            self.priority_waiters -= 1
            if self.priority_waiters == 0:
                self.priority_done.set()

    async def low_priority_text(self, messages, limit, *, temperature=None):
        while True:
            await self.priority_done.wait()
            async with self.background_slot:
                if self.priority_waiters:
                    continue
                return await self.complete_background(messages, limit, temperature=temperature)

    async def complete_background(self, messages, limit, *, temperature=None, thinking=None, reasoning_effort=None):
        options = {"temperature": temperature, "thinking": thinking, "reasoning_effort": reasoning_effort}
        result = await self.local_background(messages, limit, **options)
        if result or not self.mac:
            return result
        try:
            return await self.complete(self.mac, messages, limit, **options)
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            return ""

    async def local_background(self, messages, limit, **options):
        try:
            return await finish_when_idle(self, self.local, messages, limit, **options)
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            return ""
