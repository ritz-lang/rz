"""The host's speed floor for the live-swap judge
(projects/harland/tools/host_speed.py): the median of the host's CPUs, or
the quietest reading its cache agrees on."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
import host_speed  # noqa: E402


@pytest.mark.unit
def test_a_hybrid_host_reads_its_median_cpu_not_its_fastest():
    performance, efficiency = [19_000] * 4, [37_000] * 5
    assert host_speed.host_ticks(performance + efficiency) == 37_000


@pytest.mark.unit
@pytest.mark.parametrize(
    "readings, ticks", [([36_000], 36_000), ([20_000, 30_001], 25_000)]
)
def test_host_ticks_is_the_median(readings, ticks):
    assert host_speed.host_ticks(readings) == ticks


@pytest.mark.integration
def test_each_reading_runs_pinned_to_its_cpu(tmp_path):
    # A stand-in cpuperf that prints the CPU it was pinned to.
    fake = tmp_path / "cpuperf"
    fake.write_text(
        f"#!{sys.executable}\nimport os\nprint(1000 + min(os.sched_getaffinity(0)))\n"
    )
    fake.chmod(0o755)
    cpu = max(host_speed.os.sched_getaffinity(0))
    assert host_speed.reading_on(str(fake), cpu) == 1000 + cpu


NOW = 1_800_000_000.0
DAY = 24 * 3600


def cached(path: Path, *ticks: int, age_s: float = 60.0) -> None:
    runs = [{"ticks": t, "at": NOW - age_s - i} for i, t in enumerate(ticks)]
    path.write_text(json.dumps({"runs": runs}))


def kept(path: Path) -> list[int]:
    return [r["ticks"] for r in json.loads(path.read_text())["runs"]]


@pytest.mark.unit
def test_a_loaded_host_takes_the_quiet_floor_from_its_cache(tmp_path):
    cache = tmp_path / "speed.json"
    cached(cache, 17_400, 17_900, 18_300, 19_000)
    ticks, note = host_speed.floor(cache, 46_000, NOW)
    assert ticks == 18_300, note
    assert "from the cache" in note and "this run 46000" in note, note
    assert 46_000 in kept(cache), "this run is recorded"


@pytest.mark.unit
def test_a_host_with_no_cache_takes_this_run(tmp_path):
    cache = tmp_path / "rz" / "speed.json"
    ticks, note = host_speed.floor(cache, 46_000, NOW)
    assert ticks == 46_000 and "from this run" in note, note
    assert kept(cache) == [46_000], "the cache is started"


@pytest.mark.unit
def test_a_corrupt_cache_takes_this_run_and_says_so(tmp_path):
    cache = tmp_path / "speed.json"
    for junk in ("{not json", '{"runs": [{"ticks": "fast"}]}', "[]"):
        cache.write_text(junk)
        ticks, note = host_speed.floor(cache, 21_000, NOW)
        assert ticks == 21_000 and "unreadable" in note, note
        assert kept(cache) == [21_000], "started again"


@pytest.mark.unit
def test_an_unwritable_cache_still_gives_a_floor(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("")
    ticks, note = host_speed.floor(blocked / "speed.json", 21_000, NOW)
    assert ticks == 21_000 and "not written" in note, note


@pytest.mark.unit
def test_one_freak_fast_reading_does_not_set_the_floor(tmp_path):
    cache = tmp_path / "speed.json"
    cached(cache, 900, 40_000, 41_000)
    ticks, note = host_speed.floor(cache, 42_000, NOW)
    assert ticks == 41_000, note


@pytest.mark.unit
def test_the_cache_forgets_old_runs(tmp_path):
    cache = tmp_path / "speed.json"
    cached(cache, 17_000, 17_100, 17_200, age_s=host_speed.MAX_AGE_S + DAY)
    ticks, note = host_speed.floor(cache, 30_000, NOW)
    assert ticks == 30_000, note
    assert kept(cache) == [30_000], "the old runs dropped"


@pytest.mark.unit
def test_the_cache_keeps_only_the_latest_runs(tmp_path):
    cache = tmp_path / "speed.json"
    cached(cache, *range(10_000, 10_000 + 3 * host_speed.KEEP, 3))
    host_speed.floor(cache, 50_000, NOW)
    runs = kept(cache)
    assert len(runs) == host_speed.KEEP and runs[-1] == 50_000, runs


@pytest.mark.unit
def test_a_quiet_run_beats_the_cache(tmp_path):
    cache = tmp_path / "speed.json"
    cached(cache, 20_000, 21_000, 22_000)
    ticks, note = host_speed.floor(cache, 17_000, NOW)
    assert ticks == 17_000 and "from this run" in note, note


def sources(tmp_path: Path, *texts: str) -> list[Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, text in enumerate(texts):
        p = tmp_path / f"workload{i}.ritz"
        p.write_text(text)
        paths.append(p)
    return paths


@pytest.mark.unit
def test_a_rebuilt_cpuperf_keeps_the_hosts_cache(tmp_path, monkeypatch):
    # Every compiler change rebuilds cpuperf; a cache started again by each
    # rebuild holds only the loaded runs since, and its floor is a loaded
    # host's.
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    workload = sources(tmp_path, "fn workload()\n", "fn main()\n")
    assert host_speed.cache_file(workload) == host_speed.cache_file(list(workload))
    key = host_speed.cache_file(workload)
    assert key.parent == tmp_path / "cache" / "rz", key


@pytest.mark.unit
def test_a_changed_workload_starts_a_new_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    before = host_speed.cache_file(sources(tmp_path / "a", "fn workload()\n"))
    after = host_speed.cache_file(sources(tmp_path / "b", "fn workload() # 2x\n"))
    assert before != after


@pytest.mark.unit
def test_the_workload_is_ritzlib_speed_and_cpuperf(tmp_path):
    names = {p.name for p in host_speed.WORKLOAD}
    assert names == {"speed.ritz", "main.ritz"}, names
    assert all(p.is_file() for p in host_speed.WORKLOAD), host_speed.WORKLOAD
