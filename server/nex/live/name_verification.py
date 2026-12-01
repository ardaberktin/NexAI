"""Compare two acoustic hypotheses for names in Nex's public service directory."""

from difflib import SequenceMatcher

from ..accounts.credentials import LABELS
from ..conversation_intent import words


def spans(tokens):
    # Recognizers can split a spoken name at a different word boundary.
    return {"".join(tokens[start:start + size]) for start in range(len(tokens))
            for size in range(1, min(3, len(tokens) - start) + 1)}


def confusable_names(transcript):
    tokens = words(transcript).split()
    present = spans(tokens)
    names = {"".join(words(label).split()) for label in LABELS.values()}
    return {name for name in names - present if any(
        len(token) >= 4 and abs(len(token) - len(name)) <= 3 and token[0] == name[0]
        and SequenceMatcher(None, token, name).ratio() >= 0.70 for token in tokens)}


def corroborates_name(original, alternative, candidates):
    if not candidates or not alternative:
        return False
    first, second = words(original), words(alternative)
    return bool(candidates & spans(second.split()) and SequenceMatcher(None, first, second).ratio() >= 0.78)
