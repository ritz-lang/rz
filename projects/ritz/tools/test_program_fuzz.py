"""The program fuzzer: what it generates, what it calls a difference, how it reduces."""

import program_fuzz as pf
import pytest


def runs(text):
    return ("runs", f"exit 0: {text}")


def all_three(ritz0, bootstrap, ritz1):
    return {"ritz0": ritz0, "ritz1_bootstrap": bootstrap, "ritz1": ritz1}


def test_what_counts_as_a_difference():
    same, refused = runs("1"), ("refused", "unknown")
    table = [
        ("one output", all_three(same, same, same), False),
        ("two outputs", all_three(same, runs("2"), runs("2")), True),
        ("refusals in other words", all_three(("refused", "no such type"), refused, refused), False),
        ("one compiler refuses", all_three(same, refused, refused), True),
        ("all crash", all_three(("crash", "x"), ("crash", "x"), ("crash", "x")), True),
        ("all write bad IR", all_three(("bad-ir", "x"), ("bad-ir", "x"), ("bad-ir", "x")), True),
    ]
    assert {name: pf.differs(v) for name, v, _ in table} == {name: want for name, _, want in table}


def test_a_reduction_keeps_only_the_lines_that_differ(monkeypatch, tmp_path):
    def verdicts(source, work, opt="-O0"):
        other = runs("2") if "bad" in source else runs("1")
        return all_three(runs("1"), other, other)

    monkeypatch.setattr(pf, "verdicts", verdicts)
    source = "fn main() -> i32\n    let a: i32 = 1\n    bad\n    if true\n        out(2)\n    0\n"
    assert pf.reduce(source, tmp_path, "-O0").strip() == "bad"
    assert pf.signature(verdicts(source, tmp_path)) == pf.signature(verdicts("bad", tmp_path))


@pytest.mark.integration
def test_ritz0_accepts_most_generated_programs(tmp_path, monkeypatch):
    monkeypatch.setattr(pf, "COMPILERS", {"ritz0": pf.COMPILERS["ritz0"]})
    monkeypatch.setattr(pf, "run_ir", lambda ll, exe, opt: runs(""))
    assert pf.program(7) == pf.program(7), "a seed names one program"
    kinds = [pf.verdicts(pf.program(seed), tmp_path)["ritz0"][0] for seed in range(1, 21)]
    assert kinds.count("runs") >= 15, kinds
