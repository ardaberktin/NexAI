"""Private handoff and revision-safe Pages operations through the shared assistant."""

import asyncio
import json
import unittest
from datetime import UTC, datetime
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.assistant import Assistant
from nex.daybook import DayContext
from nex.live.public_reply import public_reply
from nex.mcp.planning import CHOOSE_CONNECTED
from nex.mcp.tool import Tool
from nex.pages.prompts import DESIGN, FILES, SELECT, source_prompt
from nex.pages.storage import Pages
from nex.privacy import public, requests
from nex.privacy.chat_history import ChatFollowups
from nex.store import Store
from nex.workspace_features import update

ROUTE = '{"capabilities":["pages"],"language":"en"}'
DESIGN_PLAN = {"mode": "draft", "message": "Preview a shelf of books.", "brief": "Store titles and ratings.",
               "title": "Reading", "files": list(FILES)}
SOURCES = {"html": '<button id="rate">Rate</button>', "css": "button {color: navy}",
           "javascript": "document.querySelector('#rate').addEventListener('click', () => nex.saveState({rating:5}));"}


class PageAssistantTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.session = unlock(self.store)
        self.pages = Pages(self.store)
        self.assistant = Assistant(self.store, None, None)
        self.history = ChatFollowups()
        self.choice = {"operation": "create"}
        self.plan = DESIGN_PLAN
        self.source = SOURCES.copy()
        self.steps, self.receipts = [], []
        self.finish = "Review the shelf and save it."
        self.assistant.generate_conversation = model(
            [{"name": "pages"}], goal_intent=ROUTE, code=self.page_step, approval_notice="Pending approval.",
            compose=lambda data: self.receipts.append(data["tools"]["pages"]) or self.finish,
        )

    def page_step(self, messages):
        prompt, data = messages[0]["content"], json.loads(messages[1]["content"])
        self.steps.append((prompt, data))
        self.assertTrue(messages.direct)
        if prompt == SELECT:
            return json.dumps(self.choice)
        if prompt == DESIGN:
            return json.dumps(self.plan)
        self.assertEqual(prompt, source_prompt(data["file"]))
        value = self.source[data["file"]]
        return None if value is None else json.dumps({"source": value})

    def chat(self, question, *, identifier=None, **kwargs):
        response = public.chat(self.assistant, identifier or str(uuid4()), "mac", question, "en", "UTC",
                               session=self.session, followups=self.history, **kwargs)
        self.assertEqual(response["engine"], "private_request")
        return requests.inbox(self.store.privacy, self.store)["items"][0]

    def add(self, title, *, saved=True, **kwargs):
        return self.pages.write(str(uuid4()), {"title": title, "html": "<main></main>", **kwargs}, 0, 0,
                                save=saved, request_id=str(uuid4()))["summary"]["id"]

    def test_chat_creation_retry_and_contextual_edit_preserve_unmodified_files(self):
        question = "I want an interactive shelf for the novels I finish."
        identifier = str(uuid4())
        first = self.chat(question, identifier=identifier)
        link = first["page"]
        self.assertEqual(link["title"], "Reading")
        self.assertTrue(link["draft"])
        self.assertEqual(self.receipts[-1]["status"], "draft_ready")
        self.assertTrue(self.receipts[-1]["requires_save"])
        self.assertEqual([step for step, _ in self.steps], [SELECT, DESIGN, *map(source_prompt, FILES)])
        self.assertEqual(self.chat(question, identifier=identifier), first)
        self.assertEqual(len(self.steps), 5)
        self.add("Newer Page")
        self.choice = {"operation": "edit", "target": 2}
        self.plan = DESIGN_PLAN | {"files": ["css"]}
        self.source["css"] = "button {color: purple}"
        second = self.chat("Use plum for that control instead.")
        self.assertEqual(second["page"], link)
        self.assertTrue(self.steps[5][1]["directory"][1]["recent_link"])
        self.assertEqual(self.steps[5][1]["history"][0]["content"], question)
        current = self.pages.detail(link["id"])
        self.assertEqual(current["summary"]["revision"], 0)
        self.assertEqual(current["summary"]["draft_revision"], 2)
        self.assertEqual(current["draft"]["javascript"], SOURCES["javascript"])
        self.assertEqual(current["draft"]["css"], self.source["css"])
        self.assertEqual(len(current["conversation"]), 4)

    def test_locked_recorded_and_live_voice_wait_for_unlock_and_relay_only_as_fallback(self):
        order, speech = [], []

        def emit(text, language):
            speech.append((text, language))

        async def generate(client, messages, *_args, **_kwargs):
            order.append(client)
            if client == "excalibur":
                return None
            return self.assistant.generate_conversation(messages)

        recording = str(uuid4())
        recorded = public.answer(self.assistant, self.store.privacy, recording, "mac",
                                 "Build a reading log I can interact with.", "en", "UTC", spoken=True, emit=emit)
        voice = SimpleNamespace(id=str(uuid4()), device="mac", text="Could I browse my books in a mini app?",
                                language="en", zone="UTC", started=datetime.now(UTC), journal=None,
                                coordinates=None, speaker="fixture")
        dialogue = SimpleNamespace(memory=self.store, local="excalibur", mac="gemma", complete=generate)
        live = asyncio.run(public_reply(dialogue, voice, (), emit))
        self.assertEqual(order, ["excalibur", "gemma"] * 2)
        self.assertEqual(speech, [("Pending approval.", "en")] * 2)
        self.assertFalse(self.pages.list()["items"])
        self.assertFalse(self.steps)
        for identifier, notice in ((recording, recorded), (voice.id, live)):
            self.assertEqual(notice["engine"], "private_request")
            self.assertEqual(notice["approval_notice"], "Pending approval.")
            self.assertNotIn("page", notice)
            requests.resolve(self.store.privacy, "mac", self.session, identifier, self.assistant, None)
        self.assertEqual(len(self.pages.list()["items"]), 2)
        inbox = requests.inbox(self.store.privacy, self.store)
        self.assertTrue(all(item["page"]["draft"] for item in inbox["items"]))

    def test_an_explanation_about_pages_does_not_authorize_a_draft(self):
        self.assistant.generate_conversation = model(
            [{"name": "nex_help"}], goal_intent='{"capabilities":["nex_help"],"language":"en"}',
            compose=lambda data: data["tools"]["nex_help"]["pages"]["editing"],
        )
        reply = public.chat(self.assistant, str(uuid4()), "mac", "How can I create a Page for my reading list?",
                            "en", "UTC", session=self.session)
        self.assertIn("Ask Nex", reply["text"])
        self.assertFalse(self.pages.list()["items"])

    def test_connected_archive_button_is_only_a_declaration_until_save_and_approval(self):
        tool = Tool("archive_message", "Archive one message", {"properties": {"id": {"type": "string"}}}, False)
        alias = tool.alias("mailbox")
        catalog = {alias: ("Mailbox", tool)}
        self.plan = DESIGN_PLAN | {"actions": [{"id": "archive", "tool": alias}]}
        self.source["javascript"] = (
            "document.querySelector('button').addEventListener('click', "
            "() => nex.requestAction('archive', {id:'one'}))"
        )
        choice = {"workflow": "pages", "tools": [1], "language": "en", "execution": "execute_now_or_use_workflow",
                  "execution_words": None, "read_before_change": None}
        engines = SimpleNamespace(generate=Mock(return_value=json.dumps(choice)),
                                  generate_page=self.assistant.generate_conversation)
        self.assistant = Assistant(self.store, engines, None)
        with (patch("nex.conversation.sync.catalog", return_value=catalog),
              patch("nex.pages.planning.catalog", return_value=catalog),
              patch("nex.conversation.reply.connected_evidence") as dispatch):
            item = self.chat("Put an archive button on an interactive mailbox Page.")
            dispatch.assert_not_awaited()
        self.assertEqual(engines.generate.call_args.args[0][0]["content"], CHOOSE_CONNECTED)
        self.assertTrue(item["page"]["draft"])
        self.assertEqual(self.receipts[-1]["actions"], [alias])
        self.assertEqual(list(self.steps[1][1]["action_tools"]), [alias])

    def test_journal_selection_can_only_propose_the_chosen_date(self):
        self.add("Unrelated")
        journal = DayContext("2026-11-01", "UTC")
        self.plan = DESIGN_PLAN | {"bindings": [{"id": "today", "source": "daybook", "date": journal.day}]}
        result = self.chat("Make an interactive timeline of this day.", journal=journal)
        self.assertTrue(result["page"]["draft"])
        self.assertNotIn("Unrelated", str(self.steps))
        self.assertEqual(set(self.steps[1][1]["sources"]), {"daybook"})

    def test_title_search_inspect_ambiguity_and_refresh(self):
        owner = self.add("Northern lights", bindings_json='[{"id":"events","source":"daybook"}]')
        self.add("Northern texts")
        for index in range(41):
            self.add(f"Log {index}")
        self.choice = {"operation": "edit", "query": "Northern"}
        self.assertNotIn("page", self.chat("Can you adjust the Northern one?"))
        self.assertEqual(self.receipts[-1]["status"], "clarification_needed")
        self.assertCountEqual(self.receipts[-1]["titles"], ["Northern texts", "Northern lights"])
        for operation in ("find", "inspect", "refresh"):
            self.choice = {"operation": operation, "query": "lights"}
            item = self.chat("Northern lights")
            self.assertEqual(item["page"], {"id": owner, "title": "Northern lights", "draft": False})
        self.assertIn("daybook", self.receipts[-2]["configuration"])
        self.assertEqual(self.receipts[-1]["status"], "refresh_queued")
        self.assertEqual([step for step, _ in self.steps], [SELECT] * 4)

    def test_interruption_and_failed_reply_leave_distinct_recoverable_states(self):
        self.source["javascript"] = None
        self.assertEqual(self.chat("A shelf I can sort")["state"], "failed")
        self.assertFalse(self.pages.list()["items"])
        self.source = SOURCES.copy()
        self.finish = ""
        item = self.chat("Try the bookshelf again.")
        self.assertEqual(item["state"], "failed")
        self.assertTrue(item["page"]["draft"])
        update(self.store, "pages", False)
        self.assertNotIn("page", self.chat("Find the shelf."))
        self.assertEqual(self.receipts[-1]["status"], "workspace_feature_disabled")

    def test_conflicting_other_device_draft_wins(self):
        owner = self.add("Reading")
        self.choice = {"operation": "edit", "target": 1}
        original = self.pages.write

        def race(*args, **kwargs):
            original(owner, {"title": "New title"}, 1, 0, request_id=str(uuid4()))
            return original(*args, **kwargs)

        with patch.object(Pages, "write", side_effect=race):
            self.assertNotIn("page", self.chat("Add stars to the Reading page."))
        self.assertEqual(self.receipts[-1]["status"], "conflict")
        self.assertEqual(self.pages.detail(owner)["draft"]["title"], "New title")

    def test_web_off_cannot_enqueue_a_public_research_refresh(self):
        self.add("Research", bindings_json='[{"id":"references","source":"web","query":"clouds"}]')
        self.choice = {"operation": "refresh", "target": 1}
        with patch.object(Pages, "change") as change:
            self.chat("Refresh the research", tool_modes={"web": "off"})
            change.assert_not_called()
        self.assertEqual(self.receipts[-1], {"status": "disabled", "tool": "web"})
