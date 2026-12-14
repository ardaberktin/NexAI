"""Model-directed public Chat and recorded voice with private handoff and replay."""
import asyncio
import json
from dataclasses import asdict, replace
from datetime import datetime
from functools import partial

from .. import chat_threads
from ..conversation.access import can_preflight, needs_unlock
from ..conversation.chat_tools import ChatTools
from ..conversation.clock import DeviceClock, time_basis
from ..conversation.goal_context import routing_titles, with_goal_state
from ..conversation.plan import validated
from ..conversation.reply import reply, spoken_text
from ..conversation.sync import execute, generator, make_turn, select
from ..live.sentence_playback import SentencePlayback
from ..live.weather_location import Coordinates
from ..personal_learning import enqueue_context
from ..store import now
from . import chat_settings
from .chat_recall import recall_chat
from .chat_topics import TopicCheckUnavailable, match_topic
from .continuation import current_private_exchange
from .goal_update_context import resolve_update
from .keys import validate_session
from .requests import queue, request_notice, resolve
from .voice import with_approval_notice


def location_request(turn):
    return reply(turn, "", "weather_location_request")


def handoff(assistant, turn, plan, **options):
    return queue(assistant.store.privacy, turn.id, turn.device, turn.text, turn.language, turn.zone,
                 journal=turn.journal, screen=plan.screen, plan=plan, history=turn.history, assistant=assistant,
                 exclude=turn.exclude, device_clock=turn.device_clock, time_basis=turn.time_basis, recalled_chat=turn.recalled_chat,
                 attachments=turn.attachments, agent_loop=turn.agent_loop, thinking=turn.thinking,
                 thinking_mode=turn.thinking_mode, goal_update=turn.goal_update, chat_id=turn.chat_id,
                 tool_modes=turn.tool_modes.overrides, private_reply=turn.private_reply, **options)


def answer(assistant, state, identifier, device, text, preference, zone, *, journal=None, force=False, spoken=False,
           asked_at=None, speaker="unverified", emit=None, lookup_only=False, exclude=None, history=(),
           ask_location=False, location=None, thinking_mode=None):
    turn = make_turn(identifier, device, text, preference, zone, asked_at=asked_at, history=history,
                     journal=journal, spoken=spoken, exclude=exclude, thinking_mode=thinking_mode)
    plan = select(assistant, turn)
    if plan.error == "model_unavailable":
        if lookup_only:
            return None
        status = reply(turn, "", plan.error)
        return status | {"public_voice": True} if spoken else status
    private = needs_unlock(turn, plan, force)
    if lookup_only and (private or not can_preflight(plan)):
        return None
    playback = SentencePlayback(emit) if spoken else None
    if private:
        result = handoff(assistant, turn, plan, asked_at=asked_at, speaker=speaker, spoken=spoken)
        if spoken:
            result = asyncio.run(with_approval_notice(result, generator(assistant, turn)))
    elif ask_location and plan.location and location is None:
        return location_request(turn)
    else:
        coordinates = Coordinates.for_turn(identifier, location) if location is not None and plan.location else None
        result = execute(assistant, turn, plan, coordinates=coordinates, playback=playback)
    if playback:
        playback.finish(result)
    elif emit and (speech := spoken_text(result)):
        emit(speech, result["language"])
    return result | {"public_voice": True} if spoken else result


def previous_private(store, turn, session, location, ask_location, lookup_only):
    state = store.privacy
    with state.transaction() as db:
        if session:
            validate_session(db, turn.device, session)
        row = db.execute("SELECT r.*,g.goal_id FROM requests r LEFT JOIN request_goals g ON r.id=g.request_id "
                         "WHERE r.id=?", (turn.id,)).fetchone()
        if row is None and db.execute("SELECT 1 FROM private_chat_ids WHERE id=?", (turn.id,)).fetchone():
            raise ValueError("This private exchange has expired or was dismissed.")
    if row is None:
        return None
    data = json.loads(row["payload"])
    if (row["device"], data["text"], data.get("asked_at"), data.get("chat_id", "main")) != (
            turn.device, turn.text, None, turn.chat_id):
        raise ValueError("This question ID belongs to another exchange.")
    if data.get("journal") != (asdict(turn.journal) if turn.journal else None):
        raise ValueError("This question ID belongs to a different Daybook selection.")
    if lookup_only or not session or row["state"] != "pending":
        notice = request_notice(data)
        return notice | {"goal_id": row["goal_id"]} if session and row["goal_id"] else notice
    if data.get("needs_location") and ask_location and location is None:
        return location_request(turn)
    coordinates = Coordinates.for_turn(turn.id, location) if location is not None and data.get("needs_location") else None
    return coordinates, data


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
        store.add_memory(db, "q-" + turn.id, now(), "question", turn.device, turn.text, chat_id=turn.chat_id)
        if not pending:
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


def plan_chat(assistant, turn, saved, session, *, force, defaults, lookup_only):
    store = assistant.store
    history = turn.history
    recall = partial(recall_chat, store, turn, session) if session and not lookup_only else None
    if saved:
        if history and history[-1].get("private"):
            turn.history = ()
        return restore_plan(turn, saved), False, None

    def decide():
        plan = select(assistant, turn, recall=recall)
        rule = chat_settings.matching_rule(defaults, turn, plan)
        return plan, needs_unlock(turn, plan, force) or bool(rule), rule

    turn.history = with_goal_state(store, history)
    if session and not lookup_only and not turn.journal:
        turn.goal_titles = routing_titles(store)
    plan, private, rule = decide()
    # A private follow-up's context must never enter a public answer or public search terms.
    if history and history[-1].get("private") and not private:
        if (session and defaults.get("enabled") and not (lookup_only or plan.error or plan.clarify or plan.tools)
                and turn.recalled_chat is None):
            match = asyncio.run(current_private_exchange(turn, generator(assistant, turn)))
            if match:
                turn.recalled_chat = match
                return plan, True, None
        turn.history = ()
        turn.goal_titles = ()
        turn.recalled_chat = None
        turn.resolved_language = None
        plan, private, rule = decide()
        if private and session and any(tool["name"] == "manage_goal" for tool in plan.tools):
            # Supply prior receipts only inside a separately authorized private operation.
            turn.history = with_goal_state(store, history)
    if not private and (topics := chat_settings.selected_topics(defaults)):
        rule = asyncio.run(match_topic(turn, topics, generator(assistant, turn)))
        private = bool(rule)
    if not private:
        turn.private_tools = chat_settings.selected_tools(defaults)
    return plan, private, rule


def chat(assistant, identifier, device, text, preference, zone, *, journal=None, force=False, lookup_only=False,
         followups=None, session=None, ask_location=False, location=None, device_clock=None,
         standard=False, private_reply=False, attachments=(), agent_loop=False, thinking=None,
         thinking_mode=None, after_goal_update=None, chat_id="main", tool_modes=None):
    modes = ChatTools.read(tool_modes)
    if journal and modes.overrides:
        raise ValueError("Chat tool choices do not apply to Daybook selections.")
    if thinking is not None and not isinstance(thinking, bool):
        raise ValueError("Chat thinking must be a boolean.")
    if thinking_mode not in (None, "auto", "on", "off"):
        raise ValueError("Choose auto, on, or off for Chat thinking.")
    if after_goal_update is not None and (not isinstance(after_goal_update, str) or not 1 <= len(after_goal_update) <= 128):
        raise ValueError("Invalid goal update ID.")
    store = assistant.store
    chat_threads.validate_destination(store, chat_id, session, journal, after_goal_update)
    history = followups.previous(device, session, chat_id) if followups else ()
    clock = DeviceClock.read(device_clock)
    turn = make_turn(identifier, device, text, preference, zone, history=history, journal=journal,
                     device_clock=clock, attachments=tuple(attachments or ()), agent_loop=bool(agent_loop),
                     thinking=thinking, thinking_mode=thinking_mode, chat_id=chat_id,
                     tool_modes=modes, private_reply=private_reply)
    existing = previous_private(store, turn, session, location, ask_location, lookup_only)
    if existing is not None:
        if isinstance(existing, tuple):
            coordinates, data = existing
            goal = resolve(store.privacy, device, session, identifier, assistant, coordinates)
            if followups:
                followups.remember_private(store.privacy, device, session, identifier, text,
                                           data.get("tools", []), chat_id=chat_id)
            notice = request_notice(data)
            return notice | {"goal_id": goal} if goal else notice
        return None if lookup_only else existing
    saved = cached_public(store, turn)
    if saved and (force or journal):
        raise ValueError("This question ID already belongs to a public exchange.")
    if saved and "pending_tools" not in saved:
        return saved if not lookup_only or saved["engine"] in {"web_lookup", "python_sandbox", "calculation"} else None
    if lookup_only and saved and saved.get("recalled_chat") is not None:
        return None
    preferences = chat_settings.settings(store.privacy)
    if force and not preferences["enabled"] and not (private_reply or journal):
        return None if lookup_only else reply(turn, "", "private_chat_disabled")
    defaults = preferences if preferences["enabled"] and not standard else {}
    # previous_private has validated the session before any goal content is read.
    if (after_goal_update and session and not (saved or lookup_only or journal)
            and not resolve_update(assistant, turn, after_goal_update)):
        return reply(turn, "", "model_unavailable")
    try:
        plan, private, rule = plan_chat(assistant, turn, saved, session, force=force, defaults=defaults,
                                        lookup_only=lookup_only)
    except TopicCheckUnavailable:
        return None if lookup_only else reply(turn, "", "model_unavailable")
    if plan.error == "model_unavailable":
        return None if lookup_only else reply(turn, "", plan.error)
    if lookup_only and (private or not can_preflight(plan)):
        return None
    coordinates = Coordinates.for_turn(identifier, location) if plan.location and location is not None else None
    ask = ask_location and plan.location and location is None and journal is None
    if private:
        # Tool authorization and the user's Chat privacy choice are independent.
        if force and preferences["enabled"]:
            rule = "reply" if private_reply else "manual"
        result = handoff(assistant, turn, plan, session=session, coordinates=coordinates, defer=bool(session and ask),
                         typed_chat=True, private_message=bool(rule), privacy_rule=rule)
        if ask and session:
            return location_request(turn)
        if followups:
            followups.remember_private(store.privacy, device, session, identifier, text, plan.tools, chat_id=chat_id)
        return result
    if not saved and not lookup_only:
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
    if ask:
        return location_request(turn)
    result = execute(assistant, turn, plan, coordinates=coordinates)
    if not result["text"]:
        return result
    save_public(store, turn, result, learn=bool(session and not lookup_only))
    if followups:
        followups.remember(device, session, identifier, text, result, tools=plan.tools, chat_id=chat_id)
    return result
