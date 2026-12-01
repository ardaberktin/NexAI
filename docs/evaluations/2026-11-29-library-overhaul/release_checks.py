"""Verify the final server's prompt matrix, local build records and Apple observations."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from client_checks import client_status, verified_checks, verify_native_clients
from observation_match import observable_state
from priority_checks import turn
from release_control_checks import (
    PREVIOUS,
    verify_connector_locality,
    verify_controls,
    verify_scheduled_retries,
)
from release_driver_checks import BRANCH, verify_drivers

HERE = Path(__file__).resolve().parent
REVISION = "9e8e5341028d7a848f98c4f358363877ca5cd0c9"
SERVER_SHA256 = "5616bb7762a0bab76043b66c4b470866b99141f109f069ef5095c1b59937d2bb"
MODELS = ("qwen", "gemma")


def fingerprint(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def load_evidence():
    observations, samples = {}, defaultdict(list)
    with gzip.open(HERE / "release-evidence.jsonl.gz", "rt", encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            expected = REVISION
            if record["series"] == "earlier capture":
                expected = PREVIOUS
            elif record["series"] in {
                "unshipped connector prompt", "unshipped connector judgment", "unshipped web retry feedback",
                "unshipped web retry",
            }:
                expected = "experiment"
            elif (record["series"] in {"baseline first text", "baseline client routes"}
                  or record["series"] == "driver comparison" and record["implementation"] == "branch point"):
                expected = BRANCH
            assert record["revision"] == expected
            if record["series"] != "matrix":
                samples[record["series"]].append(record)
                continue
            key = record["model"], turn(record["observation"])
            assert key not in observations and record["server_nex_py_sha256"] == SERVER_SHA256
            observations[key] = record
    return observations, samples


def verify_build(samples):
    build, = (r["observation"] for r in samples["build"])
    assert build["revision"] == REVISION and build["server_nex_py_sha256"] == SERVER_SHA256
    assert build["archive_blobs"] == {"apple": 238, "server": 451}
    assert build["ubuntu"] == "24.04" and build["python"] == "3.12.3" and build["tests_passed"] == 734
    assert build["shell_checks"] and build["ruff"] and build["compileall"]
    before, = (r["observation"] for r in samples["baseline client routes"])
    after, = (r["observation"] for r in samples["release client routes"])
    assert before["archive_path_literals"] == after["archive_path_literals"]
    assert len({path for group in after["archive_path_literals"].values() for path in group}) == 59
    live = {tuple(item) for item in before["live_methods_and_routes"]}
    assert len(live) == 19 and {tuple(item) for item in after["live_methods_and_routes"]} == live | {("POST", "/v2/speech")}
    apple = [r["observation"] for r in samples["Apple build"]]
    assert {r["platform"] for r in apple} == {"macOS", "iOS", "watchOS"}
    assert all(r["warnings"] == 0 and r["tree"] == build["git_trees"]["apple"] for r in apple)
    swift = [r["observation"] for r in samples["Swift fixture"]]
    assert {r["check"] for r in swift} == {"ChatSync", "VisionAssets", "HostedAccount", "AccountSignIn", "SpokenLanguage"}
    assert all(r["passed"] and r["warnings"] == 0 for r in swift)
    offline, = (r["observation"] for r in samples["offline"])
    assert offline["external_connection_attempts"] == [] and offline["cold_assets"]["returned"] == ["Sailing kit"]
    assert offline["missing_assets"] == {"encoder_loaded": False, "returned": ["Sailing kit"]}
    failure = offline["missing_socket"]
    assert failure["reply"]["engine"] == "model_unavailable" and not failure["reply"]["text"] and not failure["speech"]
    assert all(failure["before"][k] == failure["after"][k] for k in ("goals", "clocks", "pending", "sent"))


def verify_conversation_samples(samples):
    for model in MODELS:
        variants = [r["observation"] for r in samples["correction controls"] if r["model"] == model]
        assert {turn(r) for r in variants} == {
            (name, "chat", i) for name in ("revised-index", "turkish-index", "revised-distance", "workshop-count")
            for i in (1, 2)
        }
        assert all((r.get("private") or {}).get("answer") or (r.get("reply") or {}).get("text") for r in variants)
        direct = [r["observation"] for r in samples["writing probe"] if r["model"] == model]
        assert len(direct) == 10 and len({r["case"] for r in direct}) == 10
        for row in direct:
            assert row["answer"] and row["evidence"] in {"conversation", "owner_measurements"}
            assert row["used_owner_measurements"] == (row["evidence"] == "owner_measurements")
        assert {r["case"] for r in direct if r["case"] in ("cooking", "count") and not r["used_owner_measurements"]} == {
            "cooking", "count"
        }


def combined_result(row, model):
    application, answer = row[f"{model}_harness"], row[f"{model}_answer"]
    if "fail" in (application, answer):
        return "fail"
    if "blocked" in (application, answer):
        expected_silence = row["case"] == "failure-model" and application == "pass"
        device_only = row["case"] in {"screen-deny", "screen-share", "voice-offline"}
        device_only |= row["case"] in {"voice-pause", "voice-barge", "voice-watch"} and answer == "pass"
        if not (expected_silence or row["device_check"] and device_only):
            return "blocked"
    if row["device_check"] or row[f"{model}_client_ui_status"] == "pending":
        return "device pending"
    return "pass"


def verify():
    observations, samples = load_evidence()
    with (HERE / "matrix.csv").open(encoding="utf-8", newline="") as stream:
        original = {turn(r): r for r in csv.DictReader(stream)}
    with (HERE / "release-matrix.csv").open(encoding="utf-8", newline="") as stream:
        matrix = list(csv.DictReader(stream))
    assert len(original) == len(matrix) == 205 and len(observations) == 410
    assert len({r["case"] for r in matrix}) == 115 and {turn(r) for r in matrix} == original.keys()
    native = [r["observation"] for r in samples["native client"]]
    sources = {(r["model"], r["source_run"], turn(r)) for r in native}
    verify_native_clients(native, [{"model": m, "run": run, "observation": observations[m, k]["observation"]}
                                   for m, run, k in sources], fingerprint)
    checks = verified_checks(native)
    matched = {key: record for key, record in observations.items() if record["review"].get("matching_prior_observation")}
    with gzip.open(HERE / "evidence.jsonl.gz", "rt", encoding="utf-8") as stream:
        for line in stream:
            old = json.loads(line)
            if old.pop("series") != "matrix":
                continue
            model = old.pop("model")
            old.pop("run")
            key = model, turn(old)
            if record := matched.pop(key, None):
                review = record["review"]
                assert review["matching_prior_observation"] == fingerprint(old)
                assert observable_state(old) == observable_state(record["observation"])
                assert (review["harness"], review["answer"]) == (
                    original[key[1]][f"{model}_harness"], original[key[1]][f"{model}_model"]
                )
    assert not matched
    for row in matrix:
        k = turn(row)
        assert all(row[field] == original[k][field] for field in
                   ("prompt", "operator", "harness_check", "model_check", "device_check", "client_ui_check"))
        assert row["physical_status"] == ("pending" if row["device_check"] else "")
        for model in MODELS:
            record = observations[model, k]
            assert row[f"{model}_source"] == record["run"] == "release-clock-" + record["phase"]
            sha = fingerprint(record["observation"])
            assert row[f"{model}_observation_sha256"] == sha
            raw = record["observation"]
            assert row[f"{model}_elapsed_ms"] == (str(raw["elapsed_ms"]) if raw.get("elapsed_ms") is not None else "")
            assert int(row[f"{model}_model_calls"]) == len(raw.get("usage", []))
            assert row[f"{model}_client_ui_status"] == client_status(row, sha, checks)
            for field in ("harness", "answer"):
                assert row[f"{model}_{field}"] == record["review"][field] in {"pass", "fail", "blocked"}
            assert row[f"{model}_result"] == combined_result(row, model)
    verify_build(samples)
    verify_conversation_samples(samples)
    verify_controls(samples, MODELS)
    verify_connector_locality(samples, MODELS)
    verify_scheduled_retries(samples, observations, MODELS)
    verify_drivers(HERE, samples["driver comparison"], observations, MODELS, REVISION, SERVER_SHA256, fingerprint)
    for model in MODELS:
        totals = [dict(Counter(r[f"{model}_{field}"] for r in matrix)) for field in ("harness", "answer")]
        print(f"{model} final release, {len(matrix)} turns, application {totals[0]}, answer {totals[1]}")


if __name__ == "__main__":
    verify()
