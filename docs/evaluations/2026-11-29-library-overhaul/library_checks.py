"""Validate the standalone measurements for local libraries and the client route inventory."""

import hashlib
import json
from base64 import b64decode
from collections import defaultdict
from statistics import median

SPEECH = ("speech-matrix", "voice-whisper-matrix", "speech-final")
LIBRARY_SERIES = frozenset((*SPEECH, "read-aloud-voices", "bilingual OCR", "turkish-suffix-forms", "candidate-offline",
                            "semantic-scan-scale", "MCP processing", "publisher formats", "MCP event framing", "client routes"))


def verify_retrieval(records):
    groups = defaultdict(dict)
    for row in records:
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


def verify_offline_models(evidence):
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


def verify_client_routes(records):
    revisions = {r["revision"]: r for r in records}
    before, current = revisions["9d98c04"], revisions["8684a0e"]
    archive = before["archive_path_literals"]
    assert archive == current["archive_path_literals"]
    assert len({path for values in archive.values() for path in values}) == 59
    old, new = (set(map(tuple, r["live_methods_and_routes"])) for r in (before, current))
    assert len(old) == 19 and new == old | {("POST", "/v2/speech")}


def verify_licenses(rows):
    packages = {row["package"]: row for row in rows}
    assert len(packages) == len(rows) == 40
    roots = {name for name, row in packages.items() if row["requirement"] in {"assistant", "memory"}}
    assert len(roots) == 9
    reached = roots.copy()
    for _ in range(len(packages)):
        additions = {name for name, row in packages.items() if reached.intersection(row["required_by"].split(", "))}
        if additions <= reached:
            break
        reached.update(additions)
    assert reached == packages.keys()
    for name, row in packages.items():
        assert row["tested_version"] and row["license"] and row["source"].startswith("https://")
        if row["bundled_license"]:
            assert all(len(bytes.fromhex(row[field])) == 32 for field in ("mac_sha256", "ubuntu_sha256"))
        else:
            assert name in {"flatbuffers", "tokenizers"} and not row["mac_sha256"] and not row["ubuntu_sha256"]
    assert packages["turkic-suffix-library"]["license"] == "GPL-3.0-or-later"


def verify_libraries(evidence, memory, licenses):
    verify_licenses(licenses)
    verify_retrieval(memory)
    verify_offline_models(evidence)
    verify_client_routes(evidence["client routes"])
    verify_protocol_fixtures("publisher feeds", evidence["publisher formats"],
                             lambda r: r["xml"].encode(r["encoding"]), "returned")
    verify_protocol_fixtures("MCP event framing", evidence["MCP event framing"],
                             lambda r: b64decode(r["wire"], validate=True), "observed")
    verify_connector_calls(evidence["MCP processing"])
