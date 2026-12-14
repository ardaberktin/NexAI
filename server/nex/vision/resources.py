"""Sample the private service cgroups. Only aggregate resource use leaves the host."""

import os
from pathlib import Path
from threading import Lock
from time import monotonic


def totals():
    here = Path("/proc/self/cgroup").read_text().strip()
    if not here.startswith("0::/") or "\n" in here:
        return None
    archive = Path("/sys/fs/cgroup") / here[4:]
    if archive.name != "nex.service":
        return None
    memory = cpu = 0
    for group in (archive, archive.with_name("nex-live.service")):
        memory += int((group / "memory.current").read_text())
        stats = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
        cpu += int(stats["usage_usec"])
    return memory, cpu


class Resources:
    def __init__(self):
        self.lock = Lock()
        self.previous = None
        self.percent = None

    def sample(self):
        with self.lock:
            try:
                if not (counters := totals()):
                    return {}
            except (OSError, KeyError, ValueError):
                return {}
            memory, cpu = counters
            stamp = monotonic()
            if self.previous:
                last, previous_cpu = self.previous
                if stamp - last >= 0.5:
                    cores = os.cpu_count() or 1
                    ratio = (cpu - previous_cpu) / (stamp - last) / 1e6 / cores
                    self.percent = round(100 * max(0, min(ratio, 1)), 1)
                    self.previous = stamp, cpu
            else:
                self.previous = stamp, cpu
            return {"memory_mb": round(memory / 1048576, 1), "cpu_percent": self.percent}
