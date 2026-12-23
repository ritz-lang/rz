"""Best-of-7 user time of an AES-round chain and of an alwaysinline rotate, per rllvm."""
import resource, subprocess, sys, tempfile
from pathlib import Path
H = Path(__file__).parent
T = Path(tempfile.mkdtemp(dir=H))
HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'
rounds = "\n".join(f"""  %a{i} = load <2 x i64>, ptr %st
  %k{i} = load <2 x i64>, ptr %key
  %e{i} = call <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64> %a{i}, <2 x i64> %k{i})
  store <2 x i64> %e{i}, ptr %st""" for i in range(9))
AES = HEAD + f"""declare <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64>, <2 x i64>)
@rk = global <2 x i64> <i64 81985529216486895, i64 -81985529216486896>, align 16
define i32 @main() "target-features"="+aes" {{
entry:
  %st = alloca <2 x i64>
  %key = alloca <2 x i64>
  %rk = load <2 x i64>, ptr @rk
  store <2 x i64> %rk, ptr %key
  store <2 x i64> %rk, ptr %st
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
{rounds}
  %i1 = add i64 %i, 1
  %c = icmp slt i64 %i1, 20000000
  br i1 %c, label %loop, label %out
out:
  %f = load <2 x i64>, ptr %st
  %lo = extractelement <2 x i64> %f, i64 0
  %r = trunc i64 %lo to i32
  %m = and i32 %r, 127
  ret i32 %m
}}
"""
calls, prev = [], "%x"
for i in range(160):
    calls.append(f"  %v{i} = call i32 @rotr(i32 {prev}, i32 7)"); prev = f"%v{i}"
ROT = HEAD + """define i32 @rotr(i32 %x, i32 %n) alwaysinline {
entry:
  %wide = icmp uge i32 %n, 32
  br i1 %wide, label %trap, label %shr
trap:
  unreachable
shr:
  %hi = lshr i32 %x, %n
  %gap = sub i32 32, %n
  %back = icmp uge i32 %gap, 32
  br i1 %back, label %trap, label %shl
shl:
  %lo = shl i32 %x, %gap
  %out = or i32 %hi, %lo
  ret i32 %out
}
define i32 @main() {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %x = phi i32 [ 12345, %entry ], [ LAST, %loop ]
CALLS
  %i1 = add i64 %i, 1
  %c = icmp slt i64 %i1, 1000000
  br i1 %c, label %loop, label %out
out:
  %m = and i32 LAST, 127
  ret i32 %m
}
""".replace("CALLS", "\n".join(calls)).replace("LAST", prev)
for name, text in (("aes", AES), ("rotr", ROT)):
    for tag in sys.argv[1:]:
        ll, o, b = T / f"{name}.ll", T / f"{name}-{tag}.o", T / f"{name}-{tag}"
        ll.write_text(text)
        cc = "clang" if tag == "clang" else str(H / f"rllvm-{tag}")
        subprocess.run([cc, "--target=x86_64-unknown-linux-gnu", "-c", "-O2", str(ll), "-o", str(o)], check=True)
        subprocess.run(["clang", str(o), "-o", str(b)], check=True)
        best = 9e9
        for _ in range(7):
            u = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
            rc = subprocess.run([str(b)]).returncode
            best = min(best, resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime - u)
        print(f"{name:5} {tag:10} {best*1000:7.0f} ms rc={rc}")
