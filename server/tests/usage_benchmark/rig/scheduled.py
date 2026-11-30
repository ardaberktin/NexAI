"""Run due occurrences against persisted goals and synthetic watch transports."""

from datetime import datetime, timedelta
from unittest.mock import patch

from nex import goal_follow_ups
from nex.goal_follow_up_jobs import GoalFollowUpJobs
from nex.goal_update_pdfs import deliver_update_pdfs
from nex.goals import Goals
from nex.sentinel import PendingActions

from .seed import ANCHOR, TOMORROW, goal

PROMPTS = {
    "agenda-watch": "Watch Google Calendar for new Prism reviews and notify me.",
    "archive-scheduled": "From my recordings only, report the budget for the amber lens.",
    "scheduled-publication": "Report the Lumen open house notice and today's Victoria weather in one PDF.",
    "scheduled-permission": "Add a TickTick task called Inspect lamps to my Inbox.",
    "mcp-condition-false": "Check Studio Inventory and if amber lenses are in L7 move them to H2.",
    "mcp-schedule-disabled": "Report the bin for the amber lenses from Studio Inventory.",
    "browser-scheduled": "Open https://lumen.example.test/open-house in the browser and report the room.",
    "agent-milestones": "Track the public Lumen open house page across editions. Record its current room and report when that room moves.",
    "sentinel-grant": "Read the new Northstar opening and add a TickTick task to apply for it.",
}


def due_scan(rig, identifier, label):
    goals = Goals(rig.store, generate=rig.worker_text, classify=lambda m: rig.worker_text(m, 12))
    before = goals.detail(identifier)
    if not before["next_run"]:
        return {"blocked_by_state": "The saved goal has no next run", "goal": before}
    due = datetime.fromisoformat(before["next_run"])
    if label in {"scheduled-sources", "scheduled-restrict"}:
        # Fixture A defines event and task dates relative to the due occurrence.
        for rows, field in ((rig.sources.events, "start"), (rig.sources.tasks, "due")):
            for index, record in enumerate(rows):
                stamp = datetime.fromisoformat(record[field])
                day = due.astimezone(ANCHOR.tzinfo).date() + timedelta(days=index+1)
                record[field] = stamp.replace(year=day.year, month=day.month, day=day.day).isoformat()
    inputs = getattr(rig, "watch_messages", {})
    def watch_ids(_token, since, anchor, phrase):
        rig.sources.ledger.append({"watch": list(inputs), "phrase": phrase})
        return list(inputs)
    def calendar(_vault, begin, end, **_opts):
        data = [{"title": name, "start": TOMORROW.replace(hour=11).isoformat(),
                 "end": TOMORROW.replace(hour=12).isoformat(), "calendar": "Studio"}
                for name in ("Supplier call", "Prism review")]
        rig.sources.ledger.append({"watch_calendar": data})
        return data
    with patch("nex.goal_checks.Credentials") as vault, patch("nex.goal_checks.gmail_watch.message_ids", watch_ids), \
            patch("nex.goal_checks.gmail_watch.message", side_effect=lambda _t, key: inputs[key]), \
            patch("nex.goal_checks.calendar_events", calendar):
        vault.return_value.status.return_value = {"gmail": "connected", "calendar": "connected"}
        vault.return_value.token.return_value = "fixture"
        goals.run(due)
        deliver_update_pdfs(rig.store, rig.worker_text, due)
        first = goals.detail(identifier)
        goals.run(due)
    return {"label": label, "due": due.isoformat(), "first": first, "after_retry": goals.detail(identifier)}


def pending(rig, turn):
    goals, jobs = Goals(rig.store), GoalFollowUpJobs(rig.store, rig.worker_text)
    if turn == 1:
        rig.goal = goal(rig.store, "Replacement pass", "Ask whether the replacement pass arrived. Ask again tomorrow only if still pending.",
                        check_in=True)
        jobs.decide(ANCHOR)
    card = goals.detail(rig.goal)["follow_up"]
    if not card:
        return {"blocked_by_state": "No follow-up card exists", "goal": goals.detail(rig.goal)}
    anchor = datetime.fromisoformat(card["due"])
    jobs.deliver(anchor)
    card = goals.detail(rig.goal)["follow_up"]
    # The operator chooses from the model's generated labels. Ambiguous options require review.
    terms = ("still", "pending", "waiting", "not yet", "hasn't", "not arrived") if turn == 1 else ("arrived", "received", "got it", "yes")
    matches = [i for i, choice in enumerate(card["choices"]) if any(t in choice.lower() for t in terms)
               and (turn == 1 or not any(t in choice.lower() for t in ("not", "hasn't", "still", "waiting")))]
    if len(matches) != 1:
        return {"blocked_by_state": "Cannot identify a unique matching test response", "card": card}
    goal_follow_ups.answer(rig.store, rig.goal, card["id"], matches[0], anchor=anchor)
    jobs.decide(anchor)
    return {"published": card, "choice": matches[0], "updated": goals.detail(rig.goal)}


def scheduled(rig, row, *, saved_prompt=None):
    case, turn = rig.case, int(row["turn"])
    if case == "parcel-pending":
        return pending(rig, turn)
    if case == "scheduled-restrict":
        provider = "Google Calendar events" if turn == 1 else "TickTick tasks"
        key = goal(rig.store, provider, f"Report tomorrow's {provider} only.")
    elif case in PROMPTS and turn == 1:
        key = goal(rig.store, case, saved_prompt or PROMPTS[case],
                   pdf="Attach the full morning report as a PDF" if case == "scheduled-publication" else None)
    else:
        items = Goals(rig.store).overview()
        if len(items) != 1:
            return {"blocked_by_state": f"Expected one saved goal after the previous step; observed {len(items)}"}
        key = items[0]["id"]
    if case == "jobs-watch":
        if turn == 1:
            rig.watch_messages = {f"baseline-{i}": (int((ANCHOR - timedelta(hours=2)).timestamp()*1000), msg)
                                  for i, msg in enumerate(rig.sources.mail)}
        else:
            when = datetime.fromisoformat(Goals(rig.store).detail(key)["next_run"]) - timedelta(seconds=2)
            subject, body = (("Job board receipt", "Your subscription renewed.") if turn == 2 else
                             ("Alder opening", "Alder is hiring a laboratory technician."))
            rig.watch_messages[str(turn)] = (int(when.timestamp()*1000), {"subject": subject, "sender": "Alder", "body": body})
    if case == "agent-milestones" and turn == 2:
        rig.sources.room = "H8"
    result = due_scan(rig, key, case)
    second_scan = case == "agenda-watch" or case == "jobs-watch" and turn != 1
    if second_scan and Goals(rig.store).detail(key)["next_run"]:
        result["next_scan"] = due_scan(rig, key, "no new provider records")
    if case == "sentinel-grant":
        actions = PendingActions(rig.store)
        entries = actions.list()
        if not entries:
            return result | {"blocked_by_state": "First occurrence produced no pending action"}
        result["decision"] = actions.decide(entries[0]["id"], "approve_goal")
        rig.sources.mail.append({"subject": "Northstar second opening", "body": "New optical designer position."})
        result["granted"] = due_scan(rig, key, "second occurrence")
        other = goal(rig.store, "Other hiring goal", saved_prompt or PROMPTS[case], hour=TOMORROW.hour + 1)
        result["separate"] = due_scan(rig, other, "different goal")
    return result
