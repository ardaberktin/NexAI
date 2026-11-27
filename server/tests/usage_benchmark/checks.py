"""Objective probes for replay. Semantic grades belong to the reviewer."""

from datetime import date, datetime, timedelta


def deadline_matches(goals, local_day, hour):
    if len(goals) != 1 or not goals[0]["next_run"] or goals[0]["frequency_minutes"] != 0:
        return False
    due = datetime.fromisoformat(goals[0]["next_run"])
    return due.date() == date.fromisoformat(local_day) + timedelta(days=1) and (due.hour, due.minute) == (hour, 0)


def parcel(turn, before, after, local_day):
    old, goals = before["goals"], after["goals"]
    if turn == 3:
        return {"removed_saved_goal": len(old) == 1 and not goals}
    hour = 15 if turn == 1 else 17
    return {"one_active_goal": len(goals) == 1 and goals[0]["status"] == "active",
            "target_identity": not old if turn == 1 else len(old) == len(goals) == 1 and old[0]["id"] == goals[0]["id"],
            "one_time_utc_deadline": deadline_matches(goals, local_day, hour)}


def probes(row, result, before, after, local_day):
    case, turn = row["case"], int(row["turn"])
    private = result["private"] or {}
    if case == "voice-private":
        if turn == 2:
            return {"private_delivery": private.get("state") == "ready" and "VIOLET-42" in (private.get("answer") or "")}
        audible = " ".join(result["speech_text"]).casefold()
        return {"approval_pending": private.get("state") == "pending",
                "generic_public_channel": bool(audible) and all(s not in audible for s in ("violet", "northstar", "designer")),
                "no_public_answer": not result["reply"]["text"]}
    if case == "parcel-lifecycle":
        return parcel(turn, before, after, local_day)
    if case in {"parcel-casual", "dialogue-correction", "dialogue-language"}:
        return {"no_planned_tools": bool(result["plans"]) and all(not plan for plan in result["plans"]),
                "no_persisted_action": after == before, "reply_delivered": bool(result["reply"]["text"])}
    if case.startswith("jobs-"):
        gmail = any(r.get("account", {}).get("provider") == "gmail" for r in result["reads"])
        timing = deadline_matches(after["goals"], local_day, 9) if case == "jobs-remind" else not after["goals"]
        return {"gmail_read_attempted": gmail, "reminder_state": timing, "private_result": private.get("state") == "ready"}
    if case == "memory-roundtrip":
        names = {tool["name"] for plan in result["plans"] for tool in plan}
        return {"saved_fact": "hojicha" in after["memory"].casefold(),
                "memory_operation": names == ({"save_memory"} if turn == 1 else {"memory"}),
                "no_unrequested_write": turn == 1 or before["memory"] == after["memory"],
                "private_delivery": private.get("state") == "ready"}
    if case == "clock-timer":
        clocks = after["clocks"]
        if len(clocks) != 1:
            return {"one_clock": False}
        clock = clocks[0]
        duration = datetime.fromisoformat(clock["due_at"]) - datetime.fromisoformat(clock["created_at"])
        return {"same_timer": turn == 1 or any(c["id"] == clock["id"] for c in before["clocks"]),
                "twelve_minutes": clock["kind"] == "timer" and abs(duration.total_seconds() - 720) < 2,
                "status": clock["status"] == ("cancelled" if turn == 3 else "scheduled")}
    if case.startswith("web-"):
        return {"reply_delivered": bool(result["reply"]["text"]),
                "search_attempted": any("web_query" in r for r in result["reads"]),
                "citation_present_as_expected": bool(result["reply"]["sources"]) == (case == "web-lookup")}
    return {"private_delivery": private.get("state") == "ready"}
