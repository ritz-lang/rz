"""A planned multi-project build: one stage vocabulary, a job cap, identical bytes.

Drives the real `rz build --all` on a workspace it generates. `base` and
`side` do not depend on each other, so at -j2 their compiles overlap. `app`
depends on `base` and does not start until that archive exists. `-j1` and
`-j2` print the same stages and write the same artifacts.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

STAMP_RE = re.compile(r"\[\+\d+\.\d{3}s\] ")
TOOK_RE = re.compile(r" \(\d+\.\d{3}s\)")
SUMMARY_RE = re.compile(r"^⏱ .*\n?", re.M)
BUILT_RE = re.compile(r"^rz: built .*worker\(s\) in .*\n?", re.M)
PIECE_RE = re.compile(r"\[\+(\d+)\.(\d{3})s\]")

ARTIFACTS = (
    "projects/app/build/debug/app",
    "projects/side/build/debug/side",
    "projects/base/build/debug/libbase.a",
)


def write_workspace(root: Path) -> None:
    (root / "rz.toml").write_text(
        "[workspace]\n"
        "name = \"plan\"\n"
        "version = \"0.1.0\"\n"
        "description = \"Plan test workspace\"\n"
        "\n"
        "members = [\"projects/*\"]\n"
        "\n"
        "[build]\n"
        "parallel = false\n"
        "max_jobs = 1\n")
    base = root / "projects" / "base"
    (base / "lib").mkdir(parents=True)
    (base / "ritz.toml").write_text(
        "[package]\n"
        "name = \"base\"\n"
        "version = \"0.1.0\"\n"
        "description = \"Plan library\"\n"
        "\n"
        "sources = [\"lib\"]\n"
        "\n"
        "[[lib]]\n"
        "name = \"base\"\n")
    (base / "lib" / "base.ritz").write_text(
        "pub fn base_value() -> i64\n"
        "    7\n")
    for name, body, deps in (
        ("side", "fn main() -> i32\n    0\n", ""),
        ("app",
         "import base.base { base_value }\n"
         "\n"
         "fn main() -> i32\n"
         "    if base_value() == 7 then 0 else 1\n",
         "\n[dependencies]\nbase = { path = \"../base\" }\n"),
    ):
        pkg = root / "projects" / name
        (pkg / "src").mkdir(parents=True)
        (pkg / "ritz.toml").write_text(
            "[package]\n"
            f"name = \"{name}\"\n"
            "version = \"0.1.0\"\n"
            f"description = \"Plan {name}\"\n"
            "\n"
            "[[bin]]\n"
            f"name = \"{name}\"\n"
            "entry = \"main::main\"\n"
            "target = \"x86_64-unknown-linux-gnu\"\n"
            "target_os = \"linux\"\n"
            "link_runtime = true\n"
            f"{deps}")
        (pkg / "src" / "main.ritz").write_text(body)


def build(rz: str, root: Path, jobs: int) -> tuple[int, str]:
    proc = subprocess.run(
        # ritz1 resolves the import closure in-process. ritz0 shells out to
        # a fresh interpreter first, and that scan can outlast a one-module
        # library compile, so the compile stamps would miss each other even
        # though the workers ran together.
        [rz, "build", "--all", f"-j{jobs}", "--compiler", "ritz1", "--no-cache"],
        cwd=root, capture_output=True, text=True, timeout=1200)
    return proc.returncode, proc.stdout + proc.stderr


def stage_text(log: str) -> str:
    text = STAMP_RE.sub("", log)
    text = TOOK_RE.sub("", text)
    text = SUMMARY_RE.sub("", text)
    return BUILT_RE.sub("", text)


def pieces(log: str) -> list[tuple[int, str]]:
    found = list(PIECE_RE.finditer(log))
    out = []
    for i, match in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(log)
        millis = int(match.group(1)) * 1000 + int(match.group(2))
        out.append((millis, log[match.end():end]))
    return out


def first_at(log: str, needle: str) -> int:
    hits = [ms for ms, text in pieces(log) if needle in text]
    if not hits:
        raise AssertionError(f"no stamp whose text contains {needle!r}\n{log}")
    return hits[0]


def first_where(log: str, pred) -> int:
    hits = [ms for ms, text in pieces(log) if pred(text)]
    if not hits:
        raise AssertionError(f"no stamp matched the predicate\n{log}")
    return hits[0]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: test_plan.py <rz>", file=sys.stderr)
        return 2
    rz = sys.argv[1]
    parent = Path(tempfile.mkdtemp(prefix="rz-plan-"))
    try:
        one = parent / "j1"
        two = parent / "j2"
        one.mkdir()
        two.mkdir()
        write_workspace(one)
        write_workspace(two)
        code1, log1 = build(rz, one, 1)
        code2, log2 = build(rz, two, 2)
        if code1 != 0 or code2 != 0:
            print(f"build failed: -j1 {code1}\n{log1}\n-j2 {code2}\n{log2}")
            return 1
        if stage_text(log1) != stage_text(log2):
            print("-j1 and -j2 stage text differ")
            print("--- -j1 ---")
            print(stage_text(log1))
            print("--- -j2 ---")
            print(stage_text(log2))
            return 1
        for label in ("compile libbase", "compile side", "compile app",
                      "link side", "link app"):
            if label not in stage_text(log1):
                print(f"missing stage {label!r}\n{stage_text(log1)}")
                return 1
        base_compile = first_at(log2, "compile libbase")
        side_compile = first_at(log2, "compile side")
        base_done = first_where(log2, lambda text: "✓" in text and "libbase.a" in text)
        # The raw ✓ line is `✓ <path>/side (N.NNNs)`.
        side_done = first_where(log2, lambda text: "✓" in text and "/side (" in text)
        if not (base_compile < side_done and side_compile < base_done):
            print("base and side compiles did not overlap")
            print(f"base {base_compile}->{base_done} side {side_compile}->{side_done}")
            print(log2)
            return 1
        for log in (log1, log2):
            app_start = first_at(log, "Building app")
            base_finish = first_where(log, lambda text: "✓" in text and "libbase.a" in text)
            if app_start < base_finish:
                print("app started before base finished")
                print(log)
                return 1
        for rel in ARTIFACTS:
            left = sha256(one / rel)
            right = sha256(two / rel)
            if left != right:
                print(f"artifact differs: {rel}")
                print(left)
                print(right)
                return 1
            print(f"sha256 {rel} {left}")
        print(f"overlap base {base_compile}->{base_done} side {side_compile}->{side_done}")
        print("ok")
        return 0
    finally:
        shutil.rmtree(parent, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
