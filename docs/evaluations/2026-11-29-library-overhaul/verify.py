"""Check the identity of every graded turn and reproduce the headline counts offline."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
MODELS = ("qwen", "gemma")
ORDER = ("fail", "blocked", "device pending", "pass")
SPEECH = ("speech-matrix", "voice-whisper-matrix", "speech-final")


def table(name):
    with (HERE / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def turn(row):
    return row["case"], row["surface"], int(row["turn"])


def load_evidence():
    seen = {}
    components = defaultdict(list)
    with gzip.open(HERE / "evidence.jsonl.gz", "rt", encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            series = record.pop("series")
            if series in (*SPEECH, "bilingual OCR", "turkish-suffix-forms", "candidate-offline", "semantic-scan-scale"):
                components[series].append(record)
            if series != "matrix":
                continue
            model, run = record.pop("model"), record.pop("run")
            key = model, turn(record)
            assert key not in seen, f"Duplicate observation {key}"
            data = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            seen[key] = run, hashlib.sha256(data.encode()).hexdigest()
    return seen, components


def verify_retrieval():
    groups = defaultdict(dict)
    for row in table("memory.csv"):
        keys = json.loads(row["returned_keys"])
        expected = row["expected"]
        rank = keys.index(expected) + 1 if expected in keys else None
        assert str(rank or "") == row["top_five_rank"] and len(keys) <= 5
        observations = groups[row["configuration"]]
        query = row["corpus"], row["query"], expected
        assert query not in observations
        observations[query] = rank
    reference = groups["baseline"].keys()
    assert len(reference) == 22 and all(observations.keys() == reference for observations in groups.values())
    for configuration, observations in groups.items():
        ranks = list(observations.values())
        print(f"{configuration} retrieval, {ranks.count(1)} first, {len(ranks) - ranks.count(None)}/22 in top five")


def verify_components(evidence):
    for series in SPEECH:
        rows = evidence[series]
        assert len(rows) == 61 and all(len(row["sha256"]) == 64 for row in rows)
        total = sum(row["reference_words"] for row in rows)
        errors = sum(row["word_edits"] for row in rows)
        print(f"{series} speech, {errors} word edits across {total} reference words")
    images = evidence["bilingual OCR"]
    assert {row["sample"] for row in images} == set(range(4)) and len(images) == 4
    for reader in ("vision", "tesseract"):
        exact = sum(row[reader] == row["expected"] for row in images)
        print(f"{reader} OCR, {exact}/{len(images)} verbatim")
    forms = evidence["turkish-suffix-forms"]
    assert len(forms) == 16 and all(row["expected_hour"] == row["observed_hour"] for row in forms)
    scans = evidence["semantic-scan-scale"]
    assert [row["facts"] for row in scans] == [1_000, 10_000, 100_000]
    for row in scans:
        assert row["nearest_id"] == "0" and row["median_warm_ms"] == median(row["warm_samples_ms"])
    (offline,) = evidence["candidate-offline"]
    missing = offline["missing_socket"]
    assert not offline["external_connection_attempts"] and missing["reply"]["engine"] == "model_unavailable"
    assert not missing["speech"] and not missing["reply"]["text"]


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
    verify_retrieval()
    verify_components(components)
    verify_public_chat(observations)


if __name__ == "__main__":
    verify()
