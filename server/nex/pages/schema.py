"""All Page data belongs to the current account's workspace database."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS page_directory (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL
);
INSERT OR IGNORE INTO page_directory VALUES(1,0);
CREATE TABLE IF NOT EXISTS pages (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, search_title TEXT NOT NULL, icon TEXT NOT NULL,
    updated TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 0,
    draft_revision INTEGER NOT NULL DEFAULT 0, draft_counter INTEGER NOT NULL DEFAULT 0,
    document TEXT, draft TEXT, previous TEXT, conversation TEXT NOT NULL DEFAULT '[]',
    pending_prompt TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '{}', state_revision INTEGER NOT NULL DEFAULT 0,
    snapshot TEXT NOT NULL DEFAULT '{}', data_revision INTEGER NOT NULL DEFAULT 0, refreshed TEXT,
    refresh_id TEXT, requested TEXT, lease_until TEXT, scheduled_at TEXT, next_run TEXT
);
CREATE INDEX IF NOT EXISTS pages_updated ON pages(updated DESC,id DESC);
CREATE INDEX IF NOT EXISTS pages_due ON pages(next_run) WHERE next_run IS NOT NULL;
CREATE INDEX IF NOT EXISTS pages_requested ON pages(requested) WHERE requested IS NOT NULL;
CREATE TABLE IF NOT EXISTS retired_pages (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS page_requests (
    id TEXT PRIMARY KEY, page_id TEXT NOT NULL, draft INTEGER NOT NULL,
    operation TEXT NOT NULL, fingerprint TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS page_requests_owner ON page_requests(page_id);
CREATE TABLE IF NOT EXISTS page_actions (
    id TEXT PRIMARY KEY, page_id TEXT NOT NULL, revision INTEGER NOT NULL, action TEXT NOT NULL,
    request_id TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL, contract TEXT NOT NULL, epoch INTEGER NOT NULL,
    device TEXT NOT NULL, alias TEXT NOT NULL, server_name TEXT NOT NULL, tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL, status TEXT NOT NULL, receipt_json TEXT, expires TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS page_actions_owner ON page_actions(page_id);
"""
