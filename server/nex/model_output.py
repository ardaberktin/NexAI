"""Interpret model stop signals before releasing an answer to a caller."""

import json

LENGTH_REASONS = ("length", "max_tokens")


class CompletionLimit(ValueError):
    """Generation stopped at the token limit, even if the text looks complete."""


def check_finish(choice, *, allow_length=False):
    reason = choice.get("finish_reason")
    if reason in LENGTH_REASONS:
        # Warmup and fixed-width decisions intentionally exhaust their allowance.
        if not allow_length:
            raise CompletionLimit("Model reached the completion token limit")
    elif reason not in (None, "", "stop", "tool_calls", "function_call"):
        raise ValueError("Model did not complete the response")


class CompletionStream:
    """Track the exact deltas sent to playback across a single model request."""

    def __init__(self):
        self.parts = []
        self.completed = False

    def read(self, line):
        if not line.startswith("data:"):
            return None
        data = line[5:].strip()
        if data == "[DONE]":
            self.completed = True
            return None
        payload = json.loads(data)
        if payload.get("error"):
            raise ValueError("Model reported a stream error")
        if not (choices := payload.get("choices")):
            return None
        choice = choices[0]
        check_finish(choice)
        if choice.get("finish_reason"):
            self.completed = True
        if delta := choice.get("delta", {}).get("content"):
            self.parts.append(delta)
            return delta
        return None

    def result(self):
        if not self.completed:
            raise ValueError("Model stream ended before the answer was complete")
        return "".join(self.parts).strip()

    def remaining(self, answer):
        # A buffered retry may finish a stream only if everything delivered still matches.
        prefix = "".join(self.parts).lstrip()
        if not answer.startswith(prefix):
            raise ValueError("Model changed the answer after streaming began")
        return answer[len(prefix):]
