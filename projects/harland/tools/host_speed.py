#!/usr/bin/env python3
"""host_speed.py CPUPERF: the host's at-speed reading in ritzlib.speed's ticks.

Runs CPUPERF (rperf's cpuperf) pinned to each CPU this process may use and
takes the median of their readings: on a hybrid CPU the fastest is a
performance core, and a guest on the efficiency cores would read slow
beside it on a quiet host. Each CPU's reading goes to stderr.

A loaded host reads slow too, so this run's median alone cannot say how
fast the host is at its best. Each run's median is kept in a per-machine
cache (keyed by the CPU model and the workload's source, WORKLOAD), and the
floor is the
lower of this run's and the cache's quiet reading: the AGREE-th fastest
median of the last KEEP runs within MAX_AGE_S. A reading enters the floor
only when AGREE runs were at least that fast, so one freak reading does not
move it, and the cache forgets a host that changed within MAX_AGE_S. A
floor too fast leaves swaps unjudged (INCONCLUSIVE), never passed.

The key is the source, not cpuperf's bytes: every compiler change rebuilds
cpuperf, and a cache started again with each build would hold only the
runs since, on a busy host all loaded, so its floor would be a loaded
host's and a loaded boot would be judged against it. A compiler that makes
the workload slower leaves the floor too fast, the safe side; one that
makes it faster is beaten by this run.

Prints `FLOOR<TAB>NOTE`, the note saying where the floor came from and what
this run read. A missing, corrupt or unwritable cache falls back to this
run's reading and says so in the note.
"""

import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AGREE = 3  # runs that must read at least as fast as the floor
KEEP = 20  # the most recent runs kept
MAX_AGE_S = 30 * 24 * 3600  # a run older than this is forgotten
ROOT = Path(__file__).resolve().parents[3]
# The sources whose instructions cpuperf times.
WORKLOAD = [
    ROOT / "projects" / "ritz" / "ritzlib" / "speed.ritz",
    ROOT / "projects" / "rperf" / "cpu" / "main.ritz",
]


def reading_on(cpuperf: str, cpu: int) -> int:
    """cpuperf's ticks with it pinned to `cpu`."""
    done = subprocess.run(
        [cpuperf],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
        preexec_fn=lambda: os.sched_setaffinity(0, {cpu}),
    )
    return int(done.stdout.strip())


def host_ticks(readings: list[int]) -> int:
    """The median of the CPUs' readings, rounded down."""
    return int(statistics.median(readings))


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def cache_file(workload: list[Path]) -> Path:
    """The cache for this CPU model and this workload's source."""
    digest = hashlib.sha256(cpu_model().encode())
    for source in workload:
        digest.update(source.read_bytes())
    key = digest.hexdigest()[:16]
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "rz" / f"host_speed-{key}.json"


def recent(runs: list[dict], now: float) -> list[dict]:
    """The runs within MAX_AGE_S, the latest KEEP of them, oldest first."""
    kept = [r for r in runs if now - r["at"] <= MAX_AGE_S]
    return sorted(kept, key=lambda r: r["at"])[-KEEP:]


def quiet_reading(runs: list[dict]) -> int | None:
    """The AGREE-th fastest run's ticks; None with fewer runs."""
    ticks = sorted(r["ticks"] for r in runs)
    return ticks[AGREE - 1] if len(ticks) >= AGREE else None


def load(path: Path) -> tuple[list[dict], str | None]:
    """The cached runs, and a note when the cache could not be read."""
    try:
        runs = json.loads(path.read_text())["runs"]
        if not all(
            isinstance(r["ticks"], int) and isinstance(r["at"], (int, float))
            for r in runs
        ):
            raise ValueError("a run without ticks and a time")
        return runs, None
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [], f"cache {path} unreadable ({e}), starting it again"


def store(path: Path, runs: list[dict]) -> str | None:
    """Write the runs whole or not at all; a note when it failed."""
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump({"runs": runs}, f)
        os.replace(tmp, path)
        return None
    except OSError as e:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
        return f"cache {path} not written ({e})"


def floor(path: Path, now_ticks: int, now: float) -> tuple[int, str]:
    """The floor and its note; records this run in the cache."""
    runs, unread = load(path)
    runs = recent(runs, now)
    quiet = quiet_reading(runs)
    if quiet is not None and quiet < now_ticks:
        ticks, said = (
            quiet,
            f"from the cache, reached by {AGREE} of its {len(runs)} runs",
        )
    else:
        ticks, said = now_ticks, "from this run"
    unwritten = store(path, recent(runs + [{"ticks": now_ticks, "at": now}], now))
    notes = [n for n in (unread, unwritten) if n]
    return ticks, "; ".join(
        [f"host floor {ticks} ticks {said}, this run {now_ticks}"] + notes
    )


def main(cpuperf: str) -> int:
    cpus = sorted(os.sched_getaffinity(0))
    readings = [reading_on(cpuperf, cpu) for cpu in cpus]
    pairs = " ".join(f"{cpu}:{ticks}" for cpu, ticks in zip(cpus, readings))
    print(f"host cpu ticks {pairs}", file=sys.stderr)
    try:
        path = cache_file(WORKLOAD)
    except OSError as e:
        now_ticks = host_ticks(readings)
        print(
            f"{now_ticks}\thost floor {now_ticks} ticks from this run; no cache ({e})"
        )
        return 0
    ticks, note = floor(path, host_ticks(readings), time.time())
    print(f"{ticks}\t{note}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
