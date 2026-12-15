import json
import sys
import unittest
from unittest.mock import AsyncMock, patch

from nex.conversation.plan import Turn
from nex.conversation.public_dialogue import (
    CHOOSE_REVISION,
    FOLLOW_UP,
    PUBLIC,
    REWRITE,
    SPOKEN,
    VOICE_OPENING,
)
from nex.conversation.quantity_comparison import (
    CHOOSE_EVIDENCE,
    CONTINUE,
    CURRENT_QUANTITIES,
)
from nex.conversation.read_planning import scoped_read
from nex.conversation.reply import compose
from nex.conversation.tools import fetch
from nex.conversation.word_order import (
    ANSWER,
    CRITERION,
    checked_order,
    comparison_task,
    order_labels,
    sorting_language,
)


class PublicDialogueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.turn = Turn("test", "mac", "Could you explain it to a beginner?", "en", "UTC",
                         history=({"kind": "question", "text": "Explain the greenhouse effect."},
                                  {"kind": "answer", "text": "Some gases absorb infrared radiation."}))

    async def test_revision_receives_the_actual_previous_exchange_and_latest_message(self):
        generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"none"}', "A revised explanation."])
        self.assertEqual(await compose(self.turn, {}, generate), "A revised explanation.")
        select, criterion, write = (call.args[0] for call in generate.await_args_list)
        self.assertEqual([item[0]["content"] for item in (select, criterion, write)], [CHOOSE_REVISION, CRITERION, REWRITE])
        source = json.loads(write[1]["content"])
        self.assertEqual((source["previous_question"], source["previous_answer"], source["latest_message"]),
                         (self.turn.history[0]["text"], self.turn.history[1]["text"], self.turn.text))

    async def test_unresolved_revision_uses_the_full_conversation_and_new_topic(self):
        self.turn.text = "How do I set a reminder?"
        for selection in ('{"mode":"follow_up"}', None):
            generate = AsyncMock(side_effect=[selection, "The model's answer."])
            self.assertEqual(await compose(self.turn, {}, generate), "The model's answer.")
            context = json.loads(generate.await_args.args[0][1]["content"])
            self.assertEqual((context["question"], context["history"][0]["content"]),
                             (self.turn.text, self.turn.history[0]["text"]))

    async def test_empty_archive_lookup_keeps_the_immediate_exchange_available_for_a_revision(self):
        self.turn.recalled_chat = {"status": "no_match", "exchanges": []}
        generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"none"}', "Updated explanation."])
        self.assertEqual(await compose(self.turn, {}, generate), "Updated explanation.")
        prompt = generate.await_args.args[0]
        data = json.loads(prompt[1]["content"])
        self.assertEqual(prompt[0]["content"], REWRITE)
        self.assertEqual(data["previous_answer"], self.turn.history[1]["text"])
        self.assertEqual(data["recalled_chat"], self.turn.recalled_chat)

    async def test_an_unresolved_reference_to_an_older_exchange_retains_the_actual_lookup_result(self):
        self.turn.recalled_chat = {"status": "no_match", "exchanges": []}
        self.turn.text = "What was in the plan we discussed last month?"
        generate = AsyncMock(side_effect=['{"mode":"follow_up"}', "I couldn't find that earlier plan."])
        self.assertEqual(await compose(self.turn, {}, generate), "I couldn't find that earlier plan.")
        prompt = generate.await_args.args[0]
        self.assertEqual(json.loads(prompt[1]["content"])["recalled_chat"], self.turn.recalled_chat)
        self.assertNotIn(prompt[0]["content"], (FOLLOW_UP, REWRITE))

    async def test_follow_up_can_compare_the_options_nex_just_suggested(self):
        self.turn.history = ({"kind": "question", "text": "Where could we hold the club meeting?"},
                             {"kind": "answer", "text": "The garden or the study room."})
        self.turn.text = "Which one would be easier if it rains?"
        self.turn.spoken = True
        generate = AsyncMock(side_effect=['{"mode":"follow_up"}', "The study room would keep everyone dry."])
        self.assertEqual(await compose(self.turn, {}, generate), "The study room would keep everyone dry.")
        message = generate.await_args.args[0]
        self.assertEqual(message[0]["content"], SPOKEN + VOICE_OPENING)
        context = json.loads(message[1]["content"])
        self.assertEqual([item["content"] for item in context["history"]], [item["text"] for item in self.turn.history])
        self.assertEqual((context["question"], context["spoken"]), (self.turn.text, True))

    async def test_public_reply_is_separate_from_private_preferences_and_clarifications(self):
        self.turn.history = ()
        for options in ({}, {"preferences": "Use short sentences."}, {"clarify": True}):
            generate = AsyncMock(return_value="A response.")
            await compose(self.turn, {}, generate, **options)
            prompt = generate.await_args.args[0]
            self.assertEqual(prompt[0]["content"].startswith(PUBLIC), not options)
            if not options:
                context = json.loads(prompt[1]["content"])
                self.assertEqual(context["question"], self.turn.text)
                self.assertNotIn("local_time_zone", context)
                self.assertNotIn("reference", context)

    async def test_product_help_is_supplied_as_evidence_when_the_model_requests_it(self):
        plan = await scoped_read(self.turn, {"nex_help"}, {}, None)
        self.assertFalse(plan.private)
        evidence = fetch(None, self.turn, plan.tools[0], private=False, coordinates=None)
        self.assertEqual(evidence.data["goals"]["create_or_edit_in"], "Chat")
        self.assertFalse(evidence.data["goals"]["weekday_subsets"])
        self.assertEqual(evidence.data["thinking"]["default"], "Auto")
        self.assertIn("code", evidence.data["private_chat"]["topics"])
        self.assertIn("photo", evidence.data["private_chat"]["automatic"])

    async def test_check_in_help_distinguishes_temporary_listening_from_private_readout(self):
        plan = await scoped_read(self.turn, {"nex_help"}, {}, None)
        evidence = fetch(None, self.turn, plan.tools[0], private=False, coordinates=None)
        for question in ("How can Nex listen when recording is off?", "Why does a spoken request need approval?"):
            self.turn.text = question
            generate = AsyncMock(return_value="Model explanation.")
            await compose(self.turn, {"nex_help": evidence}, generate)
            data = json.loads(generate.await_args.args[0][-1]["content"])
            self.assertEqual(data["question"], question)
            facts = data["tools"]["nex_help"]
            microphone = facts["check_ins"]["continuous_audio_off"]
            self.assertEqual(microphone["public_idle_seconds"], {"first_reply": 12, "follow_up": 20})
            self.assertIn("voice clips", microphone["storage"])
            self.assertIn("authorization", facts["check_ins"]["personal_readout"])
            self.assertIn("Main chat", facts["voice_approval"]["review"])

    async def test_model_selects_current_labels_and_receives_the_checked_order(self):
        self.turn.history = ({"kind": "question", "text": "Between melon and pear, which comes last alphabetically?"},
                             {"kind": "answer", "text": "Pear comes last."})
        self.turn.text = "Rename pear to apple. Which comes last now?"
        choice = {"position": "last", "items": [{"label": "apple"}, {"label": "melon"}]}
        generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"alphabetical"}',
                                          json.dumps(choice), '{"alphabet":"default","alphabet_words":null}', "Melon comes last."])
        self.assertEqual(await compose(self.turn, {}, generate), "Melon comes last.")
        message = generate.await_args.args[0]
        self.assertEqual(message[0]["content"], ANSWER)
        result = json.loads(message[1]["content"])["comparison"]
        self.assertEqual(result, {"ordered_labels": ["apple", "melon"], "requested_position": "last",
                                  "selected_label": "melon"})

    def test_only_distinct_complete_grounded_current_labels_are_comparable(self):
        def compare(labels, alphabet="en"):
            return checked_order({"items": [{"label": label} for label in labels], "position": "first"},
                                 "An apple and two pears.", "Replace apple with melon.", alphabet)

        self.assertIsNotNone(compare(["pears", "melon"]))
        for labels in (["pear", "melon"], ["pears", "lime"], ["melon", "MELON"], ["pears", None], ["pears"]):
            self.assertIsNone(compare(labels))
        self.assertIsNone(compare(["pears", "melon"], "other"))

    def test_optional_icu_and_plain_english_order(self):
        with patch.dict(sys.modules, {"icu": None}):
            self.assertEqual(order_labels(["Quartz", "Larch"], "en"), ["Larch", "Quartz"])
            self.assertIsNone(order_labels(["Irmak", "İpek"], "tr"))
            self.assertIsNone(order_labels(["Érable", "Kiwi"], "en"))
        try:
            import icu  # noqa: F401 -- exercise the installed optional collation library
        except ImportError:
            self.skipTest("The optional ICU binding is not installed.")
        self.assertEqual(order_labels(["İpek", "Işık", "Irmak", "İzmir"], "tr"), ["Irmak", "Işık", "İpek", "İzmir"])
        for words, actual in (("Turkish alphabetical order", "tr"), ("Swedish alphabet", None),
                              ("alphabetically", "en"), ("alphabetical order", "en")):
            selected = sorting_language({"alphabet": "other", "alphabet_words": words},
                                        "Use the " + words + ".", "Answer in English.", "en")
            self.assertEqual(selected, actual)

    async def test_recalculate_with_both_owner_measurements_after_a_correction(self):
        earlier = "The left board weighs 25 grams and the right weighs 40. Which is heavier?"
        self.turn.history = ({"kind": "question", "text": earlier},
                             {"kind": "answer", "text": "The right board is heavier."})
        self.turn.text = "I reweighed the left board. It is 50 grams. Which is heavier now?"
        generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"numeric"}',
                                          '{"evidence":"owner_measurements"}', "The left board."])
        self.assertEqual(await compose(self.turn, {}, generate), "The left board.")
        message = generate.await_args.args[0]
        choose = generate.await_args_list[-2].args[0]
        self.assertEqual(choose[0]["content"], CHOOSE_EVIDENCE)
        self.assertEqual(json.loads(choose[1]["content"])["previous_answer"], self.turn.history[1]["text"])
        self.assertEqual(message[0]["content"], CURRENT_QUANTITIES)
        self.assertEqual(json.loads(message[1]["content"]),
                         {"earlier_question": earlier, "latest_request": self.turn.text,
                          "requested_language": "en", "spoken": False})

    async def test_spoken_revision_keeps_the_options_named_only_in_the_answer(self):
        self.turn.history = ({"kind": "question", "text": "Where could we meet?"},
                             {"kind": "answer", "text": "The park or the reading room."})
        self.turn.text = "Which one is better in the rain?"
        self.turn.spoken = True
        for choice in ('{"evidence":"conversation"}', None):
            with self.subTest(choice=choice):
                generate = AsyncMock(side_effect=['{"mode":"rewrite_answer"}', '{"operation":"numeric"}',
                                                  choice, "The reading room."])
                self.assertEqual(await compose(self.turn, {}, generate), "The reading room.")
                instructions, message = generate.await_args.args[0]
                self.assertEqual(instructions["content"], CONTINUE + VOICE_OPENING)
                context = json.loads(message["content"])
                self.assertEqual((context["previous_answer"], context["latest_request"], context["spoken"]),
                                 (self.turn.history[1]["text"], self.turn.text, True))

    async def test_private_recalculation_uses_the_owners_values(self):
        earlier = "A handle weighs 55 grams and the bolt weighs 70 grams."
        self.turn.text = "The handle actually weighs 85 grams. Which is heavier?"
        guidance, data = await comparison_task(earlier, self.turn, AsyncMock(return_value='{"operation":"numeric"}'))
        self.assertEqual(guidance, CURRENT_QUANTITIES)
        self.assertEqual(data, {"earlier_question": earlier, "latest_request": self.turn.text,
                                "requested_language": self.turn.language, "spoken": False})
