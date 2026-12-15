"""Use the shared planner with the foreground voice model and ask the device for context."""
import asyncio

import httpx

from ..chat_delivery import save_failure
from ..conversation.access import needs_unlock
from ..conversation.plan import Turn as ConversationTurn
from ..conversation.plan import choose
from ..conversation.reply import run
from ..live_memory import save_spoken_question
from ..mcp.connections import catalog
from ..model_context import messages_for_mode
from ..privacy.failed_routing import save_unrouted
from ..privacy.requests import queue
from ..privacy.voice import with_approval_notice
from .chat_writer import INTERRUPTED, finish_when_idle, until_voice
from .sentence_playback import SentencePlayback


async def public_reply(dialogue, voice, history, emit, locate=None, *, read_clock=None):
    turn = ConversationTurn(voice.id, voice.device, voice.text, voice.language, voice.zone, voice.started,
                            history=history, journal=voice.journal, spoken=True, exclude=voice.id,
                            thinking_mode=getattr(voice, "thinking_mode", "off"))
    released = getattr(voice, "speech_ready", None)

    def speak(text, language):
        emit(text, language)
        if released is not None and voice.streaming_public:
            dialogue.leave()
            released.set()

    playback = SentencePlayback(speak)

    async def complete(client, prompt, tokens, on_delta):
        if not on_delta:
            return await dialogue.complete(client, prompt, tokens, temperature=0)
        request = dialogue.complete(client, prompt, tokens, temperature=0, on_delta=on_delta)
        if released is None:
            return await request
        text = await until_voice(request, dialogue.become_busy, released=released)
        if text is INTERRUPTED:
            async with dialogue.background_slot:
                return await finish_when_idle(dialogue, client, prompt, tokens, temperature=0)
        return text

    async def generate(messages, tokens, *, on_delta=None):
        prompt = messages_for_mode(messages, turn.thinking_mode)
        relay = getattr(dialogue, "mac", None)
        try:
            text = await complete(dialogue.local, prompt, tokens, on_delta)
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError):
            # Never splice a second writer onto a partially delivered answer.
            if not relay or (on_delta and (playback.raw or playback.sent)):
                raise
            text = None
        if text or not relay or (on_delta and (playback.raw or playback.sent)):
            return text
        return await complete(relay, prompt, tokens, on_delta)

    async def stream_answer(messages, tokens, history, *, reviewed=None):
        voice.streaming_public = True
        if reviewed:
            playback.reviewed_answer(reviewed, turn.language)
        return await generate(messages, tokens, on_delta=playback.writer(history, turn.language))

    speaker = getattr(voice, "speaker", "unverified")
    plan = await route_voice(dialogue.memory, turn, speaker, read_clock, generate)
    if plan.error == "model_unavailable":
        result = await run(dialogue.memory, turn, plan, generate)
    elif needs_unlock(turn, plan):
        result = await asyncio.to_thread(queue, dialogue.memory.privacy, turn.id, turn.device, turn.text,
                                         turn.language, turn.zone, journal=turn.journal, screen=plan.screen,
                                         plan=plan, history=history, speaker=speaker,
                                         asked_at=turn.started.isoformat(), device_clock=turn.device_clock,
                                         spoken=True, thinking_mode=turn.thinking_mode, time_basis=turn.time_basis)
        try:
            result = await with_approval_notice(result, generate)
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError):
            # The committed request can still be shown and approved in the app.
            pass
    else:
        result = await shared_reply(dialogue.memory, turn, plan, voice, locate, generate, stream_answer)
    playback.finish(result)
    return result | {"public_voice": True}


async def route_voice(store, turn, speaker, read_clock, generate):
    plan = None
    try:
        if read_clock and not turn.journal:
            turn.device_clock, turn.mcp_tools = await asyncio.gather(
                read_clock(turn.id), asyncio.to_thread(catalog, store),
            )
        elif read_clock:
            turn.device_clock = await read_clock(turn.id)
        elif not turn.journal:
            turn.mcp_tools = await asyncio.to_thread(catalog, store)
        plan = await choose(turn, generate)
        return plan
    finally:
        if not turn.journal and (plan is None or plan.error == "model_unavailable"):
            await asyncio.to_thread(save_unrouted, store.privacy, turn.id, turn.device, turn.text,
                                    turn.started.isoformat(), speaker=speaker)


async def shared_reply(store, turn, plan, voice, locate, generate, stream_answer):
    # Join the short publication transaction before marking an interrupted turn.
    # Otherwise socket shutdown can race the database write on the worker thread.
    publish = asyncio.create_task(asyncio.to_thread(save_spoken_question, store, turn.id, turn.device,
                                                    turn.started, turn.text))
    try:
        await asyncio.shield(publish)
        if plan.location and locate:
            await locate(voice)
        result = await run(store, turn, plan, generate, coordinates=voice.coordinates, stream_answer=stream_answer)
    except asyncio.CancelledError:
        await publish
        await asyncio.to_thread(save_failure, store, turn.id, "interrupted")
        raise
    except Exception:
        await asyncio.to_thread(save_failure, store, turn.id, "reply_failed")
        raise
    if not result["text"]:
        await asyncio.to_thread(save_failure, store, turn.id, result["engine"])
    return result
