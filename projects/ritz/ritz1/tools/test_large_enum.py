"""ritz1's time on an enum grows no worse than with the square of its variants.

wx's Win32kCall has 1,540 variants.  Laying an enum out used to restart the
variant list for every variant, and every `return` in the generated `from` lays
it out again: a cube, 11 s of CPU for 1,316 variants in each module that
imported the enum, 0.12 s without it.

The suite lives in ritz1/tools because it times the built compiler, which
`make ritz1-tools-unit` builds first.  Under tools/test_ritz1_*.py the train
precheck ran it on whatever ritz1 an earlier tree had left, and timed that.
"""

import resource
import subprocess
from pathlib import Path

import pytest

RITZ = Path(__file__).resolve().parents[2]
RITZ1 = RITZ / "ritz1" / "build" / "ritz1"

SMALL = 400
LARGE = 1600
# Measured at 4x the variants: 11x the CPU, and 97x with the cube.
MAX_RATIO = 40


def _compile_cpu_s(tmp_path: Path, variants: int) -> float:
    source = tmp_path / f"calls{variants}.ritz"
    source.write_text(
        "import ritzlib.option { Option }\n\npub enum Call: u16\n"
        + "".join(f"    Variant{i} = {i}\n" for i in range(variants))
    )
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
    subprocess.run(
        [RITZ1, source, "-o", source.with_suffix(".ll"), "-I", RITZ],
        check=True, capture_output=True, timeout=120,
    )
    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime - before


def test_enum_compile_time_is_not_cubic(tmp_path):
    if not RITZ1.exists():
        pytest.fail(f"no ritz1 at {RITZ1}; run `make -C {RITZ} ritz1-bootstrap`")
    small = _compile_cpu_s(tmp_path, SMALL)
    large = _compile_cpu_s(tmp_path, LARGE)
    assert large < MAX_RATIO * small, f"{SMALL} variants {small:.3f}s, {LARGE} variants {large:.3f}s"
