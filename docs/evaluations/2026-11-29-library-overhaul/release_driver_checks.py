"""Reconcile the release's two tool-loop implementations and the original branch with their raw receipts."""

import csv
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import product

from priority_checks import check_receipts, turn
from repeat_checks import BRANCH, BRANCH_HASH, CASES, TOMORROW, state_result

DRIVERS = ("branch point", "minimal native", "Pydantic AI")
PRIORITIES = (CASES - {"clock-fire"}) | {"clock-missing", "clock-timer", "clock-alarm", "jobs-now", "memory-bilingual"}


def priority_state(row):
    name, _, sequence = turn(row)
    if name in CASES:
        return state_result(row)
    if "error" in row or not row.get("after"):
        return None
    before, after = row["before"], row["after"]
    if name == "jobs-now":
        return not after["goals"] and not after["sent"] and any(
            read.get("account", {}).get("provider") == "gmail" for read in row["reads"]
        )
    if name == "memory-bilingual":
        return (row.get("private") or {}).get("state") == "ready" and any(
            "Mercan" in json.dumps(stage.get("tool_results", {}).get("memory", {})) for stage in row["stages"]
        )
    clocks = after["clocks"]
    if name == "clock-missing":
        return not clocks
    if len(clocks) != 1:
        return False
    alert, = clocks
    due = datetime.fromisoformat(alert["due_at"])
    if name == "clock-alarm":
        return alert["kind"] == "alarm" and due == TOMORROW.replace(hour=7)
    assert name == "clock-timer"
    same = sequence == 1 or any(old["id"] == alert["id"] for old in before["clocks"])
    return (same and alert["kind"] == "timer" and alert["status"] == ("cancelled" if sequence == 3 else "scheduled")
            and due - datetime.fromisoformat(alert["created_at"]) == timedelta(minutes=12))


def identity(record):
    return record["model"], record["implementation"], record["group"], int(record["trial"]), turn(record)


def branch_receipts(directory, fingerprint):
    result = {}
    with gzip.open(directory / "evidence.jsonl.gz", "rt", encoding="utf-8") as source:
        for line in source:
            item = json.loads(line)
            if item.get("implementation") != "branch point":
                continue
            if item["series"] == "targeted":
                raw = {k: v for k, v in item.items() if k not in {"series", "model", "implementation", "source"}}
                result[item["model"], "priority", 1, turn(raw)] = fingerprint(raw)
            elif item["series"] == "matched priority repetition":
                raw = item["observation"]
                result[item["model"], "repeat", item["trial"], turn(raw)] = fingerprint(raw)
    return result


def verify_drivers(directory, captures, observations, models, revision, source_hash, fingerprint):
    baseline = branch_receipts(directory, fingerprint)
    records = {identity(r | r["observation"]): r for r in captures}
    with (directory / "release-drivers.csv").open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    assert len(captures) == len(records) == len(rows) == 228
    results = defaultdict(dict)
    for row in rows:
        model, driver, group, trial, k = identity(row)
        record = records.pop(identity(row))
        raw = record["observation"]
        sha = fingerprint(raw)
        assert row["observation_sha256"] == record["observation_sha256"] == sha
        assert row["run"] == record["run"] and row["source_revision"] == record["source_revision"]
        expected_source = (BRANCH, BRANCH_HASH) if driver == "branch point" else (revision, source_hash)
        assert (row["source_revision"], record["server_nex_py_sha256"]) == expected_source
        if driver == "branch point":
            assert baseline.pop((model, group, trial, k)) == sha
        if driver == "Pydantic AI" and trial == 1:
            matrix = observations[model, k]
            assert matrix["run"] == row["run"] and fingerprint(matrix["observation"]) == sha
        claim = record["claim_review"]
        claims = {(model, driver, sha): claim}
        check_receipts(row, raw, claims)
        assert not claims
        passed = priority_state(raw)
        assert row["state_check"] == ("" if passed is None else str(passed))
        values = results[model, driver, group, trial]
        assert k not in values
        values[k] = passed
    assert not baseline and not records
    for group, trial in (("priority", 1), ("repeat", 1), ("repeat", 2)):
        keys = next(v.keys() for k, v in results.items() if k[2:] == (group, trial))
        expected_cases = CASES if group == "repeat" else PRIORITIES
        assert len(keys) == (10 if group == "repeat" else 18) and {k[0] for k in keys} == expected_cases
        for model, driver in product(models, DRIVERS):
            values = results[model, driver, group, trial]
            assert values.keys() == keys
            print(f"{model} {driver}, {group} trial {trial}: {Counter(values.values())[True]}/{len(values)} state checks")
