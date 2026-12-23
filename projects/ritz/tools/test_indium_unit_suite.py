"""projects/indium/test's Python unit tests pass.

`./rz test indium` runs only the package's `.ritz` suites, so this is what puts
the `.py` ones in the gate. The integration tests boot a guest or build a
package, and are left to the boot jobs.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]


@pytest.mark.integration  # one nested pytest, ~5 s
def test_indium_python_unit_tests_pass(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
         "--disable-plugin-autoload", f"--basetemp={tmp_path / 'indium'}",
         "-m", "not integration", "projects/indium/test"],
        cwd=REPO, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-2000:]
