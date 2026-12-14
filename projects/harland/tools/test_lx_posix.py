import tempfile
import unittest
from pathlib import Path

from lx_posix import inventory, results


class PosixTests(unittest.TestCase):
    def test_inventory_includes_missing_and_compile_only(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for group in ("conformance", "functional", "stress"):
                path = root / group
                path.mkdir()
                (path / "Makefile").write_text("MAKE_TARGETS+= a.run-test b.test\nMAKE_TARGETS+= c.sh\n")
                (path / "c.sh").touch()
            self.assertEqual(len(inventory(root)), 9)

    def test_missing_group_is_an_error(self):
        with tempfile.TemporaryDirectory() as work, self.assertRaises(ValueError):
            inventory(Path(work))

    def test_missing_duplicate_and_unexpected_results_are_errors(self):
        for log in ["", "posix 1 0\nposix 1 0\n", "posix 2 0\n", "posix 1 bad\n"]:
            with self.subTest(log=log), self.assertRaises(ValueError):
                results(["case"], log)

    def test_nonzero_is_preserved(self):
        self.assertEqual(results(["a", "b"], "posix 1 0\r\nposix 2 141\n"), {"a": 0, "b": 141})

    def test_interrupted_batch_keeps_only_finished_cases(self):
        from lx_posix import partial_results
        log = "posix 1 0\nstarting 2 b\nposix 2 1"
        self.assertEqual(partial_results(["a", "b"], log), {"a": 0})
        self.assertEqual(partial_results(["a", "b"], log + "\n"), {"a": 0, "b": 1})

    def test_expected_distinguishes_build_from_runtime(self):
        from lx_posix import expected
        cases = ["a.run-test", "b.test", "c.sh"]
        text = "a.run-test\t0\nb.test\tcompiled\nc.sh\t4\tunsupported on Linux too\n"
        self.assertEqual(expected(cases, text), {"a.run-test": 0, "b.test": "compiled", "c.sh": 4})

    def test_expected_refuses_an_unexplained_code_and_a_changed_inventory(self):
        from lx_posix import expected
        for text in ["a.run-test\t4\n", "a.run-test\t4\t\n", "a.run-test\tcompiled\n",
                     "a.run-test\t0\tno reason needed\n", "a.run-test\t0\na.run-test\t0\n",
                     "b.run-test\t0\n", ""]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                expected(["a.run-test"], text)

    def test_a_case_passes_with_the_expected_code(self):
        from lx_posix import status
        self.assertEqual(status(0, 0), "pass")
        self.assertEqual(status(5, 5), "pass")
        self.assertEqual(status(0, 5), "exit0")
        self.assertEqual(status(1, 0), "exit1")

    def test_only_a_started_case_can_be_interrupted(self):
        from lx_posix import interrupted_case
        cases = ["a", "b"]
        self.assertIsNone(interrupted_case(cases, "l9: shell\n", {}))
        self.assertIsNone(interrupted_case(cases, "starting 1 a", {}))
        self.assertIsNone(interrupted_case(cases, "starting 1 b\n", {}))
        self.assertEqual(interrupted_case(cases, "starting 2 b\r\n", {"a": 0}), "b")

    def test_each_case_ends_what_it_left_running(self):
        from lx_posix import stage
        with tempfile.TemporaryDirectory() as work:
            root, dest = Path(work) / "root", Path(work) / "dest"
            (root / "bin").mkdir(parents=True)
            (root / "bin/t0").touch()
            for name in ("g/a.run-test", "g/b.run-test"):
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).touch()
            stage(root, dest, ["g/a.run-test", "g/b.run-test"])
            lines = (dest / "run").read_text().splitlines()
            reports = [i for i, line in enumerate(lines) if line.startswith("printf")]
            self.assertEqual(len(reports), 2)
            for at in reports:
                self.assertEqual(lines[at + 1], "kill -KILL -1 2>/dev/null")
