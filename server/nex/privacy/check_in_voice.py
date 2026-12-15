"""One-use handoff from authorized personal playback to ephemeral private voice."""

import secrets
from time import time

from ..workspace_features import enabled
from . import private_voice
from .state import AccessDenied, digest

MAX_SESSION = 120


def pause_state(state):
    """Keep the same opaque pause ID through the final guard band and release."""
    with state.transaction() as db:
        now = time()
        db.execute("BEGIN")
        span = db.execute("SELECT span FROM private_voice_check_in").fetchone()
        active = db.execute("SELECT id FROM private_voice_ranges WHERE until>=? AND started<=?", (now, now))
        current = {row[0] for row in active}
        result = {"pause": bool(current)}
        if span and current <= {span[0]}:
            result["checkIn"] = span[0]
        return result


def issue(api, token):
    from ..activities.playback import authorize

    data = api.object(512)
    if (not isinstance(data.get("id"), str) or not isinstance(data.get("launch"), str)
            or not authorize(api, data=data | {"renew": True})["authorized"]):
        raise AccessDenied("Private playback expired.")
    client = api.client_identity
    ticket = secrets.token_urlsafe(32)
    with api.privacy.transaction(write=True) as db:
        settings = private_voice.policy(db, client.id)
        changed = db.execute(
            "UPDATE private_voice_check_in SET device=?,launch=?,session=?,ticket=?,ticket_until=? "
            "WHERE speech=? AND device IS NULL",
            (client.id, data["launch"], digest(token), digest(ticket), time() + 8, data["id"]))
        if not changed.rowcount:
            raise AccessDenied("Private playback is no longer available.")
    return {"authentication": False, "ticket": ticket, "policy": settings}


def begin(store, client, ticket):
    if not isinstance(ticket, str) or len(ticket) != 43:
        raise AccessDenied("Private playback ticket required.")
    with store.privacy.transaction(write=True) as db:
        now = time()
        row = db.execute("SELECT * FROM private_voice_check_in WHERE device=? AND ticket=? AND ticket_until>?",
                         (client.id, digest(ticket), now)).fetchone()
        if not row:
            raise AccessDenied("Private playback ticket expired.")
        db.execute("UPDATE private_voice_check_in SET ticket=NULL")
        settings = private_voice.policy(db, client.id)
    grant = CheckInGrant(store, client, row, settings, now)
    grant.check()
    return grant


class CheckInGrant:
    """Never mint, replace, or extend the underlying private authorization."""

    def __init__(self, store, client, row, settings, now):
        self.store, self.client, self.settings = store, client, settings
        self.row = row
        self.deadline = now + MAX_SESSION
        self.last_renewed = now
        self.opening = None
        self.playback_finished = False

    def check(self, *, interaction=False):
        with self.store.connect() as db:
            opening = db.execute(
                "SELECT last_text FROM activity_policy WHERE EXISTS "
                "(SELECT 1 FROM activity_speech WHERE id=? AND device=? AND started IS NOT NULL)",
                (self.row["speech"], self.client.id)).fetchone()
            if not enabled(db, "activities") or not opening or not opening[0]:
                raise AccessDenied("Private check-in withdrawn.")
        renew = time() - self.last_renewed >= private_voice.LEASE / 3
        with self.store.privacy.transaction(write=renew) as db:
            # A blocked archive read or lease renewal cannot revive an expired guard.
            now = time()
            if now >= min(self.deadline, self.last_renewed + private_voice.LEASE):
                raise AccessDenied("Private reply timed out.")
            if not private_voice.authorized_check_in(db, self.client.id, self.settings, self.row["launch"], now):
                raise AccessDenied("Private authorization expired.")
            if not db.execute(
                "SELECT 1 FROM private_voice_check_in c JOIN sessions s ON c.session=s.token "
                "JOIN session_devices d ON s.token=d.token JOIN private_voice_ranges r ON c.span=r.id "
                "WHERE c.span=? AND c.device=d.device_id AND c.device=? AND r.until>? "
                "AND (s.expires IS NULL OR s.expires>?)", (self.row["span"], self.client.id, now, now)
            ).fetchone():
                raise AccessDenied("Private check-in locked.")
            if renew:
                db.execute("UPDATE private_voice_ranges SET until=MAX(until,?) WHERE id=?",
                           (now + private_voice.LEASE, self.row["span"]))
                self.last_renewed = now
        if self.opening is None:
            self.opening = opening[0]
        elif self.opening != opening[0]:
            raise AccessDenied("Private check-in replaced.")

    def close(self):
        self.opening = None
        # Retire the playback lease before shortening the offline upload guard.
        # The two databases use the same lock order as the playback endpoint.
        if self.playback_finished:
            with self.store.connect() as db:
                db.execute("DELETE FROM activity_speech WHERE id=? AND device=?", (self.row["speech"], self.client.id))
        with self.store.privacy.transaction(write=True) as db:
            db.execute("UPDATE private_voice_check_in SET session=NULL,launch=NULL,speech=NULL WHERE span=?",
                       (self.row["span"],))
            # A failed handoff must leave the original playback guard intact.
            if self.playback_finished:
                db.execute("UPDATE private_voice_ranges SET until=? WHERE id=?", (time() + 3, self.row["span"]))
