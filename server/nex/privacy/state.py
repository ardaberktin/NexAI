"""Cross-process privacy state, separate from searchable chat and recordings."""

import hashlib
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY, device TEXT, purpose TEXT, subject TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, device TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS session_devices(
    token TEXT PRIMARY KEY REFERENCES sessions(token) ON DELETE CASCADE, device_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests(
    id TEXT PRIMARY KEY, device TEXT, payload TEXT, speaker TEXT, created REAL, state TEXT,
    updated REAL, answer TEXT
);
CREATE TABLE IF NOT EXISTS voices(device TEXT PRIMARY KEY, template BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS voice_changes(device TEXT PRIMARY KEY, nonce TEXT);
CREATE TABLE IF NOT EXISTS generated_images(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, png BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS retained_images(request_id TEXT PRIMARY KEY, png BLOB NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_picture(id INTEGER PRIMARY KEY CHECK(id = 1), jpeg BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS avatar_preferences(
    id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL, style TEXT NOT NULL, character TEXT
);
CREATE TABLE IF NOT EXISTS avatar_history(
    id TEXT PRIMARY KEY, jpeg BLOB, thumbnail BLOB, character TEXT, saved REAL NOT NULL,
    CHECK((jpeg IS NULL) != (character IS NULL))
);
CREATE TABLE IF NOT EXISTS citations(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, sources TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_goals(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, goal_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_failures(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, code TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_recall(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, cursor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_goal_choices(
    request_id TEXT PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE, choices TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_privacy(name TEXT PRIMARY KEY, enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS private_chat_ids(id TEXT PRIMARY KEY);
"""


class AccessDenied(Exception):
    pass


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def approval_subject(row):
    return row["id"] + ":" + digest(f'{row["created"]}\n{row["device"]}\n{row["payload"]}')


class PrivacyState:
    def __init__(self, root):
        from .private_voice import SCHEMA as VOICE_SCHEMA

        self.root = Path(root)
        with self.transaction() as db:
            db.executescript(SCHEMA + VOICE_SCHEMA)

    @contextmanager
    def transaction(self, *, write=False):
        db = sqlite3.connect(self.root / "privacy.sqlite", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()
