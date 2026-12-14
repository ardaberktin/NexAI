"""Keep a released public answer writing without holding up the next voice turn."""

import asyncio
import logging

LOG = logging.getLogger(__name__)
INTERRUPTED = object()


async def until_voice(work, busy, *, released=None):
    """Cancel just the inference request when a new voice operation needs the model."""
    async def foreground():
        if released is not None:
            await released.wait()
        await busy.wait()

    request = asyncio.create_task(work)
    interrupt = asyncio.create_task(foreground())
    try:
        await asyncio.wait((request, interrupt), return_when=asyncio.FIRST_COMPLETED)
        return request.result() if request.done() else INTERRUPTED
    finally:
        request.cancel()
        interrupt.cancel()
        await asyncio.gather(request, interrupt, return_exceptions=True)


async def finish_when_idle(dialogue, client, messages, tokens, **options):
    """Retry the writer on the same backend. No rerouting, tool execution or audio."""
    while True:
        await dialogue.idle.wait()
        result = await until_voice(dialogue.complete(client, messages, tokens, **options), dialogue.become_busy)
        if result is not INTERRUPTED:
            return result


class PendingChat:
    """Own in-flight final writes across socket interruptions until workspace shutdown."""

    def __init__(self):
        self.tasks = set()

    def retain(self, task):
        self.tasks.add(task)
        task.add_done_callback(self.finished)

    def finished(self, task):
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()):
            LOG.warning("Interrupted voice Chat write failed (%s)", type(error).__name__)

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


async def write_reply(dialogue, turn, history, emit, **options):
    result, _ = await dialogue.live_reply(turn, history, emit, **options)
    if result["engine"] != "private_request" and result["text"]:
        await asyncio.to_thread(dialogue.memory.save_turn_reply, turn, result)
    return result


async def live_answer(dialogue, turn, history, emit, **options):
    writer = asyncio.create_task(write_reply(dialogue, turn, history, emit, **options))
    try:
        return await asyncio.shield(writer)
    except asyncio.CancelledError:
        if turn.speech_ready.is_set():
            # Only a public, single-delivery writer can outlive the socket. It owns no more audio.
            dialogue.pending_chat.retain(writer)
        else:
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
        raise
