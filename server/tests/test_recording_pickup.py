import asyncio
import importlib.util
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from nex.live.attention import Attention

LIVE = importlib.util.find_spec("pipecat") and importlib.util.find_spec("fastapi")


@unittest.skipUnless(LIVE, "requires live speech dependencies")
class StandbyConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_slots_are_exclusive_until_disconnect_and_reusable_after_every_exit(self):
        from fastapi import FastAPI, WebSocketDisconnect

        from nex.live.standby import install_standby

        app = FastAPI()
        install_standby(app, lambda ws: ws.device)
        routes = {route.path: route.endpoint for route in app.routes}
        workspace = object()

        def socket(state=workspace, device="mac"):
            return SimpleNamespace(scope={"nex.workspace": state}, app=app, device=device, query_params={},
                                   accept=AsyncMock(), close=AsyncMock())

        entered, finish = asyncio.Event(), asyncio.Event()

        async def hold():
            entered.set()
            await finish.wait()

        with patch("nex.live.standby.Standby") as listener:
            run = listener.return_value.run = AsyncMock(side_effect=hold)
            first = asyncio.create_task(routes["/v2/listen"](socket()))
            await asyncio.wait_for(entered.wait(), 1)
            run.side_effect = None
            same = socket()
            await routes["/v1/listen"](same)
            same.close.assert_awaited_once_with(code=1008)
            for other in (socket(object()), socket(device="iphone")):
                await routes["/v2/listen"](other)
                other.accept.assert_awaited_once()
            finish.set()
            await first
            for cause in (None, WebSocketDisconnect(1000), TimeoutError, asyncio.CancelledError, None):
                run.side_effect = cause
                next_socket = socket()
                if cause == asyncio.CancelledError:
                    with self.assertRaises(asyncio.CancelledError):
                        await routes["/v1/listen"](next_socket)
                else:
                    await routes["/v2/listen"](next_socket)
                next_socket.accept.assert_awaited_once()


@unittest.skipUnless(LIVE, "requires live speech dependencies")
class RecordingPickupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dialogue = Mock(classify=AsyncMock(return_value="YES"))
        self.attention = Attention(Mock(), self.dialogue, AsyncMock())
        self.state = SimpleNamespace(active=asyncio.Lock(), attention=self.attention)
        self.mac = self.listener("mac")
        self.frame = bytes(1024)

    def listener(self, device, *, early=True):
        from pipecat.audio.vad.vad_analyzer import VADState

        from nex.live.standby import Standby

        engine = Mock()
        engine.vad.num_frames_required.return_value = 512
        engine.vad.analyze_audio = AsyncMock(return_value=VADState.SPEAKING)
        engine.feed.return_value = ""
        engine.prime_vad = engine.vad.cleanup = engine.smart.cleanup = AsyncMock()
        state = SimpleNamespace(**vars(self.state), speech=Mock(listen=Mock(return_value=engine)))
        ws = Mock(send_json=AsyncMock(), receive=AsyncMock())
        listener = Standby(state, ws, device, "auto", wake_chime=True, early_pickup=early)
        if listener.preview:
            self.addAsyncCleanup(listener.preview.reset)
        return listener

    def events(self, listener):
        return [call.args[0] for call in listener.ws.send_json.await_args_list]

    async def control(self, listener, text):
        listener.ws.receive.return_value = {"type": "websocket.receive", "text": text}
        await listener.receive()

    async def test_room_and_recognition_overlap_but_background_speech_cannot_open_a_turn(self):
        overlap = threading.Barrier(2, timeout=3)

        def busy(audio, context):
            overlap.wait()
            return True

        def recognize():
            overlap.wait()
            return "How far away is the Moon?"

        self.attention.room = Mock(busy=Mock(side_effect=busy))
        self.mac.listener.finish.side_effect = recognize
        await self.mac.input.receive(self.frame)
        await self.mac.input.flush()
        self.attention.room.busy.assert_called_once_with(self.frame, b"")
        self.assertIsNone(self.mac.input.room_check)
        self.assertIsNone(self.events(self.mac)[-1]["ticket"])
        self.dialogue.classify.assert_not_called()

    async def test_partial_wake_still_checks_the_room_if_the_final_address_changes(self):
        self.attention.room = Mock(busy=Mock(return_value=True))
        self.mac.listener.feed.return_value = "Hey Nex"
        self.mac.listener.finish.return_value = "Which route would you take?"
        await self.mac.input.receive(self.frame)
        await self.mac.input.flush()
        self.attention.room.busy.assert_called_once_with(self.frame, b"")
        self.assertIsNone(self.events(self.mac)[-1]["ticket"])
        self.dialogue.classify.assert_not_called()

    async def test_cancelled_endpoint_discards_pending_room_evidence(self):
        loop = asyncio.get_running_loop()
        started, release = asyncio.Event(), threading.Event()

        def busy(audio, context):
            loop.call_soon_threadsafe(started.set)
            return release.wait(3)

        self.attention.room = Mock(busy=Mock(side_effect=busy))
        self.mac.listener.finish.return_value = "How far is that?"
        await self.mac.input.receive(self.frame)
        endpoint = asyncio.create_task(self.mac.input.flush())
        try:
            await asyncio.wait_for(started.wait(), 2)
            check = self.mac.input.room_check
            endpoint.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await endpoint
            self.assertTrue(check.cancelled())
            self.assertIsNone(self.mac.input.room_check)
            self.dialogue.classify.assert_not_called()
            self.assertFalse(self.events(self.mac))
        finally:
            release.set()

    async def test_wake_hint_requires_negotiation_and_real_audio_and_cannot_bypass_attention(self):
        with self.assertRaises(ValueError):
            await self.control(self.listener("iphone", early=False), "wake_hint")
        await self.control(self.mac, "wake_hint")
        self.assertFalse(self.events(self.mac))
        await self.mac.input.receive(self.frame)
        await self.control(self.mac, "wake_hint")
        cue, = self.events(self.mac)
        self.assertTrue(cue["named"])
        self.assertIsNone(self.attention.tickets.claim("mac", cue["wake_token"]))
        self.dialogue.classify.return_value = "NO"
        self.mac.listener.finish.return_value = "An ordinary conversation."
        await self.mac.input.flush()
        self.dialogue.classify.assert_awaited_once()
        self.assertIsNone(self.events(self.mac)[-1]["ticket"])
        self.assertIsNone(self.attention.tickets.pending)

    async def test_partial_is_revisable_and_never_persisted_or_used_as_the_question(self):
        for partial, final, verdict in (("Could you explain", "Could you explain why it rains?", "YES"),
                                        ("Bana yardım", "Bana yardım eder misin?", "YES"),
                                        ("Could you please", "Could you please pass me the glass?", "NO")):
            with self.subTest(partial=partial):
                self.dialogue.classify.side_effect = ["YES", verdict]
                self.mac.ws.send_json.reset_mock()
                self.mac.listener.feed.return_value = partial
                self.mac.listener.finish.return_value = final
                await self.mac.input.receive(self.frame * 2)
                await self.mac.preview.task
                cue, = self.events(self.mac)
                self.assertFalse(cue["named"])
                self.assertIsNone(self.attention.tickets.claim("mac", cue["wake_token"]))
                await self.mac.input.flush()
                requests = self.dialogue.classify.await_args_list[-2:]
                self.assertEqual([json.loads(c.args[0][-1]["content"])["latest_utterance"] for c in requests],
                                 [partial, final])
                decision = self.events(self.mac)[-1]
                self.assertEqual(decision["end"], self.mac.input.position)
                if verdict == "YES":
                    self.assertEqual(decision["ticket"], cue["wake_token"])
                    ticket = self.attention.tickets.claim("mac", decision["ticket"])
                    self.assertEqual((ticket.text, ticket.audio), (final, self.frame * 2))
                else:
                    self.assertIsNone(decision["ticket"])
                    self.assertIsNone(self.attention.tickets.pending)

    async def test_short_decisions_include_room_context_and_keep_final_authority(self):
        from nex.live.attention import addressed

        self.dialogue.classify.side_effect = ["1", "0", ""]
        self.mac.listener.feed.return_value = "Why does the"
        self.mac.listener.finish.return_value = "Why does the door keep banging, Sam?"
        await self.mac.input.receive(self.frame)
        await self.mac.preview.task
        await self.mac.input.flush()
        cue, decision = self.events(self.mac)
        self.assertFalse(cue["named"])
        self.assertIsNone(decision["ticket"])
        self.assertFalse(await addressed(self.dialogue, "Why?", ["Come over here."], ["An earlier question."]))
        preview, final, followup = self.dialogue.classify.await_args_list
        for call in (preview, final, followup):
            self.assertEqual(call.kwargs["limit"], 1)
            self.assertEqual(call.args[0].response_format["json_schema"]["schema"]["enum"], [0, 1])
        self.assertNotEqual(preview.args[0][0], final.args[0][0])
        self.assertLess(preview.kwargs["timeout"], final.kwargs["timeout"])
        context = json.loads(followup.args[0][-1]["content"])
        self.assertEqual(context["recent_ambient_speech"], ["Come over here."])
        self.assertEqual(context["recent_nex_conversation"], ["An earlier question."])

    async def test_cancel_slow_preview_on_endpoint_without_delaying_or_losing_audio(self):
        entered = asyncio.Event()

        async def slow(_messages, *, limit, timeout):
            entered.set()
            await asyncio.Event().wait()

        self.dialogue.classify.side_effect = slow
        self.mac.listener.feed.return_value = "How could we"
        await self.mac.input.receive(self.frame)
        await asyncio.wait_for(entered.wait(), 1)
        task = self.mac.preview.task
        await self.mac.input.receive(self.frame * 3)
        self.mac.listener.finish.return_value = "Hey Nex, how could we get there?"
        await self.mac.input.flush()
        self.assertTrue(task.cancelled())
        cue, decision = self.events(self.mac)
        self.assertTrue(cue["named"])
        self.assertEqual(self.attention.tickets.claim("mac", decision["ticket"]).audio, self.frame * 4)

    async def test_skipped_cue_immediately_frees_the_other_microphone(self):
        phone = self.listener("iphone")
        for recorder in (self.mac, phone):
            await recorder.input.receive(self.frame)
        await self.control(self.mac, "wake_hint")
        cue, = self.events(self.mac)
        await self.control(self.mac, "cue_skipped:expired")
        self.assertTrue(self.attention.tickets.waking("mac", cue["wake_token"]))
        await self.control(self.mac, "cue_skipped:" + cue["wake_token"])
        await self.control(phone, "wake_hint")
        next_cue, = self.events(phone)
        self.assertTrue(self.attention.tickets.waking("iphone", next_cue["wake_token"]))

    async def test_simultaneous_pickup_and_owner_disconnect_do_not_repeat_a_played_cue(self):
        phone = self.listener("iphone")
        for recorder in (self.mac, phone):
            await recorder.input.receive(self.frame)
        for recorder in (self.mac, phone):
            await self.control(recorder, "wake_hint")
        cue, = self.events(self.mac)
        self.assertFalse(self.events(phone))
        await self.control(self.mac, "cue_played:" + cue["wake_token"])
        self.mac.release_wake()
        phone.listener.finish.return_value = "Hey Nex, how far away is it?"
        await phone.input.flush()
        decision, = self.events(phone)
        self.assertTrue(decision["already_chimed"])
        self.assertIsNotNone(self.attention.tickets.claim("iphone", decision["ticket"]))
        self.assertIsNone(self.attention.tickets.claim("mac", cue["wake_token"]))
