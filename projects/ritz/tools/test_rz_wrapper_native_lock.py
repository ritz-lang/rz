"""`./rz` builds the native rz once, however many callers race for it.

The wrapper's `ensure_native` builds projects/rz with rz0 when its binary or
stamp is missing or stale. Callers that start together on a fresh checkout
(xdist workers each reaching `rz list`) must not each run that build: one
builds under the lock, the rest wait and find the stamp current.

The real wrapper runs in a fake root whose `rz0` counts its builds, so no
compiler runs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[3]

FAKE_RZ0 = """\
#!/bin/sh
# Stands in for rz0: `build rz --compiler ritz0` makes the native binary.
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
[ "$1 $2" = "build rz" ] || { echo "fake rz0: unexpected: $*" >&2; exit 2; }
echo build >> "$root/builds.log"
sleep 1
mkdir -p "$root/projects/rz/build/debug"
printf '#!/bin/sh\\necho listed\\n' > "$root/projects/rz/build/debug/rz"
chmod +x "$root/projects/rz/build/debug/rz"
"""


@pytest.fixture
def fake_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    shutil.copy2(REPO / "rz", root / "rz")
    (root / "tools" / "rz-routes").write_text("list        native\n")
    (root / "rz0").write_text(FAKE_RZ0)
    (root / "rz0").chmod(0o755)
    return root


def _env(tmp_path: Path) -> dict[str, str]:
    # The fake root is no repository: stop git's search at tmp_path.
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(tmp_path))
    env.pop("RZ_IMPL", None)
    return env


def test_concurrent_callers_build_native_rz_once(fake_root, tmp_path):
    env = _env(tmp_path)
    procs = [subprocess.Popen([str(fake_root / "rz"), "list"], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True)
             for _ in range(4)]
    results = [p.communicate(timeout=60) + (p.returncode,) for p in procs]
    for out, err, rc in results:
        assert rc == 0, err
        assert out == "listed\n", (out, err)
    builds = (fake_root / "builds.log").read_text().splitlines()
    assert builds == ["build"], f"{len(builds)} builds of native rz, want 1"


def test_a_current_stamp_builds_nothing(fake_root, tmp_path):
    env = _env(tmp_path)
    for _ in range(2):
        r = subprocess.run([str(fake_root / "rz"), "list"], env=env,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
    assert (fake_root / "builds.log").read_text().splitlines() == ["build"]
