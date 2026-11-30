"""Durable owner approvals and scheduled tool grants."""

SENTINEL_SCHEMA = """
CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL CHECK(source_type IN ('chat','goal')),
    source_id TEXT NOT NULL,
    goal_id TEXT,
    tool_alias TEXT NOT NULL,
    server_name TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    operation TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    tainted INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('pending','approved_once','approved_goal','denied','executed','failed')),
    receipt_json TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pending_actions_status ON pending_actions(status, created DESC);
CREATE INDEX IF NOT EXISTS pending_actions_source ON pending_actions(source_type, source_id);
CREATE TABLE IF NOT EXISTS goal_action_grants (
    goal_id TEXT NOT NULL,
    tool_alias TEXT NOT NULL,
    granted TEXT NOT NULL,
    PRIMARY KEY(goal_id, tool_alias)
);
CREATE TABLE IF NOT EXISTS goal_action_occurrences (
    action_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, due TEXT NOT NULL,
    revision INTEGER NOT NULL, epoch INTEGER NOT NULL, tool_alias TEXT NOT NULL,
    UNIQUE(goal_id, due, revision, epoch, tool_alias)
);
"""
