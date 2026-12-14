"""Complete an approved plan, including requests queued by a previous release."""
import asyncio

from ..conversation.chat_tools import ChatTools
from ..conversation.clock import DeviceClock, time_basis
from ..conversation.goal_context import routing_titles
from ..conversation.plan import Plan, validated
from ..conversation.routing_prompt import saved_action
from ..conversation.sync import execute, generator, make_turn, select
from ..daybook import DayContext


def review_goal_scope(assistant, turn, plan):
    # The locked planner cannot see the owner's goal directory. After approval, the model can
    # resolve a timing failure or distinguish removing an attachment from removing its goal.
    failed_timing = plan.error == "unsupported_goal_schedule"
    attachment = plan.tools == ({"name": "manage_goal", "operation": "remove_pdf"},)
    if turn.private_chat or turn.journal or not (failed_timing or attachment):
        return plan
    turn.goal_titles = routing_titles(assistant.store)
    if turn.goal_titles:
        route = asyncio.run(saved_action(turn, generator(assistant, turn), turn.prompt(planning=True)))
        if route and ((failed_timing and route.label == "edit") or (attachment and route.label == "delete")):
            # The regular goal manager still verifies the target, request and revision before writing.
            return Plan(({"name": "manage_goal", "operation": route.label},))
    return plan


def approved_reply(assistant, identifier, device, data, asked_at, coordinates):
    context = DayContext(**data["journal"]) if data.get("journal") else None
    turn = make_turn(identifier, device, data["text"], data["language"], data["zone"], asked_at=asked_at,
                     history=data.get("history", ()), journal=context, exclude=data.get("exclude") or identifier,
                     device_clock=DeviceClock.read(data.get("device_clock")), recalled_chat=data.get("recalled_chat"),
                     attachments=tuple(data.get("attachments") or ()), agent_loop=data.get("agent_loop") is True,
                     thinking=data.get("thinking"),
                     thinking_mode=data.get("thinking_mode"), goal_update=data.get("goal_update"),
                     chat_id=data.get("chat_id", "main"), tool_modes=ChatTools.read(data.get("tool_modes")),
                     private_reply=data.get("private_reply") is True, time_basis=time_basis(data))
    turn.private_chat = data.get("private_chat") is True
    if "tools" in data:
        plan = Plan(validated(data["tools"], modes=turn.tool_modes).tools, data.get("plan_error", ""), data.get("clarify", False),
                    data.get("clarification_tool", ""), data.get("requested_interval_minutes"))
        plan = review_goal_scope(assistant, turn, plan)
    else:
        # Older requests could carry the resolved Gmail filter for a pronominal follow-up.
        turn.legacy_mail = data.get("mail")
        plan = select(assistant, turn)
    return execute(assistant, turn, plan, private=True, coordinates=coordinates)
