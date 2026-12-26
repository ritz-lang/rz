"""test_dev_services_boot.sh's serving_on_last_netd: resolvd serves on the
netd running now, judged from resolvd's own lines.

svcd logs `started netd pid N` after the spawn returns, so the netd it started
can be up, and resolvd serving on it, before that line: train 6's gate
(1d106ceed041) failed mode=prism on that order. resolvd says when it loses
netd (`netd's exchange was retired`) and when it serves again, in order, as
one process.
"""

import re
import subprocess
from pathlib import Path

import pytest
from case_table import assert_rows

SCRIPT = Path(__file__).resolve().parents[2] / "indium/tools/test_dev_services_boot.sh"

# The netd restart of the failing gate's mode=prism serial, trimmed.
RESTARTED = """\
[svcd] started netd pid 4 job 3 from /bin/netd
[resolvd] serving
[netd_check] killed netd pid 4
[resolvd] netd's exchange was retired: attaching again
[svcd] restarting netd in 250 ms
[netd] ready: generation 2 published
[resolvd] /sys/net/dns mounted
[resolvd] serving
[svcd] started netd pid 11 job 6 from /bin/netd
[netd_check] done
"""


def _serving(tmp_path: Path, log: str) -> bool:
    body = re.search(r"^serving_on_last_netd\(\) \{\n.*?^\}\n", SCRIPT.read_text(), re.S | re.M)
    assert body, "serving_on_last_netd is defined in the boot script"
    path = tmp_path / "serial.log"
    path.write_text(log)
    run = subprocess.run(["bash", "-c", body.group(0) + 'serving_on_last_netd "$1"', "-", str(path)])
    return run.returncode == 0


@pytest.mark.integration
def test_only_serving_after_the_last_retire_counts(tmp_path):
    def counts(log, want):
        assert _serving(tmp_path, log) is want

    assert_rows(counts, [
        ("serving after the last retire counts, whatever line svcd wrote later", (RESTARTED, True)),
        ("a retire with no serving after it does not count",
         (RESTARTED.replace("[resolvd] /sys/net/dns mounted\n[resolvd] serving\n", ""), False)),
        ("resolvd that never served does not count",
         ("[svcd] started netd pid 4 job 3 from /bin/netd\n", False)),
    ])
