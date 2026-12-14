"""The Prism Linux build must show the archive, link and verification in order."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session


def test_command_can_be_typed_and_does_not_echo_the_answer():
    command = prism_session.lx_build_command(12345)
    assert "https://10.0.2.2:12345/repo.git" in command
    assert prism_session.typed_line(command).endswith("ret")
    assert not prism_session.lx_build_done([command])


def test_requires_make_output_and_the_python_result():
    lines = ["ar rcs libcount.a count.o", "tcc -static -o count main.o libcount.a",
             "./count hello.txt > result.json", "python3 verify.py", "lx-count verified 12 1"]
    assert prism_session.lx_build_done(lines)
    assert not prism_session.lx_build_done(lines[::-1])
    for i in range(len(lines)):
        assert not prism_session.lx_build_done(lines[:i] + lines[i + 1:])
