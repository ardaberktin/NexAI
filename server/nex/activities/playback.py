"""A single-device, expiring private playback lease bound to a check-in and its owner."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..privacy import private_voice
from ..recall_dates import time_key
from ..vision.storage import require_encrypted
from ..workspace_features import require
from .coaching import preferences


def reserve(db, client, issued):
    identifier = str(uuid4())
    db.execute("INSERT OR REPLACE INTO activity_speech VALUES(1,?,?,?,NULL)",
               (identifier, client.id, time_key(issued + timedelta(seconds=45))))
    return identifier


def authorize(api):
    data = api.object(512)
    store, client = api.app.store, api.client_identity
    require_encrypted(store)
    now = datetime.now(UTC)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        settings, policy = preferences(db)
        row = db.execute("SELECT * FROM activity_speech WHERE id=? AND device=? AND expires>?",
                         (data.get("id"), client.id, time_key(now))).fetchone()
        if (not row or not policy["last_text"] or not settings["personal"] or not settings["spoken"]
                or not settings["enabled"] or data.get("locked") is not False):
            return {"authorized": False}
        protected = row["started"] is not None
        if protected != (data.get("renew") is True):
            return {"authorized": False}
        if not private_voice.may_speak(api.privacy, client, launch=data.get("launch"), locked=False,
                                       headphones=data.get("headphones"), protected=protected):
            db.execute("DELETE FROM activity_speech")
            return {"authorized": False}
        if not protected:
            private_voice.protect_speech(api.privacy, seconds=40)
            db.execute("UPDATE activity_speech SET started=?,expires=?",
                       (time_key(now), time_key(now + timedelta(seconds=35))))
        return {"authorized": True}
