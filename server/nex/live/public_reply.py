"""Use the shared planner with the foreground voice model and ask the device for context."""
import asyncio

import httpx

from ..conversation.access import needs_unlock
from ..conversation.plan import Turn as ConversationTurn
from ..conversation.plan import choose
from ..conversation.reply import run, spoken_text
from ..live_memory import save_spoken_question
from ..mcp.connections import catalog
from ..model_context import messages_for_mode
from ..privacy.requests import queue
from ..privacy.voice import with_approval_notice
from ..voice_stream import SpeechChunks


async def public_reply(dialogue, voice, history, emit, locate=None, *, read_clock=None):
    turn = ConversationTurn(voice.id, voice.device, voice.text, voice.language, voice.zone, voice.started,
                            history=history, journal=voice.journal, spoken=True, exclude=voice.id,
                            thinking_mode=getattr(voice, "thinking_mode", "off"))
    if read_clock is not None:
        turn.device_clock = await read_clock(turn.id)

    async def generate(messages, tokens):
        prompt = messages_for_mode(messages, turn.thinking_mode)
        try:
            text = await dialogue.complete(dialogue.local, prompt, tokens, temperature=0)
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError):
            if not getattr(dialogue, "mac", None):
                raise
            text = None
        if text or not getattr(dialogue, "mac", None):
            return text
        return await dialogue.complete(dialogue.mac, prompt, tokens, temperature=0)

    if not turn.journal:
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
        result = await run(dialogue.memory, turn, plan, generate, coordinates=voice.coordinates)
    chunks = SpeechChunks(emit)
    chunks.add(spoken_text(result), result["language"])
    chunks.flush(result["language"], final=True)
    return result | {"public_voice": True}
