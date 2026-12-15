"""Publish a shared Chat question and keep its original plan for same-ID retries."""

import json
from dataclasses import asdict, replace
from datetime import datetime

from ..chat_delivery import start_reply
from ..conversation.chat_tools import ChatTools
from ..conversation.clock import DeviceClock, time_basis
from ..conversation.plan import validated
from ..conversation_history import time_key
from ..personal_learning import enqueue_context
from ..store import now


def cached_public(store, turn):
    with store.connect() as db:
        if db.execute("SELECT 1 FROM retired_exchanges WHERE id=?", (turn.id,)).fetchone():
            raise ValueError("This exchange was removed.")
        row = db.execute("SELECT p.*,q.chat_id FROM public_chat p JOIN memory q ON q.id='q-'||p.id "
                         "WHERE p.id=?", (turn.id,)).fetchone()
        if row:
            if (row["device"], row["question"], row["chat_id"]) != (turn.device, turn.text, turn.chat_id):
                raise ValueError("This question ID belongs to another exchange.")
            return json.loads(row["result"]) if row["result"] else None
        if db.execute("SELECT 1 FROM memory WHERE id IN (?,?)", ("q-" + turn.id, "a-" + turn.id)).fetchone():
            raise ValueError("This question ID belongs to an archived exchange.")
    return None


def save_public(store, turn, result, *, pending=False, learn=False):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO public_chat VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET result=excluded.result",
                   (turn.id, turn.device, turn.text, json.dumps(result)))
        store.add_memory(db, "q-" + turn.id, time_key(turn.started), "question", turn.device, turn.text,
                         chat_id=turn.chat_id)
        if pending:
            start_reply(db, turn.id)
        else:
            store.add_memory(db, "a-" + turn.id, now(), "answer", turn.device, result["text"],
                             result["sources"], result["engine"], chat_id=turn.chat_id)
            if learn:
                enqueue_context(db, "q-" + turn.id, "dialogue", turn.text, now())


def restore_plan(turn, saved):
    turn.started = datetime.fromisoformat(saved["started"]) if saved.get("started") else turn.started
    turn.resolved_language = saved.get("language")
    turn.device_clock = DeviceClock.read(saved.get("device_clock"))
    turn.time_basis = time_basis(saved)
    turn.recalled_chat = saved.get("recalled_chat")
    turn.thinking_mode = saved.get("thinking_mode")
    turn.tool_modes = ChatTools.read(saved.get("tool_modes"))
    turn.private_tools = frozenset(saved.get("private_tools", ()))
    turn.thinking = saved.get("thinking", turn.thinking)
    return replace(validated(saved["pending_tools"], modes=turn.tool_modes), clarify=bool(saved.get("clarify")),
                   clarification_tool=saved.get("clarification_tool", ""))


def begin_public(store, turn, plan, saved):
    if saved:
        with store.connect() as db:
            start_reply(db, turn.id)
        return
    pending = {"pending_tools": plan.tools, "started": turn.started.isoformat(), "language": turn.language}
    if turn.thinking is not None:
        pending["thinking"] = turn.thinking
    if turn.thinking_mode is not None:
        pending["thinking_mode"] = turn.thinking_mode
    if turn.private_tools:
        pending["private_tools"] = sorted(turn.private_tools)
    if turn.tool_modes.overrides:
        pending["tool_modes"] = turn.tool_modes.overrides
    if turn.device_clock is not None:
        pending["device_clock"] = asdict(turn.device_clock)
    if turn.time_basis != "supplied":
        pending["time_basis"] = turn.time_basis
    if turn.recalled_chat is not None:
        pending["recalled_chat"] = turn.recalled_chat
    if plan.clarify:
        pending["clarify"] = True
    if plan.clarification_tool:
        pending["clarification_tool"] = plan.clarification_tool
    save_public(store, turn, pending, pending=True)
