# Bench-only (AGAST #7563 step 2, not committed): linuxinit's `bench` stage
# as room ritz-task-7559 patches it (its bench_patch.py, run first, unchanged),
# then on top:
#   - steps setup, version, init, reinit (schema and the bare provider need
#     7559's exec of a program past 512 MiB, which this tree lacks);
#   - /sys/storage/crypt printed before the first step and after each one;
#   - `stage=bench-sealed`: the same bench with /home/harland sealed first,
#     under a fixed key, through the syscall authd's login uses (HomeKeyLoad),
#     as room ritz-task-7533's benchrun_sealed.ritz did.
# Usage: patch.py LINUXINIT_RITZ BENCH_PATCH_7559
import runpy
import sys

path, upstream = sys.argv[1], sys.argv[2]
sys.argv = [upstream, path]
runpy.run_path(upstream, run_name="__main__")

s = open(path).read()


def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


rep("import ritzlib.command { Child, Command, command }",
    "import ritzlib.cap { CapHandle, CAP_RIGHT_READ, CAP_RIGHT_WRITE }\n"
    "import ritzlib.command { Child, Command, command }")
rep("import ritzlib.instant { Instant }",
    "import ritzlib.instant { Instant }\nimport ritzlib.job { Job }")
rep("    Bench\n\nimpl Stage", "    Bench\n    BenchSealed\n\nimpl Stage")
rep('        if name.eq("bench")\n            return Some(Stage.Bench)',
    '        if name.eq("bench")\n            return Some(Stage.Bench)\n'
    '        if name.eq("bench-sealed")\n            return Some(Stage.BenchSealed)')
rep("        Bench => bench_boot()",
    "        Bench => bench_boot()\n        BenchSealed => bench_sealed()")
rep('const BENCH_STEPS: [6]StrView = ["setup", "version", "init", "schema", "bare", "schema"]',
    'const BENCH_STEPS: [3]StrView = ["setup", "version", "init"]')
rep(', "LX_MEMORY_MIB=1024"]', "]")
rep("const LOGIN_ENV: [3]", "const LOGIN_ENV: [2]")
rep("    for step in BENCH_STEPS\n",
    '    print_crypt("start")\n    for step in BENCH_STEPS\n')
rep('        eprint("\\nbench-step {step} ms={ms}\\n")\n',
    '        eprint("\\nbench-step {step} ms={ms}\\n")\n        print_crypt(step)\n')

# Drop the two bare provider runs: from their loop to the line before `bench ok`.
start = s.index("    for _ in 0..2\n        var bare: Transcript")
end = s.index('    eprint("\\nlinuxinit: bench ok\\n")')
s = s[:start] + s[end:]

s += '''
const CRYPT_FILE: StrView = "/sys/storage/crypt"

# /sys/storage/crypt as it reads after `label`, between two marker lines.
fn print_crypt(label: StrView)
    match read_file(CRYPT_FILE)
        Ok(text) => eprint("\\nbench-crypt {label}\\n{text.as_view()}\\nbench-crypt-end\\n")
        Err(_) => eprint("\\nbench-crypt {label} unreadable\\nbench-crypt-end\\n")

# init's seeds (indium/src/init_caps.ritz): the namespace, the root job.
const INIT_NAMESPACE_PACKED: u64 = (4 << 32) | 3
const INIT_ROOT_JOB_PACKED: u64 = (7 << 32) | 6
const BENCH_HOME_KEY_BYTE: u8 = 0x42

# Seal `home` under a fixed key, as a login does, so every file the bench
# writes there is a sealed dataset's.
fn seal_home(home: StrView) -> bool
    let ns: CapHandle = CapHandle.from_packed(INIT_NAMESPACE_PACKED)
    let narrowed: CapHandle = match ns.narrow_namespace(home, CAP_RIGHT_READ | CAP_RIGHT_WRITE)
        Ok(h) => h
        Err(e) =>
            eprint("\\nbench-seal narrow failed {e.name()}\\n")
            return false
    let job: Job = Job.from_handle(CapHandle.from_packed(INIT_ROOT_JOB_PACKED))
    var store: [32]u8 = [BENCH_HOME_KEY_BYTE; 32]
    let key: [u8] = @store
    match job.hold_home_key(@narrowed, key)
        Ok(_) =>
            eprint("\\nbench-seal ok\\n")
            true
        Err(e) =>
            eprint("\\nbench-seal key failed {e.name()}\\n")
            false

fn bench_sealed() -> Result<(), InitError>
    if not seal_home(HOME)
        return Err(InitError.Step("seal the bench home"))
    print_crypt("sealed")
    bench_boot()
'''
open(path, "w").write(s)
