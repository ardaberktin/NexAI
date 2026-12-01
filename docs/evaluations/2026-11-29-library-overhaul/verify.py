"""Check the identity of every graded turn and reproduce the headline counts offline."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import median

from client_checks import client_status, verified_checks, verify_native_clients
from completion_checks import (
    verify_check_ins,
    verify_completion,
    verify_owner_decisions,
    verify_pdf_delivery,
)
from grounding_checks import verify_grounding
from inventory_checks import verify_inventory, verify_inventory_scope
from library_checks import LIBRARY_SERIES, verify_browser_pages, verify_libraries
from priority_checks import native_sources, turn, verify_priority
from repeat_checks import preserved_capture, verify_preserved_runs, verify_repetitions
from request_checks import (
    verify_citation_parser,
    verify_markdown,
    verify_request_scope,
    verify_signed_in_scope,
)
from timing_checks import verify_timings

HERE = Path(__file__).resolve().parent
MODELS = ("qwen", "gemma")
ORDER = ("fail", "blocked", "device pending", "pass")
REVISION = "239b4d8"
SUPPLEMENTAL = "7e34425"
SERVER_SHA256 = "d17aadf4455b5323cdaa68a6a3f08f19f7069865f442d492b8138b4dc1d740e6"


def table(name):
    with (HERE / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def fingerprint(row):
    data = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def load_evidence():
    seen = {}
    components = defaultdict(list)
    captured = set()
    preserved = []
    with gzip.open(HERE / "evidence.jsonl.gz", "rt", encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            series = record.pop("series")
            sample = preserved_capture(series, record)
            if sample is not None:
                captured.add(fingerprint(sample))
            if series == "preserved replay inventory":
                preserved.append(record)
            if series in LIBRARY_SERIES or series in {
                "targeted", "alternate wording", "native client", "native client source", "stream first text", "goal order",
                "action claim review", "scheduled PDF preference", "committed owner decisions",
                "Python reply Markdown", "Python prose source", "typed request scope",
                "scheduled citation parsing", "citation source draft", "signed-in request scope", "matched priority repetition",
                "scheduled mail scope", "personal check-in outcome", "confirmation worker retries",
                "confirmation revision experiment", "inventory approval replay", "inventory owner scope",
                "inventory permission experiment",
            }:
                components[series].append(record)
            if ((series == "matrix" and record["case"] in {"parcel-check-in", "parcel-pending", "scheduled-permission"})
                or (series == "observed run" and record["run"] == "delivery-check-interactive"
                    and record["model"] == "gemma" and record["case"] == "parcel-check-in")):
                components["check-in workflows"].append(record.copy())
            if series == "observed run" and record["run"] in {"notice-retry-native", "notice-retry-native-skill"}:
                components["native loop source"].append(record)
            if series != "matrix":
                continue
            model, run = record.pop("model"), record.pop("run")
            key = model, turn(record)
            assert key not in seen, f"Duplicate observation {key}"
            seen[key] = run, fingerprint(record)
    verify_preserved_runs(preserved, captured)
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
    checks = verified_checks(components["native client"])
    runs = table("runs.csv")
    for model in MODELS:
        verify_scorecard(model, matrix)
        chosen = Counter()
        for row in matrix:
            evidence = observations[model, turn(row)]
            assert evidence == (row[f"{model}_run"], row[f"{model}_observation_sha256"]), (model, turn(row))
            assert row[f"{model}_client_ui_status"] == client_status(row, evidence[1], checks)
            assert row["physical_status"] == ("pending" if row["device_check"] else "")
            ui_states = {row[f"{m}_client_ui_status"] for m in MODELS}
            assert row["client_ui_status"] == (ui_states.pop() if len(ui_states) == 1 else "partial")
            chosen[evidence[0]] += 1
        manifest = {r["run"]: int(r["selected_matrix_rows"]) for r in runs if r["model"] == model}
        assert chosen == {run: count for run, count in manifest.items() if count}, f"{model} run counts"
        for run in runs:
            if run["model"] == model and int(run["selected_matrix_rows"]):
                assert run["matching_commit"] == REVISION and run["server_nex_py_sha256"] == SERVER_SHA256
                assert run["source_capture"] == "frozen files" and run["run"].startswith("notice-retry-")
        for case in cases:
            turns = by_case[case["case"]]
            assert len(turns) == int(case["surface_turns"])
            for field in ("harness", "model", "result", "historical_result"):
                column = f"{model}_{field}"
                worst = min((r[column] for r in turns), key=ORDER.index)
                assert worst == case[column], (model, case["case"], field)
        print(model, dict(Counter(r[f"{model}_result"] for r in cases)))
    verify_timings(table("timings.csv"), components["stream first text"], MODELS, REVISION)
    verify_completion(table("goal-completion.csv"), components["goal order"], fingerprint, REVISION)
    verify_check_ins(components["check-in workflows"], MODELS)
    verify_grounding(components, fingerprint, MODELS, REVISION, SERVER_SHA256)
    verify_pdf_delivery(components["scheduled PDF preference"], fingerprint, observations, REVISION, SERVER_SHA256)
    verify_owner_decisions(components["committed owner decisions"], fingerprint, REVISION)
    verify_inventory(components["inventory approval replay"], MODELS, REVISION, fingerprint)
    verify_inventory_scope(components["inventory owner scope"], components["inventory permission experiment"],
                           MODELS, REVISION, fingerprint)
    verify_libraries(components, table("memory.csv"), table("licenses.csv"), REVISION, SUPPLEMENTAL)
    verify_browser_pages(components["browser DOM follow-up"], REVISION, fingerprint)
    verify_markdown(components["Python reply Markdown"], components["Python prose source"], fingerprint)
    verify_citation_parser(components["scheduled citation parsing"], components["citation source draft"], fingerprint, "a05f134")
    verify_request_scope(components["typed request scope"], MODELS, REVISION)
    verify_signed_in_scope(components["signed-in request scope"], MODELS, REVISION, fingerprint)
    verify_native_clients(components["native client"], components["native client source"], fingerprint)
    verify_public_chat(observations)
    native = native_sources(components["native loop source"], runs, REVISION, SERVER_SHA256, fingerprint)
    verify_priority(table("targeted.csv"), components, observations, native, REVISION, fingerprint)
    verify_repetitions(table("matched-repeats.csv"), components["matched priority repetition"], observations, runs,
                       MODELS, REVISION, SERVER_SHA256, fingerprint)


if __name__ == "__main__":
    verify()
