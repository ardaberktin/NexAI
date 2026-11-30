"""Check the identity of every graded turn and reproduce the headline counts offline."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import median

from client_checks import verify_native_clients
from library_checks import LIBRARY_SERIES, verify_libraries

HERE = Path(__file__).resolve().parent
MODELS = ("qwen", "gemma")
ORDER = ("fail", "blocked", "device pending", "pass")


def table(name):
    with (HERE / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def turn(row):
    return row["case"], row["surface"], int(row["turn"])


def fingerprint(row):
    data = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def load_evidence():
    seen = {}
    components = defaultdict(list)
    with gzip.open(HERE / "evidence.jsonl.gz", "rt", encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            series = record.pop("series")
            if series in LIBRARY_SERIES or series in {"targeted", "alternate wording", "native client", "native client source"}:
                components[series].append(record)
            if series != "matrix":
                continue
            model, run = record.pop("model"), record.pop("run")
            key = model, turn(record)
            assert key not in seen, f"Duplicate observation {key}"
            seen[key] = run, fingerprint(record)
    return seen, components


def verify_public_chat(observations):
    groups = defaultdict(list)
    seen = set()
    for row in table("chat-latency.csv"):
        key = row["model"], turn(row)
        assert key not in seen and row["surface"] == "chat"
        seen.add(key)
        assert observations[key] == (row["current_run"], row["current_observation_sha256"])
        for field in ("historical_ms", "current_ms"):
            groups[row["model"], field].append(int(row[field]))
    for (model, field), values in groups.items():
        values.sort()
        print(f"{model} Chat {field}, {len(values)} turns, median {median(values):g}, p95 {values[ceil(.95 * len(values)) - 1]}")


def verify_priority(evidence):
    measurements = {}
    matched = defaultdict(lambda: defaultdict(set))
    for series in ("targeted", "alternate wording"):
        for record in evidence[series]:
            model = record["model"]
            variant = record.get("implementation", series)
            key = model, variant, turn(record)
            assert key not in measurements
            raw = {k: v for k, v in record.items() if k not in {"model", "implementation", "source"}}
            measurements[key] = raw
            if series == "targeted":
                matched[model][variant].add(turn(record))
    rows = table("targeted.csv")
    assert len(rows) == len(measurements)
    for row in rows:
        key = row["model"], row["implementation"], turn(row)
        raw = measurements.pop(key)
        assert fingerprint(raw) == row["observation_sha256"]
        private = raw.get("private") or {}
        answer = private.get("answer") or (raw.get("reply") or {}).get("text") or ""
        assert row["private_state"] == private.get("state", "")
        assert row["answer"] == answer and row["delivered"] == str(bool(answer))
        assert row["elapsed_ms"] == ("" if raw.get("elapsed_ms") is None else str(raw["elapsed_ms"]))
        assert int(row["model_calls"]) == len(raw.get("usage", []))
        writes = [call["provider_write"] for call in raw.get("reads", []) if call.get("provider_write")]
        assert int(row["provider_write_count"]) == len(writes) and row["provider_write_targets"] == " | ".join(writes)
        state = raw.get("after") or {}
        assert row["goal_intervals_minutes"] == " | ".join(str(goal["frequency_minutes"]) for goal in state.get("goals", []))
        for collection, field, column in (("goals", "id", "goal_ids"), ("goals", "next_run", "goal_next_runs"),
                                          ("clocks", "id", "clock_ids"), ("clocks", "due_at", "clock_deadlines")):
            assert row[column] == " | ".join(str(item[field] or "") for item in state.get(collection, []))
    for model, variants in matched.items():
        reference = variants["branch point"]
        assert len(variants) == 4 and all(keys == reference for keys in variants.values())
        print(f"{model} priority comparison, {len(reference)} matched state and delivery observations per implementation")


def verify_scorecard(model, matrix):
    cards = table(f"{model}-scorecard.csv")
    assert len(cards) == len(matrix)
    for card, row in zip(cards, matrix):
        assert turn(card) == turn(row)
        for field in ("prompt", "harness_check", "model_check"):
            assert card[field] == row[field], (model, turn(row), field)
        assert card["harness"] == row[f"{model}_harness"] and card["model_result"] == row[f"{model}_model"]
        assert card["evidence"] == row[f"{model}_run"] + " · " + row[f"{model}_observation"]


def verify():
    matrix, cases = table("matrix.csv"), table("cases.csv")
    observations, components = load_evidence()
    by_case = defaultdict(list)
    for row in matrix:
        by_case[row["case"]].append(row)
    assert len(matrix) == 205 and len(by_case) == len(cases) == 115
    assert len(observations) == len(MODELS) * len(matrix)
    runs = table("runs.csv")
    for model in MODELS:
        verify_scorecard(model, matrix)
        chosen = Counter()
        for row in matrix:
            evidence = observations[model, turn(row)]
            assert evidence == (row[f"{model}_run"], row[f"{model}_observation_sha256"]), (model, turn(row))
            chosen[evidence[0]] += 1
        manifest = {r["run"]: int(r["selected_matrix_rows"]) for r in runs if r["model"] == model}
        assert chosen == {run: count for run, count in manifest.items() if count}, f"{model} run counts"
        for case in cases:
            turns = by_case[case["case"]]
            assert len(turns) == int(case["surface_turns"])
            for field in ("harness", "model", "result", "historical_result"):
                column = f"{model}_{field}"
                worst = min((r[column] for r in turns), key=ORDER.index)
                assert worst == case[column], (model, case["case"], field)
        print(model, dict(Counter(r[f"{model}_result"] for r in cases)))
    timings = defaultdict(list)
    for row in table("timings.csv"):
        timings[row["model"], row["workload"], row["implementation"]].append(row)
    for group, rows in timings.items():
        assert {int(r["index"]) for r in rows} == set(range(10)) and len(rows) == 10
        times = sorted(int(r["first_text_ms"]) for r in rows)
        print(f"{' / '.join(group)} first text in ms, median {median(times):g}, p95 {times[ceil(.95 * len(times)) - 1]}")
    verify_libraries(components, table("memory.csv"), table("licenses.csv"))
    verify_native_clients(components["native client"], components["native client source"], fingerprint)
    verify_public_chat(observations)
    verify_priority(components)


if __name__ == "__main__":
    verify()
