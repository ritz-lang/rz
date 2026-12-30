/* ptracetest: the ptrace calls strace makes, one check per line.
 *
 * No libc: every call is a raw syscall, so the requests, statuses and
 * structs are exactly the kernel's. Each check prints "pt: <name> ok" or
 * "pt: <name> FAIL <detail>"; the last line is "pt: done <passed>/<checks>"
 * and the exit status is 0 only when all pass. Every check passes on Linux
 * first (run it there as a user, not root): lx must give the same answers.
 * `ptracetest exit7` is the program the exec checks run; it exits 7.
 *
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -Wall -Wextra -s -o ptracetest ptracetest.c
 */

typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned char u8;

#define SYS_write 1
#define SYS_getpid 39
#define SYS_fork 57
#define SYS_execve 59
#define SYS_exit 60
#define SYS_wait4 61
#define SYS_kill 62
#define SYS_chdir 80
#define SYS_ptrace 101
#define SYS_getppid 110
#define SYS_nanosleep 35
#define SYS_futex 202
#define SYS_clock_gettime 228
#define SYS_exit_group 231
#define SYS_process_vm_readv 310

#define PTRACE_TRACEME 0
#define PTRACE_PEEKDATA 2
#define PTRACE_PEEKUSER 3
#define PTRACE_CONT 7
#define PTRACE_DETACH 17
#define PTRACE_SYSCALL 24
#define PTRACE_SETOPTIONS 0x4200
#define PTRACE_GETEVENTMSG 0x4201
#define PTRACE_GETSIGINFO 0x4202
#define PTRACE_GETREGSET 0x4204
#define PTRACE_SEIZE 0x4206
#define PTRACE_INTERRUPT 0x4207
#define PTRACE_LISTEN 0x4208
#define PTRACE_GET_SYSCALL_INFO 0x420e

#define O_TRACESYSGOOD 0x1
#define O_TRACEFORK 0x2
#define O_TRACEEXEC 0x10
#define O_TRACEEXIT 0x40
#define O_EXITKILL 0x100000

#define EVENT_FORK 1
#define EVENT_EXEC 4
#define EVENT_EXIT 6
#define EVENT_STOP 128

#define SIGUSR1 10
#define SIGTRAP 5
#define SIGCONT 18
#define SIGSTOP 19
#define WSTOPPED 2
#define WALL 0x40000000
#define NT_PRSTATUS 1

#define EPERM 1
#define ENOENT 2
#define ESRCH 3
#define EIO 5
#define ENOSYS 38
#define ETIMEDOUT 110
#define FUTEX_WAIT_PRIVATE 128

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    i64 ret;
    register i64 r10 __asm__("r10") = d;
    register i64 r8 __asm__("r8") = e;
    register i64 r9 __asm__("r9") = f;
    __asm__ __volatile__("syscall"
                         : "=a"(ret)
                         : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                         : "rcx", "r11", "memory");
    return ret;
}
#define sys0(n) sys6(n, 0, 0, 0, 0, 0, 0)
#define sys1(n, a) sys6(n, (i64)(a), 0, 0, 0, 0, 0)
#define sys2(n, a, b) sys6(n, (i64)(a), (i64)(b), 0, 0, 0, 0)
#define sys3(n, a, b, c) sys6(n, (i64)(a), (i64)(b), (i64)(c), 0, 0, 0)
#define sys4(n, a, b, c, d) sys6(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), 0, 0)

static i64 ptrace(i64 req, i64 pid, u64 addr, u64 data) {
    return sys4(SYS_ptrace, req, pid, addr, data);
}

static i64 len_of(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    return n;
}

static void say(const char *s) { sys3(SYS_write, 1, s, len_of(s)); }

static void say_num(i64 v) {
    char buf[24];
    int i = 23;
    int neg = v < 0;
    u64 u = neg ? (u64)(-v) : (u64)v;
    buf[i] = 0;
    do {
        buf[--i] = (char)('0' + u % 10);
        u /= 10;
    } while (u);
    if (neg) buf[--i] = '-';
    say(buf + i);
}

static void say_hex(u64 v) {
    char buf[20];
    int i = 19;
    buf[i] = 0;
    do {
        buf[--i] = "0123456789abcdef"[v & 15];
        v >>= 4;
    } while (v);
    buf[--i] = 'x';
    buf[--i] = '0';
    say(buf + i);
}

static int checks;
static int passed;

static void ok(const char *name) {
    checks++;
    passed++;
    say("pt: ");
    say(name);
    say(" ok\n");
}

/* A failed check, with the value it saw. */
static void fail(const char *name, const char *what, i64 got) {
    checks++;
    say("pt: ");
    say(name);
    say(" FAIL ");
    say(what);
    say(" ");
    say_hex((u64)got);
    say("\n");
}

static void check(const char *name, int good, const char *what, i64 got) {
    if (good)
        ok(name);
    else
        fail(name, what, got);
}

static __attribute__((noreturn)) void die(int code) {
    for (;;) sys1(SYS_exit_group, code);
}

static i64 wait_for(i64 pid, int *status, i64 options) {
    *status = 0;
    return sys4(SYS_wait4, pid, status, options, 0);
}

static int stopped_with(int status) { return (status & 0xff) == 0x7f ? (status >> 8) & 0xffff : -1; }

struct syscall_info {
    u8 op;
    u8 reserved;
    unsigned short flags;
    u32 arch;
    u64 ip;
    u64 sp;
    union {
        struct {
            u64 nr;
            u64 args[6];
        } entry;
        struct {
            i64 rval;
            u8 is_error;
        } exit;
    };
};

struct user_regs {
    u64 r15, r14, r13, r12, rbp, rbx, r11, r10, r9, r8, rax, rcx, rdx, rsi, rdi, orig_rax, rip, cs,
        eflags, rsp, ss, fs_base, gs_base, ds, es, fs, gs;
};

struct iov {
    void *base;
    u64 len;
};

static const char *self_path;
static char **self_envp;
static const char missing[] = "/pt-missing-dir";

/* The child of a TRACEME check: it stops itself, then makes the calls the
 * parent watches. getpid's number is in r10 too, to see the arguments. */
static __attribute__((noreturn)) void traceme_child(void) {
    i64 me = sys0(SYS_getpid);
    if (ptrace(PTRACE_TRACEME, 0, 0, 0) != 0) die(90);
    if (ptrace(PTRACE_TRACEME, 0, 0, 0) != -EPERM) die(91);
    sys2(SYS_kill, me, SIGSTOP);
    sys1(SYS_chdir, missing);
    sys6(SYS_getpid, 0xa1, 0xa2, 0xa3, 0xa4, 0xa5, 0xa6);
    die(3);
}

/* The syscall-stop the child reaches next, resumed with SYSCALL. */
static int next_syscall_stop(i64 pid, struct syscall_info *info) {
    int status;
    if (ptrace(PTRACE_SYSCALL, pid, 0, 0) != 0) return -1;
    if (wait_for(pid, &status, 0) != pid) return -2;
    if (stopped_with(status) != (SIGTRAP | 0x80)) return status;
    for (u64 i = 0; i < sizeof(*info); i++) ((u8 *)info)[i] = 0xff;
    i64 n = ptrace(PTRACE_GET_SYSCALL_INFO, pid, sizeof(*info), (u64)info);
    return n > 0 ? 0 : (int)n;
}

/* strace's own probe (test_ptrace_get_syscall_info), and the registers,
 * memory and siginfo it reads at each stop. */
static void test_traceme(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) traceme_child();
    int status;
    i64 got = wait_for(pid, &status, 0);
    check("traceme stop", got == pid && stopped_with(status) == SIGSTOP, "status", status);
    check("setoptions", ptrace(PTRACE_SETOPTIONS, pid, 0, O_TRACESYSGOOD) == 0, "rc", 0);
    check("setoptions refuses unknown", ptrace(PTRACE_SETOPTIONS, pid, 0, 0x800000) == -22, "rc", 0);
    struct syscall_info info;
    i64 n = ptrace(PTRACE_GET_SYSCALL_INFO, pid, sizeof(info), (u64)&info);
    check("info at a signal stop", n == 24 && info.op == 0 && info.arch == 0xc000003e && info.ip && info.sp,
          "size", n);
    u32 si[32];
    i64 sig = ptrace(PTRACE_GETSIGINFO, pid, 0, (u64)si);
    check("getsiginfo", sig == 0 && si[0] == SIGSTOP && (i64)si[4] == pid, "signo", si[0]);
    check("unknown request", ptrace(0x4299, pid, 0, 0) == -EIO, "rc", 0);
    int at = next_syscall_stop(pid, &info);
    check("chdir entry", at == 0 && info.op == 1 && info.entry.nr == SYS_chdir, "stop", at);
    char path[32];
    struct iov local = {path, sizeof(missing)};
    struct iov remote = {(void *)info.entry.args[0], sizeof(missing)};
    i64 read = sys6(SYS_process_vm_readv, pid, (i64)&local, 1, (i64)&remote, 1, 0);
    int same = read == (i64)sizeof(missing);
    for (u64 i = 0; same && i < sizeof(missing); i++) same = path[i] == missing[i];
    check("process_vm_readv", same, "read", read);
    u64 word = 0;
    i64 peek = ptrace(PTRACE_PEEKDATA, pid, info.entry.args[0], (u64)&word);
    check("peekdata", peek == 0 && word == *(const u64 *)missing, "word", (i64)word);
    struct user_regs regs;
    struct iov regset = {&regs, sizeof(regs)};
    i64 r = ptrace(PTRACE_GETREGSET, pid, NT_PRSTATUS, (u64)&regset);
    check("getregset at entry", r == 0 && regset.len == sizeof(regs) && regs.orig_rax == SYS_chdir &&
          (i64)regs.rax == -ENOSYS && regs.rdi == info.entry.args[0] && regs.rip == info.ip,
          "orig_rax", (i64)regs.orig_rax);
    u64 user = 0;
    i64 pu = ptrace(PTRACE_PEEKUSER, pid, 15 * 8, (u64)&user);
    check("peekuser orig_rax", pu == 0 && user == SYS_chdir, "word", (i64)user);
    at = next_syscall_stop(pid, &info);
    check("chdir exit", at == 0 && info.op == 2 && info.exit.is_error == 1 && info.exit.rval == -ENOENT,
          "rval", info.exit.rval);
    at = next_syscall_stop(pid, &info);
    check("getpid entry args", at == 0 && info.op == 1 && info.entry.nr == SYS_getpid &&
          info.entry.args[0] == 0xa1 && info.entry.args[3] == 0xa4 && info.entry.args[5] == 0xa6,
          "arg3", (i64)info.entry.args[3]);
    at = next_syscall_stop(pid, &info);
    check("getpid exit", at == 0 && info.op == 2 && info.exit.rval == pid && info.exit.is_error == 0,
          "rval", info.exit.rval);
    at = next_syscall_stop(pid, &info);
    check("exit_group entry", at == 0 && info.entry.nr == SYS_exit_group, "stop", at);
    ptrace(PTRACE_CONT, pid, 0, 0);
    got = wait_for(pid, &status, 0);
    check("tracee exits", got == pid && status == (3 << 8), "status", status);
}

/* The child of the seize check: stopped by itself before it is seized, as
 * strace's is; then it runs this program again, which exits 7. */
static __attribute__((noreturn)) void exec_child(void) {
    sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
    const char *argv[] = {"ptracetest", "exit7", 0};
    sys3(SYS_execve, self_path, argv, self_envp);
    die(92);
}

/* strace's startup: SEIZE a stopped child, INTERRUPT, SIGCONT, LISTEN at
 * the group-stop; then the exec and exit events and the exit status. */
static void test_seize_exec(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) exec_child();
    int status;
    i64 got = wait_for(pid, &status, WSTOPPED);
    check("child stops itself", got == pid && stopped_with(status) == SIGSTOP, "status", status);
    u64 opts = O_TRACESYSGOOD | O_TRACEEXEC | O_TRACEEXIT | O_EXITKILL;
    check("seize", ptrace(PTRACE_SEIZE, pid, 0, opts) == 0, "rc", 0);
    check("seize again", ptrace(PTRACE_SEIZE, pid, 0, opts) == -EPERM, "rc", 0);
    check("interrupt", ptrace(PTRACE_INTERRUPT, pid, 0, 0) == 0, "rc", 0);
    sys2(SYS_kill, pid, SIGCONT);
    int group = 0, entry = 0, exec_event = 0, exec_exit = 0, exit_event = 0, exited = 0, rounds = 0;
    int in_exec = 0, exit_status = -1;
    while (!exited && rounds++ < 200) {
        got = wait_for(-1, &status, WALL);
        if (got != pid) break;
        if ((status & 0x7f) == 0) {
            exited = 1;
            exit_status = status;
            break;
        }
        int stop = stopped_with(status);
        i64 restart = PTRACE_SYSCALL;
        u64 sig = 0;
        if (stop == (SIGSTOP | (EVENT_STOP << 8))) {
            group++;
            restart = PTRACE_LISTEN;
        } else if (stop == (SIGTRAP | 0x80)) {
            struct syscall_info info;
            ptrace(PTRACE_GET_SYSCALL_INFO, pid, sizeof(info), (u64)&info);
            if (info.op == 1 && info.entry.nr == SYS_execve) {
                entry++;
                in_exec = 1;
            } else if (info.op == 2 && in_exec) {
                exec_exit += info.exit.rval == 0;
                in_exec = 0;
            }
        } else if (stop == (SIGTRAP | (EVENT_EXEC << 8))) {
            u64 msg = 0;
            ptrace(PTRACE_GETEVENTMSG, pid, 0, (u64)&msg);
            exec_event += msg == (u64)pid;
        } else if (stop == (SIGTRAP | (EVENT_EXIT << 8))) {
            u64 msg = 0;
            ptrace(PTRACE_GETEVENTMSG, pid, 0, (u64)&msg);
            exit_event += msg == (7 << 8);
        } else if ((stop & 0xff) == stop && stop != SIGTRAP) {
            sig = (u64)stop;
        }
        ptrace(restart, pid, 0, sig);
    }
    check("group-stop as an event", group >= 1, "count", group);
    check("execve entry", entry == 1, "count", entry);
    check("exec event", exec_event == 1, "count", exec_event);
    check("execve exit", exec_exit == 1, "count", exec_exit);
    check("exit event", exit_event == 1, "count", exit_event);
    check("exited", exited, "rounds", rounds);
    check("exit status", exit_status == (7 << 8), "status", exit_status);
}

/* A child that forks a grandchild exiting 5, and exits with its status + 1. */
static __attribute__((noreturn)) void fork_child(void) {
    sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
    i64 pid = sys0(SYS_fork);
    if (pid == 0) die(5);
    int status;
    if (wait_for(pid, &status, 0) != pid) die(93);
    die(((status >> 8) & 0xff) + 1);
}

/* TRACEFORK: the grandchild is traced from its first instruction, its exit
 * comes to the tracer, and its parent still reaps it. */
static void test_fork_follow(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) fork_child();
    int status;
    wait_for(pid, &status, WSTOPPED);
    ptrace(PTRACE_SEIZE, pid, 0, O_TRACEFORK);
    sys2(SYS_kill, pid, SIGCONT);
    i64 grandchild = 0;
    int fork_events = 0, first_stop = 0, grandchild_exit = 0, child_exit = 0, rounds = 0;
    while (!child_exit && rounds++ < 100) {
        i64 got = wait_for(-1, &status, WALL);
        if (got <= 0) break;
        if ((status & 0x7f) == 0) {
            if (got == pid)
                child_exit = status;
            else if (got == grandchild)
                grandchild_exit = status;
            continue;
        }
        int stop = stopped_with(status);
        u64 sig = 0;
        if (got == pid && stop == (SIGTRAP | (EVENT_FORK << 8))) {
            u64 msg = 0;
            ptrace(PTRACE_GETEVENTMSG, pid, 0, (u64)&msg);
            grandchild = (i64)msg;
            fork_events++;
        } else if (got != pid && stop == (SIGTRAP | (EVENT_STOP << 8))) {
            first_stop++;
        } else if ((stop & 0xff) == stop && stop != SIGTRAP) {
            sig = (u64)stop;
        }
        ptrace(PTRACE_CONT, got, 0, sig);
    }
    check("fork event", fork_events == 1 && grandchild > 0, "count", fork_events);
    check("grandchild starts stopped", first_stop == 1, "count", first_stop);
    check("grandchild exit to the tracer", grandchild_exit == (5 << 8), "status", grandchild_exit);
    check("parent still reaps it", child_exit == (6 << 8), "status", child_exit);
}

/* A signal-delivery-stop: suppressed once, then delivered. */
static __attribute__((noreturn)) void signal_child(void) {
    i64 me = sys0(SYS_getpid);
    ptrace(PTRACE_TRACEME, 0, 0, 0);
    sys2(SYS_kill, me, SIGUSR1);
    sys2(SYS_kill, me, SIGUSR1);
    die(4);
}

static void test_signal_stops(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) signal_child();
    int status;
    wait_for(pid, &status, 0);
    check("signal stop", stopped_with(status) == SIGUSR1, "status", status);
    u32 si[32];
    si[0] = 0;
    ptrace(PTRACE_GETSIGINFO, pid, 0, (u64)si);
    check("its siginfo", si[0] == SIGUSR1 && si[2] == 0 && (i64)si[4] == pid, "signo", si[0]);
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status, 0);
    check("suppressed, it runs on", stopped_with(status) == SIGUSR1, "status", status);
    ptrace(PTRACE_CONT, pid, 0, SIGUSR1);
    wait_for(pid, &status, 0);
    check("delivered, it dies of it", status == SIGUSR1, "status", status);
}

/* A signal that comes while the tracee is in a syscall-entry-stop waits
 * for the call: resumed, the call runs, its exit-stop comes, and only then
 * the signal's stop. The call is a FUTEX_WAKE of a word nobody waits on,
 * which never fails: exit 1 when it returns anything but 0. */
#define FUTEX_WAKE_PRIVATE 129
static __attribute__((noreturn)) void wake_child(void) {
    ptrace(PTRACE_TRACEME, 0, 0, 0);
    sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
    u32 word = 0;
    i64 got = sys3(SYS_futex, &word, FUTEX_WAKE_PRIVATE, 1);
    die(got == 0 ? 0 : 1);
}

static void test_signal_after_entry(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) wake_child();
    int status;
    wait_for(pid, &status, 0);
    ptrace(PTRACE_SETOPTIONS, pid, 0, O_TRACESYSGOOD);
    struct syscall_info info;
    int at = next_syscall_stop(pid, &info);
    check("futex wake entry", at == 0 && info.op == 1 && info.entry.nr == SYS_futex, "stop", at);
    sys2(SYS_kill, pid, SIGUSR1);
    at = next_syscall_stop(pid, &info);
    check("a signal waits for the call", at == 0 && info.op == 2 && info.exit.rval == 0, "stop", at);
    ptrace(PTRACE_SYSCALL, pid, 0, 0);
    wait_for(pid, &status, 0);
    check("then the signal stops it", stopped_with(status) == SIGUSR1, "status", status);
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status, 0);
    check("the wake did not fail", status == 0, "status", status);
}

static u64 now_ms(void) {
    u64 ts[2];
    sys2(SYS_clock_gettime, 1, ts);
    return ts[0] * 1000 + ts[1] / 1000000;
}

/* A futex wait a signal stop interrupts: suppressed, the wait goes on to
 * its own end, ETIMEDOUT, as Linux restarts it, with the time it had left.
 * The wait is 1 s and the signal comes at 500 ms: a wait that starts over
 * ends near 1.5 s. Exit 1 for another result, 2 for one that ran long. */
static __attribute__((noreturn)) void futex_child(void) {
    ptrace(PTRACE_TRACEME, 0, 0, 0);
    u32 word = 0;
    u64 limit[2] = {1, 0};
    u64 start = now_ms();
    i64 got = sys4(SYS_futex, &word, FUTEX_WAIT_PRIVATE, 0, limit);
    u64 took = now_ms() - start;
    die(got != -ETIMEDOUT ? 1 : took > 1300 ? 2 : 0);
}

static void test_futex_restart(void) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) futex_child();
    u64 pause[2] = {0, 500000000};
    sys2(SYS_nanosleep, pause, 0);
    sys2(SYS_kill, pid, SIGUSR1);
    int status;
    wait_for(pid, &status, 0);
    check("futex wait stops", stopped_with(status) == SIGUSR1, "status", status);
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status, 0);
    check("futex wait goes on", status == 0, "status", status);
}

/* What a caller may not do, of a child that runs until it is killed. */
static void test_refusals(void) {
    i64 me = sys0(SYS_getpid);
    check("seize self", ptrace(PTRACE_SEIZE, me, 0, 0) == -EPERM, "rc", 0);
    check("no such task", ptrace(PTRACE_CONT, sys0(SYS_getppid) + 100000, 0, 0) == -ESRCH, "rc", 0);
    i64 pid = sys0(SYS_fork);
    if (pid == 0)
        for (;;) sys0(SYS_getppid);
    check("not traced by the caller", ptrace(PTRACE_CONT, pid, 0, 0) == -ESRCH, "rc", 0);
    check("seize a running child", ptrace(PTRACE_SEIZE, pid, 0, 0) == 0, "rc", 0);
    check("running, not in a ptrace-stop", ptrace(PTRACE_CONT, pid, 0, 0) == -ESRCH, "rc", 0);
    check("seize with an address", ptrace(PTRACE_SEIZE, pid, 8, 0) == -EIO, "rc", 0);
    check("interrupt it", ptrace(PTRACE_INTERRUPT, pid, 0, 0) == 0, "rc", 0);
    int status;
    i64 got = wait_for(pid, &status, WALL);
    check("interrupt-stop", got == pid && stopped_with(status) == (SIGTRAP | (EVENT_STOP << 8)), "status", status);
    check("a bad signal", ptrace(PTRACE_CONT, pid, 0, 65) == -EIO, "rc", 0);
    check("detach", ptrace(PTRACE_DETACH, pid, 0, 0) == 0, "rc", 0);
    check("detached", ptrace(PTRACE_CONT, pid, 0, 0) == -ESRCH, "rc", 0);
    sys2(SYS_kill, pid, 9);
    got = wait_for(pid, &status, 0);
    check("killed untraced", got == pid && status == 9, "status", status);
}

/* What an untraced call costs: getppid's average over many, printed for a
 * comparison with an lx without ptrace, not checked. */
static void time_untraced(void) {
    u64 start[2], end[2];
    sys2(SYS_clock_gettime, 1, start);
    for (int i = 0; i < 100000; i++) sys0(SYS_getppid);
    sys2(SYS_clock_gettime, 1, end);
    i64 ns = (i64)((end[0] - start[0]) * 1000000000 + end[1]) - (i64)start[1];
    say("pt: untraced getppid ");
    say_num(ns / 100000);
    say(" ns\n");
}

static int streq(const char *a, const char *b) {
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}

#define AT_EXECFN 31

static u64 aux_value(u64 *sp, u64 key) {
    u64 argc = sp[0];
    u64 *p = sp + 1 + argc + 1;
    while (*p) p++;
    for (p++; p[0]; p += 2)
        if (p[0] == key) return p[1];
    return 0;
}

int start_c(u64 *sp) {
    i64 argc = (i64)sp[0];
    char **argv = (char **)(sp + 1);
    self_envp = argv + argc + 1;
    if (argc > 1 && streq(argv[1], "exit7")) die(7);
    self_path = (const char *)aux_value(sp, AT_EXECFN);
    time_untraced();
    test_traceme();
    test_seize_exec();
    test_fork_follow();
    test_signal_stops();
    test_signal_after_entry();
    test_futex_restart();
    test_refusals();
    say("pt: done ");
    say_num(passed);
    say("/");
    say_num(checks);
    say("\n");
    die(passed == checks ? 0 : 1);
}

__attribute__((naked)) void _start(void) {
    __asm__ __volatile__("mov %rsp, %rdi\n and $-16, %rsp\n call start_c\n hlt");
}
