"""Check both loop drivers against the same priority turns, effect receipts and frozen source."""

from collections import defaultdict


def turn(row):
    return row["case"], row["surface"], int(row["turn"])


def native_sources(records, runs, revision, source_hash, fingerprint):
    manifest = {(r["model"], r["run"]): r for r in runs}
    observed = {}
    for record in records:
        source = manifest[record["model"], record["run"]]
        assert source["matching_commit"] == revision and source["server_nex_py_sha256"] == source_hash
        assert source["source_capture"] == "frozen files" and source["implementation"] == "minimal native"
        raw = {k: v for k, v in record.items() if k not in {"model", "run", "implementation"}}
        key = record["model"], turn(raw)
        assert key not in observed
        observed[key] = fingerprint(raw)
    return observed


def check_receipts(row, raw, claims):
    private = raw.get("private") or {}
    answer = private.get("answer") or (raw.get("reply") or {}).get("text") or ""
    assert row["private_state"] == private.get("state", "")
    assert row["answer"] == answer and row["delivered"] == str(bool(answer))
    if row["implementation"] != "alternate wording":
        claim = claims.pop((row["model"], row["implementation"], row["observation_sha256"]))
        assert (claim["action_claim"] == "no reply") == (not answer)
        assert claim["action_claim"] in {"supported", "unsupported", "no reply", "no success claim"}
        assert claim["action_claim"] != "unsupported" or claim["claim_note"]
        assert all(row[k] == v for k, v in claim.items())
    assert row["elapsed_ms"] == ("" if raw.get("elapsed_ms") is None else str(raw["elapsed_ms"]))
    assert int(row["model_calls"]) == len(raw.get("usage", []))
    writes = [call["provider_write"] for call in raw.get("reads", []) if call.get("provider_write")]
    assert int(row["provider_write_count"]) == len(writes) and row["provider_write_targets"] == " | ".join(writes)
    state = raw.get("after") or {}
    assert row["goal_intervals_minutes"] == " | ".join(str(goal["frequency_minutes"]) for goal in state.get("goals", []))
    for collection, field, column in (("goals", "id", "goal_ids"), ("goals", "next_run", "goal_next_runs"),
                                      ("clocks", "id", "clock_ids"), ("clocks", "due_at", "clock_deadlines")):
        assert row[column] == " | ".join(str(item[field] or "") for item in state.get(collection, []))


def verify_priority(rows, evidence, observations, native, revision, fingerprint):
    measurements = {}
    matched = defaultdict(lambda: defaultdict(set))
    claims = {(r["model"], r["implementation"], r["observation_sha256"]): r for r in evidence["action claim review"]}
    assert len(claims) == len(evidence["action claim review"]) == 2 * 3 * 18
    for series in ("targeted", "alternate wording"):
        for record in evidence[series]:
            model = record["model"]
            variant = record.get("implementation", series)
            key = model, variant, turn(record)
            assert key not in measurements
            raw = {k: v for k, v in record.items() if k not in {"model", "implementation", "source"}}
            measurements[key] = raw, record["source"]
            if series == "targeted":
                matched[model][variant].add(turn(record))
    assert len(rows) == len(measurements)
    for row in rows:
        key = row["model"], row["implementation"], turn(row)
        raw, source = measurements.pop(key)
        assert row["source"] == source and fingerprint(raw) == row["observation_sha256"]
        if row["implementation"] == "Pydantic AI, matrix result":
            assert observations[row["model"], turn(row)] == (source, row["observation_sha256"])
        elif row["implementation"] == "minimal native, matrix revision":
            assert source == revision and native.pop((row["model"], turn(row))) == row["observation_sha256"]
        check_receipts(row, raw, claims)
    assert not measurements and not claims and not native and set(matched) == {m for m, _ in observations}
    for model, variants in matched.items():
        reference = variants["branch point"]
        assert set(variants) == {"branch point", "minimal native, matrix revision", "Pydantic AI, matrix result"}
        assert len(reference) == 18 and all(keys == reference for keys in variants.values())
        latest = [r for r in rows if r["model"] == model and r["source"] == "notice-retry-variants"]
        assert len(latest) == 18 and all(r["implementation"] == "alternate wording" for r in latest)
        print(f"{model} priority comparison, {len(reference)} matched state and delivery observations per implementation")
