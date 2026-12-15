"""Check microphone transcripts against audio sent to this live connection."""

from ..store import normalized
from ..transcription import has_spoken_text

# Account for output buffering, microphone packets and speech detection latency.
PLAYBACK_TAIL = 0.5


def words(value):
    return "".join(c if c.isalnum() else " " for c in normalized(value)).split()


def matches_playback(text, playback, *, min_fragment=4):
    candidate, source = words(text), words(playback)
    # One or two words can be a genuine reply, even to a very short question.
    if len(candidate) < 3:
        return False
    return candidate == source or (
        len(candidate) >= min_fragment and f" {' '.join(candidate)} " in f" {' '.join(source)} "
    )


class PlaybackEcho:
    def __init__(self, invitation=None):
        self.sent = [invitation] if invitation else []
        self.overlap = ()

    def begin(self, now, audible_until):
        # Keep this reference until final verification, even if playback ends
        # during recognition. Only audio already underway can cause this onset.
        self.overlap = self.sent if self.sent and now < audible_until + PLAYBACK_TAIL else ()
        return bool(self.overlap)

    def defer_pause(self, partial):
        if not self.overlap:
            return False
        # Streaming recognition can end mid-word. Keep listening in full duplex
        # until the first distinct speech, or verify the short turn at its end.
        candidate = " ".join(words(partial))
        playback = " ".join(words(" ".join(self.overlap)))
        return not has_spoken_text(candidate) or f" {candidate}" in f" {playback}"

    def finish(self, text):
        overlap, self.overlap = self.overlap, ()
        return bool(overlap) and matches_playback(text, " ".join(overlap), min_fragment=3)
