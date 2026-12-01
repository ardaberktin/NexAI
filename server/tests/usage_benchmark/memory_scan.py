"""Time Nex's exact semantic shortlist on progressively larger disposable SQLite archives."""

import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from nex.memory_search import semantic_matches
from nex.store import Store

DIMENSIONS = 384
MODEL = "synthetic-unit-vectors"
STAMP = "2026-11-27T20:00:00+00:00"


def populate(db, first, last, random, needle):
    for start in range(first, last, 256):
        ids = range(start, min(start + 256, last))
        vectors = random.standard_normal((len(ids), DIMENSIONS), dtype=np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        if start == 0:
            vectors[0] = needle
        db.executemany("""INSERT INTO memory_facts(id,fact_key,display_key,content,created,updated)
                          VALUES(?,?,?,?,?,?)""",
                       ((str(i), f"fact-{i}", f"Fact {i}", f"Synthetic observation {i}", STAMP, STAMP) for i in ids))
        db.executemany("INSERT INTO memory_semantic_vectors(fact_id,model,vector) VALUES(?,?,?)",
                       ((str(i), MODEL, vector.tobytes()) for i, vector in zip(ids, vectors, strict=True)))


def measure(sizes):
    random = np.random.default_rng(71)
    needle = random.standard_normal(DIMENSIONS, dtype=np.float32)
    needle /= np.linalg.norm(needle)
    with TemporaryDirectory() as directory:
        store = Store(Path(directory), 0, 2**24)
        previous = 0
        for size in sizes:
            with store.connect() as db:
                populate(db, previous, size, random, needle)
            with store.connect() as db:
                db.execute("BEGIN")
                samples = []
                for _ in range(6):
                    start = perf_counter()
                    shortlist = semantic_matches(db, MODEL, needle, STAMP, 24)
                    samples.append(round((perf_counter() - start) * 1000, 2))
                    assert len(shortlist) == min(size, 24) and max(shortlist, key=shortlist.get) == "0"
            yield {"facts": size, "dimensions": DIMENSIONS, "first_scan_ms": samples[0],
                   "warm_samples_ms": samples[1:], "median_warm_ms": median(samples[1:]), "nearest_id": "0"}
            previous = size


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", type=int, nargs="*", default=[1_000, 10_000, 100_000])
    options = parser.parse_args()
    if options.sizes != sorted(set(options.sizes)) or any(size < 1 for size in options.sizes):
        parser.error("Supply increasing, positive archive sizes.")
    for row in measure(options.sizes):
        print(json.dumps(row), flush=True)
