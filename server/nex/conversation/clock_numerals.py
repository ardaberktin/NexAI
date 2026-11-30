"""Bind a model-selected hour numeral to its spelling in the owner's quoted time."""

import re
from functools import cache
from itertools import pairwise

from num2words import num2words

from ..goal_writing import json_object, model_messages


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
    canonical = names.get(numeral_key(word))
    if literal and canonical is not None:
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
    if spelling not in choices or number != canonical:
        return None
    return number if names.get(numeral_key(spelling), number) == number else None
