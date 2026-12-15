"""Generate a spoken acknowledgment from the public approval status alone."""

from ..goal_writing import json_object, model_messages

WRITE_APPROVAL_NOTICE = """You are Nex. Report the pending review status and where it is available
in one short declarative sentence in the supplied language. Other people may hear it.
Use only this status. Give no request details. The app may already be open and unlocked.
Omit navigation instructions, questions, permission requests and offers to read anything aloud.
Do not imply completion or promise later action. Return a JSON object with plain text in notice."""
NOTICE_SCHEMA = {
    "type": "object", "required": ["notice"], "additionalProperties": False,
    "properties": {"notice": {"type": "string", "minLength": 1, "maxLength": 240}},
}


async def with_approval_notice(result, generate):
    if not result.pop("approval_pending", False):
        return result
    status = {"status": "pending_approval", "review_surface": "Main chat", "language": result["language"]}
    raw = await generate(model_messages(WRITE_APPROVAL_NOTICE, status, schema=NOTICE_SCHEMA), 72)
    notice = json_object(raw).get("notice") if isinstance(raw, str) else None
    if isinstance(notice, str) and 0 < len(notice.strip()) <= 240:
        return result | {"approval_notice": " ".join(notice.split())}
    return result


def voice_reply_text(result):
    if result.get("engine") == "private_request":
        return result.get("approval_notice") or ""
    return result.get("spoken_text", result.get("text", ""))
