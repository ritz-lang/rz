#!/usr/bin/env python3
"""Regenerate the three-way merge golden corpus from `git merge-file`.

The test at ritzlib/tests/test_merge3.ritz reads these files, so a change
here is a change to what the test pins. Run this script to refresh the
goldens after adding or editing a case:

    python3 projects/ritz/tools/gen_merge3_corpus.py

Each case is three files, `<name>.base`, `<name>.ours`, `<name>.theirs`, and
git's output for each variant is stored beside them: `<name>.merge`,
`<name>.diff3`, `<name>.zdiff3`. A conflicting case also gets favor outputs
`<name>.favor-ours`, `<name>.favor-theirs`, `<name>.favor-union`, and one
gets `<name>.marker3` for a three-byte marker. Labels are always A (ours), O
(ancestor), B (theirs), matching what the test passes.

git merge-file is run outside any repository, so merge.conflictStyle in the
caller's config cannot change the output.
"""

import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CORPUS = ROOT / "ritzlib" / "tests" / "merge3"

# name -> (base, ours, theirs), raw bytes.
CASES = {
    # Both sides change distant lines: a clean merge.
    "clean": (
        b"l0\nl1\nl2\nl3\nl4\nl5\nl6\nl7\n",
        b"l0\nOURS\nl2\nl3\nl4\nl5\nl6\nl7\n",
        b"l0\nl1\nl2\nl3\nl4\nl5\nl6\nTHEIRS\n",
    ),
    # Changes on adjacent lines: git merges them without a conflict.
    "adjacent": (
        b"l0\nl1\nl2\nl3\nl4\n",
        b"OURS\nl1\nl2\nl3\nl4\n",
        b"l0\nTHEIRS\nl2\nl3\nl4\n",
    ),
    # The same change on both sides: one copy, no conflict.
    "identical": (
        b"l0\nl1\nl2\n",
        b"l0\nSAME\nl2\n",
        b"l0\nSAME\nl2\n",
    ),
    # The same line changed differently: a conflict.
    "conflict": (
        b"l0\nl1\nl2\n",
        b"l0\nOURS\nl2\n",
        b"l0\nTHEIRS\nl2\n",
    ),
    # Appending at EOF without a trailing newline, on the side that is not
    # changing the line before it.
    "eof-no-newline": (
        b"x\n",
        b"x\ntail",
        b"THEIRS\n",
    ),
    # Both sides append at EOF without a newline: a conflict at EOF.
    "eof-conflict": (
        b"x\n",
        b"x\nours",
        b"x\ntheirs",
    ),
    # CRLF lines: the conflict markers take the surrounding line ending.
    "crlf": (
        b"l0\r\nl1\r\nl2\r\n",
        b"l0\r\nOURS\r\nl2\r\n",
        b"l0\r\nTHEIRS\r\nl2\r\n",
    ),
    # One side deletes a line the other changes: a conflict.
    "delete-modify": (
        b"l0\nl1\nl2\n",
        b"l0\nl2\n",
        b"l0\nTHEIRS\nl2\n",
    ),
    # An empty ancestor with both sides adding: a conflict.
    "empty-base": (b"", b"ours\n", b"theirs\n"),
    # A conflict whose sides share a leading and trailing line, so zdiff3
    # trims the shared lines out of the markers.
    "zdiff3-trim": (
        b"l0\nl1\nl2\nl3\n",
        b"l0\nP\nQ\nR\nl3\n",
        b"l0\nP\nS\nR\nl3\n",
    ),
    # Two conflicts three lines apart: git joins them into one.
    "simplify": (
        b"l0\nl1\nl2\nl3\nl4\nl5\nl6\nl7\nl8\n",
        b"l0\nOURS1\nl2\nl3\nl4\nOURS2\nl6\nl7\nl8\n",
        b"l0\nTHEIRS1\nl2\nl3\nl4\nTHEIRS2\nl6\nl7\nl8\n",
    ),
    # Two conflicts four lines apart, the gap holding letters: git keeps them
    # apart.
    "simplify-alnum": (
        b"l0\nl1\nl2\nl3\nl4\nl5\nl6\nl7\n",
        b"l0\nOURS1\nl2\nl3\nl4\nl5\nOURS2\nl7\n",
        b"l0\nTHEIRS1\nl2\nl3\nl4\nl5\nTHEIRS2\nl7\n",
    ),
    # Two conflicts four lines apart, the gap blank: no letter or digit, so
    # git joins them.
    "simplify-blank": (
        b"l0\n\n\n\n\n\nl6\nl7\n",
        b"l0\nOURS1\n\n\n\n\nOURS2\nl6\nl7\n",
        b"l0\nTHEIRS1\n\n\n\n\nTHEIRS2\nl6\nl7\n",
    ),
    # Repeated lines make several shortest scripts possible; which one git
    # picks decides where the conflict falls.
    "repeat-tie": (
        b"d\nd\ny\nb\ny\n",
        b"d\nd\ny\ny\nb\naa\n",
        b"d\nd\ny\ny\na\n",
    ),
    # A final line with no newline cannot match the same text with one, and
    # the lines it repeats decide the script.
    "eof-tie": (
        b"\ny\ny\naa",
        b"x\ny\ny\naa",
        b"y\ny",
    ),
}

CASES_WITH_MARKER3 = ("conflict",)

STYLES = {
    "merge": [],
    "diff3": ["--diff3"],
    "zdiff3": ["--zdiff3"],
}

FAVORS = {
    "favor-ours": ["--ours"],
    "favor-theirs": ["--theirs"],
    "favor-union": ["--union"],
}


def run_merge(tmp, base, ours, theirs, extra):
    (tmp / "base").write_bytes(base)
    (tmp / "ours").write_bytes(ours)
    (tmp / "theirs").write_bytes(theirs)
    args = [
        "git",
        "merge-file",
        "-p",
        "-L",
        "A",
        "-L",
        "O",
        "-L",
        "B",
        *extra,
        "ours",
        "base",
        "theirs",
    ]
    proc = subprocess.run(args, cwd=tmp, capture_output=True, check=False)
    if proc.returncode < 0 or proc.returncode > 127:
        raise SystemExit(
            f"git merge-file failed for {extra}: rc={proc.returncode} "
            f"stderr={proc.stderr!r}"
        )
    return proc.stdout


def main():
    CORPUS.mkdir(parents=True, exist_ok=True)
    written = 0
    with tempfile.TemporaryDirectory(prefix="merge3-gen-") as tmp:
        tmp = pathlib.Path(tmp)
        for name, (base, ours, theirs) in CASES.items():
            for suffix, data in (
                ("base", base),
                ("ours", ours),
                ("theirs", theirs),
            ):
                (CORPUS / f"{name}.{suffix}").write_bytes(data)
                written += 1
            outputs = {}
            for style, flags in STYLES.items():
                outputs[style] = run_merge(tmp, base, ours, theirs, flags)
            for variant, data in outputs.items():
                (CORPUS / f"{name}.{variant}").write_bytes(data)
                written += 1
            if b"<<<<<<<" in outputs["merge"]:
                for variant, flags in FAVORS.items():
                    data = run_merge(tmp, base, ours, theirs, flags)
                    (CORPUS / f"{name}.{variant}").write_bytes(data)
                    written += 1
                if name in CASES_WITH_MARKER3:
                    data = run_merge(
                        tmp, base, ours, theirs, ["--marker-size", "3"]
                    )
                    (CORPUS / f"{name}.marker3").write_bytes(data)
                    written += 1
    print(f"wrote {written} files to {CORPUS}")


if __name__ == "__main__":
    main()
