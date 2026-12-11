/* Capacity of the Linux personality: descriptors, tasks and memory, each
   filled to its cap and refused past it with the errno Linux gives.

   captest tasks   (in a 1 GiB guest) 1024 descriptors, then EMFILE; 127
                   children each holding 6 MiB, then EAGAIN; all reaped.
   captest oom     (in the default guest) children take 4 MiB maps until
                   one is refused ENOMEM.

   No libc: raw syscalls, so `gcc -static -nostdlib` builds it anywhere. */

#define SYS_READ 0
#define SYS_WRITE 1
#define SYS_CLOSE 3
#define SYS_MMAP 9
#define SYS_PIPE 22
#define SYS_DUP 32
#define SYS_FORK 57
#define SYS_EXIT 60
#define SYS_WAIT4 61

#define EAGAIN 11
#define ENOMEM 12
#define EMFILE 24

#define FD_CAP 1024
#define TASK_CAP 128
#define PAGE 4096L
#define CHILD_MAP (6L * 1024 * 1024)
#define OOM_CHUNK (4L * 1024 * 1024)
#define OOM_CHUNKS 8
#define OOM_CHILDREN 8

static long sys6(long n, long a, long b, long c, long d, long e, long f) {
    long ret;
    register long r10 __asm__("r10") = d;
    register long r8 __asm__("r8") = e;
    register long r9 __asm__("r9") = f;
    __asm__ volatile("syscall"
                     : "=a"(ret)
                     : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                     : "rcx", "r11", "memory");
    return ret;
}

static long sys3(long n, long a, long b, long c) { return sys6(n, a, b, c, 0, 0, 0); }

static void out(const char *s) {
    long n = 0;
    while (s[n] != 0) {
        n++;
    }
    sys3(SYS_WRITE, 1, (long)s, n);
}

static void out_num(long v) {
    char tmp[24];
    int n = 0;
    if (v < 0) {
        out("-");
        v = -v;
    }
    do {
        tmp[n++] = (char)('0' + v % 10);
        v /= 10;
    } while (v != 0 && n < 24);
    char rev[24];
    for (int i = 0; i < n; i++) {
        rev[i] = tmp[n - 1 - i];
    }
    sys3(SYS_WRITE, 1, (long)rev, n);
}

static __attribute__((noreturn)) void quit(int code) {
    for (;;) {
        sys3(SYS_EXIT, code, 0, 0);
    }
}

static void fail(const char *what, long got) {
    out("cap: FAIL ");
    out(what);
    out(" ");
    out_num(got);
    out("\n");
    quit(1);
}

static long map_anon(long bytes) {
    /* PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS */
    return sys6(SYS_MMAP, 0, bytes, 3, 0x22, -1, 0);
}

static int reap_all(long children) {
    int bad = 0;
    for (long i = 0; i < children; i++) {
        int status = 0;
        long pid = sys6(SYS_WAIT4, -1, (long)&status, 0, 0, 0, 0);
        if (pid <= 0 || status != 0) {
            bad++;
        }
    }
    return bad;
}

/* Every descriptor below FD_CAP, then EMFILE. */
static void fill_fds(void) {
    for (long want = 3; want < FD_CAP; want++) {
        long fd = sys3(SYS_DUP, 0, 0, 0);
        if (fd != want) {
            fail("dup", fd);
        }
    }
    long past = sys3(SYS_DUP, 0, 0, 0);
    if (past != -EMFILE) {
        fail("dup past the cap", past);
    }
    out("cap: fds ");
    out_num(FD_CAP);
    out(" then EMFILE\n");
    for (long fd = 3; fd < FD_CAP; fd++) {
        sys3(SYS_CLOSE, fd, 0, 0);
    }
}

/* A child that holds CHILD_MAP of its own pages until the hold pipe ends,
   then checks they still hold its mark. */
static void hold_memory(int hold_rd, long mark) {
    long at = map_anon(CHILD_MAP);
    if (at < 0) {
        quit(2);
    }
    for (long off = 0; off < CHILD_MAP; off += PAGE) {
        *(volatile long *)(at + off) = mark + off;
    }
    char b;
    while (sys3(SYS_READ, hold_rd, (long)&b, 1) > 0) {
    }
    for (long off = 0; off < CHILD_MAP; off += PAGE) {
        if (*(volatile long *)(at + off) != mark + off) {
            quit(3);
        }
    }
    quit(0);
}

static void fill_tasks(void) {
    int hold[2];
    long rc = sys3(SYS_PIPE, (long)hold, 0, 0);
    if (rc != 0) {
        fail("pipe", rc);
    }
    long children = 0;
    while (children < TASK_CAP - 1) {
        long pid = sys3(SYS_FORK, 0, 0, 0);
        if (pid == 0) {
            sys3(SYS_CLOSE, hold[1], 0, 0);
            hold_memory(hold[0], (children + 1) << 32);
        }
        if (pid < 0) {
            fail("fork", pid);
        }
        children++;
    }
    long past = sys3(SYS_FORK, 0, 0, 0);
    if (past == 0) {
        quit(4);
    }
    if (past != -EAGAIN) {
        fail("fork past the cap", past);
    }
    out("cap: tasks ");
    out_num(children + 1);
    out(" then EAGAIN\n");
    sys3(SYS_CLOSE, hold[1], 0, 0);
    sys3(SYS_CLOSE, hold[0], 0, 0);
    int bad = reap_all(children);
    if (bad != 0) {
        fail("children that lost their pages", bad);
    }
    out("cap: memory ");
    out_num(children * (CHILD_MAP >> 20));
    out(" MiB held\n");
}

/* One child after another maps OOM_CHUNK at a time, up to OOM_CHUNKS, and
   reports how many it got; a short count means the pool ran out. */
static void fill_memory(void) {
    int hold[2];
    int told[2];
    if (sys3(SYS_PIPE, (long)hold, 0, 0) != 0 || sys3(SYS_PIPE, (long)told, 0, 0) != 0) {
        fail("pipe", 0);
    }
    long children = 0;
    long refused = 0;
    while (children < OOM_CHILDREN && refused == 0) {
        long pid = sys3(SYS_FORK, 0, 0, 0);
        if (pid == 0) {
            sys3(SYS_CLOSE, hold[1], 0, 0);
            sys3(SYS_CLOSE, told[0], 0, 0);
            char got = 0;
            long last = 0;
            while (got < OOM_CHUNKS) {
                last = map_anon(OOM_CHUNK);
                if (last < 0) {
                    break;
                }
                got++;
            }
            char note[2] = {got, (char)(last == -ENOMEM)};
            sys3(SYS_WRITE, told[1], (long)note, 2);
            char b;
            while (sys3(SYS_READ, hold[0], (long)&b, 1) > 0) {
            }
            quit(0);
        }
        if (pid < 0) {
            fail("fork", pid);
        }
        children++;
        char note[2] = {0, 0};
        if (sys3(SYS_READ, told[0], (long)note, 2) != 2) {
            fail("report", children);
        }
        if (note[0] < OOM_CHUNKS) {
            if (note[1] == 0) {
                fail("a short map that was not ENOMEM", note[0]);
            }
            refused = children;
        }
    }
    if (refused == 0) {
        fail("no ENOMEM after children", children);
    }
    out("cap: memory refused ENOMEM\n");
    sys3(SYS_CLOSE, hold[1], 0, 0);
    if (reap_all(children) != 0) {
        fail("children", children);
    }
}

static int same(const char *a, const char *b) {
    while (*a != 0 && *a == *b) {
        a++;
        b++;
    }
    return *a == *b;
}

__attribute__((used)) void start(long *sp) {
    long argc = sp[0];
    char **argv = (char **)(sp + 1);
    if (argc >= 2 && same(argv[1], "tasks")) {
        fill_fds();
        fill_tasks();
    } else if (argc >= 2 && same(argv[1], "oom")) {
        fill_memory();
    } else {
        fail("usage: captest tasks|oom", argc);
    }
    out("cap: done\n");
    quit(0);
}

__asm__(".globl _start\n"
        "_start:\n"
        "    mov %rsp, %rdi\n"
        "    and $-16, %rsp\n"
        "    call start\n"
        "    hlt\n");
