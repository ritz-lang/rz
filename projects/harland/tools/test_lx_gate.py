import unittest

from lx_gate import classify, key


class LxGateTests(unittest.TestCase):
    def test_only_the_exact_failure_is_covered(self):
        unit = key("hosted", "ritzlib-tests/test_fd::test_read")
        known = {unit + "-fail": "#1"}
        self.assertTrue(classify("hosted", {"ritzlib-tests/test_fd::test_read": "fail"}, known).ok)
        changed = classify("hosted", {"ritzlib-tests/test_fd::test_read": "crash"}, known)
        self.assertEqual(changed.hard, [unit])
        self.assertEqual(changed.xpass, [unit + "-fail"])
        self.assertTrue(classify("hosted", {"different": "pass"}, known).ok)

    def test_posix_pass_with_an_excuse_is_a_failure(self):
        unit = key("posix", "stress/threads/1-1.run-test")
        known = {unit + "-exit2": "#2"}
        out = classify("posix", {"stress/threads/1-1.run-test": "pass"}, known)
        self.assertFalse(out.ok)
        self.assertEqual(out.xpass, list(known))

    def test_different_names_cannot_share_a_key(self):
        self.assertNotEqual(key("posix", "a.b"), key("posix", "a/b"))
