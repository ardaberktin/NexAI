import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from nex.live.attention import Attention, confirm_wake_transcript
from nex.live.recognition import (
    LEAD_IN_SAMPLES,
    RETRY_SAMPLES,
    Hypothesis,
    alternate_padding,
    checked_text,
)
from nex.live.verify import unfinished_utterance
from nex.wake import spoken_wake_body


class LiveRecognitionTests(unittest.TestCase):
    def test_real_quiet_context_replaces_padding_without_trimming_speech(self):
        samples = np.r_[np.full(LEAD_IN_SAMPLES, 0.0005), np.full(500, 0.5)]
        self.assertEqual(alternate_padding(samples), 0)
        self.assertEqual(alternate_padding(samples[:400]), 2 * LEAD_IN_SAMPLES)
        self.assertEqual(alternate_padding(np.flip(samples)), 2 * LEAD_IN_SAMPLES)

    def test_token_scores_only_trigger_a_retry_for_weak_short_results(self):
        recognizer = Mock()
        recognizer.ys_probs.return_value = [-0.2, -0.8]
        recognizer.get_result.return_value = "Which is the best train to pair is"
        weak = Hypothesis.read(recognizer, object())
        better = Hypothesis("Which is the best train to Paris", -0.13)
        samples = np.zeros(16000)
        with patch("nex.live.recognition.recognize", return_value=better) as retry:
            for first in (better, Hypothesis("Other words", None), Hypothesis("", -0.4)):
                self.assertEqual(checked_text(recognizer, None, "auto", samples, first), first.text)
            long = np.zeros(RETRY_SAMPLES + 1)
            self.assertEqual(checked_text(recognizer, None, "auto", long, weak), weak.text)
            retry.assert_not_called()
            self.assertEqual(checked_text(recognizer, None, "auto", samples, weak), better.text)
            retry.assert_called_once_with(recognizer, None, "auto", samples, 0)

    def test_a_retry_cannot_add_a_wake_or_replace_the_request(self):
        first = Hypothesis("Tell me about the train station", -0.4)
        for alt in (Hypothesis("", None), Hypothesis("Nex, tell me about the train station", -0.08),
                    Hypothesis("Tell me about the rain station", -0.36), Hypothesis("Set an alarm", -0.01)):
            self.assertEqual(first.choose(alt), first.text)

    def test_fragment_after_wake_gets_the_extended_pause(self):
        for fragment in ("Nex, what about the", "How are Nex", "Next, how are"):
            self.assertTrue(unfinished_utterance(fragment))
        self.assertFalse(unfinished_utterance("Nex, how are you?"))


class WakeRecognitionTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirmation_preserves_words_before_trailing_name(self):
        verifier = SimpleNamespace(recover=AsyncMock(return_value="Which one of the train, Nex?"))
        confirmed = await confirm_wake_transcript(verifier, b"pcm", "auto", "Which way to the train next")
        self.assertEqual(spoken_wake_body(confirmed), "Which way to the train")
        verifier.recover.assert_awaited_once_with(b"pcm", "auto", wake=True)

    async def test_ordinary_next_and_unrelated_second_decode_do_not_create_a_wake(self):
        verifier = SimpleNamespace(recover=AsyncMock(side_effect=["What happens next?", "Nex, open the calendar.", "Play a song, Nex."]))
        for text in ("What happens next?", "Next train from the airport", "Who goes next"):
            self.assertEqual(await confirm_wake_transcript(verifier, b"pcm", "auto", text), text)

    async def test_opening_checks_partial_after_an_explicit_wake(self):
        verifier = SimpleNamespace(recover=AsyncMock(return_value="Nex, how are you today?"))
        attention = Attention(None, None, verifier)
        ticket = await attention.check("mac", "auto", bytes(32000), asyncio.Lock(), streaming_text="Nex how are")
        self.assertEqual(attention.tickets.claim("mac", ticket).text, "how are you today?")
        verifier.recover.assert_awaited_once()

    async def test_incomplete_recheck_never_invents_missing_words(self):
        verifier = SimpleNamespace(recover=AsyncMock(return_value=""))
        self.assertEqual(await confirm_wake_transcript(verifier, b"pcm", "auto", "Nex how are"), "Nex how are")
