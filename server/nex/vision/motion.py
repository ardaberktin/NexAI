"""Short-lived camera measurements, independent of the slower scene model."""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..model_context import CHAT_MODEL_TIMEOUT
from ..privacy.private_voice import overlaps
from ..privacy.state import AccessDenied
from .sessions import authorized
from .storage import require_encrypted

# Two seconds of measurements, plus up to half a second for local detection.
LOOKBACK = 2.5
FRESH = timedelta(seconds=8)
# Match the Apple tracker. A smaller excursion on the other axis can just be drift.
MIN_SPAN_PERCENT = 6
# Keep the original question's evidence through slow routing and voice handoff.
# The eight-second capture window stays anchored to the question, never the reply.
BUFFER_SECONDS = 2 * CHAT_MODEL_TIMEOUT + int(FRESH.total_seconds())
FIELDS = {
    "samples": (4, 14), "duration_ms": (400, 2000), "fingers_above_wrist": (0, 4),
    "horizontal_span_percent": (0, 100), "vertical_span_percent": (0, 100),
    "horizontal_reversals": (0, 12), "vertical_reversals": (0, 12),
}


def validated(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or value.keys() != FIELDS.keys()
            or any(type(value[k]) is not int or not low <= value[k] <= high for k, (low, high) in FIELDS.items())
            or max(value["horizontal_reversals"], value["vertical_reversals"]) > value["samples"] - 2
            or max(value["horizontal_span_percent"], value["vertical_span_percent"]) < MIN_SPAN_PERCENT):
        raise ValueError("Invalid camera motion measurements.")
    return value


def trajectory(measurements):
    """Both axes summarize the same interval. Gesture recognition belongs to the model."""
    axes = {}
    for axis, repeated in (("horizontal", "side to side"), ("vertical", "up and down")):
        span = measurements[f"{axis}_span_percent"]
        if span >= MIN_SPAN_PERCENT:
            changes = measurements[f"{axis}_reversals"]
            axes[repeated if changes else axis] = {"direction_changes": changes, "span_percent": span}
    return {
        "fingers_raised_above_wrist": measurements["fingers_above_wrist"],
        "seconds": measurements["duration_ms"] / 1000,
        "frames": measurements["samples"],
        "simultaneous_motion": axes,
    }


@dataclass(frozen=True)
class HandSample:
    session: str
    controller: str
    device: str
    observed: datetime
    measurements: dict

    def observation(self, store, at):
        try:
            require_encrypted(store)
            # The frame timestamp was validated on upload. Check that the same
            # session is still active without applying the upload deadline twice.
            session = authorized(store, self.controller, self.session)
        except (AccessDenied, ValueError):
            return None
        if (session["started"] > at.timestamp() or not store.hosted_accounts.device_active(self.controller)
                or overlaps(store.privacy, self.observed.timestamp() - LOOKBACK, datetime.now(UTC).timestamp())):
            return None
        return {
            "basis": "Camera", "device": self.device, "confidence": "Possible", "category": "other",
            "seconds_before_request": round((at - self.observed).total_seconds(), 1),
            "hand_motion": trajectory(self.measurements),
        }


class MotionWindow:
    """Guarded by the observer lock. Never retain images or individual landmarks."""

    def __init__(self):
        self.samples = deque(maxlen=12 * BUFFER_SECONDS)

    def add(self, frame):
        self.trim()
        self.samples.append(HandSample(frame.sid, frame.session["device"], frame.device, frame.observed, frame.motion))

    def trim(self, *, cancel=None):
        cutoff = datetime.now(UTC) - timedelta(seconds=BUFFER_SECONDS)
        self.samples = deque((s for s in self.samples if s.session != cancel and s.observed >= cutoff),
                             maxlen=self.samples.maxlen)

    def current(self, at):
        self.trim()
        latest = {}
        for sample in self.samples:
            if at - FRESH <= sample.observed <= at:
                prior = latest.get(sample.session)
                if not prior or prior.observed < sample.observed:
                    latest[sample.session] = sample
        return sorted(latest.values(), key=lambda sample: sample.observed, reverse=True)
