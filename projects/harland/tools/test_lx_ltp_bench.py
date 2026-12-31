"""lx_ltp_bench.py: kirk's report, the Linux reference table and known.tsv."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lx_gate  # puts known_failures on the path
import known_failures
import lx_ltp_bench as bench

META = {"host": "bangerang", "cpu": "AMD Ryzen 9 7950X 16-Core Processor",
        "kernel": "7.0.0-48-generic", "date": "2026-12-30", "commit": "9ad702302abc",
        "ltp": bench.LTP_VERSION, "cpus": "2", "memory_mib": "4096", "jobs": "2", "vm": "none"}


def reference(**tests):
    speed = {phase: (12.25 + n, 1000 * n if n else None) for n, phase in enumerate(bench.PHASES)}
    return bench.Reference(dict(META), speed, tests or {"read01": "pass", "fork14": "conf"})


def report(*results):
    return json.dumps({"results": [{"test_fqn": name, "status": status, "test": {}}
                                   for name, status in results],
                       "stats": {"passed": 1}})


def entry(unit, agast=7312, gate="boot", compiler="ritz1"):
    return (f'[[entry]]\ngate = "{gate}"\ncompiler = "{compiler}"\n'
            f'unit = "{unit}"\nreason = "why"\nagast = {agast}\n')


class ReportTests(unittest.TestCase):
    def test_each_test_and_its_status(self):
        text = report(("read01", "pass"), ("open02", "fail"), ("fork14", "conf"),
                      ("kill10", "brok"), ("mmap01", "warn"))
        self.assertEqual(bench.results(text), {"read01": "pass", "open02": "fail", "fork14": "conf",
                                               "kill10": "brok", "mmap01": "warn"})

    def test_a_status_kirk_does_not_give_is_refused(self):
        for status in ("skip", "PASS", "", None):
            with self.assertRaises(ValueError, msg=status):
                bench.results(report(("read01", status)))

    def test_a_test_twice_or_a_malformed_report_is_refused(self):
        for text in (report(("read01", "pass"), ("read01", "fail")), "{}", "[]",
                     json.dumps({"results": [{"status": "pass"}]}), "not json"):
            with self.assertRaises(ValueError, msg=text):
                bench.results(text)


class HostTests(unittest.TestCase):
    def test_the_vm_is_the_one_the_host_reports(self):
        with tempfile.TemporaryDirectory() as bin_dir:
            tool = Path(bin_dir) / "systemd-detect-virt"
            for said, status in (("none", 1), ("amazon", 0)):
                tool.write_text(f"#!/bin/sh\necho {said}\nexit {status}\n")
                tool.chmod(0o755)
                self.assertEqual(bench.virtual_machine(str(tool)), said)

    def test_a_host_that_cannot_say_is_refused(self):
        with self.assertRaises(SystemExit):
            bench.virtual_machine("/nonexistent/systemd-detect-virt")
        with self.assertRaises(SystemExit):
            bench.virtual_machine("true")


class TableTests(unittest.TestCase):
    def test_a_table_reads_back_as_written(self):
        ref = reference()
        text = bench.write_table(ref)
        self.assertEqual(bench.read_table(text), bench.Reference(
            ref.meta, {phase: (round(seconds, 1), calls) for phase, (seconds, calls) in ref.speed.items()},
            ref.tests))

    def test_the_rows_are_meta_speed_then_test(self):
        lines = bench.write_table(reference()).splitlines()
        self.assertEqual(lines[0], "meta\thost\tbangerang")
        self.assertEqual([line.split("\t")[1] for line in lines if line.startswith("meta\t")],
                         list(bench.META_KEYS))
        self.assertEqual(lines[len(bench.META_KEYS)], "speed\tsetup\t12.2\t-")
        self.assertEqual(lines[len(bench.META_KEYS) + 1], "speed\tconfigure\t13.2\t1000")
        self.assertEqual(lines[-2:], ["test\tfork14\tconf", "test\tread01\tpass"])

    def test_a_missing_meta_key_is_refused(self):
        for key in bench.META_KEYS:
            text = "".join(line + "\n" for line in bench.write_table(reference()).splitlines()
                           if line != f"meta\t{key}\t{META[key]}")
            with self.assertRaises(ValueError, msg=key):
                bench.read_table(text)
        with self.assertRaises(ValueError):
            meta = dict(META)
            del meta["vm"]
            bench.write_table(bench.Reference(meta, reference().speed, {"read01": "pass"}))

    def test_each_malformed_row_is_refused(self):
        good = bench.write_table(reference())
        bad = {
            "an unknown meta key": good + "meta\tcolour\tblue\n",
            "a meta key twice": good + "meta\tvm\tnone\n",
            "another LTP": good.replace(f"meta\tltp\t{bench.LTP_VERSION}", "meta\tltp\t20250130"),
            "a phase missing": good.replace("speed\tclean\t", "speed\tcleaner\t"),
            "a phase twice": good + "speed\trun\t1.0\t-\n",
            "seconds that are not seconds": good.replace("speed\tclean\t15.2", "speed\tclean\tfast"),
            "a status kirk does not give": good + "test\tkill10\tskip\n",
            "a test twice": good + "test\tread01\tfail\n",
            "an unknown kind": good + "note\tread01\tpass\n",
            "a short row": good + "test\tkill10\n",
        }
        for what, text in bad.items():
            with self.assertRaises(ValueError, msg=what):
                bench.read_table(text)


class KnownTests(unittest.TestCase):
    def test_known_tsv_is_the_ltpbench_entries_for_the_reference_tests(self):
        tests = {"read01": "pass", "open02": "pass", "fork14": "conf"}
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            (folder / "7312.toml").write_text(
                entry(bench.unit("read01", "fail"))
                + entry(bench.unit("fork14", "brok"))
                + entry(bench.unit("open02", "fail"), compiler="ritz1_bootstrap")
                + entry(lx_gate.key("ltp", "read01") + "-fail"))
            (folder / "7316.toml").write_text(entry(bench.unit("open02", "warn"), agast=7316))
            rows = bench.known(known_failures.load(folder), tests)
        self.assertEqual(rows, [("fork14", "brok", 7312), ("open02", "warn", 7316),
                                ("read01", "fail", 7312)])
        self.assertEqual(bench.write_known(rows), "fork14\tbrok\t7312\nopen02\twarn\t7316\nread01\tfail\t7312\n")

    def test_an_entry_for_no_reference_test_is_refused(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            (folder / "7312.toml").write_text(entry(bench.unit("gone01", "fail")))
            with self.assertRaises(ValueError):
                bench.known(known_failures.load(folder), {"read01": "pass"})

    def test_the_unit_is_a_boot_unit_of_the_bench_script(self):
        unit = bench.unit("read01", "fail")
        script, check = unit.split(" ")
        self.assertEqual(script, "lx/bench/ltpbench.sh")
        self.assertTrue(check.startswith("ltpbench-read01-") and check.endswith("-fail"))
        self.assertTrue((Path(__file__).resolve().parents[2] / script).is_file())
        self.assertEqual(unit.rpartition("-")[0], lx_gate.key("ltpbench", "read01", runner=bench.RUNNER))


class GateTests(unittest.TestCase):
    def test_the_default_runner_still_names_the_lx_ltp_units(self):
        self.assertEqual(lx_gate.key("ltp", "creat01"), "harland/tools/test_lx_l9_boot.sh ltp-creat01-67c6651d5f41")
        self.assertIn(lx_gate.key("ltp", "creat01"), lx_gate.checks())

    def test_every_reference_test_is_a_unit(self):
        rows = bench.reference_tests()
        units = lx_gate.checks()
        for name in rows:
            self.assertIn(lx_gate.key("ltpbench", name, runner=bench.RUNNER), units)

    def test_a_table_gives_its_tests_and_no_table_none(self):
        recorded = lx_gate.LTPBENCH_LINUX
        with tempfile.TemporaryDirectory() as scratch:
            try:
                lx_gate.LTPBENCH_LINUX = Path(scratch) / "ltp_linux.tsv"
                without = lx_gate.checks()
                lx_gate.LTPBENCH_LINUX.write_text(bench.write_table(reference()))
                added = lx_gate.checks() - without
            finally:
                lx_gate.LTPBENCH_LINUX = recorded
        self.assertEqual(added, {lx_gate.key("ltpbench", name, runner=bench.RUNNER)
                                 for name in ("read01", "fork14")})


class ScriptTests(unittest.TestCase):
    def test_the_script_runs_the_modules_phases(self):
        text = bench.SCRIPT.read_text()
        found = re.findall(r'^PHASES="([^"]*)"$', text, re.M)
        self.assertEqual(len(found), 1)
        self.assertEqual(tuple(found[0].split()), bench.PHASES)

    def test_the_script_pins_the_release_the_module_names(self):
        text = bench.SCRIPT.read_text()
        self.assertIn(f"VERSION={bench.LTP_VERSION}\n", text)
        self.assertIn(f"SHA256={bench.LTP_SHA256}\n", text)
        posix = (Path(__file__).resolve().parent / "build_lx_posix.sh").read_text()
        self.assertIn(f"version={bench.LTP_VERSION}\n", posix)
        self.assertIn(f"sha={bench.LTP_SHA256}\n", posix)


if __name__ == "__main__":
    unittest.main()
