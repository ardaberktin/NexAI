import unittest
from unittest.mock import AsyncMock

from nex.live.verify import Verifier


class LocalNameVerificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirmed_spelling_comes_from_the_second_recognizer(self):
        verifier = Verifier.__new__(Verifier)
        verifier.recover = AsyncMock(return_value="Show my tick tick lists.")
        self.assertEqual(await verifier.check(b"audio", "en", "Show my TikTok lists"),
                         "Show my tick tick lists.")
        verifier.recover.assert_awaited_once_with(b"audio", "en")

    async def test_preserves_other_names_missing_audio_and_unrelated_second_hypotheses(self):
        original = "Play the TikTok video"
        for alternative in ("Play the TikTok video.", "", "Create a tick tick task for next spring."):
            verifier = Verifier.__new__(Verifier)
            verifier.recover = AsyncMock(return_value=alternative)
            self.assertEqual(await verifier.check(b"audio", "en", original), original)

    async def test_already_matching_spelling_and_clock_sounds_need_no_second_decode(self):
        verifier = Verifier.__new__(Verifier)
        verifier.recover = AsyncMock()
        for phrase in ("Show my TickTick lists", "The clock makes a tick tick sound"):
            self.assertEqual(await verifier.check(b"audio", "auto", phrase), phrase)
        verifier.recover.assert_not_awaited()
