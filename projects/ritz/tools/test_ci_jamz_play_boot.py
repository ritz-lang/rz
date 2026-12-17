"""CI boots harland and plays a WAV + FLAC playlist and an MP3 with jamz.

projects/harland/tools/test_jamz_play_boot.sh boots ICH9 HD Audio with
QEMU's wav audiodev and has jamz_play_boot play what the script lists in
/test/jamz/playlist.m3u; the capture must hold the reference
(harland/tools/jamz_reference.py for the playlist, FFmpeg's decode for the
MP3). These pin main.yml's wiring: both modes run, on the built image, and
their logs are uploaded.
"""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
SCRIPT = "projects/harland/tools/test_jamz_play_boot.sh"
TIER1_SCRIPT = "projects/harland/tools/test_tier1_boot.sh"


def _build_all() -> list[dict]:
    return yaml.safe_load(ci_local.WORKFLOW.read_text())["jobs"]["build-all"]["steps"]


def _step_index(steps: list[dict], script: str) -> int:
    hits = [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]
    assert len(hits) == 1, f"want exactly one build-all step running {script}, got {hits}"
    return hits[0]


@pytest.mark.unit
def test_both_modes_run_on_the_built_image_after_the_tier1_boot_and_before_the_upload():
    steps = _build_all()
    i = _step_index(steps, SCRIPT)
    # The Tier-1 boot is three steps, one per boot.
    tier1 = [j for j, s in enumerate(steps) if TIER1_SCRIPT in str(s.get("run", ""))]
    assert len(tier1) == 3 and i > max(tier1)
    uploads = [j for j, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > i, "the jamz logs must be uploaded too"
    step = steps[i]
    assert ci_local.is_boot_step(step["name"]), "judged with the other boots"
    assert "continue-on-error" not in step and "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    runs = [ln for ln in step["run"].splitlines() if SCRIPT in ln]
    assert [ln.split()[-1] for ln in runs] == ["playlist", "mp3"]
    for ln in runs:
        assert "SKIP_BUILD=1" in ln, "the step must consume the OS image, not build it"
        assert "boot-logs" in ln


# Runs bash.
@pytest.mark.integration
def test_an_unknown_mode_is_a_usage_error():
    done = subprocess.run(["bash", str(REPO / SCRIPT), "ogg"], capture_output=True, text=True,
                          timeout=30)
    assert done.returncode == 2
    assert "usage:" in done.stderr
