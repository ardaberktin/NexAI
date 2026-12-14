"""Use natural microphone context and recheck unstable short transcriptions."""

from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np

from ..conversation_intent import words
from ..wake import next_wake_body, spoken_wake_body
from . import INPUT_RATE

LEAD_IN_SAMPLES = INPUT_RATE // 5
TAIL_SAMPLES = INPUT_RATE * 8 // 10
RETRY_SAMPLES = INPUT_RATE * 5


def alternate_padding(samples):
    # The live buffer normally includes quiet audio before speech. Extra silence shifts
    # the encoder's frame boundaries. Keep every microphone sample in either case.
    prefix = samples[:LEAD_IN_SAMPLES]
    if prefix.size == LEAD_IN_SAMPLES and np.mean(prefix * prefix) < 1e-5:
        return 0
    return 2 * LEAD_IN_SAMPLES


def wake_kind(text):
    return spoken_wake_body(text) is not None, next_wake_body(text) is not None


@dataclass(frozen=True)
class Hypothesis:
    text: str
    score: float | None

    @classmethod
    def read(cls, recognizer, stream):
        text = str(recognizer.get_result(stream)).strip()
        scores = recognizer.ys_probs(stream)
        return cls(text, sum(scores) / len(scores) if len(scores) else None)

    @property
    def uncertain(self):
        # Mean token log probability. Missing or empty results use normal verification.
        return bool(self.text) and self.score is not None and self.score < -0.30

    def choose(self, alternative):
        if not self.uncertain or alternative.score is None or alternative.score < self.score + 0.10:
            return self.text
        if not alternative.text or wake_kind(self.text) != wake_kind(alternative.text):
            return self.text
        # An alternate alignment can repair a weak word, never replace the entire utterance.
        if SequenceMatcher(None, words(self.text), words(alternative.text)).ratio() < 0.65:
            return self.text
        return alternative.text


def recognize(recognizer, lock, language, samples, padding):
    stream = recognizer.create_stream()
    stream.set_option("language", language)
    stream.accept_waveform(INPUT_RATE, np.pad(samples, (padding, TAIL_SAMPLES)))
    stream.input_finished()
    with lock:
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        return Hypothesis.read(recognizer, stream)


def checked_text(recognizer, lock, language, samples, first):
    if first.uncertain and len(samples) <= RETRY_SAMPLES:
        other = recognize(recognizer, lock, language, samples, alternate_padding(samples))
        return first.choose(other)
    return first.text
