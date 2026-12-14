"""Release one model-written opening while the same writer finishes Chat."""

from ..conversation.reply import spoken_text, without_citations
from ..voice_stream import SENTENCE_END

# A relay can ignore the instruction to put the spoken answer on its own line.
# Keep the first complete sentence, with a ceiling for unpunctuated monologues.
MAX_OPENING = 240


def opening(text, *, final):
    text = without_citations(text.partition("```")[0]).lstrip()
    line, newline, _ = text.partition("\n")
    boundary = SENTENCE_END.search(line)
    if boundary and (final or newline or boundary.end() < len(line)):
        line = line[:boundary.end()]
    elif not (final or newline or len(line) > MAX_OPENING):
        return ""
    if len(line) > MAX_OPENING:
        line = line[:MAX_OPENING].rsplit(" ", 1)[0]
    return line.strip()


class SentencePlayback:
    def __init__(self, emit):
        self.emit = emit
        self.raw = ""
        self.sent = ""
        self.reviewed = False

    def add(self, delta, previous, language):
        self.raw += delta
        # An identical answer to a different question can still be rejected by the composer.
        if self.sent or previous.startswith(self.raw.strip()):
            return
        self.send(opening(self.raw, final=False), language)

    def recorded_writer(self, history, language):
        previous = previous_answer(history)
        return lambda delta: self.add(delta, previous, language)

    def writer(self, history, language):
        forward = self.recorded_writer(history, language)

        async def add(delta):
            forward(delta)

        return add

    def reviewed_answer(self, text, language):
        self.reviewed = True
        self.send(opening(text, final=True), language)

    def finish(self, result):
        if result.get("engine") == "private_request":
            self.send(spoken_text(result), result["language"])
            return
        if not result["text"]:
            return
        speech = opening(spoken_text(result), final=True)
        if self.sent and not self.reviewed and speech != self.sent:
            raise ValueError("Spoken answer changed after playback began")
        self.send(speech, result["language"])
        result["spoken_text"] = self.sent
        # Some writers restart the paragraph with a verbatim copy of the opening.
        first, separator, rest = result["text"].partition("\n\n")
        if separator and first == self.sent and (rest == first or rest.startswith((first + " ", first + "\n"))):
            result["text"] = rest

    def send(self, text, language):
        if text and not self.sent:
            self.sent = text
            if self.emit:
                self.emit(text, language)


def previous_answer(history):
    return history[-1]["content"].strip() if history and history[-1]["role"] == "assistant" else ""
