"""The WiFi boot's wait for a restarted netd (projects/harland/tools/wifi_session.py):
the services' lines about the new netd count in whatever order they land
around svcd's `started` line, and the previous netd's never count."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
from wifi_session import radio_settled  # noqa: E402

BOOT = (
    b"[svcd] started netd pid 4 job 2 from /bin/netd\n"
    b"[resolvd] serving\n"
    b"[resolvd] lease servers:\n"
    b"[netd] radio: pid 5 holds it\n"
    b"[wifid] the radio is ours\n"
    b"/> svc restart netd ; echo $? > /tmp/restart-status\n"
    b"[   25.213931] [quiesce] pid 4 status 0\n"
    b"[   25.219802] [net] netd pid 4 died (status 137): NetAddr NoDev, "
    b"its NIC reset and its attachments retired\n"
    b"[resolvd] netd's exchange was retired: attaching again\n"
    b"[svcd] stopped netd pid 4\n"
    b"[wifid] netd's exchange is gone: attaching again\n"
    b"[netd] the NIC is assigned to this process\n"
)

# Train 13's gate (5f10a97853cd): resolvd settled on netd pid 18 before svcd
# said it had started it.
TRAIN_13_ORDER = BOOT + (
    b"[netd] ready: generation 2 published\n"
    b"[resolvd] /sys/net/dns mounted\n"
    b"[resolvd] serving\n"
    b"[resolvd] lease servers:\n"
    b"[svcd] started netd pid 18 job 5 from /bin/netd\n"
    b"[svcd] passed: restarted netd pid 18 from /bin/netd\n"
    b"/> [netd] radio: pid 5 holds it\n"
    b"[wifid] the radio is ours\n"
)


def test_the_first_netd_settles():
    assert radio_settled(BOOT, 1)


def test_the_services_may_settle_before_svcd_says_it_started_netd():
    assert radio_settled(TRAIN_13_ORDER, 2)


def test_the_services_may_settle_after_svcd_says_it_started_netd():
    later = BOOT + (
        b"[svcd] started netd pid 18 job 5 from /bin/netd\n"
        b"[resolvd] lease servers:\n"
        b"[wifid] the radio is ours\n"
    )
    assert radio_settled(later, 2)


def test_the_previous_netds_lines_do_not_count():
    started = BOOT + b"[svcd] started netd pid 18 job 5 from /bin/netd\n"
    assert not radio_settled(started, 2)


def test_lines_before_the_previous_netd_ended_do_not_count():
    # Printed while pid 4 still served, though svcd's stop line comes later.
    early = (
        BOOT.replace(
            b"[   25.213931]",
            b"[resolvd] lease servers:\n[wifid] the radio is ours\n[   25.213931]",
        )
        + b"[svcd] started netd pid 18 job 5 from /bin/netd\n"
    )
    assert not radio_settled(early, 2)


def test_no_settling_without_the_new_netds_start():
    settled = BOOT + b"[resolvd] lease servers:\n[wifid] the radio is ours\n"
    assert not radio_settled(settled, 2)


def test_each_service_must_settle():
    only_resolvd = BOOT + (
        b"[resolvd] lease servers:\n[svcd] started netd pid 18 job 5 from /bin/netd\n"
    )
    assert not radio_settled(only_resolvd, 2)
