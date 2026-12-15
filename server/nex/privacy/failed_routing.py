"""Keep accepted questions without a disclosure decision out of shared Chat."""

import json
from datetime import datetime
from time import time

from .keys import validate_session
from .state import digest


def retry_scope(turn, force, standard, after_goal_update):
    # A failed privacy decision must never turn a private reply or attachment
    # into an ordinary message on a replay with different options.
    return digest(json.dumps({
        "force": force, "standard": standard, "private_reply": turn.private_reply,
        "attachments": turn.attachments, "tool_modes": turn.tool_modes.overrides,
        "thinking_mode": turn.thinking_mode, "thinking": turn.thinking,
        "agent_loop": turn.agent_loop, "after_goal_update": after_goal_update,
    }, sort_keys=True))


def save_unrouted(state, identifier, device, text, asked_at, *, speaker="unverified", chat_id="main",
                  retry=None, session=None):
    """An inbox-only status. It has no plan, action, attachment, answer or approval path."""
    data = {"text": text, "asked_at": asked_at}
    if chat_id != "main":
        data["chat_id"] = chat_id
    if retry is not None:
        data["retry_scope"] = retry
    now = time()
    with state.transaction(write=True) as db:
        if session:
            validate_session(db, device, session)
        if db.execute("SELECT 1 FROM private_chat_ids WHERE id=?", (identifier,)).fetchone():
            return
        inserted = db.execute("INSERT OR IGNORE INTO requests VALUES(?,?,?,?,?,'failed',?,NULL)",
                              (identifier, device, json.dumps(data), speaker, now, now))
        if inserted.rowcount:
            db.execute("INSERT INTO request_failures VALUES(?,'routing_failed')", (identifier,))
            if retry is not None:
                db.execute("INSERT INTO private_chat_ids VALUES(?)", (identifier,))


def retry_unrouted(state, turn, session, scope):
    """Release only a matching, unexecuted attempt. Dismissed IDs remain retired."""
    with state.transaction(write=True) as db:
        validate_session(db, turn.device, session)
        row = db.execute("SELECT r.* FROM requests r JOIN request_failures f ON f.request_id=r.id "
                         "WHERE r.id=? AND r.state='failed' AND f.code='routing_failed'", (turn.id,)).fetchone()
        if row is None:
            raise ValueError("This failed question has expired or was dismissed.")
        data = json.loads(row["payload"])
        if (row["device"], data["text"], data.get("chat_id", "main"), data.get("retry_scope")) != (
                turn.device, turn.text, turn.chat_id, scope):
            raise ValueError("This question ID belongs to a different request.")
        turn.started = datetime.fromisoformat(data["asked_at"])
        db.execute("DELETE FROM requests WHERE id=?", (turn.id,))
        db.execute("DELETE FROM private_chat_ids WHERE id=?", (turn.id,))
