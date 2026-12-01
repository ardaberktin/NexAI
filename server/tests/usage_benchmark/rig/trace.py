"""Instrument structured Nex decisions and receipts without changing their values."""

from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from unittest.mock import patch

from nex.conversation.plan import choose
from nex.conversation.reply import collect
from nex.goal_runner import collect_evidence
from nex.scheduled_plan import plan_for


@contextmanager
def decisions(plans, events):
    async def route(*args, **kwargs):
        plan = await choose(*args, **kwargs)
        plans.append(list(plan.tools))
        events.append({"plan": plan.tools, "error": plan.error, "clarify": plan.clarify})
        return plan

    async def execute(*args, **kwargs):
        evidence = await collect(*args, **kwargs)
        events.append({"tool_results": {name: asdict(item) for name, item in evidence.items()}})
        return evidence

    def schedule(*args, **kwargs):
        value = plan_for(*args, **kwargs)
        events.append({"scheduled_plan": value})
        return value

    def sources(*args, **kwargs):
        data, unavailable = collect_evidence(*args, **kwargs)
        events.append({"scheduled_evidence": data, "unavailable": unavailable})
        return data, unavailable

    with ExitStack() as stack:
        for target in ("nex.conversation.sync.choose", "nex.live.public_reply.choose"):
            stack.enter_context(patch(target, route))
        stack.enter_context(patch("nex.conversation.reply.collect", execute))
        stack.enter_context(patch("nex.goal_runner.plan_for", schedule))
        stack.enter_context(patch("nex.goal_runner.collect_evidence", sources))
        yield
