import sys,os,subprocess
from pathlib import Path
T=Path(os.environ["TMPDIR"]);sys.path[:0]=[str(T/"dev/projects/rllvm/tests")]
import test_loops as L
from test_opt import objdump
g={}
L.same_as_clang=lambda a,b,s,t,l="-O2": g.__setitem__("t",t)
def show(tag,l):
    (T/"p2.ll").write_text(g["t"]); subprocess.run([str(T/f"rllvm-{tag}"),"-c",l,str(T/"p2.ll"),"-o",str(T/"p2.o")],check=True)
    return "\n".join(x.split("\t",1)[-1] for x in objdump(T/"p2.o","f").split("\n"))
for l in("-O1","-O2"):
    L.test_flags_that_say_something_else_are_not_used(None,None,"label",l); print("label",l,show("t6c",l))
L.test_the_jump_back_keeps_the_values_it_just_copied(None,None,3,"signed-i8","-O2"); print("sext mutant",show("m6-sext","-O2"))
