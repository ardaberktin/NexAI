import json
import unittest
from unittest.mock import AsyncMock

from nex.conversation.clock_numerals import hour_names, source_number
from nex.conversation.edit_time import read_edit_time
from nex.conversation.turkish_clock_words import clock_words


class EditTimeTests(unittest.IsolatedAsyncioTestCase):
    def test_turkish_case_forms_apply_only_to_clock_numerals(self):
        names = hour_names("tr")
        cases = {"dördü": 4, "dörde": 4, "dörtte": 4, "ikisinde": 2, "on birde": 11,
                 "on ikiye": 12, "ondörde": 14, "yirmi üçte": 23, "yirmi üçe": 23}
        for words, hour in cases.items():
            with self.subTest(words=words):
                self.assertEqual(clock_words(words, names), {words: hour})
        self.assertEqual(clock_words("günde öğleden kediye saat dörte yirmiüce", names), {})

    async def read(self, request, quote, word, clock="20:00", *, language="en", lemma=None, saved="15:00",
                   period="pm", minute=None):
        payload = {"selected_goal": {"scheduled_local": f"2031-05-10T{saved}-07:00"},
                   "local_time": "2031-05-09T14:00-07:00", "latest_edit_request": request, "language": language}
        decisions = [json.dumps({"day": "2031-05-10", "hour_word": word, "quote": quote, "clock": clock,
                                 "period": period, "minute": int(clock[-2:]) if minute is None else minute})]
        if lemma:
            decisions.append(json.dumps({"numeral": lemma}))
        return await read_edit_time(payload, AsyncMock(side_effect=decisions))

    async def test_source_numeral_repairs_only_matching_date_period_minute_and_quote(self):
        quote = "five that afternoon"
        selected = await self.read("Move it to five that afternoon.", quote, "five")
        fields = {"start": "2031-05-10T16:00", "timing": quote}
        self.assertEqual(selected.bind(fields)["start"], "2031-05-10T17:00")
        for different in ({"start": "2031-05-11T16:00"}, {"start": "2031-05-10T04:00"},
                          {"start": "2031-05-10T16:30"}, {"timing": "three that afternoon"}):
            with self.subTest(different=different), self.assertRaises(ValueError):
                selected.bind(fields | different)

    async def test_turkish_inflection_and_24_hour_digits(self):
        selected = await self.read("Saat dörde al.", "Saat dörde", "dörde", language="tr", lemma="dört")
        self.assertEqual(selected.start.hour, 16)
        digits = await self.read("Set it to 19:00.", "19:00", "19")
        self.assertEqual(digits.start.hour, 19)
        self.assertIsNone(await self.read("Set it to 19:00.", "19:00", "9"))
        self.assertIsNone(await self.read("Set it to 19:00.", "nine tomorrow", "nine"))

    async def test_turkish_dictionary_form_matches_one_inflected_source_without_another_model_call(self):
        read = AsyncMock()
        for word, quote, hour in [("dört", "öğleden sonra saat dörde", 4), ("dörde", "saat dörde al", 4),
                                  ("İKİ", "saat İKİYE", 2), ("yirmi üç", "bugün yirmi üçte", 23)]:
            self.assertEqual(await source_number(word, quote, "tr", read), hour)
        self.assertIsNone(await source_number("on", "saat on ikiye", "tr", read))
        self.assertIsNone(await source_number("ikiye", "saat on ikiye", "tr", read))
        read.assert_not_awaited()

    async def test_competing_turkish_hours_need_an_independent_read_of_the_source_spelling(self):
        quote = "yediden öğleden sonra saat dörde"
        read = AsyncMock(return_value=json.dumps({"spelling": "dörde", "numeral": "dört"}))
        self.assertEqual(await source_number("dört", quote, "tr", read), 4)
        messages = read.await_args.args[0]
        self.assertEqual(json.loads(messages[1]["content"]), {"quote": quote, "language": "tr"})
        choices = messages.response_format["json_schema"]["schema"]["properties"]["spelling"]["enum"]
        self.assertIn("dörde", choices)
        self.assertNotIn("dört", choices)
        for mismatch in ({"spelling": "dörde", "numeral": "üç"}, {"spelling": "dört", "numeral": "dört"},
                         {"spelling": "yediden", "numeral": "dört"},
                         {"spelling": None, "numeral": None}):
            with self.subTest(mismatch=mismatch):
                self.assertIsNone(await source_number("dört", quote, "tr", AsyncMock(return_value=json.dumps(mismatch))))

    async def test_a_canonical_word_in_the_quote_cannot_be_reinterpreted_as_another_hour(self):
        incorrect = AsyncMock(return_value=json.dumps({"spelling": "üç", "numeral": "dört"}))
        self.assertIsNone(await source_number("dört", "saat üç", "tr", incorrect))
        missing = AsyncMock()
        self.assertIsNone(await source_number("four", "around lunch", "en", missing))
        missing.assert_not_awaited()

    async def test_an_inherited_clock_cannot_be_replaced_on_an_unrelated_quote(self):
        selected = await self.read("Move it to Saturday.", "Saturday", None, "15:15")
        with self.assertRaises(ValueError):
            selected.bind({"start": "2031-05-10T16:15", "timing": "Saturday"})

    async def test_a_bare_hour_can_keep_the_existing_morning_period(self):
        selected = await self.read("Make that daily at 9 instead.", "9", "9", saved="08:00")
        self.assertEqual(selected.bind({"start": "2031-05-10T09:00", "timing": "9 am"})["start"], "2031-05-10T09:00")

    async def test_morning_and_minutes_are_resolved_from_separate_model_fields(self):
        quote = "half past eight that morning"
        selected = await self.read(f"Move it to {quote}.", quote, "eight", clock="20:00", period="am", minute=30)
        self.assertEqual(selected.start.strftime("%H:%M"), "08:30")
