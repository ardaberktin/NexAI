"""Validate a goal's requested local time against its previous value and the owner's words."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from functools import cache

from num2words import num2words

from ..goal_writing import json_object, model_messages
from ..recall_dates import time_zone

READ_EDIT_TIME = """Read the owner's requested change to a saved reminder. Return hour_word as only
the digits or number word the owner used for the new hour. Copy its original spelling. Use null
when the phrase gives no direct hour number, including an offset from a different hour. For period
choose am for the first half of the day, pm for the second half, or inherit for an unstated period.
For minute return the number of minutes past the resulting hour. Also provide the 24-hour clock.
A day-only edit keeps the saved clock. A clock-only edit
keeps the saved day. Quote the owner's timing words. Use unclear if the new time is ambiguous."""
FIELDS = {
    "hour_word": {"type": ["string", "null"]},
    "period": {"enum": ["am", "pm", "inherit"]}, "minute": {"type": "integer", "minimum": 0, "maximum": 59},
    "clock": {"type": "string", "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$"},
    "day": {"type": "string", "format": "date"}, "quote": {"type": "string"},
}
SCHEMA = {"anyOf": [
    {"type": "object", "properties": FIELDS, "required": list(FIELDS), "additionalProperties": False},
    {"type": "object", "properties": {"decision": {"const": "unclear"}}, "required": ["decision"], "additionalProperties": False},
]}


def numeral_key(text):
    return "".join(text.casefold().replace("-", " ").split())


@cache
def hour_names(language):
    return {numeral_key(num2words(number, lang=language)): number for number in range(24)}


async def hour_number(word, language, generate):
    if word.isdecimal():
        number = int(word)
        return number if number < 24 else None
    names = hour_names(language)
    if (number := names.get(numeral_key(word))) is not None:
        return number
    # An inflected numeral can have a different surface form from the dictionary entry.
    # Give only the selected token to the local model. No calendar or proposed time is needed.
    schema = {"type": "object", "properties": {"numeral": {"enum": [*names, None]}},
              "required": ["numeral"], "additionalProperties": False}
    task = "Choose the dictionary form of this hour numeral. Use null for anything that is not a number."
    raw = await generate(model_messages(task, {"word": word, "language": language}, schema=schema), 32)
    result = json_object(raw or "").get("numeral")
    return names.get(result) if isinstance(result, str) else None


def contains_numeral(quote, word):
    # Validate the model-selected argument as a whole numeral, including an attached clock suffix on digits.
    boundary = r"\d" if word.isdecimal() else r"\w"
    return re.search(rf"(?<!{boundary}){re.escape(word)}(?!{boundary})", quote, re.IGNORECASE) is not None


async def resolved_clock(value, data, generate):
    clock = time.fromisoformat(value["clock"])
    minute, period, word = value["minute"], value["period"], value["hour_word"]
    if (clock.tzinfo or clock.isoformat(timespec="minutes") != value["clock"] or type(minute) is not int
            or period not in ("am", "pm", "inherit")):
        return None
    clock = clock.replace(minute=minute)
    if word is None:
        return clock
    if not isinstance(word, str) or not 1 <= len(word.strip()) <= 32 or not contains_numeral(value["quote"], word):
        return None
    language = data.get("language") if data.get("language") in ("en", "tr") else "en"
    hour = await hour_number(word, language, generate)
    if hour is None:
        return None
    if 1 <= hour <= 12:
        saved = data["selected_goal"].get("scheduled_local")
        if saved and (period == "inherit" or word.casefold() == value["quote"].strip().casefold()):
            previous = datetime.fromisoformat(saved)
            if zone := data.get("goal_time_zone"):
                previous = previous.astimezone(time_zone(zone))
            period = "pm" if previous.hour >= 12 else "am"
        if period == "inherit":
            return None
        hour = hour % 12 + (12 if period == "pm" else 0)
    return clock.replace(hour=hour)


@dataclass(frozen=True)
class EditTime:
    start: datetime
    quote: str
    hour_word: str | None

    def bind(self, changes):
        try:
            proposed = datetime.fromisoformat(changes["start"])
            wording = changes["timing"].strip().casefold()
        except (AttributeError, TypeError) as error:
            raise ValueError("Supply the local start and its timing words.") from error
        if proposed.tzinfo or proposed.isoformat(timespec="minutes") != changes["start"]:
            raise ValueError("Supply the local date and clock in minutes.")
        # Correct only the hour arithmetic when two readings selected the same quoted phrase
        # and already agree on the date, period and minutes.
        if proposed != self.start and (not self.hour_word or wording != self.quote.casefold()
                or (proposed.hour < 12) != (self.start.hour < 12) or proposed.replace(hour=self.start.hour) != self.start):
            raise ValueError("Re-read the owner's requested local day and clock.")
        return changes | {"start": self.start.isoformat(timespec="minutes"), "timing": self.quote}


async def read_edit_time(data, generate):
    owners = [data["latest_edit_request"]]
    request = {"saved_start": data["selected_goal"].get("scheduled_local"), "device_time": data["local_time"]}
    if previous := data.get("clarification"):
        owners.append(previous[0]["content"])
        request["previous_request"] = owners[-1]
        request["clarifying_question"] = previous[-1]["content"]
    raw = await generate(model_messages(READ_EDIT_TIME, request | {"owner_edit": owners[0]}, schema=SCHEMA), 145)
    value = json_object(raw or "")
    if value.keys() != FIELDS.keys():
        return None
    word, quote = value["hour_word"], value["quote"]
    if not isinstance(quote, str) or not quote.strip() or not any(quote.casefold() in s.casefold() for s in owners):
        return None
    try:
        day = date.fromisoformat(value["day"])
        clock = await resolved_clock(value, data, generate)
        if clock is None or day.isoformat() != value["day"]:
            return None
        return EditTime(datetime.combine(day, clock), quote.strip(), word)
    except (TypeError, ValueError):
        return None
