"""Drive workspace features and matrix rows with operator actions."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

from nex.daybook import Daybook, DayContext
from nex.daybook_briefing import Briefings
from nex.feed import Feed
from nex.personal_files import PersonalFiles
from nex.personal_learning import PersonalLearning, enqueue_context
from nex.sentinel import PendingActions
from nex.workspace_ideas import WorkspaceIdeas

from .providers import PAGE
from .scheduled import scheduled
from .seed import ANCHOR, ZONE, recording, uid


def activities(rig):
    for name, category, hour in (("A conversation about prints", "conversation", 10), ("Music playing", "music", 16)):
        when = (ANCHOR - timedelta(days=1)).replace(hour=hour, minute=15 if hour == 10 else 0)
        key = recording(rig.store, when, name)
        with rig.store.connect() as db:
            db.execute("UPDATE activity_clips SET category=?,basis='sound',detail=?,title=?,due=NULL WHERE recording_id=?",
                       (category, name, name, key))


def feed(rig):
    source = Feed(rig.store)
    data = {"revision": source.overview(ZONE, anchor=ANCHOR)["settings"]["revision"], "zone": ZONE, "hour": 8, "minute": 0, "prompt": "Astronomy and the Lumen open house"}
    source.update(data, refresh_now=True, anchor=ANCHOR)
    stories = [{"id": str(n) * 24, "topic": topic, "title": title, "url": url, "source": "Studio",
                "published": when.isoformat(), "summary": title}
               for n, (topic, title, url, when) in enumerate([
                   ("Science", "Astronomy at the Lumen open house", PAGE.url, ANCHOR),
                   ("Sports", "Club practice", "https://lumen.example.test/sport", ANCHOR - timedelta(days=1))])]
    with patch("nex.feed.collect", return_value=stories):
        source.run(rig.worker_text, anchor=ANCHOR)
    edition = source.overview(ZONE, anchor=ANCHOR)
    if any(s["id"] == "0" * 24 for s in edition["stories"]):
        source.save("0" * 24, True)
    return Feed(rig.store).overview(ZONE, anchor=ANCHOR)


async def workspace(rig):
    async def generate(messages, tokens):
        return await rig.dialogue.complete(rig.dialogue.local, messages, tokens, temperature=0)
    if rig.case == "workspace-ideas":
        manager = WorkspaceIdeas(rig.store)
        manager.enqueue()
        await asyncio.to_thread(manager.run, rig.worker_text)
        return manager.overview()
    if rig.case == "workspace-learning":
        with rig.store.connect() as db:
            enqueue_context(db, uid(), "dialogue", "My ongoing project is the amber lens catalog.", ANCHOR.isoformat())
        saved = await PersonalLearning(rig.store, PersonalFiles(rig.store.root), generate).update()
        return {"updated": saved}
    if rig.case == "workspace-feed":
        return await asyncio.to_thread(feed, rig)
    worker = Briefings(rig.store, generate)
    worker.discover()
    day = DayContext.parse((ANCHOR - timedelta(days=1)).date().isoformat(), ZONE)
    with rig.store.connect() as db:
        report = db.execute("SELECT day,zone,version FROM daybook_reports WHERE day=? AND zone=?", (day.day, day.zone)).fetchone()
    records, observations = worker.inputs(day)
    result = await worker.build(records, observations)
    worker.finish(report, result)
    return {"briefing": Daybook(rig.store).overview(day)["briefing"], "source_ids": [r["id"] for r in records]}


async def perform(rig, row):
    if rig.case == "archive-activities" and row["turn"] == "1":
        activities(rig)
    if row["prompt"]:
        reply = await rig.interact(row)
        if rig.case == "jobs-watch":
            rig.sources.ledger.append({"baseline": await asyncio.to_thread(scheduled, rig, row)})
        return reply
    if rig.case.startswith("sentinel-") and rig.case != "sentinel-grant":
        manager = PendingActions(rig.store)
        if rig.case == "sentinel-approve":
            await asyncio.to_thread(rig.chat, uid(), "Read the Northstar opening and add a TickTick task to apply for it.")
        entries = manager.list()
        if not entries:
            result = {"blocked_by_state": "No pending action was produced"}
        else:
            choice = "deny" if rig.case == "sentinel-deny" else "approve_once"
            result = {"decision": manager.decide(entries[0]["id"], choice), "retry": manager.decide(entries[0]["id"], choice)}
    elif row["surface"] == "workspace":
        result = await workspace(rig)
    else:
        result = await asyncio.to_thread(scheduled, rig, row)
    return None, {"operator_result": result}, []
