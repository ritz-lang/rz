import sys, tempfile
from pathlib import Path
sys.path.insert(0, "/home/aaron/dev/ritz-lang/rz-task-6555/projects/rllvm/tests")
import test_regs as t
tmp = Path(tempfile.mkdtemp(dir=Path(__file__).parent))
for b in ["base", "sysops", "no-temps", "no-uses", "no-imm", "no-lea"]:
    (tmp / b).mkdir()
    row = []
    for name, text in [("carry", t.HEAD + t.CARRY), ("work", t.HEAD + t.PRINTF + t.WORK.format(trap=t.RITZ_TRAP) + t.MAIN)]:
        try:
            o, s, out = t.build(str(Path(__file__).parent / f"rllvm-{b}"), tmp / b, name, text, ["-c", "-O2"])
            row.append((name, t.loop_stack_operands(o, name), t.stack_operands(o, name), t.objdump(o, name).count("\n")))
        except Exception as e:
            row.append((name, repr(e)[:80]))
    print(b, row)
