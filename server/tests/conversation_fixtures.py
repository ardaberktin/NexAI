"""Script the model boundary while exercising the production planner, tools and storage."""
import json
from time import time
from unittest.mock import Mock

from nex.conversation.agent import NEXT_STEP_PROMPT
from nex.conversation.catalog import (
    CHOOSE_GOAL_TARGET,
    CHOOSE_LANGUAGE,
    CLARITY,
    INSTRUCTIONS,
    PLAN_CHECK_IN,
    REVIEW_GOAL_EDIT,
    REVIEW_SCHEDULE,
    VERIFY_GOAL_PLAN,
    WEATHER_SCOPE,
)
from nex.conversation.clock_evidence import CHECK_TIMING, CHOOSE_SOURCE, READ_TIMING
from nex.conversation.clock_planning import PLAN_CLOCK
from nex.conversation.clock_tool import WRITE_CLOCK
from nex.conversation.goal_authorization import CHECK_REQUEST
from nex.conversation.goal_edit_receipt import VERIFY_WATCH, WRITE_WATCH
from nex.conversation.goal_plans import VERIFY_CHECK_IN_SUBJECT
from nex.conversation.mail_planning import PLAN_MAIL
from nex.conversation.mail_watch_plan import (
    CHOOSE_MAIL_ACTION,
    INBOX_REFERENCE,
    MAIL_WATCH_ROUTES,
    PLAN_MAIL_CHECK_AND_WATCH,
    PLAN_MAIL_WATCH,
)
from nex.conversation.public_dialogue import (
    CHOOSE_REVISION,
    FOLLOW_UP,
    PUBLIC,
    SPOKEN,
    SPOKEN_CLARIFY,
    SPOKEN_WEATHER,
)
from nex.conversation.question_quotes import SELECT_PAGE, SELECT_QUOTES
from nex.conversation.reply import (
    VERIFY_GOAL,
    WRITE,
    WRITE_GOAL,
    WRITE_MAIL_WATCH,
)
from nex.conversation.reply_instructions import (
    WEB_ONLY,
    WRITE_CURRENT_ACTIVITY,
    WRITE_UNEXECUTED_PYTHON,
)
from nex.conversation.routing_prompt import CHECK_PUBLIC_SUMMARY, ROUTE_HEADER
from nex.conversation.schedule_pattern import READ_PATTERN, REVIEW_READ_TIME
from nex.conversation.verify_tool_reply import VERIFY_TOOL_REPLY
from nex.conversation.web_citations import CITE_ANSWER
from nex.conversation.web_planning import PLAN_WEB
from nex.conversation.web_reading import READ_PAGES
from nex.privacy.continuation import BASIS
from nex.privacy.state import digest
from nex.privacy.voice import WRITE_APPROVAL_NOTICE
from nex.recorded_intent import INSTRUCTIONS as RECORDED_INTENT
from nex.web_grounding import VERIFY_WEB


def tools(*calls):
    return json.dumps({"tools": list(calls)})


def action_claims(mail_search="none", *, saved_watch=False, cadence=None, next_run_matches=True, instant_detection=False):
    return json.dumps({"mail_search": mail_search, "saved_watch": saved_watch, "cadence": cadence,
                       "wrong_next_check": not next_run_matches, "unsupported_delivery": instant_detection})


UNSPECIFIED_PATTERN = json.dumps({"pattern": "unspecified", "count": None, "unit": None, "weekdays": [], "clock": None, "first_start": "implicit"})


def model(plan, *, compose=None, code=None, language="en", web_verdict="YES", recorded=None, quotes=None,
          goal_intent="OTHER", approval_notice=None, mail_action=None, watch_start="cadence"):
    """Accept a fixed tool list or a callable of the actual turn payload."""
    current_tools = {}
    clock_timing = {}

    def remember_clock_timing(calls, payload):
        for call in calls:
            if call.get("name") == "clock" and call.get("operation") == "create":
                question = payload["question"]
                clock_timing[question] = call

    def generate(messages, *_args, **_kwargs):
        nonlocal current_tools
        prompt = messages[0]["content"]
        if prompt == CLARITY:
            return "CLEAR"
        if prompt.startswith((NEXT_STEP_PROMPT, READ_PAGES)):
            return '{"action":"done"}'
        if prompt.startswith(CITE_ANSWER):
            return '{"claims":[]}'
        if prompt.startswith(ROUTE_HEADER):
            return goal_intent
        if prompt == CHOOSE_REVISION:
            return '{"mode":"follow_up"}'
        if prompt == CHECK_PUBLIC_SUMMARY:
            return '{"source":"answer"}'
        if prompt == BASIS:
            return '{"basis":"independent"}'
        if prompt == REVIEW_READ_TIME:
            return '{"when":"now","delivery_words":null}'
        if prompt == CHECK_REQUEST:
            return json.dumps({"intent": "request", "words": json.loads(messages[1]["content"])["latest_message"]})
        if prompt == READ_PATTERN:
            return json.dumps(json.loads(UNSPECIFIED_PATTERN) | {"first_start": "implicit" if watch_start == "cadence" else watch_start})
        if prompt == CHOOSE_MAIL_ACTION:
            capabilities = json.loads(goal_intent).get("capabilities", []) if goal_intent.startswith("{") else []
            action = mail_action or next((value for value in capabilities if value in MAIL_WATCH_ROUTES), "other")
            return json.dumps({"action": action, "start": watch_start})
        if prompt == INBOX_REFERENCE:
            payload = json.loads(messages[1]["content"])
            return json.dumps({"inbox_reference": next(iter(payload["earlier_requests"]), None)})
        if prompt == WEATHER_SCOPE:
            return "USE"
        if prompt == CHOOSE_LANGUAGE:
            return language(json.loads(messages[1]["content"])) if callable(language) else language
        if prompt == WRITE_APPROVAL_NOTICE:
            text = approval_notice(json.loads(messages[1]["content"])) if callable(approval_notice) else approval_notice
            return json.dumps({"notice": text})
        if prompt.startswith(VERIFY_WEB):
            return web_verdict
        if prompt in {VERIFY_GOAL, VERIFY_GOAL_PLAN, VERIFY_CHECK_IN_SUBJECT, VERIFY_WATCH}:
            return "YES"
        if prompt == VERIFY_TOOL_REPLY:
            gmail, goal = current_tools.get("gmail"), current_tools.get("goal", {})
            mail_search = "none" if gmail is None else "unavailable" if gmail["status"] == "unavailable" else "checked"
            return action_claims(mail_search, saved_watch="schedule_text" in goal or goal.get("saved") is True, cadence=goal.get("frequency_minutes"))
        if prompt == CHOOSE_GOAL_TARGET:
            return "1"
        if prompt == RECORDED_INTENT:
            if recorded is None:
                return "{}"
            return json.dumps(recorded(json.loads(messages[1]["content"])))
        if prompt == SELECT_PAGE:
            latest = messages[-1]["content"]
            if len(messages) == 2:
                latest = json.loads(latest)["latest_request"]
            calls = plan({"question": latest}) if callable(plan) else plan
            tool = next(tool for tool in calls if tool["name"] == "past_questions")
            options = messages.response_format["json_schema"]["schema"]["properties"]["skip_through"]["enum"]
            return json.dumps({"count": tool.get("count", 1), "skip_through": options[0] if tool.get("before") else None,
                               "topic": tool.get("query")})
        if prompt == SELECT_QUOTES:
            payload = json.loads(messages[1]["content"])
            selected = quotes(payload) if quotes else [item["number"] for item in payload["candidates"]]
            return json.dumps({"kinds": ["request" if item["number"] in selected else "other" for item in payload["candidates"]]})
        if prompt == PLAN_MAIL:
            payload = json.loads(messages[1]["content"])
            calls = plan(payload) if callable(plan) else plan
            action = dict(calls[0]) if calls else {}
            name = {"gmail": "read_existing_mail", "mail_reminder": "read_mail_and_remind_once",
                    "unavailable_account_action": "report_sending_unavailable"}.get(action.pop("name", None), "answer_directly")
            function = {"name": name, "arguments": json.dumps(action if name == "read_existing_mail" else {})}
            return json.dumps({"tool_calls": [{"id": "mail-fixture", "function": function}]})
        if prompt == PLAN_WEB:
            payload = json.loads(messages[1]["content"])
            calls = plan(payload) if callable(plan) else plan
            action = calls[0]
            name, args = ("read_news_edition", {"day": action["date"], "topic": action.get("query", "")}) if "date" in action else (
                "search_public_web", {"query": action["query"]})
            function = {"name": name, "arguments": json.dumps(args)}
            return json.dumps({"tool_calls": [{"id": "web-fixture", "function": function}]})
        if prompt == PLAN_CLOCK:
            payload = json.loads(messages[1]["content"])
            calls = plan(payload) if callable(plan) else plan
            remember_clock_timing(calls, payload)
            action = dict(calls[0]) if calls else {}
            action.pop("name", None)
            operation = action.pop("operation", "")
            name = {"list": "list_alerts", "cancel": "cancel_alert"}.get(operation, "need_detail")
            for field, fn in (("duration_seconds", "start_after_interval"), ("local_time", "set_at_clock_time"),
                              ("local_at", "set_on_date")):
                if field in action:
                    name = fn
                    action["timing_words"] = payload["question"]
            function = {"name": name, "arguments": json.dumps(action if name != "need_detail" else {})}
            return json.dumps({"tool_calls": [{"id": "clock-fixture", "function": function}]})
        if prompt == CHOOSE_SOURCE:
            return '{"message_number":0}'
        if prompt == READ_TIMING:
            question = json.loads(messages[1]["content"])["latest_request"]
            return json.dumps({"words": question if question in clock_timing else None})
        if prompt == CHECK_TIMING:
            data = json.loads(messages[1]["content"])
            tool = clock_timing[data["latest_request"]]
            value = next(tool[k] for k in ("duration_seconds", "local_at", "local_time") if k in tool)
            return json.dumps({"comparison": "same" if value in data["proposal"].values() else "different"})
        if prompt in {REVIEW_GOAL_EDIT, PLAN_MAIL_WATCH, PLAN_MAIL_CHECK_AND_WATCH, PLAN_CHECK_IN} or (
                prompt.startswith((REVIEW_SCHEDULE, INSTRUCTIONS, "Fill the arguments for the selected capabilities"))):
            payload = json.loads(messages[1]["content"])
            if len(messages) > 2:
                payload["plan_feedback"] = messages[-1]["content"]
            calls = plan(payload) if callable(plan) else plan
            remember_clock_timing(calls, payload)
            return tools(*calls)
        if prompt.startswith((PUBLIC, SPOKEN, FOLLOW_UP, SPOKEN_CLARIFY, SPOKEN_WEATHER,
                WRITE_GOAL, WRITE_WATCH, WRITE_MAIL_WATCH, WRITE_CLOCK, WRITE_UNEXECUTED_PYTHON,
                WEB_ONLY, WRITE_CURRENT_ACTIVITY, WRITE)):
            payload = json.loads(messages[1]["content"])
            current_tools = payload.get("tools", {})
            if compose:
                text = compose(payload) if callable(compose) else compose
                schedule = current_tools.get("goal", {}).get("schedule_text")
                return f"{text} Next run is {schedule}." if schedule and schedule not in text else text
            if python := current_tools.get("python"):
                if python["status"] == "ok":
                    return python["output"]
                status = python["exit_code"] if python["exit_code"] is not None else python["status"]
                return f"Python status {status}.\n\n{python['output']}".strip()
            return " ".join(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) for value in current_tools.values()) or "Ready."
        if code:
            return code(messages) if callable(code) else code
        raise AssertionError("Unexpected generation prompt")
    return Mock(side_effect=generate)


def goal_clock(value, zone):
    return value.astimezone(zone).replace(tzinfo=None).isoformat(timespec="minutes")


def unlock(store, device="mac", token="open"):
    with store.privacy.transaction(write=True) as db:
        db.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?)", (digest(token), device, time() + 300))
    return token
