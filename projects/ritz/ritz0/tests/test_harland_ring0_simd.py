"""No vector code is reachable from a handler that resumes ring-0 code.

harland's interrupt and exception stubs save a process's vector registers
only when the interrupted CS is ring 1 or 3, so a handler that lands in
ring-0 code and returns to it must touch none. harland/tools/
check_ring0_simd.py walks the linked kernel's call graph from the handlers,
not following the calls its SAVED and NO_RESUME lists name, and through the
indirect calls its HOOKS list resolves. indium/tools/build_os.sh runs it on
every staged harland.elf.

The walk is tested on small images clang assembles, and on the kernel
`./rz build harland` produces: clean as it is, and red, naming the path,
once one of its user-only guards is taken away.
"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
KERNEL = ROOT / "projects" / "harland" / "build" / "debug" / "harland.elf"
CHECKER = ROOT / "projects" / "harland" / "tools" / "check_ring0_simd.py"


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("harland_check_ring0_simd", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _image(tmp_path: Path, functions: dict) -> str:
    """The disassembly of a linked image of `functions`: {name: body}."""
    text = "    .text\n"
    for name, body in functions.items():
        text += (
            f"    .globl {name}\n    .type {name},@function\n{name}:\n{body}    ret\n"
        )
    src = tmp_path / "image.s"
    src.write_text(text)
    obj = tmp_path / "image.o"
    elf = tmp_path / "image.elf"
    subprocess.run(
        ["clang", "--target=x86_64-none-elf", "-c", str(src), "-o", str(obj)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["ld", "-static", "-e", next(iter(functions)), str(obj), "-o", str(elf)],
        check=True,
        capture_output=True,
    )
    return str(elf)


def _problems(checker, elf: str, saved=(), no_resume=(), hooks=None) -> list:
    graph = checker.parse(checker.disassemble(elf))
    return checker.problems(graph, ["irq_handler"], saved, no_resume, hooks or {})


@pytest.mark.integration
def test_a_handler_reaching_no_vector_code_passes(checker, tmp_path):
    elf = _image(
        tmp_path, {"irq_handler": "    call tick\n", "tick": "    addq $1, %rax\n"}
    )
    assert _problems(checker, elf) == []


@pytest.mark.integration
def test_vector_code_under_a_handler_is_named_with_its_path(checker, tmp_path):
    elf = _image(
        tmp_path,
        {
            "irq_handler": "    call tick\n",
            "tick": "    call copy_frame\n",
            "copy_frame": "    movups (%rdi), %xmm0\n    movups %xmm0, (%rsi)\n",
        },
    )
    found = _problems(checker, elf)
    assert len(found) == 1, found
    assert found[0].startswith("irq_handler -> tick -> copy_frame: movups"), found


@pytest.mark.integration
def test_a_conditional_tail_call_is_followed(checker, tmp_path):
    # `jne other_fn` leaves the function as surely as `jmp other_fn` does.
    elf = _image(
        tmp_path,
        {
            "irq_handler": "    testq %rax, %rax\n    jne copy_frame\n",
            "copy_frame": "    movups (%rdi), %xmm0\n",
        },
    )
    found = _problems(checker, elf)
    assert len(found) == 1 and found[0].startswith("irq_handler -> copy_frame:"), found


@pytest.mark.integration
def test_vector_code_behind_a_saved_or_no_resume_call_is_not_followed(
    checker, tmp_path
):
    elf = _image(
        tmp_path,
        {
            "irq_handler": "    call user_point\n    call halt_now\n",
            "user_point": "    xorps %xmm0, %xmm0\n",
            "halt_now": "    pxor %xmm1, %xmm1\n",
        },
    )
    assert _problems(checker, elf, saved=["user_point"], no_resume=["halt_now"]) == []
    assert len(_problems(checker, elf, saved=["user_point"], no_resume=[])) == 1


@pytest.mark.integration
def test_an_unlisted_indirect_call_fails(checker, tmp_path):
    elf = _image(tmp_path, {"irq_handler": "    call *%r11\n"})
    found = _problems(checker, elf)
    assert len(found) == 1 and "indirect call HOOKS does not list" in found[0], found


@pytest.mark.integration
def test_a_listed_hook_is_followed_to_its_targets(checker, tmp_path):
    elf = _image(
        tmp_path,
        {
            "irq_handler": "    call log_line\n",
            "log_line": "    call *%r11\n",
            "console_write": "    movaps %xmm2, (%rdi)\n",
        },
    )
    found = _problems(checker, elf, hooks={"log_line": ("console_write",)})
    assert found == ["irq_handler -> log_line -> console_write: movaps %xmm2,(%rdi)"], (
        found
    )


@pytest.mark.integration
def test_the_vector_state_restore_counts_as_vector_code(checker, tmp_path):
    elf = _image(tmp_path, {"irq_handler": "    fxrstor (%rdi)\n"})
    assert len(_problems(checker, elf)) == 1


@pytest.mark.integration
def test_a_stale_list_is_an_error(checker, tmp_path):
    elf = _image(tmp_path, {"irq_handler": "    call tick\n", "tick": "    nop\n"})
    with pytest.raises(checker.StaleList):
        _problems(checker, elf, saved=["gone_from_the_kernel"])
    with pytest.raises(checker.StaleList):
        _problems(checker, elf, hooks={"tick": ("irq_handler",)})


@pytest.mark.integration
def test_the_cli_exits_2_when_the_image_lacks_the_handlers(tmp_path):
    elf = _image(tmp_path, {"start": "    nop\n"})
    r = subprocess.run(
        ["python3", "-I", str(CHECKER), elf],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "stale" in r.stderr


@pytest.fixture(scope="module")
def kernel_graph(checker):
    # `rz build` is incremental: a no-op when the image is current.
    subprocess.run(
        [str(ROOT / "rz"), "build", "harland"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    assert shutil.which("objdump") is not None, "objdump is needed to read the kernel"
    return checker.parse(checker.disassemble(str(KERNEL)))


@pytest.mark.integration
def test_the_kernel_has_no_vector_code_under_a_ring0_handler(checker, kernel_graph):
    found = checker.problems(
        kernel_graph, checker.ROOTS, checker.SAVED, checker.NO_RESUME, checker.HOOKS
    )
    assert found == [], found[:10]


@pytest.mark.integration
def test_the_kernel_goes_red_without_the_mailbox_kicks_user_only_guard(
    checker, kernel_graph
):
    saved = [name for name in checker.SAVED if name != "sched_user_safe_point"]
    found = checker.problems(
        kernel_graph, checker.ROOTS, saved, checker.NO_RESUME, checker.HOOKS
    )
    assert found, "the VM code the kick's safe point reaches uses XMM"
    assert any("sched_user_safe_point" in line and "%xmm" in line for line in found), (
        found[:5]
    )
