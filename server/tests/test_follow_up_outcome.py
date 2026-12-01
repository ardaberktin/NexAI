import json
import unittest
from unittest.mock import Mock

from nex.follow_up_outcome import quoted_outcome
from nex.follow_up_tools import choose_follow_up


class FollowUpOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.data = {"goal": "Eşyam serviste. Sonra çalışıp çalışmadığını sor.",
                     "original_request": "Hoparlörüm serviste. Sonra çalışıp çalışmadığını bana sorar mısın?",
                     "language": "tr", "check_in_requested": True, "latest_answer": None, "available_check_in_run": None}

    def test_source_spans_bind_the_question_and_buttons_to_the_owners_outcome(self):
        words = {"subject_words": "Hoparlörüm", "outcome_words": "çalışıp çalışmadığını"}
        labels = ["Çalışıyor", "Henüz çalışmıyor"]
        generate = Mock(side_effect=[
            json.dumps(words), json.dumps({"name": "schedule_follow_up", "question": "Hoparlörünüz çalışıyor mu?", "choices": labels}),
        ])
        card = choose_follow_up(generate, self.data, None)
        extract, compose = generate.call_args_list
        self.assertEqual(json.loads(extract.args[0][1]["content"])["original_request"], self.data["original_request"])
        inputs = json.loads(compose.args[0][1]["content"])
        self.assertEqual(inputs["owner_words"], words)
        self.assertEqual(inputs["saved_task"], self.data["goal"])
        self.assertEqual((card.question, card.choices), ("Hoparlörünüz çalışıyor mu?", tuple(labels)))

    def test_invented_evidence_cannot_reach_card_generation(self):
        wrong = {"subject_words": "Hoparlörüm", "outcome_words": "parcel was delivered"}
        generate = Mock(return_value=json.dumps(wrong))
        self.assertIsNone(choose_follow_up(generate, self.data, None))
        self.assertEqual(generate.call_count, 2)

    def test_a_corrected_span_can_come_from_the_current_definition_after_an_edit(self):
        correct = {"subject_words": "Eşyam", "outcome_words": "çalışıp çalışmadığını"}
        generate = Mock(side_effect=['{}', json.dumps(correct)])
        self.assertEqual(quoted_outcome(generate, self.data), correct)
        self.assertIn("validation", json.loads(generate.call_args.args[0][1]["content"]))
