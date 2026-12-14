"""A revisable recognition can request a chime, never an answer or a tool call."""

import asyncio
import logging

from ..transcription import has_spoken_text
from .attention import addressed

LOG = logging.getLogger(__name__)


class PickupPreview:
    def __init__(self, dialogue, context, notify):
        self.dialogue, self.context, self.notify = dialogue, context, notify
        self.task = None

    def consider(self, identifier, text):
        if self.task or len(text) > 480 or len(text.split()) < 2 or not has_spoken_text(text):
            return
        context = self.context(identifier)
        if context is None:
            return
        # At most one speculative inference per turn. Never wait for it in the PCM loop.
        self.task = asyncio.create_task(self.evaluate(identifier, text, *context))

    async def evaluate(self, identifier, text, recent, conversation):
        try:
            # Allow a cold first inference. Turn completion still cancels this immediately.
            async with asyncio.timeout(1.8):
                likely = await addressed(self.dialogue, text, recent, conversation, partial=True)
            if likely:
                await self.notify(identifier)
        except TimeoutError:
            pass
        except (OSError, RuntimeError, ValueError) as error:
            # Losing a speculative cue must not tear down the recorder or log speech.
            LOG.debug("Voice preview unavailable (%s)", type(error).__name__)

    async def reset(self):
        task, self.task = self.task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
