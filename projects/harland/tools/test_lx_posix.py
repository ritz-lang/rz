import tempfile
import unittest
from pathlib import Path

from lx_posix import MEMORY_KB, boot_cap, case_command, inventory, results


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

    def test_a_boot_has_time_for_its_cases_that_run_until_t0_stops_them(self):
        want = {"quick": 0, "endless": 142, "endless too": 142}
        quick = boot_cap(["quick"], want)
        self.assertEqual(boot_cap(["quick", "endless", "endless too"], want), quick + 2 * 300)

    def test_a_case_that_fills_memory_runs_under_a_limit_and_no_other_does(self):
        greedy = next(iter(MEMORY_KB))
        self.assertEqual(case_command("dir/quick.run-test", ["a b"]),
                         "/suite/t0 300 ./quick.run-test 'a b'")
        self.assertEqual(case_command(greedy, []),
                         f"(ulimit -v {MEMORY_KB[greedy]}; exec /suite/t0 300 ./{Path(greedy).name})")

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


def deb(members):
    """A .deb: an ar archive whose data.tar.xz holds `members` (path -> bytes
    or a symlink target str)."""
    import io
    import tarfile
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:xz") as tar:
        for path, body in members.items():
            info = tarfile.TarInfo("./" + path)
            if isinstance(body, str):
                info.type, info.linkname = tarfile.SYMTYPE, body
                tar.addfile(info)
            else:
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
    out = b"!<arch>\n"
    for name, body in ((b"debian-binary", b"2.0\n"), (b"control.tar.xz", b"c"),
                       (b"data.tar.xz", data.getvalue())):
        out += name.ljust(16) + b"0".ljust(12) + b"0".ljust(6) * 2 + b"100644".ljust(8)
        out += str(len(body)).encode().ljust(10) + b"`\n" + body + b"\n" * (len(body) % 2)
    return out


class GlibcTests(unittest.TestCase):
    def test_deb_members_unpack_with_their_symlinks(self):
        from lx_posix import unpack_deb
        with tempfile.TemporaryDirectory() as work:
            pkg = Path(work) / "p.deb"
            pkg.write_bytes(deb({"usr/lib/x86_64-linux-gnu/libc.so.6": b"odd",
                                 "usr/lib64/ld-linux-x86-64.so.2": "../lib/x86_64-linux-gnu/libc.so.6"}))
            dest = Path(work) / "root"
            unpack_deb(pkg, dest)
            self.assertEqual((dest / "usr/lib/x86_64-linux-gnu/libc.so.6").read_bytes(), b"odd")
            self.assertEqual((dest / "usr/lib64/ld-linux-x86-64.so.2").read_bytes(), b"odd")

    def test_a_deb_without_data_is_an_error(self):
        from lx_posix import unpack_deb
        with tempfile.TemporaryDirectory() as work:
            pkg = Path(work) / "p.deb"
            pkg.write_bytes(b"!<arch>\n")
            with self.assertRaises(ValueError):
                unpack_deb(pkg, Path(work) / "root")

    def test_member_outside_the_root_is_refused(self):
        from lx_posix import unpack_deb
        with tempfile.TemporaryDirectory() as work:
            pkg = Path(work) / "p.deb"
            pkg.write_bytes(deb({"../evil": b"x"}))
            with self.assertRaises(ValueError):
                unpack_deb(pkg, Path(work) / "root")

    def test_glibc_is_the_pin_not_the_host(self):
        import lx_posix
        self.assertEqual({name for name, _, _ in lx_posix.GLIBC_DEBS},
                         {"libc6", "libc-dev-bin", "libgcc-s1"})
        for _, url, sha in lx_posix.GLIBC_DEBS:
            self.assertTrue(url.startswith("https://snapshot.debian.org/archive/"), url)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        source = Path(lx_posix.__file__).read_text()
        self.assertNotIn('"/lib64/ld-linux', source)
        self.assertNotIn('"/usr/bin/gencat"', source)

    def test_a_suite_built_for_a_newer_glibc_is_refused(self):
        from lx_posix import GLIBC_VERSION, newest_glibc
        with tempfile.TemporaryDirectory() as work:
            old, new = Path(work) / "old", Path(work) / "new"
            old.write_bytes(b"\x00GLIBC_2.2.5\x00GLIBC_2.34\x00GLIBC_2.4\x00")
            new.write_bytes(b"\x00GLIBC_2.34\x00GLIBC_2.43\x00GLIBC_PRIVATE\x00")
            self.assertEqual(newest_glibc([old]), (2, 34))
            self.assertEqual(newest_glibc([old, new]), (2, 43))
            self.assertLess(newest_glibc([old]), GLIBC_VERSION)
            self.assertGreater(newest_glibc([new]), GLIBC_VERSION)


class JudgedTests(unittest.TestCase):
    def test_a_diagnostic_run_judges_only_what_it_ran(self):
        from lx_posix import judged
        cases = ["a.run-test", "b.test", "c.run-test", "d.run-test"]
        run = ["a.run-test", "c.run-test", "d.run-test"]
        batches = [run[:2], run[2:]]
        self.assertEqual(judged(cases, run, batches, None, False), cases)
        self.assertEqual(judged(cases, run, batches, 1, False), ["d.run-test"])
        only = ["c.run-test"]
        self.assertEqual(judged(cases, only, [only], None, True), only)
        self.assertEqual(judged(cases, only, [only], 0, True), only)
