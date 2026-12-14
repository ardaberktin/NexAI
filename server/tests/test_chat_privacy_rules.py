"""Check the opt-in privacy policy independently of any model's phrasing."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from nex.conversation.agent import allowed_followup_tools
from nex.conversation.catalog import PUBLIC
from nex.conversation.plan import Plan, Turn
from nex.privacy.chat_settings import (
    DEFAULTS,
    matching_rule,
    selected_tools,
    selected_topics,
)
from nex.privacy.chat_topics import TOPICS, match_topic
from nex.privacy.public import restore_plan


class ChatPrivacyRuleTests(unittest.TestCase):
    def setUp(self):
        self.turn = Turn("sample", "mac", "A synthetic request", "en", "UTC")

    def test_every_public_tool_has_an_independent_opt_in_rule(self):
        for name in PUBLIC:
            plan = Plan(({"name": name},))
            self.assertIsNone(matching_rule(DEFAULTS, self.turn, plan))
            self.assertIsNone(matching_rule({"general": True}, self.turn, plan))
            self.assertEqual(matching_rule({name: True}, self.turn, plan), name)
        combined = Plan(({"name": "web"}, {"name": "browser"}))
        self.assertEqual(matching_rule({"browser": True}, self.turn, combined), "browser")

    def test_all_messages_takes_precedence_while_enabled(self):
        self.turn.attachments = ("data:image/png;base64,ZmFrZQ==",)
        rules = {"photos": True, "main": True}
        self.assertEqual(matching_rule(rules | {"all": True}, self.turn, Plan(())), "all")
        self.assertEqual(matching_rule(rules, self.turn, Plan(())), "photos")

    def test_recall_needs_an_actual_history_match(self):
        self.turn.recalled_chat = {"exchanges": []}
        self.assertIsNone(matching_rule({"recall": True}, self.turn, Plan(())))
        self.turn.recalled_chat["exchanges"].append({"messages": []})
        self.assertEqual(matching_rule({"recall": True}, self.turn, Plan(())), "recall")

    def test_inbox_only_tools_cannot_be_added_to_a_pending_public_turn(self):
        selected = selected_tools({"browser": True, "python": True, "code": True})
        restore_plan(self.turn, {"pending_tools": [], "private_tools": sorted(selected)})
        self.assertEqual(allowed_followup_tools(self.turn, private=False), PUBLIC - {"browser", "python"})
        self.assertTrue(selected <= allowed_followup_tools(self.turn, private=True))
        restore_plan(self.turn, {"pending_tools": []})
        self.assertEqual(allowed_followup_tools(self.turn, private=False), PUBLIC)

    def test_each_topic_is_opt_in_and_classification_only_receives_selected_topics(self):
        self.assertFalse(selected_topics(DEFAULTS))
        for name in TOPICS:
            generate = AsyncMock(return_value=json.dumps({"match": name}))
            enabled = selected_topics(DEFAULTS | {name: True})
            self.assertEqual(asyncio.run(match_topic(self.turn, enabled, generate)), name)
            messages = generate.await_args.args[0]
            self.assertEqual(json.loads(messages[1]["content"])["selected_topics"], {name: TOPICS[name]})
            self.assertTrue(messages.direct)
