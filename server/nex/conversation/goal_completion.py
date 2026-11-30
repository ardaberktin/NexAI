"""Resolve a reported outcome to a single saved goal using the owner's own words."""

import re

from ..goal_writing import json_object, model_messages
from ..store import normalized


async def completed_subject(candidates, question, generate):
    # Extract the reported outcome before resolving it against the authorized goals. Storage order
    # and a title that describes an unfulfilled task must not shape what the owner actually said.
    instructions = ("List the objects or tasks the speaker reports have already been completed. "
                    "Copy the words identifying each distinct subject verbatim from the message, one entry per "
                    "subject. Exclude articles and verbs when possible. Use an empty list when the speaker "
                    "only discusses an outstanding, negated, or possible future outcome.")
    schema = {"type": "object", "required": ["subjects"], "additionalProperties": False,
              "properties": {"subjects": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}}
    decision = json_object(await generate(model_messages(instructions, {"message": question}, schema=schema), 100) or "")
    subjects = decision.get("subjects")
    if not isinstance(subjects, list) or len(subjects) != 1:
        return None
    subject = subjects[0]
    if not isinstance(subject, str) or not subject.strip():
        return None
    phrase = re.compile(r"(?<!\w)" + re.escape(normalized(subject.strip())) + r"(?!\w)")
    if not phrase.search(normalized(question)):
        return None
    matches = [row for row in candidates if phrase.search(normalized(row["title"]))]
    return matches[0] if len(matches) == 1 else None
