#!/usr/bin/env python3
r"""Regenerate deckard's unified-diff fixture corpus from real git.
Every `<name>.expected` is what `git diff --no-index --no-color` prints for
the case's two sides, with one line removed and the probe paths rewritten:

  * the `index <old>..<new>` line is dropped. Its two blob IDs belong to the
    object layer, which this renderer does not take as input.
  * `diff --git`, `---` and `+++` carry the case's logical path in place of
    git's probe names (`A`/`B` or `/dev/null`). A side that is absent still
    prints `/dev/null`, as git does.

Everything else -- mode headers, hunk ranges, context, function-context
headings, `\ No newline at end of file` -- is git's bytes unchanged.

`cases.tsv` is the manifest `test_diff.ritz` reads; the content files are the
case's input bytes. Run this from the repository root:

    python3 projects/deckard/test/fixtures/diff/generate.py

git is the oracle (DESIGN.md section 5); regenerate with the pinned version
when it moves.
"""

import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

REGULAR = "100644"
EXECUTABLE = "100755"
SYMLINK = "120000"


def case(name, path, old, new, old_mode=REGULAR, new_mode=REGULAR,
         src="a/", dst="b/", context=3):
    return dict(name=name, path=path, old=old, new=new,
                old_mode=old_mode, new_mode=new_mode,
                src=src, dst=dst, context=context)


NUMBERED = "".join(f"line{i}\n" for i in range(1, 11))
NUMBERED_CHANGED = NUMBERED.replace("line7\n", "changed line\n")
NUMBERED20 = "".join(f"line{i}\n" for i in range(1, 21))
TWO_HUNKS = (NUMBERED20.replace("line2\n", "second\n", 1)
             .replace("line18\n", "eighteenth\n"))


def build_cases():
    return [
        # A change in the middle: the hunk heading is the nearest preceding
        # line, as git's default driver reports it.
        case("modified", "file.txt", NUMBERED, NUMBERED_CHANGED),
        # Pure insertion and pure deletion: the hunk ranges move, the lines
        # themselves do not.
        case("insert_lines", "file.txt",
             "alpha\nbeta\ngamma\n",
             "alpha\nnew1\nnew2\nbeta\ngamma\n"),
        case("delete_lines", "file.txt",
             "alpha\nbeta\ngamma\ndelta\n",
             "alpha\ndelta\n"),
        # Two changes far enough apart that git splits them into two hunks.
        case("two_hunks", "file.txt", NUMBERED20, TWO_HUNKS),
        # A file that exists on one side only.
        case("created", "created.txt", None, "hello\nworld\n"),
        case("deleted", "deleted.txt", "bye\nnow\n", None),
        # Empty files, present and absent.
        case("modified_empty_to_text", "file.txt", "", "x\ny\n"),
        case("empty_pair", "file.txt", "", ""),
        case("create_empty", "empty.txt", None, ""),
        case("delete_empty", "empty.txt", "", None),
        # Bytes: CRLF is part of the line, and a missing final newline is
        # reported with git's marker.
        case("crlf", "file.txt", "a\r\nb\r\nc\r\n", "a\r\nB\r\nc\r\n"),
        case("no_newline", "file.txt", "alpha\nbeta", "alpha\ngamma"),
        # Mode changes, with and without a content change.
        case("mode_only", "mode.txt", "x\n", "x\n",
             old_mode=REGULAR, new_mode=EXECUTABLE),
        case("mode_and_content", "mode.txt", "x\n", "x\ny\n",
             old_mode=REGULAR, new_mode=EXECUTABLE),
        # A path prefix override on the usual `a/`/`b/` headers, for a change
        # and for a file that exists on one side only.
        case("prefix_modified", "file.txt", NUMBERED, NUMBERED_CHANGED,
             src="old/", dst="new/"),
        case("prefix_created", "new.txt", None, "hi\n",
             src="old/", dst="new/"),
        # A file whose kind changes (regular file to symlink): git reports a
        # delete and a create, not a mode change.
        case("type_change_to_symlink", "f", "target\n", "target",
             old_mode=REGULAR, new_mode=SYMLINK),
        case("type_change_from_symlink", "f", "target", "target\n",
             old_mode=SYMLINK, new_mode=REGULAR),
        # One line of context instead of the default three.
        case("narrow_context", "file.txt", NUMBERED, NUMBERED_CHANGED,
             context=1),
        # A rename as git without rename detection shows it: a delete and a
        # create, here rendered one after the other by the pair test.
        case("rename_delete", "old.txt", "same\n", None),
        case("rename_create", "new.txt", None, "same\n"),
    ]


def content_bytes(text):
    return None if text is None else text.encode()


def write_side(path, data, mode):
    if mode == SYMLINK:
        os.symlink(data.decode(), path)
        return
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, int(mode, 8))


def git_diff(c, tmp):
    old = content_bytes(c["old"])
    new = content_bytes(c["new"])
    work = os.path.join(tmp, c["name"])
    os.makedirs(work)
    probe_old = os.path.join(work, "A")
    probe_new = os.path.join(work, "B")
    old_arg = "/dev/null"
    new_arg = "/dev/null"
    if old is not None:
        write_side(probe_old, old, c["old_mode"])
        old_arg = probe_old
    if new is not None:
        write_side(probe_new, new, c["new_mode"])
        new_arg = probe_new
    args = [
        "git",
        "-c", "core.autocrlf=false",
        "-c", "core.attributesFile=/dev/null",
        "diff", "--no-index", "--no-color",
        f"--src-prefix={c['src']}", f"--dst-prefix={c['dst']}",
        f"-U{c['context']}", old_arg, new_arg,
    ]
    run = subprocess.run(args, cwd=work, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, check=False)
    return run.stdout


def rewrite(c, raw):
    """git's block with the index line dropped and the probe paths named."""
    src, dst, path = c["src"].encode(), c["dst"].encode(), c["path"].encode()
    out = []
    in_hunks = False
    for line in raw.split(b"\n"):
        if line.startswith(b"diff --git "):
            in_hunks = False
            out.append(b"diff --git " + src + path + b" " + dst + path)
            continue
        if line.startswith(b"@@ "):
            in_hunks = True
        if not in_hunks:
            if line.startswith(b"index "):
                continue
            if line.startswith(b"--- "):
                if b"/dev/null" in line:
                    out.append(b"--- /dev/null")
                else:
                    out.append(b"--- " + src + path)
                continue
            if line.startswith(b"+++ "):
                if b"/dev/null" in line:
                    out.append(b"+++ /dev/null")
                else:
                    out.append(b"+++ " + dst + path)
                continue
        out.append(line)
    return b"\n".join(out)


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def main():
    cases = build_cases()
    manifest = ["# name\tpath\told\tnew\told_mode\tnew_mode\tsrc\tdst\tcontext"]
    expected = {}
    with tempfile.TemporaryDirectory() as tmp:
        for c in cases:
            raw = git_diff(c, tmp)
            block = rewrite(c, raw)
            expected[c["name"]] = block
            manifest.append("\t".join([
                c["name"], c["path"],
                "1" if c["old"] is not None else "0",
                "1" if c["new"] is not None else "0",
                c["old_mode"], c["new_mode"],
                c["src"], c["dst"], str(c["context"]),
            ]))
            if c["old"] is not None:
                write(os.path.join(HERE, c["name"] + ".before"),
                      c["old"].encode())
            if c["new"] is not None:
                write(os.path.join(HERE, c["name"] + ".after"),
                      c["new"].encode())
            write(os.path.join(HERE, c["name"] + ".expected"), block)
    # The rename pair is the delete followed by the create, in that order.
    write(os.path.join(HERE, "rename_pair.expected"),
          expected["rename_delete"] + expected["rename_create"])
    write(os.path.join(HERE, "cases.tsv"),
          ("\n".join(manifest) + "\n").encode())


if __name__ == "__main__":
    main()
