import unittest

from lx_gate import checks, classify, key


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

    def test_checks_are_the_keys_of_the_expected_tables(self):
        posix = "conformance/interfaces/sem_unlink/sem_unlink_3-1.run-test"
        hosted = "ritzlib-tests/test_allocator::test_arena_allocator_backs_a_vec"
        units = checks()
        self.assertIn(key("posix", posix), units)
        self.assertIn(key("hosted", hosted), units)
        self.assertNotIn(key("posix", "conformance/no/such_1-1.run-test"), units)
