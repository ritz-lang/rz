"""The svcd test, read from the log of the services' svcd (session_suite.py).

The image's /etc/services holds svcd's two test manifests
(harland/svc/test/fixtures/services) beside its own. svcd starts svc_probe,
which crashes once, and refuses bad_irq, all while the boot reaches its
shell; `svcd_checks` waits for the restarted probe to settle and reads the
rest from /run/svcd.log:

  each run of the probe holds exactly its manifest's capability, in a job of
  its own, and is refused what the manifest does not grant
  each run is a marked service, as the manifest's `cpu = "service"` asks,
  homed off the boot CPU
  the crashed probe comes back after 250 ms
  the manifest asking for an IRQ is refused by name and never started
"""

from __future__ import annotations

import re

from session_guest import Guest

SVCD_LOG = "/run/svcd.log"
STEADY = "[svc_probe] steady"
STEADY_POLLS = 20
RUN = re.compile(r"^\[svc_probe\] job (\d+) caps(.*)$")
# The probe's one capability, the manifest's NAMESPACE, as `type:rights`.
MANIFEST_CAPS = " 7:2571"
NOT_GRANTED = ("channel", "resolver", "spawn", "gpu")
MARKED = re.compile(r"^\[svc_probe\] class service home [1-9]")


def _svcd_log(guest: Guest) -> list[str]:
    lines: list[str] = []
    for _ in range(STEADY_POLLS):
        lines = guest.capture(f"cat {SVCD_LOG}")
        if any(line.startswith(STEADY) for line in lines):
            break
        guest.capture("sleep 1")
    return lines


def svcd_checks(guest: Guest) -> None:
    log = _svcd_log(guest)
    text = "\n".join(log)

    def logged(line: str, what: str) -> None:
        guest.verdict(line in text, what, text[-1500:])

    guest.verdict(b"[init] the services' svcd started" in guest.con.seen, "init started svcd")
    logged("[svcd] refused bad_irq.toml: kind `irq` is never grantable",
           "the IRQ manifest is refused by name")
    guest.verdict("[svcd] started bad_irq" not in text, "the IRQ manifest's service never starts")

    runs = [m.groups() for m in map(RUN.match, log) if m]
    guest.verdict(len(runs) == 2, "the probe ran twice", f"{runs}\n{text[-1500:]}")
    guest.verdict(all(caps == MANIFEST_CAPS for _, caps in runs),
                  "each run holds exactly the manifest's NAMESPACE", str(runs))
    jobs = [job for job, _ in runs]
    guest.verdict(len(set(jobs)) == len(runs) and "0" not in jobs,
                  "each run is in a job of its own", str(jobs))
    marked = sum(1 for line in log if MARKED.match(line))
    guest.verdict(marked == 2, "both runs are a marked service homed off the boot CPU",
                  f"{marked} of the runs")
    for what in NOT_GRANTED:
        count = sum(line.startswith(f"[svc_probe] refused {what}: EPERM") for line in log)
        guest.verdict(count == 2, f"both runs are refused {what} with EPERM", f"{count} refusals")
    guest.verdict("[svc_probe] LEAK" not in text, "the probe got nothing it was not granted")
    logged("[svc_probe] crashing", "the probe's first run crashes")
    logged("[svcd] svc_probe exited 3", "svcd sees the crash")
    logged("[svcd] restarting svc_probe in 250 ms", "svcd restarts the probe after 250 ms")
    logged(STEADY, "the restarted probe settles")
