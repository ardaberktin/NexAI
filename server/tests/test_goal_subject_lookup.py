import json
import unittest
from unittest.mock import AsyncMock

from nex.conversation.goal_completion import completed_subject, requested_completion
from nex.conversation.goal_edit_fields import edit_schema
from nex.conversation.goal_lookup import PAGE_SIZE, clarified_target
from nex.conversation.goal_management_prompts import RESOLVE_PDF_REMOVAL
from nex.conversation.goal_pdf_removal import decide_page, remove_pdf


class GoalSubjectLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_reported_outcome_needs_an_exact_reference_to_only_one_title(self):
        titles = [{"target": 2, "title": "Collect the library card"}, {"target": 5, "title": "Collect the transit pass"}]
        question = "The transit pass arrived. Mark that goal done."
        for words in ([], ["transit pass", "library card"], ["transit passport"], ["transit pas"], ["the"],
                      [None], [""], "transit pass", None):
            with self.subTest(words=words):
                generate = AsyncMock(return_value=json.dumps({"subjects": words}))
                self.assertIsNone(await completed_subject(titles, question, generate))

    async def test_completion_depends_on_the_owners_report_across_saved_goal_orders(self):
        for subject, question, title, sibling in (
            ("transit pass", "The transit pass arrived.", "Collect transit pass", "Collect library card"),
            ("mavi dosya", "Mavi dosya tamamlandı.", "Mavi dosya teslimi", "Yeşil dosya teslimi"),
        ):
            rows = [{"target": 2, "title": title}, {"target": 5, "title": sibling}]
            for candidates in (rows, rows[::-1]):
                with self.subTest(subject=subject, titles=[row["title"] for row in candidates]):
                    model = AsyncMock(return_value=json.dumps({"subjects": [subject]}))
                    self.assertEqual(await completed_subject(candidates, question, model), rows[0])
                    messages, _ = model.await_args.args
                    self.assertEqual(json.loads(messages[1]["content"]), {"message": question})

    async def test_identical_saved_titles_cannot_authorize_a_single_completion(self):
        rows = [{"target": number, "title": "Collect library card"} for number in (3, 7)]
        model = AsyncMock(return_value='{"subjects":["library card"]}')
        self.assertIsNone(await completed_subject(rows, "I collected my library card.", model))

    async def test_protecting_a_goal_needs_separate_authorization_to_close_a_sibling(self):
        goals = [{"target": 1, "title": "Transit pass"}, {"target": 2, "title": "Library card"}]
        message = "Keep the library card open. I have the transit pass, so mark that one done."
        for quote, expected in (("mark that one done", goals[0]), ("close the goal", None), ("mar", None), (None, None)):
            with self.subTest(quote=quote):
                model = AsyncMock(side_effect=['{"subjects":["transit pass"]}', json.dumps({"permissions": [quote] if quote else []})])
                self.assertEqual(await requested_completion(goals, message, model), expected)
                messages, _ = model.await_args.args
                self.assertEqual(json.loads(messages[1]["content"]), {"saved_goal": "Transit pass", "message": message})

    async def test_clarification_separates_requested_and_protected_targets(self):
        candidates = [{"target": 3, "title": "Greenhouse humidity"}, {"target": 7, "title": "Greenhouse temperature"}]
        context = {"question": "Humidity, please. Leave temperature alone.",
                   "clarification": [{"content": "Move the greenhouse check to noon."}]}
        for quote, expected in (("Humidity", candidates[:1]), ("Watering", [])):
            model = AsyncMock(return_value=json.dumps({"target": 3, "reference": quote}))
            self.assertEqual(await clarified_target(candidates, context, model), expected)
            model.assert_awaited_once()

    async def test_edit_field_authorization_can_only_quote_the_current_request_or_its_clarification(self):
        data = {"latest_edit_request": "The humidity one.", "selected_goal": {"title": "Greenhouse humidity"}}
        edit = AsyncMock(return_value=json.dumps({"fields": ["start"], "authorization": "Move it to noon"}))
        self.assertIsNone(await edit_schema(data, edit))
        clarification = [{"role": "user", "content": "Move it to noon please."},
                         {"role": "assistant", "content": "Which greenhouse check?"}]
        selected = await edit_schema(data | {"clarification": clarification}, edit)
        self.assertEqual(set(selected["properties"]), {"start", "timing"})
        edit.return_value = json.dumps({"fields": ["query"], "authorization": "Which greenhouse check?"})
        self.assertIsNone(await edit_schema(data | {"clarification": clarification}, edit))

    async def test_a_shared_subject_on_different_pages_cannot_be_treated_as_unique(self):
        goals = [{"id": str(n), "target": n, "title": f"Task {n}", "task": "Routine update."}
                 for n in range(1, PAGE_SIZE + 2)]
        first, last = goals[0], goals[-1]
        first["title"], last["title"] = "Greenhouse humidity", "Greenhouse temperature"
        question = "Please turn off PDFs for the greenhouse."
        pages = []

        async def generate(messages, _tokens):
            self.assertEqual(messages[0]["content"], RESOLVE_PDF_REMOVAL)
            data = json.loads(messages[1]["content"])
            self.assertEqual(data["latest_message"], question)
            pages.append(data["goals"])
            selections = {label: label.partition(". ")[2] in (first["title"], last["title"]) for label in data["goals"]}
            return json.dumps({"action": "disable_future_pdfs", "subject": "greenhouse", "goals": selections})

        result = await remove_pdf(None, goals, goals, {"question": question}, generate)
        self.assertEqual([len(page) for page in pages], [PAGE_SIZE, 1])
        self.assertEqual(result.data["goal_choices"], [first["id"], last["id"]])

    async def test_short_answer_and_original_request_reach_one_model_decision(self):
        candidate = {"target": 3, "title": "Pass renewal", "task": "Check on the renewal."}
        exchange = [{"role": "user", "content": "Give me just text from now on."},
                    {"role": "assistant", "content": "Which goal?"}]
        decision = {"action": "disable_future_pdfs", "subject": "the pass", "goals": {"3. Pass renewal": True}}
        generate = AsyncMock(return_value=json.dumps(decision))
        context = {"question": "the pass", "history": exchange, "clarification": exchange}
        self.assertEqual(await decide_page([candidate], context, generate), [candidate])
        generate.assert_awaited_once()
        messages, _ = generate.await_args.args
        self.assertEqual(json.loads(messages[1]["content"]),
                         {"request": exchange[0]["content"], "goals": {"3. Pass renewal": candidate["task"]},
                          "current_settings": {"3. Pass renewal": {"last_discussed": False, "pdf_enabled": False}}})
        self.assertEqual(messages[2:], [exchange[1], {"role": "user", "content": "the pass"}])
