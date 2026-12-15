"""Per-reply speech synthesis and the phrases actually sent to the live player."""

import asyncio
import logging
import re
from time import monotonic

from ..voice_stream import SpeechChunks

LOG = logging.getLogger(__name__)


def english_phrases(text):
    """Start playback with enough audio to cover synthesis of the second half."""
    if len(text) < 48:
        return (text,)
    words = list(re.finditer(r"\S+", text))
    # Keep short utterances, numbers with units, and long individual tokens intact.
    # Prefer a nearby pause over a bare word boundary.
    middle = len(text) * 0.52
    candidates = [
        word.end() for word in words[2:-3]
        if abs(word.end() - middle) <= len(text) * 0.1 and not word[0][-1].isdigit()
    ]
    if not candidates:
        return (text,)
    cut = min(candidates, key=lambda i: (text[i - 1] not in ",;:", abs(i - middle)))
    return text[:cut], text[cut:].lstrip()


class ReplyAudio:
    def __init__(self, speech, send_audio):
        self.speech = speech
        self.send_audio = send_audio
        self.started = monotonic()
        self.phrases = asyncio.Queue()
        self.sent = []

    def enqueue(self, text, language):
        chunks = SpeechChunks(self.queue_phrase)
        chunks.add(text, language)
        chunks.flush(language, final=True)

    def queue_phrase(self, text, language):
        # Split only the offline English renderer. Turkish already streams natively.
        text = re.sub(r"[*#`]", "", text).strip()
        if text:
            for phrase in english_phrases(text) if language == "en" else (text,):
                self.phrases.put_nowait((phrase, language))

    def finish(self):
        self.phrases.put_nowait(None)

    async def play(self, on_drained=None):
        while (phrase := await self.phrases.get()) is not None:
            text, language = phrase
            iterator = self.speech.speak(text, language)
            first = True
            while chunk := await asyncio.to_thread(next, iterator, None):
                await self.send_audio(chunk)
                if first:
                    if not self.sent:
                        LOG.debug("Voice reply accepted_to_first_audio_ms=%.0f", (monotonic() - self.started) * 1000)
                    self.sent.append(text)
                    first = False
            if on_drained and self.phrases.empty():
                await on_drained()
