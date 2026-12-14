"""Per-reply speech synthesis and the phrases actually sent to the live player."""

import asyncio
import logging
import re
from time import monotonic

LOG = logging.getLogger(__name__)


class ReplyAudio:
    def __init__(self, speech, send_audio):
        self.speech = speech
        self.send_audio = send_audio
        self.started = monotonic()
        self.phrases = asyncio.Queue()
        self.sent = []

    def enqueue(self, text, language):
        self.phrases.put_nowait((text, language))

    def finish(self):
        self.phrases.put_nowait(None)

    async def play(self):
        while (phrase := await self.phrases.get()) is not None:
            text, language = phrase
            # Keep formatting in the archive, not the synthesizer.
            text = re.sub(r"[*#`]", "", text).strip()
            if not text:
                continue
            iterator = self.speech.speak(text, language)
            first = True
            while chunk := await asyncio.to_thread(next, iterator, None):
                await self.send_audio(chunk)
                if first:
                    if not self.sent:
                        LOG.debug("Voice reply accepted_to_first_audio_ms=%.0f", (monotonic() - self.started) * 1000)
                    self.sent.append(text)
                    first = False
