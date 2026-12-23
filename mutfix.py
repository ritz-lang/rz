import subprocess,os,shutil
T=os.environ["TMPDIR"];R=T+"/fix";P=R+"/projects/rllvm/src/lower.ritz";src=open(P).read()
M={
"slotkey":("            Some(value) => value.eq(sigil_name(name))","            Some(value) => self.slot_list.get(self.slots.get(value).unwrap_or(0)).offset == self.slot_list.get(self.slots.get(sigil_name(name)).unwrap_or(0)).offset"),
"keep":("        self.xmm0_has = None\n        match had","        match had"),
"block":("            # %xmm0, so the hold does not cross a block.\n            self.xmm0_has = None\n","            # %xmm0, so the hold does not cross a block.\n"),
"float":("        if op_writes_xmm0(inst.op)\n            self.xmm0_has = None","        if op_writes_xmm0(inst.op) and false\n            self.xmm0_has = None"),
"call":("        # clobbers every %xmm.\n        self.xmm0_has = None\n","        # clobbers every %xmm.\n"),
"asm":("            # reload. Drop before the bytes run.\n            self.xmm0_has = None\n","            # reload. Drop before the bytes run.\n"),
"always":("            Some(value) => value.eq(sigil_name(name))","            Some(value) => true"),
"never":("            Some(value) => value.eq(sigil_name(name))","            Some(value) => false"),
}
try:
  for k,(a,b) in M.items():
    assert src.count(a)==1,(k,src.count(a)); open(P,"w").write(src.replace(a,b))
    r=subprocess.run(["./rz","build","rllvm"],cwd=R,capture_output=True,text=True)
    if r.returncode: print(k,"BUILD",(r.stdout+r.stderr)[-300:]);continue
    b=f"{T}/rllvm-mf-{k}"; shutil.copy(R+"/projects/rllvm/build/debug/rllvm",b)
    r=subprocess.run(["python3","-m","pytest","-q","-p","no:cacheprovider","tests/test_vectors.py"],cwd=R+"/projects/rllvm",env={**os.environ,"RLLVM":b},capture_output=True,text=True)
    print(k,r.stdout.strip().split("\n")[-1],flush=True)
finally: open(P,"w").write(src)
