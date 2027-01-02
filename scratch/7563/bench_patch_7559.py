# Bench-only: give linuxinit a `bench` stage (not committed).
import sys
p = sys.argv[1]
s = open(p).read()
def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
rep('import ritzlib.fs { chdir, copy_file, mkdir_all, read_file, write_file }',
    'import ritzlib.fs { chdir, copy_file, mkdir_all, path_join, read_file, write_file }')
rep('import ritzlib.strview { StrView }', 'import ritzlib.strview { SplitIter, StrView }')
rep('const LOGIN_ENV: [2]StrView = ["HOME=/home/harland", "TERM=xterm"]',
    'const LOGIN_ENV: [3]StrView = ["HOME=/home/harland", "TERM=xterm", "LX_MEMORY_MIB=1024"]')
rep('    var cmd: Command = command(LINUX, words)',
    '    let prog: StrView = if words[0].eq("lx") then "/bin/lx" else LINUX\n    var cmd: Command = command(prog, words)')
rep('    Serve\n\nimpl Stage', '    Serve\n    Bench\n\nimpl Stage')
rep('        if name.eq("storm")\n            return Some(Stage.Storm)',
    '        if name.eq("storm")\n            return Some(Stage.Storm)\n        if name.eq("bench")\n            return Some(Stage.Bench)')
rep('        Storm => vfork_storm()', '        Storm => vfork_storm()\n        Bench => bench_boot()')
s += '''
const BENCH_IMAGE: StrView = "/share/bench"
const BENCH_HOME: StrView = "/home/harland/bench"
const BENCH_LIST: StrView = "/share/bench/files"
const BENCH_STEPS: [6]StrView = ["setup", "version", "init", "schema", "bare", "schema"]
const BENCH_POLLS: i64 = 90000

fn bench_boot() -> Result<(), InitError>
    match mkdir_all(BENCH_HOME)
        Ok(_) => pass
        Err(_) => return Err(InitError.Step("mkdir ~/bench"))
    let list: String = match read_file(BENCH_LIST)
        Ok(t) => t
        Err(_) => return Err(InitError.Step("read the bench file list"))
    var lines: SplitIter = list.as_view().split('\\n')
    loop
        let name: StrView = match lines.next()
            Some(line) => line.trim()
            None => break
        if name.len == 0
            continue
        let from: String = path_join(BENCH_IMAGE, name)
        let to: String = path_join(BENCH_HOME, name)
        match copy_file(from.as_view(), to.as_view(), EXEC_MODE)
            Ok(_) => pass
            Err(_) => return Err(InitError.Step("copy a bench file to ~/bench"))
    for step in BENCH_STEPS
        var seen: Transcript = Transcript.new()
        var done: String = string_new()
        format_into(@&done, "bench-done {step}")
        let words: [4]StrView = ["linux", "sh", "/home/harland/bench/run", step]
        let at: Instant = Instant.now()
        let code: Option<i32> = one_shot(@words, done.as_view(), BENCH_POLLS, @&seen)
        let ms: i64 = at.elapsed().as_millis()
        eprint("\\nbench-step {step} ms={ms}\\n")
        if not exited_with(code, 0)
            return Err(InitError.Step("a bench step failed"))
    for _ in 0..2
        var bare: Transcript = Transcript.new()
        let lxw: [4]StrView = ["lx", "--memory", "1024", "/home/harland/bench/provider"]
        let at: Instant = Instant.now()
        let code: Option<i32> = one_shot(@lxw, "plugin", BENCH_POLLS, @&bare)
        let ms: i64 = at.elapsed().as_millis()
        let rc: i32 = code.unwrap_or(-1)
        eprint("\\nbench-step lx-bare rc={rc} ms={ms}\\n")
    eprint("\\nlinuxinit: bench ok\\n")
    Ok(())
'''
open(p, 'w').write(s)
