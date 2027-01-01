"""ltpbench_session.py: what it types at the prompt and what it reads back."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ltpbench_session as session


class FakeConsole:
    """Answers each typed line with `answer(line)`, followed by a prompt."""

    def __init__(self, answer):
        self.answer = answer
        self.typed = []

    def type_line(self, line):
        self.typed.append(line)

    def expect(self, marker, timeout):
        return self.answer(self.typed[-1])


def sysloop_answer(counted_ns, nocount_ns, kernel_box):
    def answer(line):
        if line.startswith("export LX_KERNEL="):
            kernel_box[0] = line.split("=", 1)[1]
        if line.startswith("cp "):
            return b"copied 0\n"
        if line.startswith("linux $HOME/sysloop "):
            calls = int(line.split()[2])
            counted = kernel_box[0] == session.DEFAULT_LXK
            tenths = counted_ns if counted else nocount_ns
            out = f"sysloop {calls} calls {calls * tenths // 10} ns {tenths} tenth-ns/call\n"
            if counted:
                out += f"lx: guest syscalls {calls + 40}\n"
            return out.encode()
        return b""
    return answer


class CounterTests(unittest.TestCase):
    def run_case(self, answer, words=("1000", "2")):
        con = FakeConsole(answer)
        with redirect_stdout(io.StringIO()) as out:
            rc, rows = session.counter_case(con, list(words), 60.0)
        return rc, rows, con.typed, out.getvalue()

    def test_alternates_the_kernels_and_reads_each_runs_time(self):
        rc, rows, typed, _ = self.run_case(sysloop_answer(1060, 1050, [session.DEFAULT_LXK]))
        self.assertEqual(rc, 0)
        self.assertEqual([r["kernel"] for r in rows],
                         [session.DEFAULT_LXK, session.NOCOUNT_LXK] * 2)
        self.assertEqual([r["tenth_ns_per_call"] for r in rows], [1060, 1050, 1060, 1050])
        self.assertEqual(rows[0]["syscalls"], 1040)
        self.assertIsNone(rows[1]["syscalls"])
        self.assertEqual(typed[-2:], [f"export LX_KERNEL={session.DEFAULT_LXK}",
                                      "linux $HOME/sysloop 1000 clock"])

    def test_fails_when_the_counting_lxk_counts_too_few(self):
        def answer(line):
            out = sysloop_answer(1060, 1050, box)(line)
            return out.replace(b"guest syscalls 1040", b"guest syscalls 3")
        box = [session.DEFAULT_LXK]
        rc, _, _, out = self.run_case(answer)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: the counting lxk counts", out)

    def test_fails_when_the_clock_reads_are_not_counted(self):
        def answer(line):
            out = sysloop_answer(1060, 1050, box)(line)
            return out.replace(b"syscalls 1040", b"syscalls 42") if line.endswith(" clock") else out
        box = [session.DEFAULT_LXK]
        rc, _, _, out = self.run_case(answer)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: the counting lxk counts at least 1000 clock reads", out)

    def test_fails_a_run_with_no_summary(self):
        rc, rows, _, out = self.run_case(lambda line: b"copied 0\n" if line.startswith("cp ") else b"")
        self.assertEqual(rc, 1)
        self.assertEqual(rows, [])
        self.assertIn("reports its time", out)


class BenchTests(unittest.TestCase):
    ROWS = b"configure\t61200\t81234\t12\t3\nrun\t900\t-\t0\t1\n"

    def run_case(self, bench_out):
        def answer(line):
            if line.startswith("ltpbench"):
                return bench_out
            return self.ROWS if line.startswith("cat ") else b""
        con = FakeConsole(answer)
        with redirect_stdout(io.StringIO()) as out:
            rc, rows = session.bench_case(con, ["--quick"], 60.0)
        return rc, rows, con.typed, out.getvalue()

    def test_runs_ltpbench_with_its_words_and_keeps_the_phase_rows(self):
        rc, rows, typed, _ = self.run_case(b"speed\nltpbench-exit 0\n")
        self.assertEqual(rc, 0)
        self.assertEqual(typed[0], "ltpbench --quick; echo ltpbench-exit $?")
        self.assertEqual(rows, [{"row": "configure\t61200\t81234\t12\t3"}, {"row": "run\t900\t-\t0\t1"}])

    def test_fails_a_run_that_exits_non_zero(self):
        rc, _, _, out = self.run_case(b"ltpbench: configure failed\nltpbench-exit 1\n")
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: `ltpbench --quick` exits 0", out)

    def test_prints_the_end_of_the_failed_phases_log(self):
        said = b"ltpbench: phase setup ended with status 54: see /home/h/logs/setup.log\nltpbench-exit 1\n"
        _, _, typed, out = self.run_case(said)
        self.assertIn("cat /home/h/logs/setup.log", typed)
        self.assertIn("61200", out)

    def test_fails_a_run_that_never_returns_to_the_prompt(self):
        rc, _, _, out = self.run_case(None)
        self.assertEqual(rc, 1)
        self.assertIn("returns to the prompt", out)


if __name__ == "__main__":
    unittest.main()
