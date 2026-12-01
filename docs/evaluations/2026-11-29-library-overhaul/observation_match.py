"""Compare answers, calls and persisted state across fresh disposable workspaces."""

import json
import re
from datetime import datetime

UUID = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f])")
SUBJECT = re.compile(r"(?i)([0-9a-f-]{36}):([0-9a-f]{64})")


def observable_state(row):
    ids = {}
    captured = row.get("captured_at")

    def alias(value, kind):
        return ids.setdefault((kind, value), f"{{{kind}-{len(ids) + 1}}}")

    def standard(value, field=""):
        if isinstance(value, list):
            return [standard(v) for v in value]
        if isinstance(value, dict):
            if value.get("type") == "function" and "function" in value and isinstance(value.get("id"), str):
                value = value | {"id": alias(value["id"], "native-call")}
            return {k: standard(value[k], k) for k in sorted(value)
                    if k not in {"captured_at", "elapsed_ms", "ms", "usage"}}
        if not isinstance(value, str):
            return value
        if field == "output" and value.startswith("{"):
            try:
                decoded = json.loads(value)
            except ValueError:
                pass
            else:
                if isinstance(decoded, dict) and isinstance(decoded.get("tool_calls"), list):
                    return standard(decoded)
        if field == "subject" and (match := SUBJECT.fullmatch(value)):
            return alias(match[1], "uuid") + ":" + alias(match[2], "signed-subject")
        if field == "updated_at" and captured:
            try:
                elapsed = datetime.fromisoformat(captured) - datetime.fromisoformat(value)
            except (TypeError, ValueError):
                pass
            else:
                if 0 <= elapsed.total_seconds() < 3600:
                    return "{updated during this run}"
        return UUID.sub(lambda match: alias(match[0], "uuid"), value)

    return standard(row)
