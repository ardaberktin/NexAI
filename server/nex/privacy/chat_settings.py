"""Account defaults for keeping otherwise ordinary typed exchanges private."""

from ..conversation.catalog import PUBLIC
from .chat_topics import TOPICS

MESSAGE_RULES = {"all", "main", "side", "general", "photos", "recall"}
DEFAULTS = {"enabled": True, **dict.fromkeys(sorted(MESSAGE_RULES | PUBLIC | TOPICS.keys()), False)}


def settings(state):
    with state.transaction() as db:
        return snapshot(db)


def snapshot(db):
    return DEFAULTS | {row["name"]: bool(row["enabled"]) for row in db.execute("SELECT * FROM chat_privacy")}


def update(state, name, enabled):
    if not isinstance(name, str) or name not in DEFAULTS or type(enabled) is not bool:
        raise ValueError("Choose a Chat privacy setting and an on or off value.")
    with state.transaction(write=True) as db:
        db.execute("INSERT INTO chat_privacy VALUES(?,?) ON CONFLICT(name) DO UPDATE SET enabled=excluded.enabled",
                   (name, enabled))
        return snapshot(db)


def selected_tools(preferences):
    return frozenset(name for name in PUBLIC if preferences.get(name))


def selected_topics(preferences):
    return {name for name in TOPICS if preferences.get(name)}


def matching_rule(preferences, turn, plan):
    """The all-messages switch pauses individual rules without clearing them."""
    if preferences.get("all"):
        return "all"
    if turn.attachments and preferences.get("photos"):
        return "photos"
    if turn.recalled_chat and turn.recalled_chat.get("exchanges") and preferences.get("recall"):
        return "recall"
    for tool in plan.tools:
        if tool["name"] in PUBLIC and preferences.get(tool["name"]):
            return tool["name"]
    if not plan.tools and preferences.get("general"):
        return "general"
    scope = "main" if turn.chat_id == "main" else "side"
    return scope if preferences.get(scope) else None
