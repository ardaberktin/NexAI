"""Bind a model-selected hour numeral to its spelling in the owner's quoted time."""

import asyncio
import re
from functools import cache
from itertools import pairwise

from num2words import num2words

from ..goal_writing import json_object, model_messages
from .turkish_clock_words import clock_words, lower


def numeral_key(text):
    return "".join(text.casefold().replace("-", " ").split())


@cache
def hour_names(language):
    return {numeral_key(num2words(number, lang=language)): number for number in range(24)}


def contains_numeral(quote, word):
    # The digit in "5pm" is a clock argument. The 5 in "15" is a different numeral.
    boundary = r"\d" if word.isdecimal() else r"\w"
    return re.search(rf"(?<!{boundary}){re.escape(word)}(?!{boundary})", quote, re.IGNORECASE) is not None


def spellings(quote):
    words = list(re.finditer(r"[^\W\d_]+", quote))
    choices = [word.group() for word in words]
    for first, second in pairwise(words):
        if quote[first.end():second.start()].isspace():
            choices.append(quote[first.start():second.end()])
    return list(dict.fromkeys(choices))


async def source_number(word, quote, language, generate):
    if not isinstance(word, str) or not 1 <= len(word.strip()) <= 32:
        return None
    literal = contains_numeral(quote, word)
    if word.isdecimal():
        number = int(word)
        return number if literal and number < 24 else None
    names = hour_names(language)
    canonical = names.get(numeral_key(lower(word) if language == "tr" else word))
    if language == "tr":
        source_hours = await asyncio.to_thread(clock_words, quote, names)
        if literal and lower(word) in source_hours:
            return source_hours[lower(word)]
        if literal and any(contains_numeral(phrase, lower(word)) for phrase in source_hours):
            return None
        if canonical is not None:
            if literal:
                return None  # The selected component belongs to a longer numeral.
            if set(source_hours.values()) == {canonical}:
                return canonical
    elif literal and canonical is not None:
        return canonical
    fields = {"numeral": {"enum": [*names, None]}}
    if literal:
        # Read the inflected token independently of the calendar and the proposed time.
        task = "Choose the dictionary form of this hour numeral. Use null for anything that is not a number."
        data = {"word": word, "language": language}
    else:
        if language != "tr" or canonical is None:
            return None
        # A Turkish model can give a dictionary form even when asked for the inflected word.
        # Independently reread the literal quote without showing the proposed numeral.
        choices = spellings(quote)
        if canonical in source_hours.values():
            choices = [choice for choice in choices if lower(choice) in source_hours]
        if not choices:
            return None
        fields["spelling"] = {"enum": [*choices, None]} if len(choices) <= 64 else {"type": ["string", "null"]}
        task = ("Select the original word or words for the hour in this quote, including the case suffix. "
                "Return the source spelling and its dictionary numeral. Use null for missing or ambiguous numerals.")
        data = {"quote": quote, "language": language}
    schema = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    raw = await generate(model_messages(task, data, schema=schema), 55)
    result = json_object(raw or "")
    numeral = result.get("numeral")
    number = names.get(numeral) if isinstance(numeral, str) else None
    if literal:
        return number
    spelling = result.get("spelling")
    if not isinstance(spelling, str) or spelling not in choices or number != canonical:
        return None
    # The model can resolve competing times, but cannot change the value of a known source word.
    if lower(spelling) in source_hours:
        return number if source_hours[lower(spelling)] == number else None
    if any(contains_numeral(phrase, lower(spelling)) for phrase in source_hours):
        return None
    return number
