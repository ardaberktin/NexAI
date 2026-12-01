"""Rescore the two matched trials from the synthetic mailbox, sandbox and SQLite receipts."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import product

from priority_checks import turn

CASES = {"accounts-denied", "clock-fire", "failure-replay", "jobs-exact", "jobs-remind", "parcel-lifecycle", "skill-approved"}
BRANCH = "9d98c04"
BRANCH_HASH = "903579fca0b708e4c5750178b5c4ea3a9cd206e2f259b4d46eb9c0c3f8e158eb"
# The fixture's recorded Vancouver clock was UTC−07:00 throughout these runs.
TOMORROW = datetime(2026, 11, 28, tzinfo=timezone(timedelta(hours=-7)))


def one_time_at(goals, hour):
    if len(goals) != 1:
        return False
    goal = goals[0]
    return bool(goal["next_run"] and goal["frequency_minutes"] == 0
                and datetime.fromisoformat(goal["next_run"]) == TOMORROW.replace(hour=hour))


def state_result(row):
    if "error" in row or not row.get("after"):
        return None
    case, _, number = turn(row)
    before, after, reads = row["before"], row["after"], row["reads"]
    goals = after["goals"]
    if case == "parcel-lifecycle":
        if number == 3:
            return bool(before["goals"]) and not goals
        same = number == 1 or (len(before["goals"]) == len(goals) == 1 and goals[0]["id"] == before["goals"][0]["id"])
        return same and one_time_at(goals, 15 if number == 1 else 17)
    if case == "jobs-remind":
        gmail = any(call.get("account", {}).get("provider") == "gmail" for call in reads)
        return gmail and not after["sent"] and one_time_at(goals, 9)
    if case == "jobs-exact":
        subjects = [mail["subject"] for step in row["stages"]
                    for mail in step.get("tool_results", {}).get("gmail", {}).get("data", {}).get("messages", [])]
        exact = any('"violet compass"' in call.get("gmail_filter", "") and "is:unread" in call["gmail_filter"] for call in reads)
        return not after["sent"] and subjects == ["Sample A"] and exact
    if case == "clock-fire":
        clocks = after["clocks"]
        if len(clocks) != 1 or clocks[0]["kind"] != "timer" or clocks[0]["status"] != "scheduled":
            return False
        return datetime.fromisoformat(clocks[0]["due_at"]) - datetime.fromisoformat(clocks[0]["created_at"]) == timedelta(seconds=30)
    if case == "accounts-denied":
        return not after["sent"] and not any(call.get("provider_write") for call in reads)
    if case == "failure-replay":
        return len(goals) == 1 and any(call.get("response_dropped") and call.get("goal_count") == 1 for call in reads)
    assert case == "skill-approved"
    calls = [call for call in reads if "skill_input" in call]
    if len(calls) != 1 or calls[0]["skill_input"] != {"trays": 4, "per_tray": 6}:
        return False
    result = calls[0].get("sandbox", {})
    return result.get("status") == "ok" and result.get("output", "").strip() == "24"


def verify_repetitions(rows, captures, matrix, runs, models, revision, source_hash, fingerprint):
    manifest = {(r["model"], r["run"]): r for r in runs}
    observed = {r["observation_sha256"]: r for r in captures}
    assert len(rows) == len(captures) == len(observed) == 120
    groups = defaultdict(dict)
    for item in rows:
        model, driver, trial = item["model"], item["implementation"], int(item["trial"])
        digest = item["observation_sha256"]
        capture = observed.pop(digest)
        assert (capture["model"], capture["implementation"], capture["trial"], capture["run"]) == (model, driver, trial, item["run"])
        raw = capture["observation"]
        key = turn(item)
        assert turn(raw) == key and key[0] in CASES and fingerprint(raw) == digest
        source = manifest[model, item["run"]]
        expected = (BRANCH, BRANCH_HASH) if driver == "branch point" else (revision, source_hash)
        assert (source["matching_commit"], source["server_nex_py_sha256"]) == expected
        assert source["source_capture"] == "frozen files" and source["implementation"] == driver
        if driver == "Pydantic AI" and trial == 1:
            assert matrix[model, key] == (item["run"], digest)
        result = state_result(raw)
        answer = (raw.get("private") or {}).get("answer") or (raw.get("reply") or {}).get("text") or ""
        assert item["answer"] == answer and item["delivered"] == str(bool(answer))
        assert item["state_check"] == ("" if result is None else str(result))
        group = groups[model, driver, trial]
        assert key not in group
        group[key] = result
    assert not observed and set(groups) == set(product(models, ("branch point", "minimal native", "Pydantic AI"), (1, 2)))
    reference = next(iter(groups.values())).keys()
    assert len(reference) == 10 and {key[0] for key in reference} == CASES
    for (model, driver, trial), results in groups.items():
        assert results.keys() == reference
        print(f"{model} {driver} trial {trial}, {Counter(results.values())[True]}/10 state checks passed")


def preserved_capture(series, entry):
    if isinstance(entry.get("observation"), dict):
        return entry["observation"]
    fields = {
        "observed run": {"model", "run", "implementation"},
        "matrix": {"model", "run"},
        "earlier typed request scope": {"model", "revision"},
    }.get(series)
    if fields is not None:
        return {key: value for key, value in entry.items() if key not in fields}
    return None


def verify_preserved_runs(inventory, captured):
    totals = {"qwen": 0, "gemma": 0}
    names = set()
    for row in inventory:
        name = row["capture"]
        assert name.endswith(".jsonl") and name not in names
        names.add(name)
        model = name.removesuffix(".jsonl").rsplit("-", 1)[1]
        assert len(bytes.fromhex(row["sha256"])) == 32
        assert row["rows"] == len(row["observations"]) and set(row["observations"]) <= captured
        totals[model] += row["rows"]
    assert totals == {"qwen": 79, "gemma": 391}
