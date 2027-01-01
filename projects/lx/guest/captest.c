/* Capacity of the Linux personality: descriptors, tasks and memory, each
   filled to its cap and refused past it with the errno Linux gives.

   captest tasks   (in a 1 GiB guest) 1024 descriptors, then EMFILE; 1023
                   children, the first 127 each holding 6 MiB, then EAGAIN;
                   all reaped.
   captest oom     (in a 128 MiB guest) a child maps past guest memory
                   and is refused ENOMEM; a child that touches what it
                   maps until no page is left is killed with SIGKILL; a
                   child that writes its parent's pages until no copy is
                   left is killed with SIGKILL too, not SIGSEGV.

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
#define SYS_WAITID 247

#define EAGAIN 11
#define ENOMEM 12
#define EMFILE 24

#define FD_CAP 1024
/* lx's tasks in a 1 GiB guest, its largest: memplan's TASK_CAP. */
#define TASK_CAP 1024
/* Children that hold CHILD_MAP: as many as 1 GiB holds beside the pool. */
#define HOLDERS 127
#define PAGE 4096L
#define CHILD_MAP (6L * 1024 * 1024)
#define OOM_CHUNK (4L * 1024 * 1024)
/* The guest capinit runs `captest oom` in (--memory 128), and four times it:
   more address space than lx gives it. */
#define GUEST_BYTES (128L * 1024 * 1024)
#define OOM_SPACE_CAP (4 * GUEST_BYTES)
#define OOM_NOT_ENOMEM 254
#define OOM_NOT_KILLED 255
/* How the copier's parent ends: a copier killed with SIGKILL, with another
   signal, or every copier finished with pages still left. */
#define COPIER_KILLED 0
#define COPIER_WRONG_SIGNAL 1
#define COPIES_NEVER_RAN_OUT 2
#define SIGKILL 9
/* Dead children left unreaped, which together touched twice the guest. */
#define ZOMBIES 16
#define ZOMBIE_BYTES (2 * GUEST_BYTES / ZOMBIES)
#define P_PID 1
#define WEXITED 4
#define WNOWAIT 0x01000000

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

/* A child that holds `bytes` of its own pages until the hold pipe ends,
   then checks they still hold its mark. */
static void hold_memory(int hold_rd, long mark, long bytes) {
    long at = map_anon(bytes);
    if (at < 0) {
        quit(2);
    }
    for (long off = 0; off < bytes; off += PAGE) {
        *(volatile long *)(at + off) = mark + off;
    }
    char b;
    while (sys3(SYS_READ, hold_rd, (long)&b, 1) > 0) {
    }
    for (long off = 0; off < bytes; off += PAGE) {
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
            hold_memory(hold[0], (children + 1) << 32, children < HOLDERS ? CHILD_MAP : PAGE);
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
    out_num(HOLDERS * (CHILD_MAP >> 20));
    out(" MiB held\n");
}

/* A child that maps OOM_CHUNK at a time, never touching it, until mmap
   fails. The address space is overcommitted, so it maps past guest
   memory, and bounded, so it is refused ENOMEM short of OOM_SPACE_CAP.
   Its exit code is the chunks it got, or OOM_NOT_ENOMEM. */
static void map_until_refused(void) {
    long got = 0;
    while (got < OOM_SPACE_CAP / OOM_CHUNK) {
        long at = map_anon(OOM_CHUNK);
        if (at == -ENOMEM) {
            quit((int)got);
        }
        if (at < 0) {
            quit(OOM_NOT_ENOMEM);
        }
        got++;
    }
    quit((int)got);
}

/* A child that touches every page it maps until the guest has no page
   left for it; lx then kills it with SIGKILL, as Linux's OOM killer would. */
static void touch_until_killed(void) {
    for (long n = 0; n < OOM_SPACE_CAP / OOM_CHUNK; n++) {
        long at = map_anon(OOM_CHUNK);
        if (at < 0) {
            quit(OOM_NOT_KILLED);
        }
        for (long off = 0; off < OOM_CHUNK; off += PAGE) {
            *(volatile long *)(at + off) = off;
        }
    }
    quit(OOM_NOT_KILLED);
}

/* The pages the copier forks with: the mapper's, each touched. */
static long g_held_at[OOM_SPACE_CAP / OOM_CHUNK];
static long g_held;

/* The pipe a copier waits on until its mapper lets it copy. */
static int g_turn[2];

/* Once let go, write every page the mapper holds: each write breaks a
   copy-on-write share and takes a page of the copy pool. */
static void copy_all(void) {
    char go;
    if (sys3(SYS_READ, g_turn[0], (long)&go, 1) != 1) {
        quit(1);
    }
    for (long c = 0; c < g_held; c++) {
        for (long off = 0; off < OOM_CHUNK; off += PAGE) {
            *(volatile long *)(g_held_at[c] + off) = off + 1;
        }
    }
    quit(0);
}

static int wait_for(long pid);
static long spawn(void (*child)(void));

/* A fork shares the caller's stack too, so its next write there takes a page.
   Write every stack page the caller and what it calls use, to have them
   already when none is left. */
static __attribute__((noinline)) void own_stack(void) {
    volatile char below[2 * PAGE];
    for (long off = 0; off < 2 * PAGE; off += PAGE) {
        below[off] = 1;
    }
    (void)below[0];
}

/* Touch one more chunk each round, then fork a copier that writes them
   all. The two need twice the pages the mapper holds, and the mapper needs
   none of its own while the copier runs, so a copier runs out before the
   mapper does. */
static void hold_and_copy(void) {
    long rc = sys3(SYS_PIPE, (long)g_turn, 0, 0);
    if (rc != 0) {
        fail("copier's pipe", rc);
    }
    for (long n = 0; n < OOM_SPACE_CAP / OOM_CHUNK; n++) {
        long at = map_anon(OOM_CHUNK);
        if (at < 0) {
            quit(COPIES_NEVER_RAN_OUT);
        }
        for (long off = 0; off < OOM_CHUNK; off += PAGE) {
            *(volatile long *)(at + off) = off;
        }
        g_held_at[g_held++] = at;
        long copier = spawn(copy_all);
        own_stack();
        long told = sys3(SYS_WRITE, g_turn[1], (long)"g", 1);
        if (told != 1) {
            fail("telling the copier to copy", told);
        }
        int status = wait_for(copier);
        if ((status & 0x7f) == SIGKILL) {
            quit(COPIER_KILLED);
        }
        if ((status & 0x7f) != 0) {
            quit(COPIER_WRONG_SIGNAL);
        }
    }
    quit(COPIES_NEVER_RAN_OUT);
}

static int wait_for(long pid) {
    int status = 0;
    if (sys6(SYS_WAIT4, pid, (long)&status, 0, 0, 0, 0) != pid) {
        fail("wait", pid);
    }
    return status;
}

static long spawn(void (*child)(void)) {
    long pid = sys3(SYS_FORK, 0, 0, 0);
    if (pid == 0) {
        child();
    }
    if (pid < 0) {
        fail("fork", pid);
    }
    return pid;
}

static void touch_and_quit(void) {
    long at = map_anon(ZOMBIE_BYTES);
    if (at < 0) {
        quit(1);
    }
    for (long off = 0; off < ZOMBIE_BYTES; off += PAGE) {
        *(volatile long *)(at + off) = off;
    }
    quit(0);
}

/* A process gives its memory back as it exits, not as it is waited for:
   children that each fit the guest, one after another, all do. */
static void leave_zombies(void) {
    static char info[128];
    long pids[ZOMBIES];
    for (long i = 0; i < ZOMBIES; i++) {
        pids[i] = spawn(touch_and_quit);
        long r = sys6(SYS_WAITID, P_PID, pids[i], (long)info, WEXITED | WNOWAIT, 0, 0);
        if (r != 0) {
            fail("waitid", r);
        }
    }
    for (long i = 0; i < ZOMBIES; i++) {
        int status = wait_for(pids[i]);
        if (status != 0) {
            fail("a child short of memory beside zombies, status", status);
        }
    }
    out("cap: zombies hold no memory\n");
}

/* lx refuses memory before the guest runs out: a map past the address
   space is ENOMEM, and a touch past the pool kills only the toucher. */
static void fill_memory(void) {
    leave_zombies();
    int status = wait_for(spawn(map_until_refused));
    if ((status & 0x7f) != 0) {
        fail("mapper killed by signal", status & 0x7f);
    }
    long chunks = (status >> 8) & 0xff;
    if (chunks == OOM_NOT_ENOMEM) {
        fail("a refused map that was not ENOMEM", chunks);
    }
    if (chunks * OOM_CHUNK <= GUEST_BYTES || chunks * OOM_CHUNK >= OOM_SPACE_CAP) {
        fail("ENOMEM after MiB", chunks * (OOM_CHUNK >> 20));
    }
    out("cap: memory refused ENOMEM\n");
    status = wait_for(spawn(touch_until_killed));
    if ((status & 0x7f) != SIGKILL) {
        fail("toucher not killed, status", status);
    }
    out("cap: memory toucher killed\n");
    status = wait_for(spawn(hold_and_copy));
    if ((status & 0x7f) != 0) {
        fail("mapper killed before a copier ran out, signal", status & 0x7f);
    }
    if (((status >> 8) & 0xff) != COPIER_KILLED) {
        fail("copier not killed with SIGKILL, mapper status", (status >> 8) & 0xff);
    }
    out("cap: copy-on-write breaker killed\n");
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
