"""shell_session.Console.type_bytes: a burst goes out at once, up to what the
guest's line discipline holds.

QEMU's UART takes bytes from the socket only as its FIFO frees, so there is
no need to pace them; the limit is the guest's 256-byte edit line and echo
queue (projects/harland/kernel/src/tty/ldisc.ritz). The guest end here is the
other half of a socket pair, so no guest is booted.
"""

from __future__ import annotations

import io
import socket
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import shell_session as ss  # noqa: E402
from case_table import assert_rows  # noqa: E402

# A line as long as login_session.py's longest, typed at the old 20 ms a byte,
# took 1.2 s.
LINE = "echo '    println(\"{adler32(text.ptr, text.len)}\")' >> checksum/src/main.ritz"


def _pair() -> tuple[ss.Console, socket.socket]:
    ours, guest = socket.socketpair()
    guest.settimeout(2)
    return ss.Console(ours, io.BytesIO()), guest


def _read(guest: socket.socket, n: int) -> bytes:
    got = b""
    while len(got) < n:
        got += guest.recv(n - len(got))
    return got


def _a_line_is_typed_at_once():
    con, guest = _pair()
    start = time.monotonic()
    con.type_line(LINE)
    took = time.monotonic() - start
    assert _read(guest, len(LINE) + 1) == (LINE + "\r").encode()
    assert took < 0.1, f"{len(LINE) + 1} bytes took {took:.2f} s"


def _a_burst_the_size_of_the_guest_line_is_typed():
    con, guest = _pair()
    con.type_bytes(b"x" * ss.TYPE_BURST_MAX)
    assert _read(guest, ss.TYPE_BURST_MAX) == b"x" * ss.TYPE_BURST_MAX


def _a_burst_longer_than_the_guest_line_is_refused_and_nothing_is_sent():
    con, guest = _pair()
    try:
        con.type_bytes(b"x" * (ss.TYPE_BURST_MAX + 1))
    except ValueError as exc:
        assert "257 bytes typed at once" in str(exc), exc
    else:
        raise AssertionError("a 257-byte burst was not refused")
    guest.setblocking(False)
    try:
        sent = guest.recv(1)
    except BlockingIOError:
        return
    raise AssertionError(f"the refused burst still sent {sent!r}")


def _a_guest_that_hung_up_takes_nothing():
    con, guest = _pair()
    guest.close()
    con.type_line("exit")


def _deckards_checkout_check_types_long_paths_in_lines_that_fit():
    """deckard_session.checkout_matches batches paths by bytes: four long
    names would not fit one line, and every file is still checked once."""
    import deckard_session
    want = {f"projects/deckard/lib/object/{'n' * 50}_{i}.ritz": "0" * 64 for i in range(9)}
    typed: list[str] = []
    deckard_session.checkout_matches(lambda line, what, check: typed.append(line),
                                     want, "/tmp/scplike", "clone")
    assert all(len(line) + 1 <= ss.TYPE_BURST_MAX for line in typed), typed
    named = [w for line in typed for w in line.split()[1:]]
    assert sorted(named) == sorted(f"/tmp/scplike/{p}" for p in want)


# A logout as login_session.py's log_out reads it: job 3's key, the home's
# lock and authd's end of the session, then the next prompt.
WIPED = b"[   18.807292] [keys] job 3 ended: 1 home key(s) wiped of 1 held\r\n"
ENDED = b"authd: session job 3 ended\r\n"
LOCKED = b"[   18.900331] kfs: 1 home(s) locked\r\n"
PROMPT_BACK = b"login: "
LOGOUT_TIMEOUT_S = 0.6


def _log_out(guest_says: bytes) -> tuple[bool, str]:
    """What log_out made of a guest that printed `guest_says` after `exit`:
    its verdict, and the PASS and FAIL lines it printed."""
    import contextlib
    import login_session
    con, guest = _pair()
    session = login_session.Session(con, LOGOUT_TIMEOUT_S, 1, "harland", "harland", "new",
                                    None, None, None)
    guest.sendall(b"exit\r\nGoodbye!\r\nsession: job 3 logging out\r\n" + guest_says)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        back = session.log_out("3")
    return back, printed.getvalue()


def _the_end_before_the_lock_passes():
    back, printed = _log_out(WIPED + ENDED + LOCKED + PROMPT_BACK)
    assert back, printed
    assert "FAIL" not in printed, printed


def _a_missing_lock_fails_by_its_name_and_reports_the_rest():
    back, printed = _log_out(WIPED + ENDED + PROMPT_BACK)
    assert not back, printed
    assert "FAIL: the home locks with the last session's key" in printed, printed
    assert "PASS: the logout wipes the home key" in printed, printed
    assert "PASS: `exit` ends the session" in printed, printed


def _the_prompt_before_the_lock_fails():
    back, printed = _log_out(WIPED + ENDED + PROMPT_BACK + b"\r\n" + LOCKED)
    assert not back, printed
    assert "FAIL: `login: ` comes only after the key is wiped" in printed, printed


@pytest.mark.unit
def test_log_out_takes_the_logout_lines_in_any_order_but_the_prompt_last():
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("authd's end before the home's lock passes", (_the_end_before_the_lock_passes,)),
        ("a missing lock fails by its name and reports the rest",
         (_a_missing_lock_fails_by_its_name_and_reports_the_rest,)),
        ("`login: ` before the home's lock fails", (_the_prompt_before_the_lock_fails,)),
    ])


OPENED_JIMMY = b"[   23.284406] kfs: /home/jimmy: its own dataset now, 0 files moved in, 38 ms\r\n"
SHELL_UP = b"session: job 4 console\r\nsession: shell is pid 354\r\n\r\nrzsh\r\n\r\n~> "
STARTED_4 = b"login: session job 4 started\r\n"


def _log_in(guest_says: bytes) -> tuple[str | None, str, bytes]:
    """What log_in made of a guest that printed `guest_says` after the
    password: the job, the PASS and FAIL lines, and what it left unread."""
    import contextlib
    import login_session
    con, guest = _pair()
    session = login_session.Session(con, LOGOUT_TIMEOUT_S, 1, "jimmy", "jimmy", "new",
                                    None, None, None)
    guest.sendall(b"password: " + OPENED_JIMMY + guest_says)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        job = session.log_in("jimmy", login_session.MADE)
    return job, printed.getvalue(), con.buf


def _login_before_the_shell_passes():
    job, printed, _ = _log_in(STARTED_4 + SHELL_UP)
    assert job == "4", printed
    assert "FAIL" not in printed, printed


def _login_after_the_shells_prompt_passes_and_is_read():
    # login says so once authd has answered; the shell its session started
    # may print its prompt first.
    job, printed, left = _log_in(SHELL_UP + b"\r\n" + STARTED_4)
    assert job == "4", printed
    assert "FAIL" not in printed, printed
    assert STARTED_4 not in left, left


def _no_login_line_fails():
    job, printed, _ = _log_in(SHELL_UP)
    assert job is None, printed
    assert "FAIL: jimmy logs in to an rzsh prompt" in printed, printed


@pytest.mark.unit
def test_log_in_takes_logins_line_and_the_shells_prompt_in_any_order():
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("login's line before the shell passes", (_login_before_the_shell_passes,)),
        ("login's line after the shell's prompt passes, and is read",
         (_login_after_the_shells_prompt_passes_and_is_read,)),
        ("no login line fails", (_no_login_line_fails,)),
    ])


@pytest.mark.unit
def test_type_bytes_sends_a_burst_at_once_up_to_the_guest_line():
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("a line is typed at once", (_a_line_is_typed_at_once,)),
        ("a burst the size of the guest line is typed", (_a_burst_the_size_of_the_guest_line_is_typed,)),
        ("a burst longer than the guest line is refused and nothing is sent",
         (_a_burst_longer_than_the_guest_line_is_refused_and_nothing_is_sent,)),
        ("a guest that hung up takes nothing", (_a_guest_that_hung_up_takes_nothing,)),
        ("deckard's checkout check types long paths in lines that fit",
         (_deckards_checkout_check_types_long_paths_in_lines_that_fit,)),
    ])
