"""Drive the develop Chat and post-recognition live entry points with observed tool state."""

import asyncio
import base64
import io
import json
from contextlib import ExitStack
from datetime import UTC, datetime
from time import monotonic
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image, ImageDraw

from conversation_fixtures import unlock
from nex.clock_alerts import ClockAlerts
from nex.conversation.clock import DeviceClock
from nex.conversation.sync import make_turn
from nex.goal_follow_up_jobs import GoalFollowUpJobs
from nex.goal_follow_up_notices import GoalFollowUpNotices
from nex.goals import Goals
from nex.live.dialogue import Turn
from nex.pdf.artifacts import content
from nex.personal_files import PersonalFiles
from nex.privacy import public
from nex.privacy.keys import validate_session
from nex.privacy.requests import question_time, resolve
from nex.privacy.state import AccessDenied
from nex.sentinel import PendingActions
from nex.skills_sandbox import SkillsManager
from nex.weather import Weather
from nex.workspace_content import artifacts
from nex.workspace_features import FeatureDisabled

from ..fixtures import receipt
from ..replay import Conversation
from .providers import Sources
from .seed import ANCHOR, TOKYO, ZONE, FixtureDateTime, uid
from .trace import decisions
from .transport import ChatTransport


def shapes():
    image = Image.new("RGB", (320, 150), "white")
    draw = ImageDraw.Draw(image)
    for x in (12, 84, 156):
        draw.ellipse((x, 38, x + 48, 86), fill="blue")
    draw.rectangle((240, 38, 290, 88), fill="orange")
    data = io.BytesIO()
    image.save(data, format="PNG")
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


class Rig(Conversation):
    def __init__(self, root, socket, case):
        super().__init__(root, socket)
        self.case, self.sources = case, Sources(self.store, case)
        self.day, self.turn_number = None, 0
        self.decisions = []
        self.fault = False
        self.dialogue.local_context = 12288
        self.session.zone = ZONE
        self.dialogue.local.event_hooks["request"].append(self.trace_options)
        self.native_model = self.dialogue.complete
        self.dialogue.complete = self.infer

    async def trace_options(self, request):
        if request.url.path == "/v1/chat/completions" and self.case == "model-thinking":
            payload = json.loads(request.content)
            self.decisions.append({"inference_options": {k: payload[k] for k in
                                   ("temperature", "max_tokens", "reasoning_budget_tokens", "chat_template_kwargs")
                                   if k in payload}})

    async def infer(self, client, messages, limit, **opts):
        instruction = str(messages[0]["content"]).splitlines()[0][:95]
        fail = self.case == "failure-compose" and not self.fault and Goals(self.store).overview()
        if self.case == "failure-model" or fail:
            self.fault = True
            self.decisions.append({"fault": "model unavailable on this call", "stage": instruction})
            raise httpx.ConnectError("Injected model unavailable")
        started = monotonic()
        try:
            value = await self.native_model(client, messages, limit, **opts)
        except httpx.HTTPError as error:
            self.decisions.append({"stage": instruction, "transport": str(error)[:200]})
            raise
        event = {"stage": instruction, "ms": round(1000 * (monotonic() - started)), "output": value}
        if isinstance(messages[-1]["content"], str):
            try:
                request = json.loads(messages[-1]["content"])
            except ValueError:
                request = None
            if isinstance(request, dict):
                for field in ("goal_state", "previous_state", "prior_observations"):
                    if field in request:
                        event[field] = request[field]
        if isinstance(messages[-1]["content"], list):
            event["image"] = True
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                event["fields"] = {k: v for k, v in parsed.items()
                                   if k in {"tools", "capabilities", "workflow", "operation", "status", "language",
                                            "candidate", "quote"}}
        except (ValueError, TypeError):
            pass
        self.decisions.append(event)
        return value

    def generate(self, messages, config, language, limit, on_speech, **options):
        coro = self.dialogue.complete(self.dialogue.local, messages, limit, temperature=0,
                                      thinking=options.get("thinking", False))
        try:
            return asyncio.run_coroutine_threadsafe(coro, self.loop).result()
        except httpx.HTTPError:
            return None

    def worker_text(self, messages, limit=400, **_kwargs):
        return self.generate(messages, {}, "en", limit, None)

    def check_in_cards(self):
        goals = Goals(self.store)
        jobs = GoalFollowUpJobs(self.store, self.worker_text)
        jobs.decide(ANCHOR)
        GoalFollowUpNotices(self.store, self.worker_text).run(ANCHOR)
        cards = []
        for goal in goals.overview():
            card = goals.detail(goal["id"])["follow_up"]
            if card:
                jobs.deliver(datetime.fromisoformat(card["due"]))
                cards.append(goals.detail(goal["id"])["follow_up"])
        return cards

    def chat(self, identifier, prompt):
        fresh = self.case in {"memory-roundtrip", "memory-style"} and self.turn_number == 2
        if fresh:
            self.history.clear("mac")
        opts = {"agent_loop": True, "session": unlock(self.store, token="second-unlock" if fresh else "open"),
                "followups": self.history}
        if self.case == "archive-daybook":
            opts["journal"] = self.day
        if self.case == "dialogue-clock":
            opts["device_clock"] = TOKYO
        if self.case in {"privacy-standard", "privacy-public-query"} and self.turn_number == 2:
            opts["standard"] = True
        if self.case == "vision-attachment":
            opts["attachments"] = [shapes()]
        if self.case == "model-thinking":
            opts["thinking"] = self.thinking
        try:
            return public.chat(self.assistant, identifier, "mac", prompt, "auto", ZONE, **opts)
        except AccessDenied:
            # Slow or queued inference can outlive the fixture's five-minute unlock. Exercise
            # the signed-in owner's normal re-unlock and replay the same request at most once.
            with self.store.privacy.transaction() as db:
                try:
                    validate_session(db, "mac", opts["session"])
                except AccessDenied:
                    pass
                else:
                    raise
            self.decisions.append({"operator": "fixture owner unlocked again after session expiry"})
            opts["session"] = unlock(self.store, token=opts["session"])
            return public.chat(self.assistant, identifier, "mac", prompt, "auto", ZONE, **opts)

    def state(self):
        store = self.store
        try:
            goals, clocks = Goals(store).overview(), ClockAlerts(store).overview(anchor=ANCHOR)
        except FeatureDisabled:
            with store.connect() as db:
                goals = [dict(r) for r in db.execute("SELECT id,title,status FROM goals")]
                clocks = [dict(r) for r in db.execute("SELECT id,status FROM clock_alerts")]
        files = PersonalFiles(store.root)
        place = Weather(store).saved("mac")
        with store.connect() as db:
            public_ids = [r[0] for r in db.execute("SELECT id FROM memory WHERE kind IN ('question','answer')")]
        documents = artifacts(store)
        for document in documents:
            if document["kind"] == "pdf":
                from pypdfium2 import PdfDocument
                with PdfDocument(content(store, document["id"])) as pdf:
                    document["extracted_text"] = [page.get_textpage().get_text_bounded() for page in pdf]
        return {"goals": goals, "clocks": clocks, "memory": files.read("memory")["markdown"],
                "style": files.read("soul")["markdown"], "place": place.label if place else "",
                "files": documents, "pending": PendingActions(store).list(), "public_ids": public_ids,
                "bin": self.sources.bin, "sent": self.sources.sent.copy(),
                "skills": SkillsManager(store).list()}

    async def interact(self, row):
        identifier, text = uid(), row["prompt"]
        if row["surface"] != "live":
            if self.case in {"failure-replay", "failure-compose"}:
                transport = ChatTransport(self)
                first = await asyncio.to_thread(transport.post, identifier, text, lose=self.case == "failure-replay")
                self.sources.ledger.append({"first_response": first})
                result = await asyncio.to_thread(transport.post, identifier, text)
            else:
                result = await asyncio.to_thread(self.chat, identifier, text)
            return identifier, result, []
        if not text and self.case == "voice-private":
            identifier = self.pending_id
            if not identifier:
                return None, {"engine": "missing_private_handoff"}, []
            await asyncio.to_thread(resolve, self.store.privacy, "mac", unlock(self.store), identifier, self.assistant, None)
            return identifier, {}, []
        self.ws.reset_mock()
        self.speech.speak.reset_mock()
        if self.case == "dialogue-clock":
            self.session.clock_supported = True
            self.session.read_clock = AsyncMock(return_value=DeviceClock.read(TOKYO))
        turn = Turn(identifier, "mac", text, "auto", ZONE, ANCHOR, speaker=getattr(self, "speaker", "unverified"))
        await self.session.respond(turn, b"")
        events = [c.args[0] for c in self.ws.send_json.await_args_list]
        result, = [e["reply"] for e in events if e["kind"] == "reply"]
        self.pending_id = identifier if result["engine"] == "private_request" else None
        if self.pending_id and self.case not in {"voice-private", "screen-share", "voice-speaker"}:
            await asyncio.to_thread(resolve, self.store.privacy, "mac", unlock(self.store), identifier, self.assistant, None)
        return identifier, result, [c.args[0] for c in self.speech.speak.call_args_list]

    async def measure_full(self, row, action=None):
        self.turn_number = int(row["turn"])
        plans = []
        self.decisions.clear()
        self.model_usage.clear()
        self.sources.ledger.clear()
        before = self.state()
        started = monotonic()
        stamp = lambda *a, **kw: make_turn(*a, **({"asked_at": ANCHOR} | kw))
        with ExitStack() as stack:
            for module in ("nex.clock_alerts", "nex.goals", "nex.conversation.goal_plans", "nex.conversation.goal_tools",
                           "nex.conversation.goal_edit"):
                stack.enter_context(patch(module + ".datetime", FixtureDateTime))
            stack.enter_context(patch("nex.privacy.public.make_turn", side_effect=stamp))
            stack.enter_context(patch("nex.privacy.requests.question_time", side_effect=lambda data, created:
                                      question_time(data, created) if data.get("asked_at") else ANCHOR))
            stack.enter_context(decisions(plans, self.decisions))
            try:
                identifier, reply, speech = await (action(self, row) if action else self.interact(row))
                result = {"reply": reply, "speech": speech}
                if self.case == "parcel-check-in":
                    result["follow_ups"] = await asyncio.to_thread(self.check_in_cards)
                result["private"] = receipt(self.store, identifier) if identifier else None
            except Exception as error:  # noqa: BLE001
                result = {"error": f"{type(error).__name__}: {error}"}
        return {**result, "elapsed_ms": round(1000 * (monotonic() - started)), "captured_at": datetime.now(UTC).isoformat(),
                "plans": plans, "reads": self.sources.ledger.copy(), "before": before, "after": self.state(),
                "stages": self.decisions.copy(), "usage": self.model_usage.copy()}
