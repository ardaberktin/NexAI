"""Use the shared planner with the foreground voice model and ask the device for context."""
import asyncio

import httpx

from ..conversation.access import needs_unlock
from ..conversation.plan import Turn as ConversationTurn
from ..conversation.plan import choose
from ..conversation.reply import run
from ..live_memory import save_spoken_question
from ..mcp.connections import catalog
from ..model_context import messages_for_mode
from ..privacy.requests import queue
from ..privacy.voice import with_approval_notice
from .sentence_playback import SentencePlayback


async def public_reply(dialogue, voice, history, emit, locate=None, *, read_clock=None):
    turn = ConversationTurn(voice.id, voice.device, voice.text, voice.language, voice.zone, voice.started,
                            history=history, journal=voice.journal, spoken=True, exclude=voice.id,
                            thinking_mode=getattr(voice, "thinking_mode", "off"))
    playback = SentencePlayback(emit)

    async def generate(messages, tokens, *, on_delta=None):
        prompt = messages_for_mode(messages, turn.thinking_mode)
        options = {"on_delta": on_delta} if on_delta else {}
        relay = getattr(dialogue, "mac", None)
        try:
            text = await dialogue.complete(dialogue.local, prompt, tokens, temperature=0, **options)
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError):
            # Never splice a second writer onto a partially delivered answer.
            if not relay or (on_delta and playback.raw):
                raise
            text = None
        if text or not relay or (on_delta and playback.raw):
            return text
        return await dialogue.complete(relay, prompt, tokens, temperature=0, **options)

    async def stream_answer(messages, tokens, history):
        voice.streaming_public = True
        return await generate(messages, tokens, on_delta=playback.writer(history, turn.language))

    if read_clock and not turn.journal:
        turn.device_clock, turn.mcp_tools = await asyncio.gather(
            read_clock(turn.id), asyncio.to_thread(catalog, dialogue.memory),
        )
    elif read_clock:
        turn.device_clock = await read_clock(turn.id)
    elif not turn.journal:
        turn.mcp_tools = await asyncio.to_thread(catalog, dialogue.memory)
    plan = await choose(turn, generate)
    if needs_unlock(turn, plan) and plan.error != "model_unavailable":
        result = await asyncio.to_thread(queue, dialogue.memory.privacy, turn.id, turn.device, turn.text,
                                         turn.language, turn.zone, journal=turn.journal, screen=plan.screen,
                                         plan=plan, history=history, speaker=voice.speaker,
                                         asked_at=turn.started.isoformat(), device_clock=turn.device_clock,
                                         spoken=True, thinking_mode=turn.thinking_mode)
        try:
            result = await with_approval_notice(result, generate)
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError):
            # The committed request can still be shown and approved in the app.
            pass
    else:
        if not plan.error:
            await asyncio.to_thread(save_spoken_question, dialogue.memory, turn.id, turn.device, turn.started, turn.text)
        if plan.location and locate:
            await locate(voice)
        result = await run(dialogue.memory, turn, plan, generate, coordinates=voice.coordinates,
                           stream_answer=stream_answer)
    playback.finish(result)
    return result | {"public_voice": True}
