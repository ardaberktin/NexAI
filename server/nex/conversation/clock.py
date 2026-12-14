"""Device clock samples and the model's choice of clock context for an answer."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..recall_dates import time_zone

TIME_BASIS = {"enum": ["supplied", "device_clock", "device_zone"]}
CHOOSE_TIME = """Select time_basis by the information the writer needs to answer the latest request.
device_zone = the user asks for the device's time zone setting or a conversion requiring its zone rules.
device_clock = read the current local time, date or weekday, or calculate relative to now.
supplied = everything else, including social conversation, physical location and hypothetical situations.
The writer receives no clock data unless you select device_clock or device_zone. Use supplied for
questions about someone's whereabouts. A time zone cannot establish a person's location."""
CLOCK_FIELDS = {"local_time", "local_date", "local_time_display", "local_time_zone", "tomorrow_date"}
LOCATION_GUIDANCE = """Only a location observation or the person's own statement can establish their
whereabouts. Leave physical location unknown without such evidence."""
CLOCK_GUIDANCE = """Use local_time_display for the device time. A zone identifier names a device setting.
Never infer anyone's location from a clock, offset or time zone. For a simple clock question, answer
in one short sentence with only the requested values. Omit extra dates, times, examples and conversions."""


def with_time_basis(schema):
    if "anyOf" in schema:
        # A recall request gets a fresh routing decision after the lookup.
        ordinary, recall = schema["anyOf"]
        return {"anyOf": [with_time_basis(ordinary), recall]}
    return schema | {"properties": schema["properties"] | {"time_basis": TIME_BASIS},
                     "required": [*schema["required"], "time_basis"]}


def time_basis(decision):
    value = decision.get("time_basis")
    return value if value in TIME_BASIS["enum"] else "supplied"


def reply_context(data, basis):
    """Limit ambient clock metadata without touching user text, tool receipts or the original sample."""
    if basis == "device_zone":
        return data
    omit = {"local_time_zone"} if basis == "device_clock" else CLOCK_FIELDS
    return {key: value for key, value in data.items() if key not in omit}


def clock_context(instructions, data, basis):
    data = reply_context(data, basis)
    if not CLOCK_FIELDS.isdisjoint(data):
        instructions += "\n" + CLOCK_GUIDANCE
    return instructions, data


@dataclass(frozen=True)
class DeviceClock:
    unix_seconds: int
    utc_offset_seconds: int
    time_zone: str

    @classmethod
    def read(cls, payload):
        if not isinstance(payload, dict):
            return None
        seconds, offset = payload.get("unix_seconds"), payload.get("utc_offset_seconds")
        zone = payload.get("time_zone")
        if type(seconds) is not int or type(offset) is not int or abs(offset) > 18 * 3600:
            return None
        clock = cls(seconds, offset, zone)
        try:
            time_zone(zone)
            clock.local_time()
        except (ValueError, OverflowError, OSError):
            return None
        return clock

    def local_time(self):
        return datetime.fromtimestamp(self.unix_seconds, timezone(timedelta(seconds=self.utc_offset_seconds)))
