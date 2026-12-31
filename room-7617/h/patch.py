import sys,os,shutil
wt,h=sys.argv[1],os.path.dirname(os.path.abspath(sys.argv[0]))
shutil.copy(h+'/benchrun.ritz',wt+'/projects/lx/lib/benchrun.ritz')
p=wt+'/projects/lx/src/linuxinit.ritz'; s=open(p).read()
def r(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a); s=s.replace(a,b)
r("import lib.hostpty { guest_pty }\n","import lib.benchrun { Counters }\nimport lib.hostpty { guest_pty }\n")
r("import ritzlib.strview { StrView }","import ritzlib.strview { SplitIter, StrView }")
r("import ritzlib.fs { chdir, copy_file, mkdir_all, read_file, write_file }","import ritzlib.fs { chdir, copy_file, mkdir_all, path_join, read_file, write_file }")
r("    Net\n    Serve\n\nimpl Stage","    Net\n    Serve\n    Bench\n\nimpl Stage")
r('''            return Some(Stage.Serve)
''','''            return Some(Stage.Serve)
        if name.eq("bench")
            return Some(Stage.Bench)
''')
r("        Serve => serve_boot(args.mirror)\n","        Serve => serve_boot(args.mirror)\n        Bench => bench_boot()\n")
r("pub fn main() -> i32\n",'''const BENCH_IMAGE: StrView = "/share/bench"
const BENCH_HOME: StrView = "/home/harland/bench"
const BENCH_LIST: StrView = "/share/bench/files"
const BENCH_STEPS: [9]StrView = ["setup", "version", "version", "version", "version", "version", "version", "version2", "init"]
# Polls of 20 ms: the longest step may take this long.
const BENCH_POLLS: i64 = 30000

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
        let before: Counters = Counters.read()
        let at: Instant = Instant.now()
        let code: Option<i32> = one_shot(@words, done.as_view(), BENCH_POLLS, @&seen)
        let ms: i64 = at.elapsed().as_millis()
        let after: Counters = Counters.read()
        eprint("\\nbench-step {step} ms={ms}\\n")
        after.report_since(@before, step)
        if not exited_with(code, 0)
            return Err(InitError.Step("a bench step failed"))
    eprint("\\nlinuxinit: bench ok\\n")
    Ok(())

pub fn main() -> i32
''')
open(p,'w').write(s)
t=wt+'/projects/harland/tools/test_lx_linux_boot.sh'; s=open(t).read()
r('install|reboot|net|storm|serve|prism) ;;','install|reboot|net|storm|serve|prism|bench) ;;')
r('--file "$CERTS/ca.pem:/share/lx/test-ca.pem" \\','--file "$CERTS/ca.pem:/share/lx/test-ca.pem" \\\n    --dir "$BENCH_DIR:/share/bench" \\')
r('-o size=512M','-o size=6G'); r('-smp "$cpus" -m 2G','-smp "$cpus" -m "${BENCH_MEM:-5G}"')
i=s.index('if wants install; then\n    boot install'); s=s[:i]+'boot bench bench "${BENCH_CPUS:-4}"\n'
open(t.replace('test_lx_linux_boot','bench_boot'),'w').write(s)
