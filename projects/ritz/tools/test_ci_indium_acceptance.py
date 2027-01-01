"""The v1 acceptance gate's own judgement (AGAST #6498).

projects/indium/tools/test_acceptance_boot.sh walks the release disk; these
run what decides its verdict without a guest: the STAGE lines it reads back,
which stages may SKIP and why, and that a failed stage ends the walk.
test_ci_workflows.py pins the job, `indium-acceptance`.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_acceptance.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "indium" / "tools"))

import acceptance_session as walk  # noqa: E402
import prism_m1  # noqa: E402
from case_table import assert_rows  # noqa: E402

NO_VMX = "SKIP this host lends a guest neither VMX nor SVM"


def log_of(changed: dict[str, str | None] | None = None) -> str:
    """A whole walk's output, each stage passed but those `changed`: to
    another result, or to None, which leaves its line out."""
    results = {**dict.fromkeys(walk.STAGES, "PASS done (3s)"), **(changed or {})}
    lines = [f"STAGE {name} {result}" for name, result in results.items() if result is not None]
    return "\n".join(["--- boot: setup", *lines, "TIMELINE 12.2s"])


@pytest.mark.unit
def test_the_verdict_takes_only_a_whole_walk_in_order():
    first, second, *rest = walk.STAGES
    swapped = "\n".join(f"STAGE {name} PASS" for name in (second, first, *rest))

    def judged(log: str, problems: list[str]) -> None:
        assert walk.verdict(log) == problems

    assert_rows(judged, [
        ("all-pass", (log_of(), [])),
        ("lx-skips", (log_of({"lx": NO_VMX, "lx-run": NO_VMX}), [])),
        ("skip-with-no-reason", (log_of({"lx": "SKIP"}), ["lx: skipped with no reason"])),
        ("skip-of-another", (log_of({"jamz": "SKIP no sound"}), ["jamz: skipped, and may not be"])),
        ("failed", (log_of({"ping": "FAIL no reply"}), ["ping: failed: no reply"])),
        ("missing", (log_of({"persist": None}), ["persist: never ran"])),
        ("twice", (log_of() + "\nSTAGE ssh PASS", ["ssh: reported twice"])),
        ("unknown", (log_of({"sshd": "PASS"}), ["sshd: not a stage of the walk"])),
        ("out-of-order", (swapped, ["the stages ran out of order"])),
        ("empty", ("", [f"{name}: never ran" for name in walk.STAGES])),
    ])


@pytest.mark.unit
def test_lx_skips_only_where_the_host_lends_no_vmx_or_svm():
    refused = [f"lx: this machine has {walk.NO_HARDWARE}, which", "Linux runs in", "~>"]
    # The same words, wrapped at the terminal's edge.
    wrapped = ["lx: this machine has no hardware", "virtualisation, which Linux runs in"]
    ungranted = [f"lx: this login {walk.NOT_GRANTED}, which Linux runs in"]

    def outcome(rows: list[str], lent: bool, want: object) -> None:
        try:
            got = walk.lx_outcome(rows, "hello", lent)
        except walk.StageFailure:
            got = walk.StageFailure
        assert (type(got) if isinstance(got, walk.Skipped) else got) == want

    assert_rows(outcome, [
        ("ran", (["hello", "~>"], True, "hello")),
        ("nothing-yet", (["~>"], True, None)),
        ("no-hardware", (refused, False, walk.Skipped)),
        ("no-hardware-wrapped", (wrapped, False, walk.Skipped)),
        ("no-hardware-on-a-host-that-lends-it", (refused, True, walk.StageFailure)),
        ("ungranted", (ungranted, True, walk.StageFailure)),
        ("ungranted-is-never-a-skip", (ungranted, False, walk.StageFailure)),
        ("pull-failed", (["lx: pulling alpine:3.20", "lx: pull: no linux/amd64 manifest", "~>"], True,
                         walk.PullFailed("no linux/amd64 manifest"))),
        # Until the prompt is back the line may not be whole.
        ("pull-line-not-whole", (["lx: pull: transport: conn"], True, None)),
    ])

    def lends(accel: str, cpuinfo: str, nested: dict[str, str], want: bool) -> None:
        assert walk.lends_virtualisation(accel, cpuinfo, nested) is want

    assert_rows(lends, [
        ("tcg", ("tcg", "flags : sse2", {}, True)),
        ("intel-nested", ("kvm", "flags : vmx sse2", {"kvm_intel": "Y\n"}, True)),
        ("amd-nested", ("kvm", "flags : svm", {"kvm_amd": "1\n"}, True)),
        ("intel-nesting-off", ("kvm", "flags : vmx", {"kvm_intel": "N\n"}, False)),
        ("the-other-vendor's-module", ("kvm", "flags : vmx", {"kvm_amd": "1\n"}, False)),
        ("no-flag", ("kvm", "flags : sse2", {"kvm_intel": "Y\n"}, False)),
    ])


@pytest.mark.unit
def test_a_failed_pull_is_tried_again_and_blamed_on_who_is_at_fault(monkeypatch):
    slept, tries = [], []

    def pull(answers: list, hub_up: bool, waits: list[int], want: str) -> None:
        slept.clear()
        tries[:] = answers
        monkeypatch.setattr(walk.time, "sleep", slept.append)
        monkeypatch.setattr(walk, "lx_says", lambda *_: tries.pop(0))
        monkeypatch.setattr(walk, "hub_answers", lambda: hub_up)
        guest = SimpleNamespace(state=SimpleNamespace(deadline=0), args=SimpleNamespace(timeout=1))
        try:
            got = walk.lx_run(guest)
        except walk.StageFailure as e:
            got = str(e)
        assert want in got
        assert slept == waits
        assert not tries

    lost, limited, broken, refused = (walk.PullFailed(why) for why in (
        "transport: connect: timed out", "unexpected status 429", "unexpected status 503",
        "digest mismatch 0f"))
    waits = list(walk.PULL_WAITS_S)
    assert_rows(pull, [
        ("first-time", (["ID=alpine"], True, [], "pulled it and ran it")),
        ("third-time", ([lost, limited, "ID=alpine"], True, waits[:2], "pulled it and ran it")),
        ("rate-limited", ([limited] * 4, True, waits, "Docker Hub rate-limits this host")),
        ("hub-failing", ([broken] * 4, True, waits, "Docker Hub is failing")),
        ("hub-unreachable", ([lost] * 4, False, waits, "Docker Hub is unreachable from the host too")),
        # The guest's own network at fault: never blamed on Docker Hub.
        ("guest-unreachable", ([lost] * 4, True, waits,
                               "lx could not pull alpine:3.20, and Docker Hub answers the host: transport")),
        ("lx's-own-fault", ([refused], True, [], "lx could not pull alpine:3.20: digest")),
        ("lx's-own-fault-in-an-outage", ([refused], False, [], "lx could not pull alpine:3.20: digest")),
    ])


@pytest.mark.unit
def test_the_boots_run_every_stage_and_a_failed_one_ends_the_walk(capsys):
    ran = [name for stages in walk.BOOTS.values() for name, _ in stages]
    # The script judges `audio`, from the file QEMU leaves, before the last boot.
    assert ran[:-1] + ["audio"] + ran[-1:] == list(walk.STAGES)

    def refuse(_walk):
        raise walk.StageFailure("no\nprompt")

    stages = (("setup", lambda _walk: "done"), ("lx", lambda _walk: walk.Skipped("no SVM")),
              ("login", refuse), ("ping", lambda _walk: "never reached"))
    guest = SimpleNamespace(state=SimpleNamespace(deadline=0), args=SimpleNamespace(timeout=1))
    assert walk.run_stages(stages, guest) is False
    assert capsys.readouterr().out.splitlines() == [
        "STAGE setup PASS done (0s)", "STAGE lx SKIP no SVM (0s)", "STAGE login FAIL no prompt"]


# A face that needs no font built: a character's glyph is its code's bits.
FACE = (10, 21, {0: " ", **{code: chr(code) for code in range(ord("!"), ord("~") + 1)}})


def login_asking(text: str, boxed: bool = True) -> prism_m1.Frame:
    """A frame of the login field alone, saying `text`, with neither the art
    nor the bar: what the greeter's explanation may cover of them. Not
    `boxed`, the text is there with no field round it."""
    width, height = 640, 480
    art = prism_m1._art()
    rgb = prism_m1._blank_rgb(width, height, (0, 0, 0))

    def fill(x: int, y: int, w: int, h: int, colour: tuple[int, int, int]) -> None:
        for row in range(y, y + h):
            rgb[(row * width + x) * 3:(row * width + x + w) * 3] = bytes(colour) * w

    font_w, font_h, glyphs = FACE
    stage = art.stage(width, height, FACE)
    x, y, w, h = stage.field
    if boxed:
        fill(x, y, w, h, art.k.field_border)
        fill(x + 1, y + 1, w - 2, h - 2, art.k.field_bg)
    masks = {char: mask for mask, char in glyphs.items()}
    left, top = stage.field_text(art.k.field_pad)
    for col, char in enumerate(text):
        for p in range(font_w * font_h):
            if masks[char] >> p & 1:
                fill(left + col * font_w + p % font_w, top + p // font_w, 1, 1, (255, 255, 255))
    return prism_m1.Frame(width, height, bytes(rgb))


@pytest.mark.unit
def test_the_walk_knows_the_phrase_step_without_the_bar(monkeypatch):
    monkeypatch.setattr(prism_m1, "_FACES_CACHE", (1280, {"SMALL": FACE}))
    k = prism_m1._art().k
    asking = login_asking(k.phrase_prompt)
    assert prism_m1.asks_phrase(asking)
    assert prism_m1.login_field(asking) is None, "the login of a name or a password has its bar"
    assert not prism_m1.asks_phrase(login_asking(k.name_prompt))
    assert not prism_m1.asks_phrase(login_asking(k.phrase_prompt, boxed=False))
