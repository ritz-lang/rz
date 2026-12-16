/* forkstorm: as many processes at once as lx holds, then all reaped.
 *
 * The parent forks until fork refuses. Every child blocks reading a pipe
 * whose writer only the parent holds, so all of them are alive together.
 * The refusal must be EAGAIN, after at least MIN_CHILDREN children. The
 * parent then closes the writer; each child sleeps 10 ms and exits 0, and
 * the parent reaps every one. The last line is
 * "forkstorm: <n> children, EAGAIN past them, all reaped" and the exit
 * status 0, or "forkstorm: FAIL <what> <number>" and 1.
 *
 * No libc: every call is a raw syscall.
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -o forkstorm forkstorm.c
 */

typedef unsigned long u64;
typedef long i64;

#define SYS_read 0
#define SYS_write 1
#define SYS_close 3
#define SYS_pipe 22
#define SYS_nanosleep 35
#define SYS_fork 57
#define SYS_exit 60
#define SYS_wait4 61

#define EAGAIN 11
#define ECHILD 10
/* A thousand children: Open POSIX's shm_open 23-1 runs that many at once. */
#define MIN_CHILDREN 1000
/* Far past any task table: the loop ends at fork's refusal. */
#define MAX_CHILDREN 100000

static i64 sys3(i64 n, i64 a, i64 b, i64 c) {
    i64 ret;
    __asm__ volatile("syscall" : "=a"(ret) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return ret;
}

static i64 sys4(i64 n, i64 a, i64 b, i64 c, i64 d) {
    i64 ret;
    register i64 r10 __asm__("r10") = d;
    __asm__ volatile("syscall" : "=a"(ret) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10) : "rcx", "r11", "memory");
    return ret;
}

static void say(const char *s) {
    i64 n = 0;
    while (s[n] != 0) {
        n++;
    }
    sys3(SYS_write, 1, (i64)s, n);
}

static void say_num(i64 v) {
    char buf[24];
    int at = 23;
    buf[at] = 0;
    if (v < 0) {
        v = -v;
    }
    do {
        buf[--at] = (char)('0' + v % 10);
        v /= 10;
    } while (v > 0);
    say(&buf[at]);
}

static void fail(const char *what, i64 number) {
    say("forkstorm: FAIL ");
    say(what);
    say(" ");
    say_num(number);
    say("\n");
    sys3(SYS_exit, 1, 0, 0);
}

/* A child: wait for the writer to close, sleep, exit 0. */
static void child(int rd, int wr) {
    char byte;
    struct { i64 sec; i64 nsec; } nap = { 0, 10000000 };
    sys3(SYS_close, wr, 0, 0);
    if (sys3(SYS_read, rd, (i64)&byte, 1) != 0) {
        sys3(SYS_exit, 2, 0, 0);
    }
    sys3(SYS_nanosleep, (i64)&nap, 0, 0);
    sys3(SYS_exit, 0, 0, 0);
}

void __attribute__((used)) start_c(void) {
    int fds[2];
    if (sys3(SYS_pipe, (i64)fds, 0, 0) != 0) {
        fail("pipe", 0);
    }
    i64 children = 0;
    i64 refused = 0;
    while (children < MAX_CHILDREN) {
        i64 pid = sys3(SYS_fork, 0, 0, 0);
        if (pid == 0) {
            child(fds[0], fds[1]);
        }
        if (pid < 0) {
            refused = -pid;
            break;
        }
        children++;
    }
    sys3(SYS_close, fds[1], 0, 0);
    i64 reaped = 0;
    for (;;) {
        int status = 0;
        i64 got = sys4(SYS_wait4, -1, (i64)&status, 0, 0);
        if (got == -ECHILD) {
            break;
        }
        if (got < 0) {
            fail("wait4", -got);
        }
        if (status != 0) {
            fail("child status", status);
        }
        reaped++;
    }
    if (refused != EAGAIN) {
        fail("fork refused with errno", refused);
    }
    if (children < MIN_CHILDREN) {
        fail("children before the refusal", children);
    }
    if (reaped != children) {
        fail("reaped", reaped);
    }
    say("forkstorm: ");
    say_num(children);
    say(" children, EAGAIN past them, all reaped\n");
    sys3(SYS_exit, 0, 0, 0);
}

__asm__(".globl _start\n_start:\n  andq $-16, %rsp\n  call start_c\n  hlt\n");
