"""Visually interpreting an old frame is less useful than finishing an interactive turn."""

import asyncio

import httpx


async def vision_text(dialogue, messages, limit, *, camera=None):
    if not dialogue.priority.idle.is_set() or dialogue.priority.text_busy.is_set() or dialogue.background_slot.locked():
        return ""
    # No queue on this path. Interrupt on speech or another workspace's foreground model request.
    async def run():
        # Once isolated, never retry on the interactive server. A paired Mac is still eligible.
        primary = dialogue.local if camera is None else await camera.acquire()
        for client in (primary, dialogue.mac):
            if client is None:
                continue
            try:
                props = await client.get("/props", timeout=2)
                if not props.is_success or not props.json().get("modalities", {}).get("vision"):
                    continue
                text = await dialogue.complete(client, messages, limit, temperature=0, thinking=False)
                if text:
                    return text
            except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
                continue
        return ""

    task = asyncio.create_task(run())
    signals = [asyncio.create_task(event.wait()) for event in (dialogue.priority.busy, dialogue.priority.text_busy)]
    try:
        await asyncio.wait([task, *signals], timeout=55, return_when=asyncio.FIRST_COMPLETED)
        return task.result() if task.done() else ""
    finally:
        for pending in [task, *signals]:
            pending.cancel()
        await asyncio.gather(task, *signals, return_exceptions=True)
