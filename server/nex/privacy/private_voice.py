"""Device-specific biometric grants, separate from workspace authorization."""

import json
import secrets
from time import time
from uuid import UUID

from .keys import consume
from .state import AccessDenied, digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS private_voice_preferences(device TEXT PRIMARY KEY,policy TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS private_voice_locks(device TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS private_voice_grants(
    device TEXT PRIMARY KEY,launch TEXT NOT NULL,start REAL NOT NULL,last REAL NOT NULL,
    conversation TEXT NOT NULL,ticket TEXT,ticket_until REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS private_voice_ranges(
    id INTEGER PRIMARY KEY,started REAL NOT NULL,until REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS private_voice_until ON private_voice_ranges(until);
CREATE TABLE IF NOT EXISTS private_voice_check_in(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), span INTEGER NOT NULL REFERENCES private_voice_ranges(id),
    speech TEXT, device TEXT, launch TEXT, session TEXT, ticket TEXT, ticket_until REAL
);
CREATE TABLE IF NOT EXISTS owner_face(id INTEGER PRIMARY KEY CHECK(id=1),template BLOB NOT NULL);
"""
DEFAULTS = {"frequency": "timed", "seconds": 1800, "inactivity": False, "locked": False, "remember": False,
            "face": False, "voice": False, "people": True, "speakers": True, "headphones": False, "resume": True}
LEASE = 10


def validate(data):
    if not isinstance(data, dict) or data.keys() != DEFAULTS.keys():
        raise ValueError("Choose all private conversation settings.")
    if data["frequency"] not in ("always", "timed", "manual", "never"):
        raise ValueError("Choose a private voice authentication frequency.")
    if type(data["seconds"]) is not int or not 1 <= data["seconds"] <= 31_536_000:
        raise ValueError("Choose an authorization window between one second and one year.")
    if any(type(data[key]) is not bool for key, default in DEFAULTS.items() if type(default) is bool):
        raise ValueError("Use switches for private voice settings.")
    return data


def policy(db, device):
    row = db.execute("SELECT policy FROM private_voice_preferences WHERE device=?", (device,)).fetchone()
    return validate(json.loads(row[0])) if row else DEFAULTS.copy()


def revoke(db, device):
    db.execute("INSERT OR IGNORE INTO private_voice_locks VALUES(?)", (device,))
    db.execute("UPDATE private_voice_check_in SET session=NULL,ticket=NULL WHERE device=?", (device,))
    db.execute("DELETE FROM private_voice_grants WHERE device=?", (device,))
    db.execute("DELETE FROM challenges WHERE device IN (?,?) AND purpose='private_voice'",
               ("mac:" + device, "iphone:" + device))


def configure(state, devices, data):
    payload = json.dumps(validate(data))
    with state.transaction(write=True) as db:
        for device in devices:
            revoke(db, device)
            db.execute("DELETE FROM private_voice_locks WHERE device=?", (device,))
            db.execute("INSERT OR REPLACE INTO private_voice_preferences VALUES(?,?)", (device, payload))


def valid(settings, row, launch, now):
    if not row or (not settings["remember"] and row["launch"] != launch):
        return False
    if now < row["last"]:
        return False
    if settings["frequency"] == "timed":
        return now - row["last" if settings["inactivity"] else "start"] < settings["seconds"]
    return True


def issue(state, client, body):
    """Exchange a fresh proof or a valid grant for a one-use connection ticket."""
    launch = body.get("launch")
    if not isinstance(launch, str) or str(UUID(launch)) != launch:
        raise ValueError("Expected the app launch ID.")
    now = time()
    with state.transaction(write=True) as db:
        settings = policy(db, client.id)
        row = db.execute("SELECT * FROM private_voice_grants WHERE device=?", (client.id,)).fetchone()
        usable = valid(settings, row, launch, now) and settings["frequency"] != "always"
        if not usable and settings["frequency"] != "never":
            if "nonce" not in body:
                return {"authentication": True}
            consume(db, client, "private_voice", launch, body)
        db.execute("DELETE FROM private_voice_locks WHERE device=?", (client.id,))
        ticket = secrets.token_urlsafe(32)
        db.execute("INSERT OR REPLACE INTO private_voice_grants VALUES(?,?,?,?,?,?,?)",
                   (client.id, launch, row["start"] if usable else now, now,
                    secrets.token_hex(16), digest(ticket), now + 45))
        return {"authentication": False, "ticket": ticket, "policy": settings}


def begin(state, client, ticket):
    if not isinstance(ticket, str) or len(ticket) != 43:
        raise AccessDenied("Private conversation ticket required.")
    now = time()
    with state.transaction(write=True) as db:
        settings = policy(db, client.id)
        row = db.execute("SELECT * FROM private_voice_grants WHERE device=? AND ticket=? AND ticket_until>?",
                         (client.id, digest(ticket), now)).fetchone()
        if not row or not valid(settings, row, row["launch"], now):
            raise AccessDenied("Private conversation authorization expired.")
        db.execute("UPDATE private_voice_grants SET ticket=NULL WHERE device=?", (client.id,))
        # A manual session permanently invalidates the pending automatic return
        # to recording, even on a client that missed the entire session offline.
        db.execute("DELETE FROM private_voice_check_in")
        # A guard band accounts for capture clocks and queued device audio at the boundary.
        span = db.execute("INSERT INTO private_voice_ranges(started,until) VALUES(?,?)",
                          (now - 3, now + LEASE)).lastrowid
        return Grant(state, client.id, settings, row["conversation"], span)


class Grant:
    def __init__(self, state, device, settings, conversation, span):
        self.state, self.device, self.settings = state, device, settings
        self.conversation, self.span = conversation, span
        self.last_renewed = time()

    def check(self, *, interaction=False):
        now = time()
        renew = now - self.last_renewed >= LEASE / 3
        with self.state.transaction(write=interaction or renew) as db:
            row = db.execute("SELECT * FROM private_voice_grants WHERE device=? AND conversation=?",
                             (self.device, self.conversation)).fetchone()
            if not row or now >= self.last_renewed + LEASE or not valid(self.settings, row, row["launch"], now):
                raise AccessDenied("Private voice is locked.")
            if interaction:
                db.execute("UPDATE private_voice_grants SET last=? WHERE device=?", (now, self.device))
            if renew:
                db.execute("UPDATE private_voice_ranges SET until=? WHERE id=?", (now + LEASE, self.span))
                self.last_renewed = now

    def close(self):
        with self.state.transaction(write=True) as db:
            db.execute("UPDATE private_voice_ranges SET until=? WHERE id=?", (time() + 3, self.span))
            if self.settings["frequency"] == "always":
                db.execute("DELETE FROM private_voice_grants WHERE device=? AND conversation=?",
                           (self.device, self.conversation))


def overlaps(state, start, end):
    """Keep only timing boundaries so delayed/offline uploads are suppressed too."""
    with state.transaction() as db:
        return db.execute("SELECT 1 FROM private_voice_ranges WHERE until>=? AND started<=? LIMIT 1",
                          (start, end)).fetchone() is not None


def authorized_check_in(db, device, settings, launch, now):
    if db.execute("SELECT 1 FROM private_voice_locks WHERE device=?", (device,)).fetchone():
        return False
    if any(settings[k] for k in ("face", "people", "voice", "speakers")) or settings["frequency"] == "always":
        return False
    row = db.execute("SELECT * FROM private_voice_grants WHERE device=?", (device,)).fetchone()
    return settings["frequency"] == "never" or valid(settings, row, launch, now)


def may_speak(state, client, *, launch, locked, headphones, protected=False):
    """Proactive playback has no verified live speaker. Deny unobservable checks."""
    if type(locked) is not bool or type(headphones) is not bool or not isinstance(launch, str):
        return False
    now = time()
    with state.transaction() as db:
        settings = policy(db, client.id)
        if (locked and not settings["locked"]) or (settings["headphones"] and not headphones):
            return False
        authorized = authorized_check_in(db, client.id, settings, launch, now)
        return authorized and (protected or not overlaps(state, now, now))


def protect_speech(state, *, seconds=40, check_in=None):
    """Protect bounded private speech even when no microphone socket is open."""
    if type(seconds) is not int or not 1 <= seconds <= 120:
        raise ValueError("Private speech protection must last between one and 120 seconds.")
    now = time()
    with state.transaction(write=True) as db:
        span = db.execute("INSERT INTO private_voice_ranges(started,until) VALUES(?,?)",
                          (now - 3, now + seconds)).lastrowid
        if check_in:
            db.execute("INSERT OR REPLACE INTO private_voice_check_in(singleton,span,speech) VALUES(1,?,?)",
                       (span, check_in))
