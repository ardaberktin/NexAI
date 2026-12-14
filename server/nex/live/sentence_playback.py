"""Speak complete sentences from the public answer writer while it generates the rest."""

from ..conversation.reply import spoken_text, without_citations
from ..voice_stream import SENTENCE_END, SpeechChunks


class SentencePlayback:
    def __init__(self, emit):
        self.chunks = SpeechChunks(emit)
        self.raw = ""
        self.sent = ""

    def writer(self, history, language):
        previous = history[-1]["content"].strip() if history and history[-1]["role"] == "assistant" else ""

        async def add(delta):
            self.raw += delta
            # The shared composer can reject an exact repeat and request a revision.
            if previous.startswith(self.raw.strip()):
                return
            text = without_citations(self.raw).lstrip()
            text = text.partition("\n\n```python\n")[0]
            for match in SENTENCE_END.finditer(text, len(self.sent)):
                if match.end() < len(text):
                    self.send(text[:match.end()], language)

        return add

    def finish(self, result):
        self.send(spoken_text(result), result["language"])

    def send(self, text, language):
        if not text.startswith(self.sent):
            raise ValueError("Spoken answer changed after playback began")
        remaining = text[len(self.sent):]
        if remaining.strip():
            self.chunks.add(remaining, language)
            self.chunks.flush(language, final=True)
        self.sent = text
