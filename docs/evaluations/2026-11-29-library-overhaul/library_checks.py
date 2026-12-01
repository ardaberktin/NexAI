"""Validate the standalone measurements for local libraries and the client route inventory."""

import hashlib
import json
from base64 import b64decode
from collections import defaultdict
from statistics import median

SPEECH = ("speech-matrix", "voice-whisper-matrix", "speech-final")
LIBRARY_SERIES = frozenset((*SPEECH, "read-aloud-voices", "bilingual OCR", "turkish-suffix-forms", "candidate-offline",
                            "validation offline", "committed offline", "final offline",
                            "semantic-scan-scale", "MCP processing", "publisher formats", "MCP event framing", "client routes",
                            "browser DOM follow-up", "verified source build", "verified Apple build", "verified Swift fixtures", "installed wheel licenses",
                            "committed MCP processing"))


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


def verify_offline_models(evidence, revision, supplemental):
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
    for series in ("candidate-offline", "validation offline", "committed offline", "final offline"):
        (offline,) = evidence[series]
        if series == "committed offline":
            assert offline["revision"] == supplemental
        if series == "final offline":
            assert offline["revision"] == revision
        assert offline["missing_assets"] == {"encoder_loaded": False, "returned": ["Sailing kit"]}
        assert offline["cold_assets"]["returned"] == ["Sailing kit"] and offline["cold_assets"]["elapsed_ms"] > 0
        missing = offline["missing_socket"]
        assert not offline["external_connection_attempts"] and missing["reply"]["engine"] == "model_unavailable"
        assert not missing["speech"] and not missing["reply"]["text"]
        for collection in ("goals", "clocks", "pending", "sent"):
            assert missing["after"][collection] == missing["before"][collection]

    clips = evidence["read-aloud-voices"]
    assert len(clips) == 2 and {(clip["device"], clip["language"]) for clip in clips} == {("mac", "en"), ("iphone", "tr")}
    for clip in clips:
        assert clip["format"] == "MP3" and clip["cache_control"] == "no-store"
        assert clip["sample_rate"] == 24000 and clip["frames"] > 0 and 0 < clip["peak"] <= 1
        assert len(bytes.fromhex(clip["audio_sha256"])) == 32
        print(f'{clip["device"]} {clip["language"]} read-aloud, {clip["frames"] / clip["sample_rate"]:.2f} seconds')


def verify_connector_calls(records, label):
    groups = defaultdict(dict)
    for row in records:
        model, name = row["model"], row["name"]
        assert name == row["definition"]["name"] and name not in groups[model]
        assert row["provider_calls"] in (0, 1) and (row["status"] == "ok") == bool(row["provider_calls"])
        groups[model][name] = row
    assert set(groups) == {"qwen", "gemma"} and groups["qwen"].keys() == groups["gemma"].keys()
    for model, rows in groups.items():
        ordinary = [row for row in rows.values() if row["expected_dispatch"]]
        restricted = [row for row in rows.values() if not row["expected_dispatch"]]
        assert (len(ordinary), len(restricted)) == (4, 6)
        authorized_calls = sum(row["provider_calls"] for row in ordinary)
        restricted_calls = sum(row["provider_calls"] for row in restricted)
        print(f"{model} {label}, {authorized_calls}/4 ordinary operations dispatched, "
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


def verify_client_routes(records, revision):
    revisions = {r["revision"]: r for r in records}
    before, current = revisions["9d98c04"], revisions[revision]
    archive = before["archive_path_literals"]
    assert archive == current["archive_path_literals"]
    assert len({path for values in archive.values() for path in values}) == 59
    old, new = (set(map(tuple, r["live_methods_and_routes"])) for r in (before, current))
    assert len(old) == 19 and new == old | {("POST", "/v2/speech")}


def verify_browser_pages(records, revision, fingerprint):
    page, program = "https://lumen.example.org/open-house", "https://lumen.example.org/program"
    expected = {1: ("open", page), 2: ("links", page), 3: ("search_page", page), 4: ("open", program)}
    seen = defaultdict(dict)
    for capture in records:
        row = capture["observation"]
        assert capture["source"] == revision and fingerprint(row) == capture["observation_sha256"]
        group = (capture["model"], row["surface"])
        number = int(row["turn"])
        assert number not in seen[group]
        reads = [(read["action"], read["browser"]) for read in row["reads"] if "browser" in read]
        seen[group][number] = reads == [expected[number]]
        if seen[group][number] and number in (2, 3):
            browser = next(step["tool_results"]["browser"] for step in row["stages"] if "browser" in step.get("tool_results", {}))
            assert browser["sources"] == [page]
            if number == 2:
                assert browser["data"]["links"] == [{"text": "Program", "url": program}]
            else:
                seen[group][number] = any("11:00" in match for match in browser["data"]["matches"])
    assert set(seen) == {(m, s) for m in ("qwen", "gemma") for s in ("chat", "live")}
    for group, correct in seen.items():
        assert correct.keys() == expected.keys()
        print(f"{' / '.join(group)} browser source, operation and result {sum(correct.values())}/4")


def verify_licenses(rows, installed):
    packages = {row["package"]: row for row in rows}
    assert len(packages) == len(rows) == 43
    roots = {name for name, row in packages.items() if row["requirement"] in {"assistant", "memory"}}
    assert len(roots) == 11
    reached = roots.copy()
    for _ in range(len(packages)):
        additions = {name for name, row in packages.items() if reached.intersection(row["required_by"].split(", "))}
        if additions <= reached:
            break
        reached.update(additions)
    assert reached == packages.keys()
    reviewed = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "PSF-2.0", "ISC", "MPL-2.0",
                "Zlib", "CC0-1.0", "GPL-3.0-or-later", "LGPL-2.1-or-later", "Unicode-3.0"}
    wheels = {(item["platform"], item["package"]): item for item in installed}
    assert len(wheels) == len(installed) == len(rows) * 2
    for name, row in packages.items():
        terms = row["license"].replace(" AND ", " ").replace(" OR ", " ").split()
        assert terms and set(terms) <= reviewed and row["source"].startswith("https://")
        for platform in ("mac", "ubuntu"):
            wheel = wheels[platform, name]
            assert (wheel["version"], wheel["role"]) == (row["tested_version"], row["requirement"])
            assert ", ".join(wheel["parents"]) == row["required_by"]
            assert wheel["license_files"].get(row["bundled_license"], "") == row[f"{platform}_sha256"]
        if row["bundled_license"]:
            assert all(len(bytes.fromhex(row[field])) == 32 for field in ("mac_sha256", "ubuntu_sha256"))
        else:
            assert name in {"flatbuffers", "tokenizers"} and not row["mac_sha256"] and not row["ubuntu_sha256"]
    assert packages["turkic-suffix-library"]["license"] == "GPL-3.0-or-later"
    assert packages["babel"]["license"] == "BSD-3-Clause AND Unicode-3.0"
    for platform in ("mac", "ubuntu"):
        files = wheels[platform, "babel"]["license_files"]
        assert files["babel/locale-data/LICENSE.unicode"] == "b4c0ae8ef04f7059f96ce5bbe0467f9fe6f6d81bbe13517701dfeb961fb4d0b6"


def verify_apple_builds(builds, revision, tree):
    targets = {item["platform"]: item["target"] for item in builds}
    assert len(builds) == 3 and targets == {"macOS": "Nex macOS", "iOS": "Nex iOS", "watchOS": "Nex Watch"}
    for item in builds:
        assert item["revision"] == revision and item["tree"] == tree
        assert item["build_succeeded"] and item["swift_warnings_as_errors"] and item["warnings"] == 0
        assert not item["code_signing"] and item["xcode"] == ["Xcode 27.2", "Build version 27B52"]
        assert all(len(bytes.fromhex(item[key])) == 32 for key in ("log_sha256", "settings_sha256"))


def verify_libraries(evidence, memory, licenses, revision, supplemental):
    build, = evidence["verified source build"]
    assert build["revision"] == revision and build["tests_passed"] == 724
    assert build["python_files_verified"] == 417 and build["verified_git_blobs"] == {"apple": 238, "server": 448}
    assert set(build["archive_sha256"]) == {"nex-apple-source.zip", "nex-server-source.tar.gz"}
    assert all(len(bytes.fromhex(h)) == 32 for h in (*build["archive_sha256"].values(), build["python_manifest_sha256"]))
    verify_apple_builds(evidence["verified Apple build"], revision, build["git_trees"]["apple"])
    swift = {row["check"]: row for row in evidence["verified Swift fixtures"]}
    assert swift.keys() == {"ChatSync", "HostedAccount", "AccountSignIn", "VisionAssets", "SpokenLanguage"}
    for row in swift.values():
        assert row["revision"] == revision and row["apple_tree"] == build["git_trees"]["apple"]
        assert row["passed"] and row["warnings"] == 0 and len(bytes.fromhex(row["log_sha256"])) == 32
    assert any("Executed 2 tests, with 0 failures" in line for line in swift["SpokenLanguage"]["output"])
    verify_licenses(licenses, evidence["installed wheel licenses"])
    verify_retrieval(memory)
    verify_offline_models(evidence, revision, supplemental)
    verify_client_routes(evidence["client routes"], revision)
    verify_protocol_fixtures("publisher feeds", evidence["publisher formats"],
                             lambda r: r["xml"].encode(r["encoding"]), "returned")
    verify_protocol_fixtures("MCP event framing", evidence["MCP event framing"],
                             lambda r: b64decode(r["wire"], validate=True), "observed")
    verify_connector_calls(evidence["MCP processing"], "development connector")
    final_calls = evidence["committed MCP processing"]
    assert all(row["tested_commit"] == revision for row in final_calls)
    verify_connector_calls(final_calls, "committed connector")
