import io
import tarfile
import tempfile
import unittest
from pathlib import Path

import lx_fixtures
from lx_fixtures import UBUNTU_KEEP, stage_layers

MULTICALL = "usr/lib/cargo/bin/coreutils/"


def layer(entries):
    """A layer tar holding `entries`: (name, kind, data or link target)."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, kind, value in entries:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.mode = 0o755
            if kind == tarfile.REGTYPE:
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
            else:
                info.linkname = value
                tar.addfile(info)
    out.seek(0)
    return tarfile.open(fileobj=out)


def ubuntu_like(skip=()):
    """Ubuntu's layout: merged /usr, ls and cat hard links to one multicall
    binary, /etc/os-release a relative link, versioned libraries."""
    links = {"bin": "usr/bin", "lib": "usr/lib", "lib64": "usr/lib64",
             "usr/lib64/ld-linux-x86-64.so.2": "../lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
             "etc/os-release": "../usr/lib/os-release", "usr/bin/sh": "dash",
             "usr/bin/ls": "../lib/cargo/bin/coreutils/ls", "usr/bin/cat": "../lib/cargo/bin/coreutils/cat",
             "usr/bin/cp": "gnucp"}
    entries = [(MULTICALL + "[", tarfile.REGTYPE, b"rust"),
               (MULTICALL + "ls", tarfile.LNKTYPE, MULTICALL + "["),
               (MULTICALL + "cat", tarfile.LNKTYPE, MULTICALL + "["),
               ("usr/bin/dash", tarfile.REGTYPE, b"dash"), ("usr/bin/gnucp", tarfile.REGTYPE, b"cp"),
               ("usr/lib/os-release", tarfile.REGTYPE, b"ID=ubuntu\n"),
               ("usr/share/coreutils/locales/ls/en-US.ftl", tarfile.REGTYPE, b"ls"),
               ("usr/share/coreutils/locales/ls/fr-FR.ftl", tarfile.REGTYPE, b"ls fr"),
               ("usr/share/coreutils/locales/cat/en-US.ftl", tarfile.REGTYPE, b"cat"),
               ("usr/share/coreutils/locales/uucore/en-US.ftl", tarfile.REGTYPE, b"uu"),
               ("usr/share/doc/big", tarfile.REGTYPE, b"not kept")]
    for keep in UBUNTU_KEEP:
        if keep not in links and not keep.endswith("/") and not any(e[0] == keep for e in entries):
            entries.append((keep, tarfile.REGTYPE, keep.encode()))
    entries += [(name, tarfile.SYMTYPE, target) for name, target in links.items()]
    return [e for e in entries if e[0] not in skip]


class StageTests(unittest.TestCase):
    def stage(self, *layers):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ubuntu"
        stage_layers(list(layers), tree)
        return tree

    def test_keeps_the_programs_their_links_and_one_multicall_binary(self):
        tree = self.stage(layer(ubuntu_like()))
        self.assertEqual((tree / "etc/os-release").read_bytes(), b"ID=ubuntu\n")
        self.assertEqual(str((tree / "usr/bin/ls").readlink()), "../lib/cargo/bin/coreutils/ls")
        ls, cat = tree / MULTICALL / "ls", tree / MULTICALL / "cat"
        self.assertEqual(ls.read_bytes(), b"rust")
        self.assertEqual(ls.stat().st_ino, cat.stat().st_ino)
        self.assertFalse((tree / MULTICALL / "[").exists())
        self.assertFalse((tree / "usr/share/doc").exists())

    def test_a_later_layer_replaces_and_whiteouts_remove(self):
        top = layer([("usr/lib/os-release", tarfile.REGTYPE, b"ID=newer\n"),
                     ("usr/share/coreutils/locales/ls/.wh.fr-FR.ftl", tarfile.REGTYPE, b"")])
        tree = self.stage(layer(ubuntu_like()), top)
        self.assertEqual((tree / "etc/os-release").read_bytes(), b"ID=newer\n")
        self.assertFalse((tree / "usr/share/coreutils/locales/ls/fr-FR.ftl").exists())
        self.assertTrue((tree / "usr/share/coreutils/locales/ls/en-US.ftl").exists())

    def test_refuses_a_link_out_of_the_root(self):
        for target in ("/usr/lib/os-release", "../../../etc/passwd"):
            entries = [e for e in ubuntu_like() if e[0] != "etc/os-release"]
            with self.assertRaises(SystemExit):
                self.stage(layer([*entries, ("etc/os-release", tarfile.SYMTYPE, target)]))

    def test_refuses_an_image_without_a_kept_name(self):
        with self.assertRaises(SystemExit) as caught:
            self.stage(layer(ubuntu_like(skip={"usr/bin/gnuls"})))
        self.assertIn("usr/bin/gnuls", str(caught.exception))

    def test_the_image_is_pinned_by_digest(self):
        self.assertRegex(lx_fixtures.UBUNTU, r"^library/ubuntu:[\w.]+@sha256:[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
