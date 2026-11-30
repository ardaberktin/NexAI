"""Plan a timed personal reminder after the user has authorized future action."""

import json

from pydantic import Field
from pydantic_ai import ToolOutput, UnexpectedModelBehavior, UsageLimitExceeded

from ..model_context import direct_generation
from .local_agent import LIMITS, local_agent
from .plan import Plan, validated
from .reminder_authorization import NoReminder, ReminderFields, validate_reminder


class PersonalReminder(ReminderFields):
    check_in: bool = Field(description="Does the user ask Nex to ask them later whether an outcome happened?")


INSTRUCTIONS = """Prepare a single personal reminder from the latest user's request.
Keep the requested action and object in task. A reminder to do a task delivers that task to the user.
An outcome check-in asks the user a question later. Only select check_in when the user wants that question.
Resolve the deadline using the supplied calendar and zone. Copy the original timing and authorization words exactly.
Use recent requests to resolve references. If the action or deadline cannot be established choose need_detail."""


async def plan_personal_reminder(turn, context, generate, *, clock=None):
    direct = direct_generation(generate)
    agent = local_agent(direct, INSTRUCTIONS, [], [
        ToolOutput(PersonalReminder, name="schedule_once", description="Save one timed reminder for the requested action."),
        ToolOutput(NoReminder, name="need_detail", description="The request needs clarification before it can be scheduled."),
    ])

    @agent.output_validator
    async def validate(choice: PersonalReminder | NoReminder):
        if isinstance(choice, PersonalReminder):
            await validate_reminder(turn, choice, direct, clock=clock)
        return choice

    try:
        result = await agent.run(json.dumps(context, ensure_ascii=False), usage_limits=LIMITS)
    except (UnexpectedModelBehavior, UsageLimitExceeded):
        return Plan((), "invalid_goal_plan")
    choice = result.output
    if isinstance(choice, NoReminder):
        return Plan((), clarify=True)
    return validated([choice.goal() | {"check_in": choice.check_in}])
