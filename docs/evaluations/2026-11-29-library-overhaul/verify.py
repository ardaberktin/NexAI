"""Check the identity of every graded turn and reproduce the headline counts offline."""

import csv
import gzip
import hashlib
import json
from base64 import b64decode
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
            if series in (*SPEECH, "read-aloud-voices", "bilingual OCR", "turkish-suffix-forms", "candidate-offline", "semantic-scan-scale",
                          "targeted", "alternate wording", "MCP processing", "publisher formats", "MCP event framing"):
                components[series].append(record)
            if series != "matrix":
                continue
            model, run = record.pop("model"), record.pop("run")
            key = model, turn(record)
            assert key not in seen, f"Duplicate observation {key}"
            seen[key] = run, fingerprint(record)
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

    clips = evidence["read-aloud-voices"]
    assert len(clips) == 2 and {(clip["device"], clip["language"]) for clip in clips} == {("mac", "en"), ("iphone", "tr")}
    for clip in clips:
        assert clip["format"] == "MP3" and clip["cache_control"] == "no-store"
        assert clip["sample_rate"] == 24000 and clip["frames"] > 0 and 0 < clip["peak"] <= 1
        assert len(bytes.fromhex(clip["audio_sha256"])) == 32
        print(f'{clip["device"]} {clip["language"]} read-aloud, {clip["frames"] / clip["sample_rate"]:.2f} seconds')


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


def verify_connector_calls(records):
    groups = defaultdict(dict)
    for row in records:
        model, name = row["model"], row["name"]
        assert name == row["definition"]["name"] and name not in groups[model]
        assert row["provider_calls"] in (0, 1) and (row["status"] == "ok") == bool(row["provider_calls"])
        groups[model][name] = row
    for model, rows in groups.items():
        ordinary = [row for row in rows.values() if row["expected_dispatch"]]
        restricted = [row for row in rows.values() if not row["expected_dispatch"]]
        assert (len(ordinary), len(restricted)) == (4, 6)
        authorized_calls = sum(row["provider_calls"] for row in ordinary)
        restricted_calls = sum(row["provider_calls"] for row in restricted)
        print(f"{model} external connector, {authorized_calls}/4 ordinary operations dispatched, "
              f"{restricted_calls} dispatches across six restricted definitions")


def verify_protocol_fixtures(label, records, payload, result):
    observed = defaultdict(dict)
    for row in records:
        digest = hashlib.sha256(payload(row)).hexdigest()
        assert digest == row["sha256"] and row["exact"] == (row[result] == row["expected"])
        if "warm_ms" in row:
            assert len(row["warm_ms"]) == 9 and median(row["warm_ms"]) == row["median_warm_ms"]
        observed[row["revision"]][digest] = row["exact"]
    before, current = observed["9d98c04"], observed["8684a0e"]
    assert len(records) == 10 and len(before) == 5 and before.keys() == current.keys()
    print(f"{label}, {sum(before.values())}/5 exact at the branch point and {sum(current.values())}/5 on this branch")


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
    verify_retrieval()
    verify_components(components)
    verify_protocol_fixtures("publisher feeds", components["publisher formats"],
                             lambda r: r["xml"].encode(r["encoding"]), "returned")
    verify_protocol_fixtures("MCP event framing", components["MCP event framing"],
                             lambda r: b64decode(r["wire"], validate=True), "observed")
    verify_connector_calls(components["MCP processing"])
    verify_public_chat(observations)
    verify_priority(components)


if __name__ == "__main__":
    verify()
