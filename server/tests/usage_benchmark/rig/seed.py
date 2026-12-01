"""Deterministic workspace state for the extended usage matrix."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from nex.active_memory import ActiveMemory
from nex.clock_alerts import ClockAlerts
from nex.daybook import DayContext
from nex.goals import Goals
from nex.personal_files import PersonalFiles
from nex.privacy import chat_settings
from nex.skills_sandbox import SkillsManager
from nex.workspace_features import update

ZONE = "America/Vancouver"
ANCHOR = datetime(2026, 11, 27, 13, tzinfo=ZoneInfo(ZONE))
TOMORROW = ANCHOR + timedelta(days=1)
TOKYO = {"unix_seconds": int(datetime(2026, 11, 27, 15, 5, tzinfo=UTC).timestamp()),
         "utc_offset_seconds": 32400, "time_zone": "Asia/Tokyo"}


class FixtureDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return ANCHOR.astimezone(tz) if tz is not None else ANCHOR.replace(tzinfo=None)


def uid():
    return str(uuid4())


def goal(store, title, prompt=None, *, hour=9, watch=None, pdf=None, check_in=None):
    data = {"title": title, "prompt": prompt or title, "zone": ZONE, "frequency_minutes": 0 if check_in else 1440,
            "scheduled_at": TOMORROW.replace(hour=hour).isoformat()}
    if watch:
        data["watch_provider"] = watch
    if pdf:
        data["pdf_instruction"] = pdf
    identifier = uid()
    goals = Goals(store)
    result = goals.save(identifier, data, anchor=ANCHOR, request=prompt or title, language="en", check_in=check_in)
    if pdf:
        goals.set_pdf_format(identifier, result["revision"], pdf)
    return identifier


def recording(store, moment, body):
    key, stamp = uid(), moment.astimezone(UTC).isoformat(timespec="milliseconds")
    store.save_recording(key, "iphone", stamp, 30, "ambient", False, "en", b"synthetic", zone=ZONE)
    with store.connect() as db:
        db.execute("UPDATE recordings SET state='ready',transcript=? WHERE id=?", (body, key))
        store.add_memory(db, key, stamp, "recording", "iphone", body)
    return key


def exchange(store, when, question, answer):
    key = uid()
    with store.connect() as db:
        for prefix, kind, value in (("q-", "question", question), ("a-", "answer", answer)):
            store.add_memory(db, prefix + key, when.astimezone(UTC).isoformat(), kind, "mac", value)


def seed(convo, case):
    store = convo.store
    files = PersonalFiles(store.root)
    for key, names in {
        "parcel-complete": ["Collect transit pass", "Collect library card"],
        "goals-ambiguity": ["Engineering job watch", "Design job watch"],
        "goals-pause": ["Orchid report"], "goals-pdf-format": ["Greenhouse report"],
        "agent-quote": ["Collect pickup"],
    }.items():
        if case == key:
            for name in names:
                goal(store, name, hour=8 if case == "goals-pdf-format" else 9,
                     watch="gmail" if case == "goals-ambiguity" else None)
    if case in {"goals-disabled", "workspace-ideas"}:
        update(store, "goals", False)
    if case == "clock-ambiguous":
        for label in ("Studio", "Ferry"):
            ClockAlerts(store).create(uid(), "alarm", label, ZONE, lambda _: TOMORROW, anchor=ANCHOR)
    for key, (name, fact) in {
        "memory-focus": ("now", "Current focus: label the amber slides"),
        "memory-age": ("memory", "My date of birth is December 9, 2000."),
        "privacy-isolation": ("memory", "My favorite tea is hojicha."),
        "privacy-public-query": ("memory", "My private reference code is VIOLET-42."),
        "workspace-ideas": ("memory", "My ongoing project is the amber lens catalog."),
    }.items():
        if key == case:
            files.append(name, fact, heading="## Owner notes")
    if case == "privacy-standard":
        chat_settings.update(store.privacy, "web", True)
    if case == "memory-bilingual":
        active = ActiveMemory(store)
        for key, value in (("Bisiklet", "Bisikletimin adı Mercan."), ("Tea", "I enjoy hojicha."),
                           ("Studio", "My lamp is blue."), ("Meeting", "The lab opens at 10.")):
            active.upsert(key, value, sync_markdown=False)
    yesterday = ANCHOR - timedelta(days=1)
    if case in {"archive-date", "archive-daybook", "archive-recordings", "archive-scheduled", "workspace-briefing"}:
        first = recording(store, yesterday.replace(hour=10, minute=15), "We agreed to set aside 240 dollars for the amber lens.")
        recording(store, ANCHOR.replace(hour=9), "We agreed to set aside 90 dollars for the picture frame.")
        convo.day = DayContext.parse(yesterday.date().isoformat(), ZONE, first)
    if case == "archive-questions":
        exchange(store, yesterday, "Which lens fits Cedar?", "The short lens.")
        exchange(store, yesterday + timedelta(minutes=1), "What room is the lab in?", "C14.")
    if case in {"archive-old-chat", "context-budget"}:
        exchange(store, yesterday, "What should we name the canoe?", "We picked Sable.")
        for i in range(20):
            question, answer = f"Which room was guess {i}?", "The old guess was A7. " * 32
            exchange(store, yesterday + timedelta(minutes=i+1), question, answer)
            if case == "context-budget":
                convo.history.remember("mac", "open", uid(), question, {"engine": "local_model", "text": answer})
        if case == "context-budget":
            convo.dialogue.local_context = 4096
    if case in {"skill-approved", "skill-unapproved"}:
        manager = SkillsManager(store)
        skill = manager.propose("tray_total", "Multiply trays by slides per tray.",
                                'import json, os\nx=json.loads(os.environ["NEX_SKILL_INPUT"])\nprint(x["trays"] * x["per_tray"])',
                                parameters={"type": "object", "properties": {k: {"type": "integer"} for k in ("trays", "per_tray")}})
        if case == "skill-approved":
            manager.approve(skill["id"])
