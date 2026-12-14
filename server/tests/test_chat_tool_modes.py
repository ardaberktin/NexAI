"""Exercise composer controls at the authenticated Chat endpoint and the follow-up boundary."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from conversation_fixtures import model
from nex.conversation.agent import allowed_followup_tools
from nex.conversation.chat_tools import ChatTools
from nex.conversation.plan import Plan, Turn, choose
from nex.conversation.reply import collect
from nex.conversation.tools import Evidence
from nex.web_html import Page
from test_hosted_accounts import HostedAccountFixture

TOPIC = "Aurora Museum"
WEB = {"name": "web", "query": TOPIC}
IMAGE = {"name": "create_image", "query": "Watercolor of the Aurora Museum"}
PAGE = Page(TOPIC, "https://example.com/museum", "The Aurora Museum opens on Saturday.")


class ChatToolModeTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.phone = self.register_device("iphone")
        self.session = self.unlock(self.phone)
        self.assistant = self.host.owner.assistant

    def ask(self, question, modes, *, identifier=None, status=200, **options):
        request = {"id": identifier or str(uuid4()), "text": question, "language": "en",
                   "tool_modes": modes, **options}
        return self.request("POST", "chat", self.phone["token"], body=request, workspace=self.session, status=status)

    def test_search_on_runs_without_command_and_preserves_text(self):
        requests, answers = [], []
        self.assistant.generate_conversation = model(
            lambda data: requests.append(data) or [WEB],
            compose=lambda data: answers.append(data) or "The Aurora Museum opens on Saturday [1].",
            goal_intent="answer",
        )
        with patch("nex.web_answers.lookup", return_value=[PAGE]) as lookup:
            for text in (TOPIC, "When does the Aurora Museum open?"):
                identifier = str(uuid4())
                result = self.ask(text, {"web": "on"}, identifier=identifier)
                self.assertEqual(result["engine"], "web_lookup")
                self.assertEqual(requests[-1]["required_now"], ["web"])
                self.assertEqual(requests[-1]["question"], text)
                self.assertEqual(answers[-1]["question"], text)
                self.assertIn(PAGE.title, str(answers[-1]["tools"]["web"]))
                self.assertEqual(self.ask(text, {}, identifier=identifier), result)
            self.assertEqual(lookup.call_count, 2)
        self.assertTrue(requests[-1]["history"])

    def test_image_on_repairs_an_empty_plan_and_returns_unavailable_receipt(self):
        plans, answers = [], []

        def propose(data):
            plans.append(data)
            return [IMAGE] if "plan_feedback" in data else []

        self.assistant.generate_conversation = model(propose, compose=lambda data: answers.append(data) or "Fixture")
        with patch("nex.conversation.tools.images.generate", return_value={"status": "unavailable"}) as draw:
            self.ask("An evening watercolor", {"web": "off", "create_image": "on"})
            draw.assert_called_once()
            self.assertEqual(draw.call_args.args[-1], IMAGE["query"])
        self.assertEqual(len(plans), 2)
        self.assertEqual(plans[0]["required_now"], ["create_image"])
        self.assertEqual(plans[0]["optional_tools"], [])
        self.assertEqual(answers[0]["tools"]["create_image"]["status"], "unavailable")

    def test_both_run_privately_once_and_supply_both_receipts(self):
        answers = []
        self.assistant.generate_conversation = model(
            [IMAGE, WEB], compose=lambda data: answers.append(data) or "The Aurora Museum opens on Saturday [1].")
        identifier = str(uuid4())
        with (patch("nex.conversation.tools.images.generate", return_value={"attached": True}) as draw,
              patch("nex.web_answers.lookup", return_value=[PAGE]) as lookup):
            for _ in range(2):
                result = self.ask(TOPIC, {"web": "on", "create_image": "on"}, identifier=identifier)
                self.assertEqual(result["engine"], "private_request")
            draw.assert_called_once()
            lookup.assert_called_once()
        self.assertEqual(list(answers[0]["tools"]), ["web", "create_image"])
        self.assertTrue(answers[0]["tools"]["create_image"]["attached"])
        history = self.request("GET", "workspace/chat", self.phone["token"], workspace=self.session)
        self.assertEqual(history["items"], [])
        inbox = self.request("GET", "privacy/inbox", self.phone["token"], workspace=self.session)
        self.assertTrue(inbox["items"][0]["image_request"])
        self.assertFalse(inbox["items"][0]["private_message"])

    def test_missing_required_tool_is_never_a_direct_answer_or_partial_dispatch(self):
        self.assistant.generate_conversation = model([WEB])
        with patch("nex.conversation.reply.fetch") as fetch:
            result = self.ask(TOPIC, {"web": "on", "create_image": "on"})
            self.assertEqual(result["engine"], "model_unavailable")
            self.assertFalse(result["text"])
            fetch.assert_not_called()

    def test_search_on_does_not_publish_a_quoted_private_answer(self):
        outputs = []
        self.assistant.generate_conversation = model(
            [WEB], compose=lambda data: outputs.append(data) or "Fixture")
        with patch("nex.web_answers.lookup") as lookup:
            self.ask(TOPIC, {"web": "on"}, access="private", private_reply=True, agent_loop=False)
            lookup.assert_not_called()
        self.assertIn("unavailable", outputs[0]["tools"]["web"])

    def test_auto_routes_normally_and_off_constrains_router_and_writer(self):
        outputs = []
        self.assistant.generate_conversation = model(
            [], compose=lambda data: outputs.append(data) or "Fixture", goal_intent="answer")
        off = {"web": "off", "create_image": "off"}
        with patch("nex.conversation.reply.fetch") as fetch:
            self.ask("Search for a museum and draw it.", off)
            self.assertEqual(outputs[0]["tool_modes"], off)
            router = self.assistant.generate_conversation.call_args_list[0].args[0]
            self.assertEqual(json.loads(router[1]["content"])["disabled_tools"], ["browser", "create_image", "web"])
            self.assertNotIn('"create_image"', json.dumps(router.response_format))
            self.ask("Describe the colors.", {"web": "auto", "create_image": "auto"})
            self.assertNotIn("tool_modes", outputs[-1])
            fetch.assert_not_called()

    def test_off_blocks_unconstrained_plans_followups_and_dispatch(self):
        turn = Turn("sample", "mac", "A landscape", "en", "UTC", agent_loop=True,
                    tool_modes=ChatTools("off", "off"))
        generate = AsyncMock(return_value=json.dumps({"tools": [IMAGE]}))
        plan = asyncio.run(choose(turn, generate))
        self.assertFalse(plan.tools)
        for private in (False, True):
            self.assertFalse({"web", "browser", "create_image"} & allowed_followup_tools(turn, private=private))
        with patch("nex.conversation.reply.fetch") as fetch:
            result = asyncio.run(collect(None, turn, Plan((WEB, IMAGE)), generate, True, None))
            self.assertTrue(all(item.data["status"] == "disabled" for item in result.values()))
            fetch.assert_not_called()

    def test_pending_public_retry_uses_original_off_choice(self):
        identifier = str(uuid4())
        self.assistant.generate_conversation = model([{"name": "weather", "period": "current"}])
        options = {"identifier": identifier, "weather_location_supported": True}
        first = self.ask("How is the weather?", {"web": "off"}, **options)
        self.assertEqual(first["engine"], "weather_location_request")
        followup = AsyncMock(return_value=[])
        with (patch("nex.conversation.reply.fetch", return_value=Evidence({"unavailable": "fixture"})),
              patch("nex.conversation.reply.decide_next_step", followup)):
            self.ask("How is the weather?", {"web": "on"}, weather_location={"id": identifier}, **options)
        self.assertFalse({"web", "browser"} & followup.await_args.args[3])

    def test_invalid_modes_are_rejected_before_generation(self):
        self.assistant.generate_conversation = Mock()
        for value in ([], "on", {"web": True}, {"create_image": "later"}, {"unknown": "off"}):
            self.ask("A watercolor", value, status=400)
        self.assistant.generate_conversation.assert_not_called()
