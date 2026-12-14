"""Dispatch the model's selected read capability to its scoped function definitions."""

from .activity_planning import plan_activities
from .agenda_planning import plan_agenda
from .mail_planning import plan_mail
from .plan_validation import Plan
from .weather_planning import plan_weather
from .web_planning import plan_web


async def scoped_read(turn, names, data, generate, *, search=None):
    if names == {"nex_help"}:
        return Plan(({"name": "nex_help"},))
    if names == {"activities"}:
        return await plan_activities(turn, data, generate)
    if names == {"gmail"}:
        return await plan_mail(turn, data, generate)
    if names == {"web"}:
        return await plan_web(data, generate, search=search)
    if names and names <= {"weather", "weather_city"}:
        return await plan_weather(turn, data, generate)
    if names and names <= {"agenda", "calendar", "ticktick"}:
        return await plan_agenda(turn, data, generate)
    return None
