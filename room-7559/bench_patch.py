# Bench-only: give linuxinit a `bench` stage (never committed).
import sys
p=sys.argv[1]; s=open(p).read()
def rep(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a); s=s.replace(a,b)
rep('import ritzlib.fs { chdir, copy_file, mkdir_all, read_file, write_file }','import ritzlib.fs { chdir, copy_file, hard_link, mkdir_all, path_join, read_file, read_file_bytes_capped, write_file }')
rep('import ritzlib.fd { Fd, O_WRONLY,','import ritzlib.fd { Fd, O_CREAT, O_TRUNC, O_WRONLY,')
rep('    var cmd: Command = command(LINUX, words)\n','    let prog: StrView = if words[0].eq("lx") then "/bin/lx" else LINUX\n    var cmd: Command = command(prog, words)\n')
rep('    Serve\n\nimpl Stage','    Serve\n    Bench\n\nimpl Stage')
rep('            return Some(Stage.Storm)\n','            return Some(Stage.Storm)\n        if name.eq("bench")\n            return Some(Stage.Bench)\n')
rep('        Storm => vfork_storm()','        Storm => vfork_storm()\n        Bench => bench_boot()')
s+='''
const BENCH_PROVIDER_DIR: StrView = "/home/harland/bench/proj/.terraform/providers/registry.terraform.io/hashicorp/aws/6.75.0/linux_amd64"
const BENCH_PART_MAX: i64 = 67108864
const BENCH_STEPS: [5]StrView = ["mem", "version", "bare", "schema", "schema"]
const BENCH_POLLS: i64 = 90000

# Join the image's `parts` files `name`.00, `name`.01.. into `to`, natively.
fn bench_join(name: StrView, parts: i64, to: StrView) -> Result<(), InitError>
    var out: Fd = match fd_open(to, O_WRONLY | O_CREAT | O_TRUNC, EXEC_MODE)
        Ok(f) => f
        Err(_) => return Err(InitError.Step("open a bench file"))
    for i in 0..parts
        var from: String = string_new()
        format_into(@&from, "/share/bench/{name}.{i / 10}{i % 10}")
        let part: Vec<u8> = match read_file_bytes_capped(from.as_view(), BENCH_PART_MAX)
            Ok(b) => b
            Err(_) => return Err(InitError.Step("read a bench part"))
        match out.write_all(@part)
            Ok(_) => pass
            Err(_) => return Err(InitError.Step("write a bench part"))
    match out.close()
        Ok(_) => Ok(())
        Err(_) => Err(InitError.Step("close a bench file"))

fn bench_copy(name: StrView, to: StrView) -> Result<(), InitError>
    let from: String = path_join("/share/bench", name)
    match copy_file(from.as_view(), to, EXEC_MODE)
        Ok(_) => Ok(())
        Err(_) => Err(InitError.Step("copy a bench file"))

const BENCH_FILES: [5]StrView = ["busy_ns", "idle_ns", "steal_ns", "forwards", "time"]

fn bench_cpus(step: StrView, when: StrView)
    for cpu in 0..4
        for name in BENCH_FILES
            var path: String = string_new()
            format_into(@&path, "/sys/cpu/{cpu}/{name}")
            match read_file(path.as_view())
                Ok(text) => eprint("\\nbench-cpu {step} {when} {cpu} {name} {text.as_view().trim()}\\n")
                Err(_) => pass

fn bench_boot() -> Result<(), InitError>
    match mkdir_all(BENCH_PROVIDER_DIR)
        Ok(_) => pass
        Err(_) => return Err(InitError.Step("mkdir ~/bench"))
    bench_join("terraform", 2, "/home/harland/bench/terraform")?
    bench_join("provider", 13, "/home/harland/bench/provider")?
    let installed: String = path_join(BENCH_PROVIDER_DIR, "terraform-provider-aws_v6.75.0_x5")
    match hard_link("/home/harland/bench/provider", installed.as_view())
        Ok(_) => pass
        Err(_) => return Err(InitError.Step("link the provider"))
    let license: String = path_join(BENCH_PROVIDER_DIR, "LICENSE.txt")
    bench_copy("license", license.as_view())?
    bench_copy("lock", "/home/harland/bench/proj/.terraform.lock.hcl")?
    bench_copy("main.tf", "/home/harland/bench/proj/main.tf")?
    bench_copy("tfrc", "/home/harland/bench/tfrc")?
    bench_copy("run", "/home/harland/bench/run")?
    eprint("\\nlinuxinit: bench tree ready\\n")
    for step in BENCH_STEPS
        var seen: Transcript = Transcript.new()
        var done: String = string_new()
        format_into(@&done, "bench-done {step}")
        let words: [4]StrView = ["linux", "sh", "/home/harland/bench/run", step]
        bench_cpus(step, "before")
        let at: Instant = Instant.now()
        let code: Option<i32> = one_shot(@words, done.as_view(), BENCH_POLLS, @&seen)
        let ms: i64 = at.elapsed().as_millis()
        let rc: i32 = code.unwrap_or(-1)
        eprint("\\nbench-step {step} rc={rc} ms={ms}\\n")
        bench_cpus(step, "after")
    for _ in 0..4
        var bare: Transcript = Transcript.new()
        let lxw: [2]StrView = ["lx", "/home/harland/bench/provider"]
        let at: Instant = Instant.now()
        let code: Option<i32> = one_shot(@lxw, "plugin", BENCH_POLLS, @&bare)
        let ms: i64 = at.elapsed().as_millis()
        let rc: i32 = code.unwrap_or(-1)
        eprint("\\nbench-step lx-bare rc={rc} ms={ms}\\n")
    eprint("\\nlinuxinit: bench ok\\n")
    Ok(())
'''
open(p,'w').write(s)
