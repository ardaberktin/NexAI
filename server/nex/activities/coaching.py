"""Local, optional check-ins. The model may remain silent and has no write capability."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..personal_files import safe_line
from ..privacy.private_voice import overlaps
from ..recall_dates import time_key, time_zone
from ..vision.storage import require_encrypted
from ..workspace_features import enabled, require
from . import check_in_decision, check_in_review

DEFAULTS = {
    "enabled": False, "spoken": False, "personal": False, "locked": False, "device": "either", "zone": "UTC",
    "quiet": True, "start": 22, "end": 8, "snooze": "", "cooldown": 30, "interval": 5,
    "interests": "", "address": "", "style": "", "retention": 90,
}
CARD_SECONDS = 60


def preferences(db):
    row = db.execute("SELECT * FROM activity_policy").fetchone()
    return DEFAULTS | json.loads(row["settings"]), row


def settings(store, data=None):
    with store.connect() as db:
        if data is not None:
            db.execute("BEGIN IMMEDIATE")
            require(db, "activities")
            if set(data) != set(DEFAULTS) or any(type(data[k]) is not type(v) for k, v in DEFAULTS.items()):
                raise ValueError("Provide all check-in preferences.")
            if data["device"] not in ("either", "mac", "iphone"):
                raise ValueError("Choose a device.")
            for key, low, high in (("start", 0, 23), ("end", 0, 23), ("cooldown", 1, 1440),
                                   ("interval", 1, 60), ("retention", 1, 3650)):
                if not low <= data[key] <= high:
                    raise ValueError("Choose a supported time window.")
            time_zone(data["zone"])
            if data["snooze"]:
                until = datetime.fromisoformat(data["snooze"])
                if not until.tzinfo:
                    raise ValueError("Supply a time zone for the pause.")
                data["snooze"] = time_key(until)
            for key in ("interests", "style", "address"):
                data[key] = safe_line(data[key], 320)
            db.execute("DELETE FROM activity_review")
            db.execute("DELETE FROM activity_speech")
            db.execute("UPDATE activity_policy SET settings=?,revision=revision+1,pending=NULL,prompt=NULL,"
                       "suggestion=NULL,expires=NULL,failure=NULL,last_text=CASE WHEN ? THEN last_text END",
                       (json.dumps(data), data["enabled"]))
        policy, row = preferences(db)
        return {"settings": policy, "failure": row["failure"], "checked": row["last_check"]}


def allowed_now(policy, at):
    if not policy["enabled"] or policy["snooze"] > time_key(at):
        return False
    hour = at.astimezone(time_zone(policy["zone"])).hour
    start, end = policy["start"], policy["end"]
    quiet_hour = start <= hour < end if start < end else hour >= start or hour < end
    return not (policy["quiet"] and quiet_hour)


def eligible(policy, row, at):
    earliest = at - timedelta(minutes=policy["cooldown"])
    return allowed_now(policy, at) and (row["last_delivery"] or "") <= time_key(earliest)


def evaluate(store, generate, at=None):
    with store.connect() as db:
        if not enabled(db, "activities") or not preferences(db)[0]["enabled"]:
            return
        db.execute("BEGIN IMMEDIATE")
        anchor = at or datetime.now(UTC)
        policy, row = preferences(db)
        if not eligible(policy, row, anchor):
            return
        review = check_in_review.reserve(db, store, policy, row, anchor)
    if review:
        messages = check_in_decision.prompt(store, policy, review, anchor)
        decision = check_in_decision.decide(generate, messages, spoken=policy["spoken"]) if messages else None
        check_in_review.publish(store, review, decision, anchor, at=at)


def delivered(db, at):
    db.execute("UPDATE activity_policy SET last_delivery=?,last_text=pending,pending=NULL,prompt=NULL,"
               "suggestion=NULL,expires=NULL,revision=revision+1", (time_key(at),))
    db.execute("UPDATE activity_review SET revision=revision+1")


def hold_card(db, client, at):
    """Allow one silent reveal on this device after a normal workspace unlock."""
    until = time_key(at + timedelta(seconds=CARD_SECONDS))
    db.execute("UPDATE activity_review SET device=?,card_until=?", (client.id, until))


def can_reveal_after_unlock(db, policy, review, at):
    return (policy["locked"] and policy["spoken"] and allowed_now(policy, at)
            and check_in_review.still_current(db, review, at))


def _claim_held_card(db, store, client, policy, row, at):
    review = check_in_review.previous(db, row)
    if not review or review["device"] != client.id or (review["card_until"] or "") <= time_key(at):
        return None
    require_encrypted(store)
    # Consume the hold even if the evidence changed. A later return to the same
    # activity cannot resurrect a stale card. Keep the delivery state for a
    # spoken response arriving just after the device became active.
    reveal = (can_reveal_after_unlock(db, policy, review, at)
              and not overlaps(store.privacy, at.timestamp(), at.timestamp()))
    db.execute("UPDATE activity_review SET card_until=NULL,device=NULL,unlocked=?", (reveal,))
    return {"message": row["last_text"]} if reveal else {}


def _deliver(db, client, policy, row, review, at, unlocked, revalidate):
    speak = review["outcome"] == "speak" and policy["spoken"]
    if not unlocked and not (policy["locked"] and speak and row["prompt"]):
        return {}
    result = {}
    if speak and row["prompt"]:
        result["prompt"] = row["prompt"]
        if client and revalidate:
            # A locked device receives no card. Only a confirmed invitation starts its cooldown.
            token = str(uuid4())
            deadline = min(row["expires"], time_key(at + timedelta(seconds=30)))
            db.execute("UPDATE activity_review SET invitation=?,device=?,unlocked=?,deadline=?,public_prompt=?",
                       (token, client.id, unlocked, deadline, row["prompt"]))
            result["invitation"] = token
            if not unlocked:
                return result
    delivered(db, at)
    if unlocked:
        result.update(message=row["pending"], habit=row["suggestion"])
        if client and speak and policy["personal"]:
            from .playback import reserve
            result["speech"] = reserve(db, client, at, row["expires"])
    return result


def claim(store, device, *, unlocked, client=None, at=None, revalidate=False):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        anchor = at or datetime.now(UTC)
        policy, row = preferences(db)
        if unlocked and client and row["last_text"] and enabled(db, "activities"):
            held = _claim_held_card(db, store, client, policy, row, anchor)
            if held is not None:
                return held
        if (not row["pending"] or row["expires"] <= time_key(anchor) or not enabled(db, "activities")
                or not eligible(policy, row, anchor) or policy["device"] not in ("either", device)):
            return {}
        require_encrypted(store)
        review = check_in_review.previous(db, row)
        if not review or not check_in_review.still_current(db, review, anchor):
            check_in_review.invalidate(db)
            return {}
        if ((review["deadline"] or "") > time_key(anchor)
                or overlaps(store.privacy, anchor.timestamp(), anchor.timestamp())):
            return {}
        return _deliver(db, client, policy, row, review, anchor, unlocked, revalidate)
