"""Only preempt camera inference when it competes for an interactive model."""

import asyncio

import httpx


async def _interpret(dialogue, client, messages, limit):
    if client is None:
        return ""
    try:
        props = await client.get("/props", timeout=2)
        if props.is_success and props.json().get("modalities", {}).get("vision"):
            return await dialogue.complete(client, messages, limit, temperature=0, thinking=False) or ""
    except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
        pass
    return ""


async def _shared(dialogue, clients, messages, limit):
    priority = dialogue.priority
    if not priority.idle.is_set() or priority.text_busy.is_set() or dialogue.background_slot.locked():
        return ""

    async def run():
        for client in clients:
            if text := await _interpret(dialogue, client, messages, limit):
                return text
        return ""

    task = asyncio.create_task(run())
    signals = [asyncio.create_task(event.wait()) for event in (priority.busy, priority.text_busy)]
    try:
        await asyncio.wait([task, *signals], return_when=asyncio.FIRST_COMPLETED)
        return task.result() if task.done() else ""
    finally:
        for pending in [task, *signals]:
            pending.cancel()
        await asyncio.gather(task, *signals, return_exceptions=True)


async def vision_text(dialogue, messages, limit, *, camera=None):
    try:
        async with asyncio.timeout(55):
            if camera is None:
                return await _shared(dialogue, (dialogue.local, dialogue.mac), messages, limit)
            # The low-priority CPU worker owns its own slot. A paired Mac is still
            # eligible when idle, but never send these frames to the voice model.
            client = await camera.acquire()
            if text := await _interpret(dialogue, client, messages, limit):
                return text
            return await _shared(dialogue, (dialogue.mac,), messages, limit)
    except TimeoutError:
        return ""
