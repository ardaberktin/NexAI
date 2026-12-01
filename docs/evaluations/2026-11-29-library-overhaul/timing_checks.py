"""Verify the paired prompts, transport samples and workload labels before calculating latency."""

from collections import defaultdict
from itertools import product
from math import ceil
from statistics import median


def verify_timings(table, evidence, models, revision):
    groups = defaultdict(list)
    prompts = {}
    measurements = {}
    for raw in evidence:
        key = (raw["model"], raw["workload"], raw["implementation"], int(raw["index"]))
        assert key not in measurements and 0 < raw["first_text_ms"] <= raw["elapsed_ms"]
        measurements[key] = {k: str(v) for k, v in raw.items()}
        assert prompts.setdefault(raw["index"], raw["prompt"]) == raw["prompt"]
    for entry in table:
        group = (entry["model"], entry["workload"], entry["implementation"])
        assert measurements.pop((*group, int(entry["index"]))) == entry
        expected = "9d98c04" if entry["implementation"] == "baseline" else (
            revision if entry["workload"] == "serial control" else "development checkout"
        )
        assert entry["source"] == expected
        groups[group].append(entry)
    assert not measurements and set(prompts) == set(range(10))
    assert set(groups) == set(product(models, ("shared evaluation queue", "serial control"), ("baseline", "current")))
    for group, rows in groups.items():
        assert len(rows) == 10 and {int(r["index"]) for r in rows} == set(range(10))
        times = sorted(int(r["first_text_ms"]) for r in rows)
        print(f"{' / '.join(group)} first text in ms, median {median(times):g}, p95 {times[ceil(.95 * len(times)) - 1]}")
