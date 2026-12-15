"""Use room state and the local model to recognize an unnamed conversational follow-up."""

from ..conversation_history import prompt_history
from ..wake import next_wake_body, spoken_wake_body
from .attention import addressed, confirm_wake_transcript, room_busy


class FollowupGate:
    def __init__(self, attention):
        self.attention = attention
        self.recent = []

    async def resolve(self, text, audio, context, language, *, history=(), room_check=None):
        text = await confirm_wake_transcript(self.attention.verifier, audio, language, text)
        if (body := spoken_wake_body(text)) is not None:
            return body.strip()
        if not text.strip():
            return ""
        room = self.attention.room
        if room and await room_busy(room, audio, context, room_check):
            return ""
        conversation = prompt_history(history)
        result = await addressed(self.attention.dialogue, text, self.recent, conversation)
        self.recent = [] if result else [text]
        return (next_wake_body(text) or text) if result else ""
