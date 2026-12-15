import json
import unittest
from unittest.mock import AsyncMock, patch

from nex.conversation.plan import Plan, Turn, choose
from nex.conversation.public_dialogue import (
    CHOOSE_REVISION,
    REWRITE,
    SPOKEN_CLARIFY,
    SPOKEN_WEATHER,
    VOICE_OPENING,
)
from nex.conversation.reply import compose
from nex.conversation.routing_prompt import SPOKEN_OFF, route_turn
from nex.conversation.tools import Evidence


def turn(text, **kwargs):
    return Turn("sample", "mac", text, "en", "UTC", spoken=True, **kwargs)


class SpokenPlanningTests(unittest.IsolatedAsyncioTestCase):
    async def test_warmed_route_keeps_model_choices_and_omits_unused_output(self):
        for language, question in (("en", "Can you explain tides?"), ("auto", "Why does the sea rise?")):
            request = Turn("sample", "mac", question, language, "UTC", spoken=True, thinking_mode="off")
            decision = {"capabilities": ["answer"], "time_basis": "supplied"}
            if language == "auto":
                decision["language"] = "en"
            generate = AsyncMock(return_value=json.dumps(decision))
            plan = await choose(request, generate)
            generate.assert_awaited_once()
            messages = generate.await_args.args[0]
            self.assertEqual(messages[0]["content"], SPOKEN_OFF)
            self.assertEqual(json.loads(messages[1]["content"])["latest_message"], question)
            schema = messages.response_format["json_schema"]["schema"]
            self.assertEqual(set(schema["required"]), set(decision))
            self.assertEqual(set(schema["properties"]), set(decision))
            self.assertEqual(plan.tools, ())
            self.assertEqual(request.language, "en")

    async def test_routing_uses_the_model_clock_scope_and_passes_private_tools_to_the_gate(self):
        request = turn("How late is it?", thinking_mode="off")
        generate = AsyncMock(return_value='{"capabilities":["answer"],"time_basis":"time_only"}')
        await choose(request, generate)
        self.assertEqual(request.time_basis, "time_only")
        request = turn("Find my saved schedule.", thinking_mode="off")
        generate.return_value = '{"capabilities":["pages"],"time_basis":"supplied"}'
        self.assertTrue((await choose(request, generate)).private)

    async def test_default_conditions_need_only_one_decision_and_keep_location_permission(self):
        for question in ("Is it raining out there?", "How cold is it outside right now?"):
            generate = AsyncMock(return_value='{"capabilities":["weather_here_now"],"language":"en"}')
            plan = await choose(turn(question), generate)
            generate.assert_awaited_once()
            request = json.loads(generate.await_args.args[0][1]["content"])
            self.assertEqual(request["latest_message"], question)
            self.assertTrue(plan.location)
            self.assertEqual(plan.tools, ({"name": "weather", "period": "current"},))

    async def test_scoped_or_legacy_weather_keeps_its_planner(self):
        for capability in ("weather_other", "weather_city", "weather"):
            generate = AsyncMock(return_value=json.dumps({"capabilities": [capability], "language": "en"}))
            with patch("nex.conversation.read_planning.plan_weather", return_value=Plan((), "model_unavailable")) as plan:
                result = await choose(turn("And tomorrow in Athens?"), generate)
                plan.assert_awaited_once()
                self.assertEqual(result.error, "model_unavailable")

    async def test_multiple_capabilities_preserve_all_requested_tools(self):
        request = turn("Tell me about the rain and my appointments.")
        generate = AsyncMock(return_value='{"capabilities":["weather_here_now","agenda"],"language":"en"}')
        route = await route_turn(request, generate, request.prompt())
        self.assertEqual(route.tools, {"weather", "agenda"})

    async def test_writer_receives_current_evidence_even_when_the_lookup_failed(self):
        for data in ({"latest_reading": {"temperature_celsius": 8}}, {"unavailable": "No location provided"}):
            generate = AsyncMock(return_value="Model response.")
            result = await compose(turn("How cold is it?"), {"weather": Evidence(data, engine="weather")}, generate)
            self.assertEqual(result, "Model response.")
            messages = generate.await_args.args[0]
            self.assertTrue(messages[0]["content"].startswith(SPOKEN_WEATHER))
            self.assertEqual(json.loads(messages[1]["content"])["tools"]["weather"], data)

    async def test_clarification_is_model_written_and_keeps_conversation_context(self):
        history = ({"kind": "question", "text": "What about the river?"},
                   {"kind": "answer", "text": "The river bends here."})
        request = turn("And the", history=history)
        generate = AsyncMock(return_value="A clarification from the model.")
        self.assertEqual(await compose(request, {}, generate, clarify=True), generate.return_value)
        messages = generate.await_args.args[0]
        self.assertEqual(messages[0]["content"], SPOKEN_CLARIFY)
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["history"][0]["content"], history[0]["text"])
        self.assertEqual(payload["question"], request.text)
        self.assertNotIn("goal_schedule_capabilities", payload)

    async def test_voice_revision_still_checks_the_previous_exchange(self):
        history = ({"kind": "question", "text": "Describe a comet."},
                   {"kind": "answer", "text": "A comet consists of ice and dust."})
        generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"none"}', "New wording."])
        await compose(turn("Put that another way.", history=history), {}, generate)
        first, _, last = generate.await_args_list
        self.assertEqual(first.args[0][0]["content"], CHOOSE_REVISION)
        self.assertEqual(last.args[0][0]["content"], REWRITE + VOICE_OPENING)
        self.assertEqual(json.loads(last.args[0][1]["content"])["previous_answer"], history[1]["text"])
