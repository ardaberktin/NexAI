"""Create and compare turn-level Nex usage scorecards. Uses only the standard library."""

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

MATRIX = Path(__file__).with_name("matrix.csv")
SURFACES = ("chat", "live", "recorded", "scheduled", "workspace")
META = ("suite", "model", "rig", "trial", "mode")
OBS = ("harness", "model_result", "latency_ms", "first_audio_ms", "evidence")
FIELDS = (*META, "case", "turn", "surface", "profile", "setup", "operator", "prompt", "capabilities",
          "harness_check", "model_check", *OBS)
GRADES = {"", "pass", "fail", "blocked"}


def matrix(path=MATRIX):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = {"case", "turn", "profile", "surfaces", "setup", "operator", "prompt", "capabilities",
                   "harness_check", "model_check"}
        if set(reader.fieldnames or ()) != columns:
            raise ValueError(f"Invalid matrix header in {path}")
        rows = list(reader)
    cases = {}
    for row in rows:
        if None in row or None in row.values() or not (row["prompt"].strip() or row["operator"].strip()):
            raise ValueError(f"Malformed matrix row in {path}")
        if row["profile"] not in {"core", "develop"} or not set(row["surfaces"].split()) <= set(SURFACES):
            raise ValueError(f"Invalid profile or surface for {row['case']}")
        last, profile, surfaces = cases.get(row["case"], (0, row["profile"], row["surfaces"]))
        if (int(row["turn"]), row["profile"], row["surfaces"]) != (last + 1, profile, surfaces):
            raise ValueError(f"Inconsistent conversation for {row['case']}")
        cases[row["case"]] = (last + 1, profile, surfaces)
    return rows


def select(profile, surface, cases, path=MATRIX):
    rows = [r for r in matrix(path) if profile == "develop" or r["profile"] == "core"]
    if cases:
        missing = set(cases) - {r["case"] for r in rows if not surface or surface in r["surfaces"].split()}
        if missing:
            raise ValueError("Unavailable cases for this selection: " + ", ".join(sorted(missing)))
    selected = []
    for row in rows:
        if cases and row["case"] not in cases:
            continue
        surfaces = row.pop("surfaces").split()
        for name in surfaces:
            if not surface or name == surface:
                selected.append(dict(row, surface=name))
    if not selected or len({key(r) for r in selected}) != len(selected):
        raise ValueError("Selection must contain unique case, surface and turn keys")
    return sorted(selected, key=key)


def metadata(args, mode, path=MATRIX):
    return {"suite": hashlib.sha256(path.read_bytes()).hexdigest()[:16], "model": args.model,
            "rig": args.rig, "trial": args.trial, "mode": mode}


def output_args(parser):
    parser.add_argument("--model", required=True, help="Model, quantization and inference settings")
    parser.add_argument("--rig", required=True, help="Build, device, fixture revision, time zone and clock")
    parser.add_argument("--trial", default="1", help="Repetition identifier")
    parser.add_argument("--output", required=True, type=Path, help="New CSV path")
    parser.add_argument("--case", action="append", help="Repeat to select whole conversations")


def writer(file):
    output = csv.DictWriter(file, FIELDS)
    output.writeheader()
    return output


def key(row):
    return row["case"], row["surface"], int(row["turn"])


def ms(row, field):
    if row[field] == "":
        return None
    value = float(row[field])
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{key(row)} has invalid {field}")
    return value


def load_run(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None or set(FIELDS) != set(reader.fieldnames):
            raise ValueError(f"Invalid scorecard header in {path}")
        rows = list(reader)
    if not rows or len({tuple(r[f] for f in META) for r in rows}) != 1:
        raise ValueError(f"Expected one nonempty run in {path}")
    entries = {}
    for row in rows:
        if None in row or None in row.values():
            raise ValueError(f"Malformed scorecard row in {path}")
        identifier = key(row)
        if identifier in entries:
            raise ValueError(f"Duplicate or malformed row {identifier} in {path}")
        for field in ("harness", "model_result"):
            if row[field] not in GRADES:
                raise ValueError(f"{identifier} has invalid {field}: {row[field]}")
            if row[field] and not row["evidence"].strip():
                raise ValueError(f"{identifier} needs evidence for the recorded grade")
        for field in ("latency_ms", "first_audio_ms"):
            ms(row, field)
        entries[identifier] = row
    return entries


def rate(passed, total):
    return f"{passed}/{total} ({passed / total:.1%})" if total else "0/0 (unscored)"


def fixture_probes(row):
    observation = json.loads(row["evidence"])
    if isinstance(observation, dict) and "error" in observation:
        return "error"
    checks = observation.get("checks") if isinstance(observation, dict) else None
    if not isinstance(checks, dict) or not checks or any(type(v) is not bool for v in checks.values()):
        raise ValueError(f"Invalid probe results for {key(row)}")
    return "pass" if all(checks.values()) else "fail"


def compare(paths):
    runs = [load_run(path) for path in paths]
    heads = [next(iter(run.values())) for run in runs]
    if len({(r["suite"], r["mode"]) for r in heads}) != 1:
        raise ValueError("Compare runs from the same matrix version and execution mode")
    common = set.intersection(*(set(run) for run in runs))
    if not common:
        raise ValueError("No common case, surface and turn")
    for k in common:
        if len({(run[k]["prompt"], run[k]["operator"], run[k]["setup"], run[k]["harness_check"],
                 run[k]["model_check"]) for run in runs}) != 1:
            raise ValueError(f"Different scripts or criteria for {k}")
    print(f"{len(common)} common turns across {len(runs)} scorecard(s)")
    for path, run, head in zip(paths, runs, heads):
        print(f"\n{path} | {head['model']} | {head['rig']} | trial {head['trial']} | {head['mode']}")
        print(f"  {len(run)} rows, {len(run) - len(common)} outside intersection")
        for field in ("harness", "model_result"):
            counts = Counter(run[k][field] for k in common)
            paired = [k for k in common if all(r[k][field] in {"pass", "fail"} for r in runs)]
            print(f"  {field}: {counts['pass']} pass, {counts['fail']} fail, "
                  f"{counts['blocked']} blocked, {counts['']} unrun; "
                  f"matched pass rate {rate(sum(run[k][field] == 'pass' for k in paired), len(paired))}")
        if head["mode"] == "fixture":
            probes = Counter(fixture_probes(run[k]) for k in common)
            print(f"  objective checks by turn: {probes['pass']} pass, {probes['fail']} fail, "
                  f"{probes['error']} error")
        for field in ("latency_ms", "first_audio_ms"):
            values = sorted(ms(run[k], field) for k in common if all(r[k][field] for r in runs))
            if values:
                print(f"  {field} paired n={len(values)}, median={median(values):g}, "
                      f"p95={values[math.ceil(.95 * len(values)) - 1]:g}")
    if len(runs) == 2:
        for k in sorted(common):
            changes = [f"{f} {runs[0][k][f]} -> {runs[1][k][f]}" for f in ("harness", "model_result")
                       if {runs[0][k][f], runs[1][k][f]} == {"pass", "fail"}]
            if changes:
                print(f"  {k[0]} / {k[1]} / turn {k[2]}: {', '.join(changes)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    new = cmds.add_parser("new", help="Create a scorecard for actual device or staging runs")
    output_args(new)
    new.add_argument("--mode", choices=("device", "develop-components"), default="device",
                     help="Use develop-components when grading the full isolated model rig")
    new.add_argument("--matrix", type=Path, default=MATRIX, help="Optional extended matrix in the same CSV format")
    new.add_argument("--profile", choices=("core", "develop"), default="core")
    new.add_argument("--surface", choices=SURFACES)
    report = cmds.add_parser("compare", help="Summarize one run or compare matched turns")
    report.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "compare":
            compare(args.paths)
        else:
            rows = select(args.profile, args.surface, args.case, args.matrix)
            with args.output.open("x", encoding="utf-8", newline="") as file:
                output = writer(file)
                meta = metadata(args, args.mode, args.matrix)
                output.writerows(row | meta for row in rows)
            print(f"{len(rows)} turns in {args.output}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
