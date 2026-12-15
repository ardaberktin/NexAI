"""A single-device, expiring private playback lease bound to a check-in and its owner."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..privacy import private_voice
from ..recall_dates import time_key
from ..vision.storage import require_encrypted
from ..workspace_features import require
from . import check_in_review
from .coaching import allowed_now, delivered, hold_card, preferences


def reserve(db, client, issued, expires):
    identifier = str(uuid4())
    db.execute("INSERT OR REPLACE INTO activity_speech VALUES(1,?,?,?,NULL)",
               (identifier, client.id, min(expires, time_key(issued + timedelta(seconds=45)))))
    return identifier


def _timely(db, policy, review, now):
    if (not review or review["outcome"] != "speak" or not policy["spoken"]
            or not allowed_now(policy, now) or not check_in_review.still_current(db, review, now)):
        check_in_review.invalidate(db)
        return False
    return True


def _matches(review, client, identifier, unlocked, now):
    return (review is not None and isinstance(identifier, str) and type(unlocked) is bool
            and review["invitation"] == identifier and review["device"] == client.id
            and review["unlocked"] == unlocked and review["deadline"] > time_key(now))


def invitation(store, client, identifier, unlocked):
    """Read only the isolated public notice. Confirmation is still required after TTS."""
    require_encrypted(store)
    with store.connect() as db:
        require(db, "activities")
        _, row = preferences(db)
        review = check_in_review.previous(db, row)
        if _matches(review, client, identifier, unlocked, datetime.now(UTC)) and review["public_prompt"]:
            return review["public_prompt"], review["revision"] + int(not unlocked)
    return None


def confirm(store, client, identifier, unlocked, *, at=None):
    """Consume one public invitation after synthesis on the device that claimed it."""
    if not isinstance(identifier, str) or type(unlocked) is not bool:
        return False
    require_encrypted(store)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        now = at or datetime.now(UTC)
        policy, row = preferences(db)
        review = check_in_review.previous(db, row)
        if not _matches(review, client, identifier, unlocked, now):
            return False
        db.execute("UPDATE activity_review SET invitation=NULL,deadline=NULL,device=NULL,unlocked=NULL,public_prompt=NULL")
        if (not _timely(db, policy, review, now)
                or private_voice.overlaps(store.privacy, now.timestamp(), now.timestamp())):
            return False
        if not unlocked:
            if not row["pending"] or not row["prompt"] or not policy["locked"]:
                return False
            delivered(db, now)
            # Standalone playback has no microphone. During Live Conversation,
            # activating the workspace can cancel the session before a reply.
            hold_card(db, client, now)
        db.execute("DELETE FROM activity_speech")
        return True


def authorize(api, data=None):
    data = api.object(512) if data is None else data
    store, client = api.app.store, api.client_identity
    require_encrypted(store)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        now = datetime.now(UTC)
        settings, policy = preferences(db)
        row = db.execute("SELECT * FROM activity_speech WHERE id=? AND device=? AND expires>?",
                         (data.get("id"), client.id, time_key(now))).fetchone()
        if (not row or not policy["last_text"] or not settings["personal"] or not settings["spoken"]
                or not settings["enabled"] or data.get("locked") is not False):
            return {"authorized": False}
        protected = row["started"] is not None
        if protected != (data.get("renew") is True):
            return {"authorized": False}
        if not _timely(db, settings, check_in_review.previous(db, policy), now):
            return {"authorized": False}
        if not private_voice.may_speak(api.privacy, client, launch=data.get("launch"), locked=False,
                                       headphones=data.get("headphones"), protected=protected):
            db.execute("DELETE FROM activity_speech")
            return {"authorized": False}
        if not protected:
            db.execute("UPDATE activity_review SET invitation=NULL,deadline=NULL,device=NULL,unlocked=NULL,public_prompt=NULL")
            private_voice.protect_speech(api.privacy, seconds=40, check_in=row["id"])
            db.execute("UPDATE activity_speech SET started=?,expires=?",
                       (time_key(now), time_key(now + timedelta(seconds=35))))
        return {"authorized": True}
