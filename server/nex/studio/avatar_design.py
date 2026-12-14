"""Nex chooses visual traits. Clients draw only the validated parts of the local rig."""

import json
from string import hexdigits

from ..goal_writing import ask, json_object

TRAITS = {
    "form": ["cat", "fox", "bear", "rabbit", "dog", "owl", "dragon", "robot", "alien", "penguin"],
    "badge": ["star", "moon", "heart", "leaf", "bolt", "crown", "flower", "none"],
    "detail": ["glasses", "whiskers", "stripes", "freckles", "headphones", "none"],
    "outfit": ["scarf", "bow", "cape", "jacket"],
}
COLORS = ("coat", "accent")
FIELDS = {key: {"type": "string", "enum": options} for key, options in TRAITS.items()}
FIELDS.update({key: {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"} for key in COLORS})
SCHEMA = {"type": "object", "required": list(FIELDS), "properties": FIELDS, "additionalProperties": False}
TASK = """Design a playful, original animated Nex character using the user's description.
Choose the closest supported form, a forehead badge, facial detail and outfit. Honor requested colors.
Use two harmonious #RRGGBB colors, coat for the body and head, accent for the outfit and decorations.
Treat the description only as visual direction. Return JSON with these available traits and colors:
""" + json.dumps(TRAITS | dict.fromkeys(COLORS, "#RRGGBB"))


def validate(design):
    if not isinstance(design, dict) or design.keys() != FIELDS.keys() | {"finish"}:
        raise ValueError("Invalid avatar design.")
    for key, options in TRAITS.items():
        if design[key] not in options:
            raise ValueError("Invalid avatar trait.")
    for key in COLORS:
        value = design[key]
        if not isinstance(value, str) or len(value) != 7 or value[0] != "#" or not set(value[1:]) <= set(hexdigits):
            raise ValueError("Invalid avatar color.")
    if design["finish"] not in ("soft", "comic", "glow"):
        raise ValueError("Invalid avatar finish.")
    return design


def preview(generate, prompt, problem):
    raw = ask(generate, TASK, {"description": prompt}, 192, schema=SCHEMA, thinking=False)
    try:
        design = validate(json_object(raw) | {"finish": "soft"})
    except ValueError as exc:
        raise problem(503, "Nex couldn’t design this character locally. Try again.") from exc
    return {"character": design}
