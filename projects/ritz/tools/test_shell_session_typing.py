"""shell_session.Console.type_bytes: a burst goes out at once, up to what the
guest's line discipline holds.

QEMU's UART takes bytes from the socket only as its FIFO frees, so there is
no need to pace them; the limit is the guest's 256-byte edit line and echo
queue (projects/harland/kernel/src/tty/ldisc.ritz). The guest end here is the
other half of a socket pair, so no guest is booted.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import socket
import sys
import threading
import time
from pathlib import Path
from unittest import mock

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


# A logout as login_session.py's log_out reads it: job 3's key and that of
# job 4, its account's services, the home's lock and authd's end of the session, then the next prompt.
WIPED = (b"[   18.807292] [keys] job 3 ended: 0 home key(s) wiped of 1 held\r\n"
         b"[   18.811430] [keys] job 4 ended: 1 home key(s) wiped of 1 held\r\n")
ENDED = b"authd: session job 3 ended\r\n"
LOCKED = b"[   18.900331] kfs: 1 home(s) locked\r\n"
PROMPT_BACK = b"login: "
LOGOUT_TIMEOUT_S = 0.6


def _log_out(guest_says: bytes) -> tuple[bool, str]:
    """What log_out made of a guest that printed `guest_says` after `exit`:
    its verdict, and the PASS and FAIL lines it printed."""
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
    assert "FAIL: the home locks with it" in printed, printed
    assert "PASS: the key is wiped with the job of the account's services" in printed, printed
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
# The first command after the login, as the guest echoes and answers it.
CAT = "cat /home/jimmy/keepsake"
CAT_SAYS = CAT.encode() + b"\r\nstill-here-after-the-reboot\r\n~> "


def _log_in(guest_says: bytes, later: bytes = b"",
            then_cat: bool = False) -> tuple[str | None, str, bytes]:
    """What log_in made of a guest that printed `guest_says` after the
    password, and `later` only once the console had read that: the job, the
    PASS and FAIL lines, and what it left unread. With then_cat, the first
    command runs too (the guest's answer, CAT_SAYS, ends `later` or follows
    guest_says) and its check is among the lines."""
    import login_session
    con, guest = _pair()
    session = login_session.Session(con, LOGOUT_TIMEOUT_S, 1, "jimmy", "jimmy", "new",
                                    None, None, None)
    guest.sendall(b"password: " + OPENED_JIMMY + guest_says)
    if later:
        # The console's first read takes all of guest_says; `later` is in
        # the socket only after it, so no read can join the two.
        first_recv = con._recv

        def recv_then_say_the_rest() -> bool:
            con._recv = first_recv
            got = first_recv()
            guest.sendall(later)
            return got
        con._recv = recv_then_say_the_rest
    elif then_cat:
        guest.sendall(CAT_SAYS)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        job = session.log_in("jimmy", login_session.MADE)
        if then_cat and job is not None:
            session.run_line(CAT, lambda p: p == ["still-here-after-the-reboot"],
                             "the first command's output")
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


def _first_command_passes(guest_says: bytes, later: bytes = b""):
    # The first command's output is its own: no line end that login's line
    # left behind, so its echo does not read as output (train 78422f771ead
    # login boot, line 23786).
    job, printed, _ = _log_in(guest_says, later, then_cat=True)
    assert job == "4", printed
    assert "FAIL" not in printed, printed
    assert f"PASS: `{CAT}`: the first command's output" in printed, printed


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
        ("login's line before the shell, then the first command passes",
         (lambda: _first_command_passes(STARTED_4 + SHELL_UP),)),
        ("login's line after the prompt, its line end in the same read, "
         "then the first command passes",
         (lambda: _first_command_passes(SHELL_UP + STARTED_4),)),
        ("login's line after the prompt, its line end in a later read, "
         "then the first command passes",
         (lambda: _first_command_passes(SHELL_UP + STARTED_4[:-2], STARTED_4[-2:] + CAT_SAYS),)),
        ("no login line fails", (_no_login_line_fails,)),
    ])


# A guest that logs an account in over serial. login's line comes LATE_S after
# the shell's prompt, or as soon as a command's first byte is echoed: that is
# where it landed in train 3's gate (d3dfb581e477), which read `uname -n`'s
# answer as ['name -n', 'lab1'].
HOSTNAME = "lab1"
UNAME = "uname -n"
STARTED_15 = b"login: session job 15 started\n"
LATE_S = 0.3
DRIVER_TIMEOUT_S = 5.0


def _typed(guest: socket.socket) -> bytes:
    """One line as the driver types it, without its Enter."""
    line = b""
    while not line.endswith(b"\r"):
        line += _read(guest, 1)
    return line[:-1]


def _guest_logs_in(guest: socket.socket, answer: bytes) -> None:
    guest.sendall(b"sshd: listening on port 22\nlogin: ")
    guest.sendall(_typed(guest) + b"\r\npassword: ")
    _typed(guest)
    guest.sendall(b"\r\nsession: job 15 console\nsession: shell is pid 22\n\r\n~> ")
    guest.settimeout(LATE_S)
    try:
        first = guest.recv(1)
    except TimeoutError:
        first = b""
    guest.settimeout(DRIVER_TIMEOUT_S)
    guest.sendall(first + STARTED_15)
    rest = _typed(guest)
    guest.sendall(rest + b"\r\n" + answer + b"\r\n~> ")


def _first_answer(log_in_and_ask, answer: bytes) -> str | None:
    """What a driver said of the first command after a login: None when it
    passed, else its failure."""
    con, guest = _pair()
    guest.settimeout(DRIVER_TIMEOUT_S)
    ends = threading.Thread(target=_guest_logs_in, args=(guest, answer), daemon=True)
    ends.start()
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            log_in_and_ask(con)
        except Exception as exc:  # noqa: BLE001 - each driver has its own Failure
            return f"{type(exc).__name__}: {exc}"
    ends.join(DRIVER_TIMEOUT_S)
    return None


def _ask(con: ss.Console) -> None:
    con.type_line(UNAME)
    problem = ss.wrong_answer(con.expect(ss.PROMPT, DRIVER_TIMEOUT_S) or b"", UNAME, [HOSTNAME])
    if problem:
        raise AssertionError(problem)


def _indium_run(con: ss.Console) -> None:
    import indium_run_session
    run = indium_run_session.Run(con, DRIVER_TIMEOUT_S, Path("/nonexistent"))
    run.log_in({"user": "ada", "password": "pw"})
    run.prints(UNAME, [HOSTNAME])


def _setup(con: ss.Console) -> None:
    import fde_session
    import setup_session
    boot = fde_session.Boot(con, None, None, None, DRIVER_TIMEOUT_S)
    with mock.patch.object(setup_session, "prints", _only_the_first(setup_session.prints)):
        setup_session.log_in(boot, {"user": "ada", "password": "pw", "hostname": HOSTNAME})


def _only_the_first(prints):
    """setup_session.prints for log_in's `uname -n`, which the guest here
    answers, and for none of the commands after it."""
    return lambda boot, command, want: prints(boot, command, want) if command == UNAME else None


def _disk(con: ss.Console) -> None:
    import disk_session
    args = argparse.Namespace(login="ada:pw", timeout=DRIVER_TIMEOUT_S, build=False)

    def bench(con, home, args):
        _ask(con)
        raise _Asked

    with mock.patch.object(disk_session, "bench", bench), contextlib.suppress(_Asked):
        disk_session.login_session(con, args)


class _Asked(Exception):
    """Ends a driver after its first command."""


def _console_password(con: ss.Console) -> None:
    import console_password_session as cps
    cps.Boot(con, DRIVER_TIMEOUT_S, None).console_login()
    _ask(con)


def _builder(con: ss.Console) -> None:
    import builder_session

    def first_line(*_):
        _ask(con)
        raise _Asked

    session = builder_session.BuilderSession(con, DRIVER_TIMEOUT_S, 1, "ada", "pw", "new",
                                             None, None, None)
    with mock.patch.object(session, "run_line", first_line), contextlib.suppress(_Asked):
        session.run()
        raise AssertionError("the builder's login failed")


@pytest.mark.unit
def test_a_driver_that_logs_in_types_only_after_logins_line():
    """One row per driver, and one each with a wrong answer, which must
    still fail."""
    sys.path[:0] = [str(REPO / "projects/indium/tools"), str(REPO / "projects/rperf/tools")]
    drivers = [("indium_run", _indium_run), ("setup", _setup), ("disk", _disk),
               ("console_password", _console_password), ("builder", _builder)]

    def reads_the_answer(driver):
        problem = _first_answer(driver, HOSTNAME.encode())
        assert problem is None, problem

    def refuses_a_wrong_one(driver):
        problem = _first_answer(driver, b"lab2")
        assert problem is not None and "printed ['lab2'], not ['lab1']" in problem, problem

    assert_rows(reads_the_answer, [(name, (driver,)) for name, driver in drivers])
    assert_rows(refuses_a_wrong_one, [(f"{name}, wrong answer", (driver,)) for name, driver in drivers])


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
