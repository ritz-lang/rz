"""lx_ltp.py: the table of LTP programs and how a guest's run of one is judged."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lx_gate
import lx_ltp

SUMMARY = "\nSummary:\npassed   3\nfailed   0\nbroken   0\nskipped  0\nwarnings 0\n"
CUT_SUMMARY = SUMMARY.replace("skipped  0", "skipped  1")


def log(name, output, code):
    return f"boot noise\nbegin ltp:{name}\n{output}end ltp:{name} {code}\nmore noise\n"


class TableTests(unittest.TestCase):
    def test_a_row_is_a_count_or_a_skip_with_its_reason(self):
        rows = lx_ltp.table("read01\t3\nfork14\tskip\tneeds 16 TiB\n")
        self.assertEqual(rows, {"read01": 3, "fork14": lx_ltp.SKIP})
        for bad in ("read01\t0", "read01\tskip", "read01\t3\nread01\t3", "read01", "read01\tfail\twhy"):
            with self.assertRaises(ValueError, msg=bad):
                lx_ltp.table(bad + "\n")

    def test_a_cut_row_is_linuxs_count_lxs_count_and_why_lx_stops(self):
        rows = lx_ltp.table("bind04\t16\t6\tits 7th case asks for SCTP\n")
        self.assertEqual(rows, {"bind04": lx_ltp.Cut(linux=16, lx=6)})
        for bad in ("bind04\t16\t6", "bind04\t16\t0\twhy", "bind04\t6\t16\twhy", "bind04\t6\t6\twhy",
                    "bind04\t16\tsix\twhy", "bind04\t16\t6\twhy\tmore"):
            with self.assertRaises(ValueError, msg=bad):
                lx_ltp.table(bad + "\n")

    def test_the_checked_in_table_reads_and_known_failures_name_its_rows(self):
        rows = lx_ltp.table(lx_ltp.TABLE.read_text())
        self.assertGreater(len(rows), 500)
        units = lx_gate.checks()
        for name in rows:
            self.assertIn(lx_gate.key("ltp", name), units)

    def test_commands_come_from_ltps_own_list(self):
        listed = "#DESCRIPTION: calls\n\nread01 read01\nfork13 fork13 -i 1000000\n"
        self.assertEqual(lx_ltp.commands(listed, ["fork13"]), {"fork13": ["fork13", "-i", "1000000"]})
        with self.assertRaises(ValueError):
            lx_ltp.commands(listed, ["gone01"])


class JudgeTests(unittest.TestCase):
    def test_the_count_linux_gives_passes(self):
        self.assertEqual(lx_ltp.judge("read01", 3, log("read01", SUMMARY, 0)), "pass")

    def test_each_way_to_differ_fails(self):
        cases = {
            "another count": (SUMMARY.replace("3", "2"), 0),
            "a failed exit": (SUMMARY, 1),
            "a broken child of a clean run": ("x.c:1: TBROK: gone\n" + SUMMARY, 0),
            "a skipped check": (SUMMARY.replace("skipped  0", "skipped  1"), 0),
            "no summary": ("", 0),
        }
        for what, (output, code) in cases.items():
            self.assertEqual(lx_ltp.judge("read01", 3, log("read01", output, code)), "fail", what)

    def test_a_skip_must_skip(self):
        skipped = "x.c:1: TCONF: needs 16 TiB\n"
        self.assertEqual(lx_ltp.judge("fork14", lx_ltp.SKIP, log("fork14", skipped, 32)), "pass")
        self.assertEqual(lx_ltp.judge("fork14", lx_ltp.SKIP, log("fork14", SUMMARY, 0)), "fail")

    def test_a_cut_run_passes_lxs_count_then_skips_once(self):
        cut = lx_ltp.Cut(linux=16, lx=3)
        stopped = "x.c:1: TCONF: socket(2, 1, 132) failed: EPROTONOSUPPORT (93)\n"
        self.assertEqual(lx_ltp.judge("bind04", cut, log("bind04", stopped + CUT_SUMMARY, 0)), "pass")
        cases = {
            "every check": (SUMMARY, 0),
            "another count": (stopped + CUT_SUMMARY.replace("passed   3", "passed   2"), 0),
            "two skips": (2 * stopped + CUT_SUMMARY.replace("skipped  1", "skipped  2"), 0),
            "a failed check": ("x.c:1: TFAIL: no\n" + stopped + CUT_SUMMARY, 1),
            "a failed exit": (stopped + CUT_SUMMARY, 1),
            "no reason": (CUT_SUMMARY, 0),
        }
        for what, (output, code) in cases.items():
            self.assertEqual(lx_ltp.judge("bind04", cut, log("bind04", output, code)), "fail", what)

    def test_linux_is_held_to_a_cut_rows_own_count(self):
        cut = lx_ltp.Cut(linux=3, lx=1)
        self.assertTrue(lx_ltp.ended_as(lx_ltp.linux_want(cut), SUMMARY, 0))
        self.assertEqual(lx_ltp.linux_want(5), 5)
        self.assertEqual(lx_ltp.linux_want(lx_ltp.SKIP), lx_ltp.SKIP)

    def test_a_program_that_did_not_finish_is_not_judged(self):
        for text in ("", "begin ltp:read01\n", 2 * log("read01", SUMMARY, 0)):
            with self.assertRaises(ValueError):
                lx_ltp.judge("read01", 3, text)


if __name__ == "__main__":
    unittest.main()
