import json
import unittest

from lx_hosted import report, transcript


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.data = {"summary": {"total": 1}, "tests": [
            {"name": "first", "status": "pass", "duration_ms": 874}]}

    def test_serial_noise_outside_json(self):
        log = "begin sample\nenosys 334\n" + json.dumps(self.data) + "\nend sample 0\n"
        self.assertEqual(transcript(log, "sample"), {"first": "pass"})

    def test_partial_output_and_bad_exit_must_fail(self):
        for tail in ("", "end sample 1", "end other 0"):
            log = "begin sample\n" + json.dumps(self.data) + "\n" + tail
            with self.assertRaises(ValueError):
                transcript(log, "sample")

    def test_incomplete_or_duplicate_test_list(self):
        self.data["summary"]["total"] = 2
        with self.assertRaises(ValueError):
            report(self.data)
        self.data["tests"] *= 2
        with self.assertRaises(ValueError):
            report(self.data)

    def test_zero_exit_with_broken_ltp_child(self):
        from lx_hosted import ltp_passes
        summary = "Summary:\npassed   0\nfailed   0\nbroken   0\nskipped  0\nwarnings 0\n"
        with self.assertRaises(ValueError):
            ltp_passes("TBROK: missing pid_max\n" + summary)
        self.assertEqual(ltp_passes(summary.replace("passed   0", "passed   100")), 100)

    def test_failed_test_keeps_its_name_in_the_diff(self):
        self.data["tests"][0]["status"] = "fail"
        log = "begin sample\n" + json.dumps(self.data) + "\nend sample 1\n"
        self.assertEqual(transcript(log, "sample"), {"first": "fail"})
