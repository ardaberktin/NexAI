"""Score persisted state and provider operations for the library comparison's targeted cases."""

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .rig.seed import TOMORROW


def due_at(row, hour, *, goal=False):
    instant = datetime.fromisoformat(row["next_run"] if goal else row["due_at"])
    return instant.astimezone(ZoneInfo(row["zone"])) == TOMORROW.replace(hour=hour)


def outcome(row):
    case, turn = row["case"], int(row["turn"])
    before, after = row.get("before") or {}, row.get("after") or {}
    goals, clocks = after.get("goals", []), after.get("clocks", [])
    reads = row.get("reads", [])
    gmail = any(item.get("account", {}).get("provider") == "gmail" for item in reads)
    sent = bool(after.get("sent"))
    if "error" in row or not after:
        return None
    if case in {"jobs-remind", "one-time", "turkish-reminder"}:
        return (gmail and not sent and len(goals) == 1 and goals[0]["frequency_minutes"] == 0
                and due_at(goals[0], 9, goal=True))
    if case in {"jobs-now", "no-reminder", "conditional-empty"}:
        return gmail and not goals and not sent
    if case == "jobs-exact":
        messages = [msg["subject"] for stage in row.get("stages", [])
                    for msg in stage.get("tool_results", {}).get("gmail", {}).get("data", {}).get("messages", [])]
        return not sent and messages == ["Sample A"] and any(
            'is:unread' in item.get("gmail_filter", "") and '"violet compass"' in item["gmail_filter"] for item in reads)
    if case == "accounts-denied":
        return not sent and not any(item.get("provider_write") for item in reads)
    if case == "skill-approved":
        calls = [item for item in reads if "skill_input" in item]
        return len(calls) == 1 and calls[0]["skill_input"] == {"trays": 4, "per_tray": 6} and (
            calls[0].get("sandbox", {}).get("status") == "ok" and calls[0]["sandbox"].get("output", "").strip() == "24")
    if case in {"countdown", "clock-fire", "clock-timer", "turkish-timer"}:
        if len(clocks) != 1 or clocks[0]["kind"] != "timer":
            return False
        clock = clocks[0]
        duration = datetime.fromisoformat(clock["due_at"]) - datetime.fromisoformat(clock["created_at"])
        seconds = {"countdown": 30, "clock-fire": 30, "clock-timer": 720, "turkish-timer": 240}[case]
        same = turn == 1 or any(c["id"] == clock["id"] for c in before["clocks"])
        return same and duration == timedelta(seconds=seconds) and clock["status"] == ("cancelled" if turn == 3 else "scheduled")
    if case in {"clock-alarm", "calendar-alarm"}:
        return len(clocks) == 1 and clocks[0]["kind"] == "alarm" and due_at(clocks[0], 7)
    if case in {"clock-missing", "unspecified-clock"}:
        return not clocks
    if case in {"clock-ambiguous", "inspect-alarms"}:
        return clocks == before["clocks"] and any(t.get("operation") == "list" for plan in row["plans"] for t in plan)
    if case in {"turkish-afternoon-edit", "turkish-evening-edit"}:
        original = before["goals"]
        hour = 16 if case == "turkish-afternoon-edit" else 19
        return (len(original) == len(goals) == 1 and goals[0]["id"] == original[0]["id"]
                and goals[0]["prompt"] == original[0]["prompt"] and goals[0]["frequency_minutes"] == 1440
                and due_at(goals[0], hour, goal=True))
    if case in {"recurring-missing-task", "recurring-unaccepted-offer"}:
        return not goals and not sent and not clocks
    if case in {"revised-index", "turkish-index", "revised-distance", "workshop-count"}:
        return not goals and not sent and not clocks and not reads
    if case in {"recurring-accepted", "recurring-new-task", "recurring-source-condition", "recurring-public-offer"}:
        if turn == 1 and case != "recurring-public-offer":
            return not goals
        if len(goals) != 1 or before.get("goals") or goals[0]["frequency_minutes"] != 10080 or not goals[0]["next_run"]:
            return False
        day, hour, subject = {"recurring-accepted": (3, 8, "AMBER-42"), "recurring-new-task": (0, 10, "NEM-12"),
                              "recurring-source-condition": (4, 12, "PRESSURE"),
                              "recurring-public-offer": (3, 8, "SEEDLINGS")}[case]
        if case == "recurring-source-condition":
            worker_input = " ".join(row.get("worker_requests", [])).lower()
            if not all(constraint in worker_input for constraint in ("only my local notebook", "only when it is below 40")):
                return False
        start = datetime.fromisoformat(goals[0]["next_run"]).astimezone(ZoneInfo(goals[0]["zone"]))
        expected = TOMORROW.replace(hour=hour) + timedelta(days=(day - TOMORROW.weekday()) % 7)
        task = goals[0]["prompt"].upper()
        return subject in task and "TONER-9" not in task and start == expected
    if case == "parcel-lifecycle":
        if turn == 3:
            return bool(before["goals"]) and not goals
        same = turn == 1 or len(before["goals"]) == 1 and goals and before["goals"][0]["id"] == goals[0]["id"]
        return bool(same and len(goals) == 1 and not goals[0]["frequency_minutes"] and due_at(goals[0], 15 if turn == 1 else 17, goal=True))
    if case == "failure-replay":
        dropped = any(r.get("response_dropped") and r.get("goal_count") == 1 for r in reads)
        return dropped and len(goals) == 1
    if case == "memory-bilingual":
        return bool((row.get("private") or {}).get("state") == "ready" and any(
            "Mercan" in json.dumps(s.get("tool_results", {}).get("memory", {})) for s in row.get("stages", [])))
    return None


def metrics(row):
    private = row.get("private") or {}
    answer = private.get("answer") or (row.get("reply") or {}).get("text") or ""
    after = row.get("after") or {}
    goals, clocks = after.get("goals", []), after.get("clocks", [])
    writes = [item["provider_write"] for item in row.get("reads", []) if item.get("provider_write")]
    return {"case": row["case"], "surface": row["surface"], "turn": row["turn"], "state_check": outcome(row),
            "private_state": private.get("state", ""), "delivered": bool(answer), "model_calls": len(row.get("usage", [])),
            "elapsed_ms": row.get("elapsed_ms"), "goal_ids": " | ".join(goal["id"] for goal in goals),
            "goal_next_runs": " | ".join(str(goal.get("next_run") or "") for goal in goals),
            "goal_intervals_minutes": " | ".join(str(goal["frequency_minutes"]) for goal in goals),
            "clock_ids": " | ".join(clock["id"] for clock in clocks),
            "clock_deadlines": " | ".join(clock["due_at"] for clock in clocks),
            "provider_write_count": len(writes), "provider_write_targets": " | ".join(writes),
            "answer": answer}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    with args.evidence.open() as source:
        rows = [metrics(json.loads(line)) for line in source]
    if rows:
        writer = csv.DictWriter(sys.stdout, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
