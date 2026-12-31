"""The WiFi boot's wait for a restarted netd (projects/harland/tools/wifi_session.py):
the services' lines about the new netd count in whatever order they land
around svcd's `started` line, and the previous netd's never count."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
from wifi_session import netds_started, radio_settled  # noqa: E402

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


def test_a_kernel_line_inside_svcds_started_line_does_not_hide_it():
    # Train 7's gate (f7ecb6d53d5f): the kernel logs while svcd's line is
    # going out, and COM1 has it in the middle.
    cut = BOOT.replace(
        b"[svcd] started netd pid 4 job 2",
        b"[svcd] started n[    4.595075] [device] nic: owner pid 2 told to exit for pid 4\r\n"
        b"[    4.595101] [quiesce] pid 2\r\netd pid 4 job 2",
    )
    assert radio_settled(cut, 1)
    assert netds_started(cut) == 1, "the session waits for the one after it"


def test_a_kernel_line_inside_a_services_line_does_not_hide_it():
    cut = BOOT.replace(b"the radio is ours", b"the ra[    4.700000] [net] up\r\ndio is ours")
    assert radio_settled(cut, 1)


def test_a_kernel_line_is_still_read_where_it_cut_a_line():
    # "netd pid 4 died" lands inside a shell line: what follows is the next netd's.
    cut = TRAIN_13_ORDER.replace(
        b"[   25.219802] [net] netd pid 4 died", b"/> [   25.219802] [net] netd pid 4 died"
    ).replace(b"[svcd] stopped netd pid 4\n", b"")
    assert radio_settled(cut, 2)
