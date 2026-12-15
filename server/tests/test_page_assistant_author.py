"""Exercise bounded local authoring using disposable Pages and synthetic account grants."""

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from nex.accounts.credentials import Credentials
from nex.mcp.tool import Tool
from nex.models import Engines, ModelError
from nex.pages.author import author_draft
from nex.pages.definition import validate
from nex.pages.markup import BodyFragment
from nex.pages.prompts import DESIGN, FILES, source_prompt
from nex.settings import Settings
from nex.store import Store
from nex.workspace_features import update
from test_account_writes import write_grant

DOC = validate({"title": "New"})
PLAN = {"mode": "draft", "title": "Alternative timeline", "icon": "clock", "message": "Preview the timeline.",
        "brief": "Compare activity periods to Daybook entries.", "files": list(FILES)}
HTML = '<main id="timeline"></main>'
CSS = "main {display: grid}"


class PageAuthorTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)

    def draft(self, question, results, *, doc=DOC, history=(), diagnostic=""):
        self.generate = AsyncMock(side_effect=[json.dumps(value) if value is not None else None for value in results])
        return asyncio.run(author_draft(self.store, doc, question, history, self.generate, diagnostic=diagnostic))

    def step(self, number):
        messages, tokens = self.generate.await_args_list[number].args
        self.assertTrue(messages.response_format)
        self.assertLessEqual(tokens, 2400)
        return messages[0]["content"], json.loads(messages[1]["content"])

    def manifest_fields(self, number=0):
        messages = self.generate.await_args_list[number].args[0]
        return messages.response_format["json_schema"]["schema"]["properties"]

    def test_personal_tracker_constrains_local_actions_and_repairs_unconstrained_output(self):
        plan = {"mode": "draft", "message": "Track favorite titles.", "files": list(FILES),
                "title": "My Favorites", "actions": [], "bindings": []}
        invented = plan | {"actions": [{"id": "add", "tool": "add_book"}]}
        markup = '<input id="title"><button id="add">Add</button>'
        script = ("document.querySelector('#add').addEventListener('click', () => "
                  "nex.saveState({title: document.querySelector('#title').value}))")
        for question in ("A page for favorite book tracking.", "Make a shelf where I can add novels I love."):
            with self.subTest(question=question):
                doc, _ = self.draft(question, [invented, plan, {"source": markup},
                                               {"source": CSS}, {"source": script}])
                for number in (0, 1):
                    self.assertEqual(self.manifest_fields(number)["actions"], {"const": []})
                    self.assertEqual(self.step(number)[1]["question"], question)
                self.assertIn("nex.saveState", self.step(1)[1]["validation_error"])
                self.assertEqual(self.step(-1)[1]["contracts"], {})
                self.assertEqual(self.step(-1)[1]["html_ids"], ["add", "title"])
                self.assertEqual((doc["html"], doc["javascript"]), (markup, script))
                self.assertEqual((doc["bindings_json"], doc["actions_json"]), ("[]", "[]"))

    def test_unavailable_action_can_be_retained_but_not_added(self):
        action = {"id": "send", "tool": "send_email"}
        original = DOC | {"html": HTML, "actions_json": json.dumps([action])}
        plan = PLAN | {"files": ["css"], "actions": [action]}
        rejected = plan | {"actions": [action, action | {"id": "another"}]}
        doc, _ = self.draft("Give it more contrast.", [rejected, plan, {"source": CSS}], doc=original)
        self.assertEqual(self.step(0)[1]["action_tools"], {})
        self.assertEqual(self.manifest_fields()["actions"]["items"]["properties"]["tool"]["enum"], ["send_email"])
        self.assertIn("validation_error", self.step(1)[1])
        self.assertEqual(json.loads(doc["actions_json"]), [action])

    def test_local_manifest_without_optional_brief_keeps_model_design_and_request(self):
        question = "Create a personal reading list with a title field and an Add button."
        plan = {"mode": "draft", "message": "Store book titles in Page state.", "files": list(FILES),
                "title": "Reading List", "icon": "book", "bindings": [], "actions": [], "frequency_minutes": 0}
        markup = '<input id="book"><button id="add">Add</button>'
        doc, reply = self.draft(question, [plan, {"source": markup}, {"source": "button {padding: 8px}"},
                                           {"source": "add.onclick = () => nex.saveState([book.value])"}])
        self.assertEqual(reply, plan["message"])
        self.assertEqual(doc["html"], markup)
        self.assertEqual(self.generate.await_count, 4)
        for step in range(1, 4):
            self.assertEqual(self.step(step)[1]["brief"], plan["message"])
            self.assertEqual(self.step(step)[1]["question"], question)
        self.assertEqual(self.step(3)[1]["related_files"]["html"], markup)
        instructions = [self.step(i)[0] for i in range(1, 4)]
        self.assertEqual(len(set(instructions)), 3)
        self.assertIn("HTML body fragment", instructions[0])
        self.assertIn("CSS", instructions[1])
        self.assertIn("nex.saveState", instructions[2])

    def test_generated_daybook_repair_stays_in_one_file_then_css_only_edit(self):
        bindings = [{"id": "journal", "source": "daybook", "date": "today"},
                    {"id": "periods", "source": "activities", "date": "today", "limit": 200}]
        plan = PLAN | {"bindings": bindings, "frequency_minutes": 60}
        script = "nex.onData(() => document.querySelector('#timeline').textContent = nex.data.journal.total)"
        question = "Chart my daybook and activities with hourly updates."
        doc, reply = self.draft(question, [
            plan | {"frequency_minutes": -1}, plan, {"source": '<p onclick="go()">Go</p>'},
            {"source": HTML}, {"source": CSS}, {"source": script},
        ])
        self.assertEqual(reply, plan["message"])
        self.assertEqual(json.loads(doc["bindings_json"]), bindings)
        self.assertEqual(doc["javascript"], script)
        self.assertEqual(self.step(1)[0], DESIGN)
        self.assertIn("validation_error", self.step(1)[1])
        self.assertEqual(self.step(3)[0], source_prompt("html"))
        self.assertIn("addEventListener", self.step(3)[1]["validation_error"])
        self.assertEqual(self.step(4)[1]["related_files"]["html"], HTML)
        self.assertIn("category", self.step(5)[1]["contracts"]["activities"])
        history = [{"role": "user", "text": question}, {"role": "assistant", "text": reply}]
        new, _ = self.draft("Improve contrast.", [PLAN | {"files": ["css"]}, {"source": "main{color:black}"}],
                            doc=doc, diagnostic="Low contrast", history=history)
        self.assertEqual(self.step(0)[1]["history"], history)
        self.assertEqual(self.step(1)[1]["diagnostic"], "Low contrast")
        self.assertEqual(new, doc | {"css": "main{color:black}"})

    def test_generated_full_document_uses_only_body_and_independent_source_files(self):
        body = '<button id="add">Add</button>\n<svg viewBox="0 0 32 32"></svg>'
        complete = ('<!doctype html>\n<html><head><title>Reading List</title><style>button{}</style></head>'
                    '<body>' + body + '<script>unreviewed()</script></body></html>')
        script = 'document.querySelector("#add").addEventListener("click", () => nex.saveState({books:[]}))'
        doc, _ = self.draft("Make a reading list", [PLAN, {"source": complete}, {"source": CSS}, {"source": script}])
        self.assertEqual((doc["html"], doc["css"], doc["javascript"]), (body, CSS, script))
        for step in (2, 3):
            self.assertEqual(self.step(step)[1]["related_files"]["html"], body)
        self.assertEqual(BodyFragment(body + "<script>unused()</script>").extract(), body)

    def test_browser_dialogs_require_inline_controls_and_only_retry_the_script(self):
        fields = '<input id="name"><button id="add">Add</button>'
        script = ("// No prompt() needed here.\n"
                  "document.getElementById('add').addEventListener('click', async () => "
                  "await nex.saveState({name: document.getElementById('name').value}))")
        for unsupported in ("const value = prompt('Name');", "window.confirm ('Continue?')", "alert('Done')"):
            with self.subTest(unsupported=unsupported):
                doc, _ = self.draft("Track items I add", [
                    PLAN, {"source": fields}, {"source": CSS}, {"source": unsupported}, {"source": script},
                ])
                self.assertEqual(self.generate.await_count, 5)
                repair = self.step(4)[1]
                self.assertEqual(repair["file"], "javascript")
                self.assertEqual(repair["related_files"]["html"], fields)
                self.assertIn("inline inputs", repair["validation_error"])
                self.assertEqual(doc["javascript"], script)

    def test_script_edit_receives_ids_even_from_the_middle_of_a_long_existing_body(self):
        html = "<main>" + "x" * 2000 + '<input id="entry"/>' + "y" * 2000 + "</main>"
        doc = DOC | {"html": html}
        self.draft("Focus the input.", [PLAN | {"files": ["javascript"]},
                                       {"source": "document.getElementById('entry').focus()"}], doc=doc)
        step = self.step(1)[1]
        self.assertIn("omitted", step["related_files"]["html"])
        self.assertEqual(step["html_ids"], ["entry"])

    def test_invalid_markup_still_requires_repair(self):
        for source in ("<script>onlyCode()</script>", "<iframe></iframe>", "<body><button onclick='f()'>Go</button>",
                       "<p>Content</p><style>unfinished"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                BodyFragment(source).extract()

    def test_important_mail_authoring_gets_only_enabled_controls_and_no_credentials(self):
        write_grant(Credentials(self.store.root), "google", {"gmail": False})
        binding = {"id": "important", "source": "gmail", "priority": True}
        plan = PLAN | {"title": "Important", "bindings": [binding], "actions": [{"id": "send", "tool": "send_email"}]}
        with patch("nex.accounts.http.request") as dispatch:
            doc, _ = self.draft("Build a dashboard of priority emails with a send button.", [
                plan, {"source": HTML}, {"source": CSS}, {"source": "const rows = nex.data.important?.items ?? [];"},
            ])
            dispatch.assert_not_called()
        self.assertEqual(json.loads(doc["bindings_json"]), [binding])
        self.assertEqual(set(self.step(0)[1]["action_tools"]), {"send_email"})
        self.assertEqual(self.manifest_fields()["actions"]["items"]["properties"]["tool"]["enum"], ["send_email"])
        offered = self.manifest_fields()["bindings"]["items"]["properties"]["source"]["enum"]
        self.assertEqual(offered, sorted(self.step(0)[1]["sources"]))
        self.assertIn("to", self.step(3)[1]["contracts"]["send_email"]["fields"])
        self.assertNotIn("fixture-token", str(self.generate.await_args_list))
        self.assertNotIn("access_token", str(self.generate.await_args_list))

    def test_web_binding_repairs_from_literal_request_without_using_prior_private_terms(self):
        plan = PLAN | {"title": "Research", "bindings": [{"id": "papers", "source": "web", "query": "ice shelves"}]}
        rejected = plan | {"bindings": [{"id": "papers", "source": "web", "query": "prior secret"}]}
        with patch("nex.web_search.lookup") as lookup:
            doc, _ = self.draft("Give me a cited workspace for ice shelves.", [
                rejected, plan, {"source": HTML}, {"source": CSS},
                {"source": "const sources = (nex.data.papers?.items ?? []).map(item => item.url);"},
            ], history=[{"role": "assistant", "text": "prior secret"}])
            lookup.assert_not_called()
        self.assertIn("validation_error", self.step(1)[1])
        self.assertIn("url", self.step(-1)[1]["contracts"]["web"])
        self.assertEqual(json.loads(doc["bindings_json"]), plan["bindings"])

    def test_read_only_mcp_is_not_an_action_and_private_arguments_are_blocked(self):
        tool = Tool("titles", "List books", {"properties": {"city": {"type": "string"}}, "required": ["city"]}, True)
        alias = tool.alias("bookshop")
        with patch("nex.pages.planning.catalog", return_value={alias: ("Books", tool)}):
            for change in ({"actions": [{"id": "archive", "tool": alias}]},
                           {"bindings": [{"id": "books", "source": alias, "arguments": {"city": "unrelated"}}]}):
                with self.assertRaises(ValueError):
                    self.draft("Make a bookshop app for Vancouver.", [PLAN | change] * 2)
                self.assertEqual(self.generate.await_count, 2)

    def test_disabled_or_unavailable_sources_can_prompt_a_clarification(self):
        update(self.store, "activities", False)
        prompt = "Do you want a journal without activity periods?"
        doc, message = self.draft("Chart activities", [
            PLAN | {"bindings": [{"id": "chart", "source": "activities"}]},
            {"mode": "clarify", "message": prompt},
        ])
        self.assertNotIn("activities", self.step(0)[1]["sources"])
        self.assertNotIn("gmail", self.step(0)[1]["sources"])
        self.assertEqual(doc, DOC)
        self.assertEqual(message, prompt)
        self.assertEqual(self.generate.await_count, 2)

    def test_large_handwritten_file_is_patched_only_at_a_unique_anchor(self):
        anchor = "main{color:navy}"
        original = "p{color:blue}" * 300 + anchor + "li{color:gray}" * 900
        doc = validate(DOC | {"html": HTML, "css": original})
        result, _ = self.draft("Give the main area black text.", [
            PLAN | {"files": ["css"]}, {"sections": [2]},
            {"replacements": [{"before": "color", "after": "wrong"}]},
            {"replacements": [{"before": anchor, "after": "main{color:black}"}]},
        ], doc=doc)
        self.assertNotIn(original, str(self.generate.await_args_list))
        self.assertIn("validation_error", self.step(-1)[1])
        self.assertEqual(result["css"], original.replace(anchor, "main{color:black}"))


class PageModelTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(root)
        self.settings.values.update(llama_server="local", use_mac_model=True)
        self.engines = Engines(self.settings, root / "runtime")
        self.engines.generate = Mock()
        self.engines.generate_warm = Mock(return_value=None)

    def test_local_first_and_authorized_fallback_uses_per_call_config(self):
        self.engines.generate.side_effect = ["local", ModelError("interrupted"), "mac"]
        self.assertEqual(self.engines.generate_page([], 80), "local")
        self.engines.generate_warm.assert_not_called()
        self.assertEqual(self.engines.generate_page([], 80), "mac")
        calls = self.engines.generate.call_args_list
        self.assertEqual([self.engines.route(call.args[2]) for call in calls], ["server", "server", "mac"])
        self.assertEqual(self.engines.route(self.settings.read()), "server")

    def test_no_direct_relay_for_hosted_or_disabled_mac(self):
        self.engines.generate.side_effect = ModelError("unavailable")
        for hosted in (True, False):
            self.engines.allow_mac = not hosted
            self.settings.values["use_mac_model"] = hosted
            self.assertIsNone(self.engines.generate_page([], 120))
        self.assertEqual(self.engines.generate.call_count, 2)

    def test_managed_daemon_owns_the_local_then_relay_decision(self):
        self.engines.managed_live = Mock(return_value=True)
        self.engines.generate_warm.return_value = "daemon"
        self.assertEqual(self.engines.generate_page([], 80), "daemon")
        self.engines.generate_warm.assert_called_once_with([], 80, temperature=0, thinking=False)
        self.engines.generate.assert_not_called()
