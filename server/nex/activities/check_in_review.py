"""Account-local, restartable activity reviews shared across capture and archive processes."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..privacy.private_voice import overlaps
from ..recall_dates import time_key
from ..vision.storage import require_encrypted
from .situation import Situation, current

# Coalesce bursts from multiple sensors without losing the latest transition.
BURST = timedelta(seconds=8)
REVISIT = timedelta(seconds=45)
RETRY = timedelta(seconds=30)
LIFETIME = timedelta(seconds=90)


@dataclass(frozen=True)
class Review:
    revision: int
    situation: Situation
    reason: str


def previous(db, policy_row):
    return db.execute("SELECT * FROM activity_review WHERE revision=?", (policy_row["revision"],)).fetchone()


def still_current(db, review, at):
    situation = current(db, at)
    return situation is not None and situation.key == review["situation"]


def invalidate(db):
    # Advancing the revision also prevents a slow model response from publishing.
    db.execute("DELETE FROM activity_review")
    db.execute("DELETE FROM activity_speech")
    db.execute("UPDATE activity_policy SET revision=revision+1,pending=NULL,prompt=NULL,suggestion=NULL,expires=NULL")


def _reason(policy, row, prior, situation, at):
    if prior is None:
        return "new observation"
    if prior["situation"] != situation.key:
        if row["last_check"] <= time_key(at - BURST):
            return "activity changed after wait" if prior["outcome"] == "wait" else "activity changed"
        return None
    if (row["expires"] or "") > time_key(at):
        return None
    if prior["outcome"] in ("failed", "evaluating"):
        # Recover from a busy model or a service restart without a retry loop.
        delay = RETRY if prior["outcome"] == "failed" else LIFETIME
        return "retry" if row["last_check"] <= time_key(at - delay) else None
    if situation.observed <= prior["observed"]:
        return None
    waiting = prior["outcome"] == "wait"
    delay = REVISIT if waiting else timedelta(minutes=policy["interval"])
    if row["last_check"] <= time_key(at - delay):
        return "reconsider after wait" if waiting else "ongoing activity"
    return None


def reserve(db, store, policy, row, at):
    """Called inside the policy transaction. No model work while holding the lock."""
    prior = previous(db, row)
    if prior and (prior["deferred_until"] or "") > time_key(at):
        return None
    situation = current(db, at)
    if not situation:
        if prior or row["pending"]:
            invalidate(db)
        return None
    reason = _reason(policy, row, prior, situation, at)
    if not reason or overlaps(store.privacy, at.timestamp(), at.timestamp()):
        return None
    require_encrypted(store)
    invalidate(db)
    revision = row["revision"] + 1
    db.execute("UPDATE activity_policy SET last_check=?", (time_key(at),))
    db.execute(
        "INSERT INTO activity_review(singleton,revision,situation,observed,outcome) VALUES(1,?,?,?,'evaluating')",
        (revision, situation.key, situation.observed),
    )
    return Review(revision, situation, reason)


def publish(store, review, decision, started, *, at=None):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        now = at or datetime.now(UTC)
        pending = db.execute(
            "SELECT * FROM activity_review WHERE revision=? AND outcome='evaluating' "
            "AND revision=(SELECT revision FROM activity_policy)", (review.revision,),
        ).fetchone()
        if not pending:
            return
        expires = started + LIFETIME
        if (not decision or now >= expires or not still_current(db, pending, now)
                or overlaps(store.privacy, now.timestamp(), now.timestamp())):
            invalidate(db)
            return
        db.execute("UPDATE activity_review SET outcome=?", (decision.outcome,))
        db.execute(
            "UPDATE activity_policy SET pending=?,prompt=?,suggestion=?,expires=?,failure=?",
            (decision.message or None, decision.invitation or None, decision.habit or None,
             time_key(expires) if decision.message else None, "model_unavailable" if decision.failed else None),
        )
