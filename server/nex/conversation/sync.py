"""Adapter for archive HTTP and recording workers, which run one request per thread."""
import asyncio
from datetime import UTC, datetime

from ..mcp.connections import catalog
from ..model_context import messages_for_mode
from .plan import Turn, choose
from .reply import run


def make_turn(identifier, device, text, preference, zone, *, asked_at=None, **kwargs):
    anchor = datetime.fromisoformat(asked_at) if isinstance(asked_at, str) else asked_at
    return Turn(identifier, device, text, preference, zone, anchor or datetime.now(UTC), **kwargs)


def generator(assistant, turn, *, page=False):
    config = assistant.settings.read() if assistant.settings else {}

    options = {"thinking": turn.thinking} if turn.thinking is not None else {}
    if page:
        options["page"] = True

    async def generate(messages, tokens, *, on_delta=None):
        messages = messages_for_mode(messages, turn.thinking_mode)
        stream = {"on_delta": on_delta} if on_delta else {}
        value = await asyncio.to_thread(assistant.generate_conversation, messages, config, turn.language,
                                        tokens, None, use_warm=True, temperature=0, **stream, **options)
        return value if isinstance(value, str) else None
    return generate


def select(assistant, turn, *, recall=None):
    if not turn.journal:
        turn.mcp_tools = catalog(assistant.store)
    return asyncio.run(choose(turn, generator(assistant, turn), recall=recall))


def execute(assistant, turn, plan, *, playback=None, **options):
    generate = generator(assistant, turn, page=any(tool["name"] == "pages" for tool in plan.tools))

    async def stream_answer(messages, tokens, history, *, reviewed=None):
        if reviewed:
            playback.reviewed_answer(reviewed, turn.language)
        return await generate(messages, tokens, on_delta=playback.recorded_writer(history, turn.language))

    return asyncio.run(run(assistant.store, turn, plan, generate,
                           stream_answer=stream_answer if playback else None, **options))
