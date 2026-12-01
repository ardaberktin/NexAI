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


async def requested_completion(candidates, question, generate):
    """Distinguish a sibling to preserve from an outcome the owner also wants marked done."""
    target = await completed_subject(candidates, question, generate)
    if target is None:
        return None
    instructions = ("List the speaker's instructions about closing the specified saved goal. Copy each phrase that "
                    "actually grants permission to mark it complete now, including indirect permission. An instruction "
                    "to preserve a different goal applies to that other goal. Use an empty list if the speaker wants "
                    "the specified goal kept open, merely reports an outcome, or is considering a future change.")
    schema = {"type": "object", "required": ["permissions"], "additionalProperties": False,
              "properties": {"permissions": {"type": "array", "maxItems": 4, "items": {"type": "string"}}}}
    data = {"saved_goal": target["title"], "message": question}
    decision = json_object(await generate(model_messages(instructions, data, schema=schema), 100) or "")
    permissions = decision.get("permissions")
    if not isinstance(permissions, list) or not permissions:
        return None
    for quote in permissions:
        if not isinstance(quote, str) or not quote.strip():
            return None
        quoted = r"(?<!\w)" + re.escape(quote.strip().casefold()) + r"(?!\w)"
        if not re.search(quoted, question.casefold()):
            return None
    return target
