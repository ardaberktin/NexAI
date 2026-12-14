"""Account-local MCP reachability, separate from the saved catalog and permissions."""

import json
from contextlib import contextmanager
from time import time

from . import MCPAccessError, MCPError

SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_health (
    connection_id TEXT PRIMARY KEY, state TEXT NOT NULL, checked REAL NOT NULL
);
"""
CHECK_LIFETIME = 300


def status(db, identifier, enabled):
    if not enabled:
        return "paused"
    row = db.execute("SELECT state,checked FROM mcp_health WHERE connection_id=?", (identifier,)).fetchone()
    if row is None or (row["state"] == "connected" and not 0 <= time() - row["checked"] < CHECK_LIFETIME):
        return "unchecked"
    return row["state"]


def save(db, identifier, state, started):
    db.execute("""INSERT INTO mcp_health VALUES(?,?,?) ON CONFLICT(connection_id) DO UPDATE
                  SET state=excluded.state,checked=excluded.checked WHERE excluded.checked>=checked""",
               (identifier, state, started))


def record(store, connection, state, started):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT url,headers,transport,enabled FROM mcp_connections WHERE id=?",
                         (connection.id,)).fetchone()
        if (row and row["enabled"] and row["url"] == connection.url and row["transport"] == connection.transport
                and json.loads(row["headers"]) == connection.headers):
            save(db, connection.id, state, started)


@contextmanager
def observed(store, connection):
    """Observe only the transport operation, never local validation or approval decisions."""
    started = time()
    try:
        yield
    except MCPError as exc:
        state = "denied" if isinstance(exc, MCPAccessError) else "unavailable"
        record(store, connection, state, started)
        raise
    else:
        record(store, connection, "connected", started)
