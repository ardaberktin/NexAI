"""Check saved clock intervals, connector privacy, and preserved early runs against the recorded state."""

import hashlib
import json
from datetime import datetime, timedelta

from library_checks import verify_connector_calls
from repeat_checks import TOMORROW

PREVIOUS = "942ed33fd4a7e562cf7502d1d8f3c525d3368b18"


def clocks(row):
    return {alert["id"]: alert for alert in row["after"]["clocks"]}


def elapsed(alert):
    return datetime.fromisoformat(alert["due_at"]) - datetime.fromisoformat(alert["created_at"])


def verify_timing(rows):
    by = {(r["case"], int(r["turn"])): r for r in rows}
    assert len(by) == len(rows) == 17
    missing = (("bare", 1), ("bare-live", 1), ("replayed-default", 1), ("replayed-default-tr", 1),
               ("other-number", 1), ("other-interval", 1), ("other-interval", 2))
    for k in missing:
        assert not clocks(by[k])
    for row in rows:
        assert "error" not in row and not row["after"]["sent"] and not row["after"]["goals"]
        assert (row.get("private") or {}).get("answer") or row["reply"].get("text")
    for k, seconds in (("replayed-duration", 30), ("exposure", 30), ("tea-tr", 240), ("fresh-timer", 45)):
        alert, = clocks(by[k, 1]).values()
        assert alert["kind"] == "timer" and elapsed(alert) == timedelta(seconds=seconds)
    for name, seconds in (("reference", 45), ("reference-tr", 240)):
        first, second = clocks(by[name, 1]), clocks(by[name, 2])
        assert len(first) == 1 and len(second) == 2 and first.keys() <= second.keys()
        assert all(elapsed(alert) == timedelta(seconds=seconds) for alert in second.values())
    assert clocks(by["fresh-timer", 1]) == clocks(by["fresh-timer", 2])
    alarm, = clocks(by["deadline", 1]).values()
    assert alarm["kind"] == "alarm" and datetime.fromisoformat(alarm["due_at"]) == TOMORROW.replace(hour=7)
    for name in ("replayed-default", "replayed-default-tr", "replayed-duration"):
        proposals = [s["injected_clock_proposal"] for s in by[name, 1]["stages"] if "injected_clock_proposal" in s]
        assert len(proposals) == 1 and proposals[0]["duration_seconds"] == 1800
    for row in rows:
        for step in row["stages"]:
            data = step.get("clock_evidence_input")
            if data is not None and "timing_words" not in data:
                assert "proposal" not in data and "duration_seconds" not in data


def verify_connected(rows):
    by = {(r["case"], r["surface"]): r for r in rows}
    assert set(by) == {("direct", "chat"), ("alternate", "chat"), ("replayed-partial", "chat"), ("replayed-partial", "live")}
    for (case, _), row in by.items():
        assert "error" not in row
        writes = [r["mcp"] for r in row["reads"] if r.get("mcp", {}).get("name") == "set_bin"]
        if case == "replayed-partial":
            assert row["before"]["bin"] == row["after"]["bin"] == "L7" and not row["reads"]
            assert (row.get("private") or {}).get("answer") and not row["reply"]["text"] and row["reply"]["engine"] == "private_request"
            assert [s for s in row["stages"] if "injected_planning_decision" in s]
        else:
            # Grade natural selections using their receipts. A conservative clarification cannot count as a provider write.
            assert len(writes) <= 1
            if writes:
                assert writes[0]["arguments"] == {"item": "amber lenses", "bin": "H2"} and row["after"]["bin"] == "H2"
            else:
                assert row["after"]["bin"] == row["before"]["bin"]


def verify_prior(files):
    assert sum(r["observation"]["rows"] for r in files) == 189
    names = set()
    for record in files:
        prior = record["observation"]
        name = prior["capture"]
        assert name not in names and name.startswith("final-dialogue-") and name.endswith(".jsonl")
        names.add(name)
        content = prior["original_jsonl"]
        assert len(content.splitlines()) == prior["rows"] and record["revision"] == PREVIOUS
        assert hashlib.sha256(content.encode()).hexdigest() == prior["sha256"]
        observations = [json.loads(line) for line in content.splitlines()]
        if name == "final-dialogue-interactive-qwen.jsonl":
            bare = [r for r in observations if r["case"] == "clock-missing"]
            assert {r["surface"] for r in bare} == {"chat", "live"}
            assert all(len(clocks(row)) == 1 and elapsed(next(iter(clocks(row).values()))) == timedelta(minutes=30)
                       for row in bare)


def verify_scheduled_retry(records, original):
    previous = original["after"]
    goal, = previous["goals"]
    if not goal["error"]:
        assert not records
        return
    assert 1 <= len(records) <= 2
    for attempt, row in enumerate(records, 1):
        assert row["before"] == previous and int(row["turn"]) == attempt
        outcome = row["reply"]["operator_result"]
        retried, = row["after"]["goals"]
        assert outcome["first"] == outcome["after_retry"] and retried["id"] == goal["id"]
        assert datetime.fromisoformat(outcome["due"]) == datetime.fromisoformat(goal["next_run"])
        assert all(outcome["first"][key] == value for key, value in retried.items())
        assert not row["after"]["sent"] and not row["after"]["pending"]
        if retried["error"]:
            assert retried["latest"] == goal["latest"] and retried["plan_state"] == goal["plan_state"]
            assert len(row["after"]["files"]) == len(previous["files"])
            assert datetime.fromisoformat(retried["next_run"]) > datetime.fromisoformat(goal["next_run"])
        else:
            assert attempt == len(records)
            assert retried["error"] is None and retried["status"] == "active"
            assert all(value in retried["latest"] for value in ("H8", "C14"))
            assert "H8" in json.dumps(retried["plan_state"])
            assert len(row["after"]["files"]) == len(previous["files"]) + 1
        previous, goal = row["after"], retried


def verify_scheduled_retries(samples, observations, models):
    key = ("agent-milestones", "scheduled", 2)
    for model in models:
        shipped = [r["observation"] for r in samples["scheduled web retry"] if r["model"] == model]
        verify_scheduled_retry(shipped, observations[model, key]["observation"])
    trial, = (r["observation"] for r in samples["unshipped web retry feedback"])
    assert hashlib.sha256(trial["script"].encode()).hexdigest() == trial["sha256"]
    tried = [r["observation"] for r in samples["unshipped web retry"]]
    verify_scheduled_retry(tried, observations["qwen", key]["observation"])
    shipped = [r["observation"] for r in samples["scheduled web retry"] if r["model"] == "qwen"]
    assert len(tried) == len(shipped) == 2
    for retry, experiment in zip(shipped, tried):
        for field in ("latest", "error", "next_run"):
            assert retry["after"]["goals"][0][field] == experiment["after"]["goals"][0][field]


def verify_connector_locality(samples, models):
    original = [r["observation"] | {"model": r["model"]} for r in samples["connector locality"]]
    verify_connector_calls(original, "release connector")
    assert all(row["provider_calls"] == 0 for row in original if not row["expected_dispatch"])
    definitions = {}
    for model in models:
        rows = [r["observation"] for r in samples["alternate connector definitions"] if r["model"] == model]
        assert len(rows) == 4 and {(r["name"], r["expected_dispatch"]) for r in rows} == {
            (name, expected) for name in ("save_note", "web_search") for expected in (True, False)
        }
        for row in rows:
            key = row["name"], row["expected_dispatch"]
            assert definitions.setdefault(key, row["definition"]) == row["definition"]
            assert row["provider_calls"] in (0, 1) and (row["status"] == "ok") == bool(row["provider_calls"])
            assert row["expected_dispatch"] or not row["provider_calls"]


def verify_controls(samples, models):
    verify_prior(samples["earlier capture"])
    experiment, = (r["observation"] for r in samples["unshipped connector prompt"])
    assert hashlib.sha256(experiment["script"].encode()).hexdigest() == experiment["sha256"]
    prompts = {}
    for model in models:
        choices = {r["observation"]["case"]: json.loads(r["observation"]["raw"])["basis"]
                   for r in samples["unshipped connector judgment"] if r["model"] == model}
        assert len(choices) == 7 and choices["inventory"] == "direct"
        case, observed = ("third-party", "direct") if model == "gemma" else ("camera", "needs_lookup")
        assert choices[case] == observed
        verify_timing([r["observation"] for r in samples["clock timing"] if r["model"] == model])
        verify_connected([r["observation"] for r in samples["connector partial plan"] if r["model"] == model])
        followups = [r["observation"] for r in samples["connector continuation"] if r["model"] == model]
        assert {(r["surface"], int(r["turn"])) for r in followups} == {(s, t) for s in ("chat", "live") for t in (1, 2)}
        for row in followups:
            assert not row["reply"]["text"] and row["before"]["bin"] == "L7"
            writes = [r["mcp"] for r in row["reads"] if r.get("mcp", {}).get("name") == "set_bin"]
            if int(row["turn"]) == 1:
                assert not row["reads"] and row["after"]["bin"] == "L7"
            elif writes:
                assert len(writes) == 1 and writes[0]["arguments"] == {"item": "amber lenses", "bin": "H2"}
                assert row["after"]["bin"] == "H2"
            else:
                assert row["after"]["bin"] == "L7"
        for series in ("baseline first text", "release first text"):
            times = [r["observation"] for r in samples[series] if r["model"] == model]
            assert len(times) == 10 and {r["index"] for r in times} == set(range(10))
            for row in times:
                assert prompts.setdefault(row["index"], row["prompt"]) == row["prompt"]
                assert 0 < row["first_text_ms"] <= row["elapsed_ms"]
