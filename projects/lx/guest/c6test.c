/* c6test: the container calls lxk answers itself, one check per line.
 *
 * No libc: every call is a raw syscall, so the numbers and structs are
 * exactly what nginx's and python's musl send. Each check prints
 * "c6: <name> ok" or "c6: <name> FAIL <detail>"; the last line is
 * "c6: done <passed>/<checks>" and the exit status is 0 only when all pass.
 * `c6test root`, run as root, is the pass of the checks that need root; it
 * ends "c6: root done <passed>/<checks>". A row only root can run is named
 * in the other pass as "c6: skipped <row>: needs root", and in root's as
 * "c6: ran <row> as root", so a skip can't pass for a pass.
 * `c6test home DIR` is the checks of files by name alone, made in /tmp and
 * then in DIR, which is on another mount; it ends "c6: home done
 * <passed>/<checks>".
 *
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -o c6test c6test.c
 */

typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;

#define SYS_read 0
#define SYS_write 1
#define SYS_open 2
#define SYS_close 3
#define SYS_stat 4
#define SYS_poll 7
#define SYS_mmap 9
#define SYS_mprotect 10
#define SYS_munmap 11
#define SYS_rt_sigaction 13
#define SYS_rt_sigprocmask 14
#define ESRCH 3
#define FIONREAD 0x541B
#define SYS_getpgid 121
#define SYS_pread64 17
#define SYS_pwrite64 18
#define SYS_readv 19
#define SYS_mremap 25
#define SYS_madvise 28
#define SYS_nanosleep 35
#define SYS_getpid 39
#define SYS_getppid 110
#define SYS_execve 59
#define SYS_exit 60
#define SYS_kill 62
#define SYS_readlink 89
#define SYS_chdir 80
#define SYS_fcntl 72
#define SYS_pipe 22
#define SYS_ioctl 16
#define SYS_socketpair 53
#define FIONBIO 0x5421
#define SYS_getsockopt 55
#define SYS_getrlimit 97
#define SYS_getuid 102
#define SYS_setuid 105
#define SYS_getgroups 115
#define SYS_setgroups 116
#define SYS_getresuid 118
#define SYS_rt_sigsuspend 130
#define SYS_prctl 157
#define SYS_gettid 186
#define SYS_futex 202
#define SYS_sched_getaffinity 204
#define SYS_getdents64 217
#define SYS_clock_gettime 228
#define SYS_tgkill 234
#define SYS_timerfd_create 283
#define SYS_timerfd_settime 286
#define SYS_timerfd_gettime 287
#define SYS_signalfd4 289
#define SYS_eventfd2 290
#define SYS_epoll_wait 232
#define SYS_select 23
#define SYS_fork 57
#define SYS_wait4 61
#define SYS_epoll_ctl 233
#define SYS_epoll_pwait 281
#define SYS_epoll_create1 291
#define SYS_prlimit64 302
#define SYS_ppoll 271
#define SYS_preadv 295
#define SYS_pwritev2 328
#define SYS_io_setup 206
#define SYS_pidfd_open 434
#define SYS_rseq 334
#define SYS_shmget 29
#define SYS_shmat 30
#define SYS_shmctl 31
#define SYS_shmdt 67
#define SYS_ftruncate 77
#define SYS_memfd_create 319
#define SYS_getrandom 318
#define SYS_arch_prctl 158
#define SYS_mkdir 83
#define SYS_sendmsg 46
#define SYS_recvmsg 47
#define SYS_symlink 88
#define SYS_utimensat 280
#define SYS_fchmodat2 452
#define AT_FDCWD (-100)
#define ARCH_GET_FS 0x1003

#define EAGAIN 11
#define ENODEV 19
#define ENOENT 2
#define ENOSPC 28
#define EEXIST 17
#define ETIMEDOUT 110
#define ETIME 62
#define EINTR 4
#define ESPIPE 29
#define ENOSYS 38
#define EPERM 1
#define EINVAL 22
#define EACCES 13
#define EFAULT 14
#define ENOTDIR 20
#define ELOOP 40
#define ENAMETOOLONG 36
#define EFBIG 27
#define EOPNOTSUPP 95
#define E2BIG 7
#define ERANGE 34
#define ENODATA 61
#define EBADF 9
#define EIO 5
#define SYS_rename 82
#define SYS_unlink 87
#define SYS_msync 26
#define SYS_pause 34
#define SYS_clone 56
#define SYS_fsync 74
#define SYS_truncate 76
#define SYS_chmod 90
#define SYS_getsid 124
#define SYS_getpriority 140
#define SYS_setpriority 141
#define SYS_fadvise64 221
#define SYS_waitid 247
#define SYS_mknod 133
#define SYS_dup 32
#define SYS_lseek 8
#define SYS_fstat 5
#define SYS_link 86
#define SYS_fchmod 91
#define ECHILD 10
#define ENXIO 6
#define ESPIPE 29

#define PROT_RW 3
#define MAP_SHARED 1
#define MAP_PRIVATE 2
#define MAP_FIXED 0x10
#define MAP_ANON 0x20
#define PROT_READ 1
#define MS_SYNC 4
#define IPC_PRIVATE 0
#define IPC_CREAT 01000
#define IPC_EXCL 02000
#define IPC_RMID 0
#define IPC_STAT 2
#define SIGBUS 7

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
#define sys5(n, a, b, c, d, e) sys6(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), (i64)(e), 0)

static int checks;
static int passed;

static u64 len(const char *s) {
    u64 n = 0;
    while (s[n] != 0) {
        n++;
    }
    return n;
}

static void out(const char *s) {
    sys3(SYS_write, 1, s, len(s));
}

static void out_num(i64 v) {
    char tmp[24];
    int n = 0;
    /* Negate in u64: -v overflows for INT64_MIN. */
    u64 u = v < 0 ? (u64)0 - (u64)v : (u64)v;
    if (v < 0) {
        out("-");
    }
    do {
        tmp[n++] = (char)('0' + u % 10);
        u /= 10;
    } while (u != 0 && n < 24);
    while (n > 0) {
        n--;
        sys3(SYS_write, 1, &tmp[n], 1);
    }
}

/* One check: `name` passes when `ok`; `got` explains a failure. */
static void check(const char *name, int ok, i64 got) {
    checks++;
    out("c6: ");
    out(name);
    if (ok) {
        passed++;
        out(" ok\n");
        return;
    }
    out(" FAIL ");
    out_num(got);
    out("\n");
}

/* Compare `n` answers with what Linux gives. Each wrong one is printed as
   "c6: <what> answer <index> got <got> want <want>", so a red row says
   which call differed and how. The first wrong index plus one, or 0. */
static int first_wrong(const char *what, const i64 *got, const i64 *want, int n) {
    int first = 0;
    for (int i = 0; i < n; i++) {
        if (got[i] != want[i]) {
            out("c6: ");
            out(what);
            out(" answer ");
            out_num(i);
            out(" got ");
            out_num(got[i]);
            out(" want ");
            out_num(want[i]);
            out("\n");
            if (first == 0) {
                first = i + 1;
            }
        }
    }
    return first;
}

static int has(const char *hay, i64 n, const char *needle) {
    u64 m = len(needle);
    for (i64 i = 0; i + (i64)m <= n; i++) {
        u64 j = 0;
        while (j < m && hay[i + j] == needle[j]) {
            j++;
        }
        if (j == m) {
            return 1;
        }
    }
    return 0;
}

static char buf[4096];

/* The first read of `path` into buf: the byte count, or an errno. */
static i64 slurp(const char *path) {
    i64 fd = sys2(SYS_open, path, 0);
    if (fd < 0) {
        return fd;
    }
    i64 n = sys3(SYS_read, fd, buf, sizeof(buf) - 1);
    sys1(SYS_close, fd);
    return n;
}

struct timespec64 {
    i64 sec;
    i64 nsec;
};

struct itimerspec64 {
    struct timespec64 interval;
    struct timespec64 value;
};

static void sleep_ms(i64 ms) {
    struct timespec64 t = {ms / 1000, (ms % 1000) * 1000000};
    sys2(SYS_nanosleep, &t, 0);
}

static void test_eventfd(void) {
    i64 fd = sys2(SYS_eventfd2, 3, 0x800);
    check("eventfd create", fd >= 0, fd);
    u64 v = 4;
    i64 w = sys3(SYS_write, fd, &v, 8);
    check("eventfd write", w == 8, w);
    struct {
        int fd;
        short events;
        short revents;
    } p = {(int)fd, 1, 0};
    i64 ready = sys3(SYS_poll, &p, 1, 0);
    check("eventfd poll readable", ready == 1 && (p.revents & 1) != 0, ready);
    v = 0;
    i64 r = sys3(SYS_read, fd, &v, 8);
    check("eventfd read sum", r == 8 && v == 7, (i64)v);
    r = sys3(SYS_read, fd, &v, 8);
    check("eventfd empty would block", r == -EAGAIN, r);
    sys1(SYS_close, fd);
    i64 sem = sys2(SYS_eventfd2, 2, 0x800 | 1);
    r = sys3(SYS_read, sem, &v, 8);
    check("eventfd semaphore", r == 8 && v == 1, (i64)v);
    sys1(SYS_close, sem);
}

/* What is left of a timer is asked of one a minute long, which no slow guest
 * lets fall due; then 200 ms, and a 100 ms interval. */
static void test_timerfd(void) {
    i64 fd = sys2(SYS_timerfd_create, 1, 0);
    check("timerfd create", fd >= 0, fd);
    struct itimerspec64 set = {{0, 0}, {60, 0}};
    i64 s = sys4(SYS_timerfd_settime, fd, 0, &set, 0);
    check("timerfd settime", s == 0, s);
    struct itimerspec64 cur;
    s = sys2(SYS_timerfd_gettime, fd, &cur);
    check("timerfd gettime", s == 0 && cur.value.sec < 60 && cur.value.sec + cur.value.nsec > 0,
          cur.value.sec);
    set.value.sec = 0;
    set.value.nsec = 200000000;
    sys4(SYS_timerfd_settime, fd, 0, &set, 0);
    u64 fired = 0;
    i64 r = sys3(SYS_read, fd, &fired, 8);
    check("timerfd blocking read", r == 8 && fired == 1, (i64)fired);
    sys1(SYS_close, fd);
    i64 nb = sys2(SYS_timerfd_create, 1, 0x800);
    struct itimerspec64 every = {{0, 100000000}, {0, 100000000}};
    sys4(SYS_timerfd_settime, nb, 0, &every, 0);
    r = sys3(SYS_read, nb, &fired, 8);
    check("timerfd not due would block", r == -EAGAIN, r);
    sleep_ms(420);
    r = sys3(SYS_read, nb, &fired, 8);
    check("timerfd interval counts", r == 8 && fired >= 3, (i64)fired);
    sys1(SYS_close, nb);
}

struct epoll_event64 {
    u32 events;
    u64 data;
} __attribute__((packed));

#define EPOLLIN 1u
#define EPOLLONESHOT (1u << 30)

static i64 epoll_add(i64 ep, int op, i64 fd, u32 events, u64 data) {
    struct epoll_event64 ev = {events, data};
    return sys4(SYS_epoll_ctl, ep, op, fd, &ev);
}

static void test_epoll(void) {
    i64 ep = sys1(SYS_epoll_create1, 0x80000);
    check("epoll create1", ep >= 0, ep);
    i64 efd = sys2(SYS_eventfd2, 0, 0x800);
    i64 a = epoll_add(ep, 1, efd, EPOLLIN, 0x1234);
    check("epoll add eventfd", a == 0, a);
    a = epoll_add(ep, 1, efd, EPOLLIN, 0x1234);
    check("epoll add twice", a == -EEXIST, a);
    struct epoll_event64 got[4];
    i64 n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check("epoll nothing ready", n == 0, n);
    u64 v = 1;
    sys3(SYS_write, efd, &v, 8);
    n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check("epoll eventfd ready", n == 1 && (got[0].events & EPOLLIN) != 0 && got[0].data == 0x1234, n);
    sys3(SYS_read, efd, &v, 8);

    i64 tfd = sys2(SYS_timerfd_create, 1, 0x800);
    struct itimerspec64 soon = {{0, 0}, {0, 30000000}};
    sys4(SYS_timerfd_settime, tfd, 0, &soon, 0);
    epoll_add(ep, 1, tfd, EPOLLIN, 2);
    n = sys4(SYS_epoll_wait, ep, got, 4, -1);
    check("epoll waits for a timerfd", n == 1 && got[0].data == 2, n);
    u64 fired = 0;
    sys3(SYS_read, tfd, &fired, 8);
    a = epoll_add(ep, 2, tfd, 0, 0);
    check("epoll del", a == 0, a);
    a = epoll_add(ep, 2, tfd, 0, 0);
    check("epoll del unwatched", a == -ENOENT, a);
    sys1(SYS_close, tfd);

    a = epoll_add(ep, 3, efd, EPOLLIN | EPOLLONESHOT, 7);
    check("epoll mod oneshot", a == 0, a);
    sys3(SYS_write, efd, &v, 8);
    n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check("epoll oneshot reports", n == 1 && got[0].data == 7, n);
    n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check("epoll oneshot then quiet", n == 0, n);
    epoll_add(ep, 3, efd, EPOLLIN, 8);
    n = sys6(SYS_epoll_pwait, ep, (i64)got, 4, 0, 0, 8);
    check("epoll pwait after rearm", n == 1 && got[0].data == 8, n);
    sys1(SYS_close, efd);
    sys1(SYS_close, ep);
}

static i64 now_ms(void) {
    struct timespec64 t;
    sys2(SYS_clock_gettime, 1, &t);
    return t.sec * 1000 + t.nsec / 1000000;
}

/* A one-shot timer reported once is asked for nothing: a later timed wait
   runs out rather than waking for it again and again. */
static void test_epoll_oneshot_timer_quiet(void) {
    i64 ep = sys1(SYS_epoll_create1, 0);
    i64 tfd = sys2(SYS_timerfd_create, 1, 0x800);
    struct itimerspec64 now = {{0, 0}, {0, 1000000}};
    sys4(SYS_timerfd_settime, tfd, 0, &now, 0);
    epoll_add(ep, 1, tfd, EPOLLIN | EPOLLONESHOT, 3);
    struct epoll_event64 got[2];
    i64 n = sys4(SYS_epoll_wait, ep, got, 2, -1);
    check("epoll oneshot timer reports", n == 1 && got[0].data == 3, n);
    n = sys4(SYS_epoll_wait, ep, got, 2, 50);
    check("epoll oneshot timer then times out", n == 0, n);
    sys1(SYS_close, tfd);
    sys1(SYS_close, ep);
}

/* A wait that sleeps toward a far timer still wakes for an eventfd another
   process writes. */
static void test_epoll_wakes_before_its_timer(void) {
    i64 ep = sys1(SYS_epoll_create1, 0);
    i64 efd = sys2(SYS_eventfd2, 0, 0);
    i64 tfd = sys2(SYS_timerfd_create, 1, 0);
    struct itimerspec64 far = {{0, 0}, {5, 0}};
    sys4(SYS_timerfd_settime, tfd, 0, &far, 0);
    epoll_add(ep, 1, efd, EPOLLIN, 1);
    epoll_add(ep, 1, tfd, EPOLLIN, 2);
    i64 start = now_ms();
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(50);
        u64 one = 1;
        sys3(SYS_write, efd, &one, 8);
        sys1(SYS_exit, 0);
    }
    struct epoll_event64 got[2];
    i64 n = sys4(SYS_epoll_wait, ep, got, 2, -1);
    i64 took = now_ms() - start;
    check("epoll woken by eventfd, not timer", n == 1 && got[0].data == 1 && took < 2000, took);
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    sys1(SYS_close, tfd);
    sys1(SYS_close, efd);
    sys1(SYS_close, ep);
}

/* Pages a fork leaves shared, copy-on-write, between parent and child. */
#define COW_FILL 'P'
static char cow_read[4096] __attribute__((aligned(4096)));
static char cow_dents[4096] __attribute__((aligned(4096)));
static char cow_random[4096] __attribute__((aligned(4096)));
static char cow_clock[4096] __attribute__((aligned(4096)));
static char cow_pread[4096] __attribute__((aligned(4096)));
static char cow_fs[4096] __attribute__((aligned(4096)));

/* The first byte of `n` in `page` that is not COW_FILL, or -1. */
static i64 cow_changed(const char *page, i64 n) {
    for (i64 i = 0; i < n; i++) {
        if (page[i] != COW_FILL) {
            return i;
        }
    }
    return -1;
}

/* A host call that writes into a page the child still shares with its
 * parent writes the child's copy: the parent's stays as it was. */
static void test_host_writes_break_cow(void) {
    for (i64 i = 0; i < 4096; i++) {
        cow_read[i] = COW_FILL;
        cow_dents[i] = COW_FILL;
        cow_random[i] = COW_FILL;
        cow_clock[i] = COW_FILL;
        cow_pread[i] = COW_FILL;
        cow_fs[i] = COW_FILL;
    }
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 exe = sys2(SYS_open, "/proc/self/exe", 0);
        sys3(SYS_read, exe, cow_read, 4);
        sys4(SYS_pread64, exe, cow_pread, 4, 0);
        sys1(SYS_close, exe);
        sys2(SYS_arch_prctl, ARCH_GET_FS, cow_fs);
        i64 root = sys2(SYS_open, "/", 0x10000);
        sys3(SYS_getdents64, root, cow_dents, sizeof(cow_dents));
        sys1(SYS_close, root);
        sys3(SYS_getrandom, cow_random, 64, 0);
        sys2(SYS_clock_gettime, 1, cow_clock);
        sys1(SYS_exit, 0);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("fork: child's host read leaves parent's page", cow_changed(cow_read, 4) < 0, cow_changed(cow_read, 4));
    check("fork: child's getdents leaves parent's page", cow_changed(cow_dents, 4096) < 0, cow_changed(cow_dents, 4096));
    check("fork: child's getrandom leaves parent's page", cow_changed(cow_random, 64) < 0, cow_changed(cow_random, 64));
    check("fork: child's clock_gettime leaves parent's page", cow_changed(cow_clock, 16) < 0, cow_changed(cow_clock, 16));
    check("fork: child's pread leaves parent's page", cow_changed(cow_pread, 4) < 0, cow_changed(cow_pread, 4));
    check("fork: child's arch_prctl(ARCH_GET_FS) leaves parent's page", cow_changed(cow_fs, 8) < 0, cow_changed(cow_fs, 8));
}

/* select with no limit wakes when a timerfd in its read set falls due. */
/* The signal a forked child that touches `p` dies of, or 0 when it exits. */
static i64 touch_dies_of(volatile char *p) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, *p == 0 ? 3 : 4);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return status & 0x7f;
}

static int mapped(char *p) {
    return (u64)p < (u64)-4096;
}

static void test_memfd_mmap(void) {
    i64 fd = sys2(SYS_memfd_create, "c6mem", 0);
    check("memfd create", fd >= 0, fd);
    i64 w = sys3(SYS_write, fd, "memfd bytes", 11);
    check("memfd write", w == 11, w);
    char *shared = (char *)sys6(SYS_mmap, 0, 8192, PROT_RW, MAP_SHARED, fd, 0);
    check("memfd mmap shared", mapped(shared), (i64)shared);
    if (!mapped(shared)) {
        return;
    }
    check("memfd mapping reads the write", has(shared, 11, "memfd bytes"), shared[0]);
    shared[0] = 'M';
    char back[2] = {0, 0};
    i64 r = sys4(SYS_pread64, fd, back, 2, 0);
    check("memfd read sees a store through the mapping", r == 2 && back[0] == 'M', back[0]);
    char *priv = (char *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_PRIVATE, fd, 0);
    check("memfd mmap private", mapped(priv) && priv[0] == 'M', (i64)priv);
    if (mapped(priv)) {
        priv[1] = 'X';
        r = sys4(SYS_pread64, fd, back, 2, 0);
        check("memfd private store stays private", back[1] == 'e' && shared[1] == 'e', back[1]);
        sys2(SYS_munmap, priv, 4096);
    }
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        shared[2] = 'C';
        sys1(SYS_exit, 0);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("memfd shared mapping survives fork", shared[2] == 'C', shared[2]);
    check("memfd page past the end is SIGBUS", touch_dies_of(shared + 4096) == SIGBUS, touch_dies_of(shared + 4096));
    i64 t = sys2(SYS_ftruncate, fd, 0);
    check("memfd truncate", t == 0, t);
    check("memfd truncated page is SIGBUS", touch_dies_of(shared) == SIGBUS, touch_dies_of(shared));
    sys2(SYS_munmap, shared, 8192);
    sys1(SYS_close, fd);
}

static void put(unsigned char *at, u64 v, int bytes) {
    for (int i = 0; i < bytes; i++) {
        at[i] = (unsigned char)(v >> (8 * i));
    }
}

/* An executable whose interpreter is not there: execve is ENOENT and the
 * caller lives on. */
/* Write `path` as an x86-64 executable whose PT_INTERP names `interp`, run
   it in a child, and give execve's answer: 0 if it ran (the child dies
   then), else the negated errno, or -1 when the program could not be
   written. */
static i64 exec_with_interp(const char *path, const char *interp) {
    static unsigned char elf[4096];
    u64 interp_len = len(interp) + 1;
    put(elf, 0x464c457f, 4);
    put(elf + 4, 0x010102, 3);
    put(elf + 16, 2, 2);            /* ET_EXEC */
    put(elf + 18, 62, 2);           /* EM_X86_64 */
    put(elf + 20, 1, 4);
    put(elf + 24, 0x400200, 8);     /* entry */
    put(elf + 32, 64, 8);           /* phoff */
    put(elf + 52, 64, 2);
    put(elf + 54, 56, 2);
    put(elf + 56, 2, 2);            /* phnum */
    unsigned char *ph = elf + 64;
    put(ph, 3, 4);                  /* PT_INTERP */
    put(ph + 4, 4, 4);
    put(ph + 8, 0x180, 8);
    put(ph + 16, 0x400180, 8);
    put(ph + 32, interp_len, 8);
    put(ph + 40, interp_len, 8);
    ph += 56;
    put(ph, 1, 4);                  /* PT_LOAD, R+X */
    put(ph + 4, 5, 4);
    put(ph + 16, 0x400000, 8);
    put(ph + 32, sizeof elf, 8);
    put(ph + 40, sizeof elf, 8);
    put(ph + 48, 4096, 8);
    for (u64 i = 0; i < interp_len; i++) {
        elf[0x180 + i] = (unsigned char)interp[i];
    }
    i64 fd = sys3(SYS_open, path, 01101, 0755);
    i64 w = sys3(SYS_write, fd, elf, sizeof elf);
    sys1(SYS_close, fd);
    if (w != (i64)sizeof elf) {
        return -1;
    }
    char *argv[2] = {(char *)path, 0};
    char *envp[1] = {0};
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, -sys3(SYS_execve, path, argv, envp));
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    sys1(SYS_unlink, path);
    return (status & 0x7f) == 0 ? -(i64)((status >> 8) & 0xff) : 0;
}

/* An interpreter that is not there is ENOENT; one that is empty has no
   header to read, EIO. Both before the program is replaced. */
static void test_exec_missing_interpreter(void) {
    i64 r = exec_with_interp("/tmp/c6-no-interp", "/no/such/ld.so");
    check("execve with no interpreter there is ENOENT", r == -ENOENT, r);
    const char *empty = "/tmp/c6-empty-ld.so";
    i64 fd = sys3(SYS_open, empty, 01101, 0755);
    sys1(SYS_close, fd);
    r = exec_with_interp("/tmp/c6-empty-interp", empty);
    check("execve with an empty interpreter is EIO", r == -EIO, r);
    sys1(SYS_unlink, empty);
}

/* struct shmid64_ds's attach count. */
static i64 shm_nattch(i64 id) {
    u64 ds[14];
    i64 r = sys3(SYS_shmctl, id, IPC_STAT, ds);
    return r < 0 ? r : (i64)ds[11];
}

static void test_shm(void) {
    i64 key = 0x6430;
    i64 id = sys3(SYS_shmget, key, 4096, IPC_CREAT | IPC_EXCL | 0600);
    check("shmget create", id >= 0, id);
    i64 again = sys3(SYS_shmget, key, 4096, IPC_CREAT | IPC_EXCL | 0600);
    check("shmget exclusive is EEXIST", again == -EEXIST, again);
    i64 found = sys3(SYS_shmget, key, 16, 0);
    check("shmget finds the key", found == id, found);
    i64 big = sys3(SYS_shmget, key, 8192, 0);
    check("shmget larger than the segment is EINVAL", big == -EINVAL, big);
    i64 none = sys3(SYS_shmget, 0x6431, 16, 0);
    check("shmget absent key is ENOENT", none == -ENOENT, none);
    volatile int *counter = (volatile int *)sys3(SYS_shmat, id, 0, 0);
    check("shmat", mapped((char *)counter), (i64)counter);
    if (!mapped((char *)counter)) {
        return;
    }
    check("shmat counts the attachment", shm_nattch(id) == 1, shm_nattch(id));
    *counter = 0;
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        for (int i = 0; i < 1000; i++) {
            __atomic_fetch_add(counter, 1, __ATOMIC_SEQ_CST);
        }
        sys1(SYS_exit, 0);
    }
    for (int i = 0; i < 1000; i++) {
        __atomic_fetch_add(counter, 1, __ATOMIC_SEQ_CST);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("shm counter shared with a forked child", *counter == 2000, *counter);
    check("the child's exit detached it", shm_nattch(id) == 1, shm_nattch(id));
    i64 rm = sys3(SYS_shmctl, id, IPC_RMID, 0);
    check("shmctl IPC_RMID", rm == 0, rm);
    check("a removed segment stays while attached", *counter == 2000 && shm_nattch(id) == 1, shm_nattch(id));
    i64 dt = sys1(SYS_shmdt, counter);
    check("shmdt", dt == 0, dt);
    check("the last detach frees a removed segment", shm_nattch(id) == -EINVAL, shm_nattch(id));
    dt = sys1(SYS_shmdt, counter);
    check("shmdt twice is EINVAL", dt == -EINVAL, dt);
}

static void test_select_timerfd(void) {
    i64 tfd = sys2(SYS_timerfd_create, 1, 0);
    struct itimerspec64 soon = {{0, 0}, {0, 30000000}};
    sys4(SYS_timerfd_settime, tfd, 0, &soon, 0);
    u64 rd[16] = {0};
    rd[tfd / 64] |= 1UL << (tfd % 64);
    i64 n = sys6(SYS_select, tfd + 1, (i64)rd, 0, 0, 0, 0);
    check("select wakes for a timerfd", n == 1 && (rd[tfd / 64] & (1UL << (tfd % 64))) != 0, n);
    sys1(SYS_close, tfd);
}

static void test_signalfd(void) {
    u64 mask = 1UL << (10 - 1);
    i64 m = sys4(SYS_rt_sigprocmask, 0, &mask, 0, 8);
    check("sigprocmask block", m == 0, m);
    /* The descriptor is an int: -1 however the high half is. */
    i64 fd = sys4(SYS_signalfd4, 0xFFFFFFFFL, &mask, 8, 0x800);
    check("signalfd create", fd >= 0, fd);
    char info[128];
    i64 r = sys3(SYS_read, fd, info, 128);
    check("signalfd empty would block", r == -EAGAIN, r);
    i64 k = sys2(SYS_kill, sys0(SYS_getpid), 10);
    check("kill to self", k == 0, k);
    r = sys3(SYS_read, fd, info, 128);
    check("signalfd read SIGUSR1", r == 128 && *(u32 *)info == 10, r);
    sys1(SYS_close, fd);
}

static void test_prctl(void) {
    i64 r = sys2(SYS_prctl, 15, "c6worker");
    check("prctl set name", r == 0, r);
    char name[16];
    r = sys2(SYS_prctl, 16, name);
    check("prctl get name", r == 0 && has(name, 8, "c6worker"), r);
    i64 n = slurp("/proc/self/status");
    check("status shows the name", n > 0 && has(buf, n, "Name:\tc6worker\n"), n);
    r = sys2(SYS_prctl, 1, 9);
    int sig = 0;
    i64 g = sys2(SYS_prctl, 2, &sig);
    check("prctl pdeathsig", r == 0 && g == 0 && sig == 9, sig);
    check("prctl dumpable", sys2(SYS_prctl, 3, 0) == 1, sys2(SYS_prctl, 3, 0));
    sys2(SYS_prctl, 4, 0);
    check("prctl clear dumpable", sys2(SYS_prctl, 3, 0) == 0, sys2(SYS_prctl, 3, 0));
    r = sys2(SYS_prctl, 9999, 0);
    check("prctl unknown is EINVAL", r == -22, r);
}

static void test_creds(void) {
    i64 uid = sys0(SYS_getuid);
    check("setuid to own id", sys1(SYS_setuid, uid) == 0, uid);
    i64 r = sys1(SYS_setuid, 0);
    check("setuid to root refused", uid == 0 || r == -EPERM, r);
    u32 ids[3] = {7, 7, 7};
    r = sys3(SYS_getresuid, &ids[0], &ids[1], &ids[2]);
    check("getresuid", r == 0 && ids[0] == uid && ids[2] == uid, ids[0]);
    check("getgroups none", sys2(SYS_getgroups, 0, 0) == 0, sys2(SYS_getgroups, 0, 0));
    u32 one = 1;
    r = sys2(SYS_setgroups, 1, &one);
    check("setgroups needs root", uid == 0 ? r == 0 : r == -EPERM, r);
}

static void test_signals(void) {
    i64 r = sys3(SYS_tgkill, sys0(SYS_getpid), sys0(SYS_gettid), 0);
    check("tgkill probe", r == 0, r);
}

static int word;

static void test_futex(void) {
    struct timespec64 t = {0, 30000000};
    i64 r = sys6(SYS_futex, (i64)&word, 128, 0, (i64)&t, 0, 0);
    check("futex wait times out", r == -ETIMEDOUT, r);
    struct timespec64 now;
    sys2(SYS_clock_gettime, 1, &now);
    now.nsec += 20000000;
    if (now.nsec >= 1000000000) {
        now.nsec -= 1000000000;
        now.sec += 1;
    }
    r = sys6(SYS_futex, (i64)&word, 9 | 128, 0, (i64)&now, 0, -1);
    check("futex bitset deadline", r == -ETIMEDOUT, r);
}

struct stat64 {
    u64 dev;
    u64 ino;
    u64 nlink;
    u32 mode;
    u32 uid;
    u32 gid;
    u32 pad;
    u64 rdev;
    i64 size;
    i64 blksize;
    i64 blocks;
    u64 times[6];
    i64 unused[3];
};

static int mode_is(const char *path, u32 type) {
    struct stat64 st;
    if (sys2(SYS_stat, path, &st) != 0) {
        return 0;
    }
    return (st.mode & 0170000) == type;
}

/* Whether directory `path` lists `name`. */
static int lists(const char *path, const char *name) {
    i64 fd = sys2(SYS_open, path, 0x10000);
    if (fd < 0) {
        return 0;
    }
    int found = 0;
    i64 n;
    while (!found && (n = sys3(SYS_getdents64, fd, buf, sizeof(buf))) > 0) {
        for (i64 at = 0; at + 19 < n && !found;) {
            unsigned short reclen = *(unsigned short *)(buf + at + 16);
            if (reclen == 0) {
                break;
            }
            found = has(buf + at + 19, len(buf + at + 19), name) && len(buf + at + 19) == len(name);
            at += reclen;
        }
    }
    sys1(SYS_close, fd);
    return found;
}

static void test_dev(void) {
    i64 null = sys2(SYS_open, "/dev/null", 2);
    check("open /dev/null", null >= 0, null);
    check("write /dev/null", sys3(SYS_write, null, "hello", 5) == 5, 0);
    check("read /dev/null", sys3(SYS_read, null, buf, 8) == 0, 0);
    char link[64];
    char path[32] = "/proc/self/fd/";
    path[14] = (char)('0' + null / 10);
    path[15] = (char)('0' + null % 10);
    path[16] = 0;
    if (null < 10) {
        path[14] = (char)('0' + null);
        path[15] = 0;
    }
    i64 ln = sys3(SYS_readlink, path, link, sizeof(link));
    check("readlink /proc/self/fd", ln == 9 && has(link, ln, "/dev/null"), ln);
    check("/proc/self/fd lists it", lists("/proc/self/fd", path + 14), 0);
    sys1(SYS_close, null);
    i64 zero = sys2(SYS_open, "/dev/zero", 0);
    buf[0] = 1;
    buf[15] = 1;
    i64 r = sys3(SYS_read, zero, buf, 16);
    check("read /dev/zero", r == 16 && buf[0] == 0 && buf[15] == 0, r);
    sys1(SYS_close, zero);
    i64 full = sys2(SYS_open, "/dev/full", 1);
    r = sys3(SYS_write, full, "x", 1);
    check("write /dev/full", r == -ENOSPC, r);
    sys1(SYS_close, full);
    i64 rnd = sys2(SYS_open, "/dev/urandom", 0);
    r = sys3(SYS_read, rnd, buf, 16);
    check("read /dev/urandom", r == 16, r);
    sys1(SYS_close, rnd);
    check("stat /dev/null is a device", mode_is("/dev/null", 0020000), 0);
    check("stat /dev/pts is a directory", mode_is("/dev/pts", 0040000), 0);
    check("/dev lists null", lists("/dev", "null"), 0);
    i64 tty = sys2(SYS_open, "/dev/tty", 2);
    check("open /dev/tty", tty >= 0, tty);
    if (tty >= 0) {
        check("write /dev/tty", sys3(SYS_write, tty, "", 0) == 0, 0);
        /* TCGETS and TCSETS move the kernel's struct termios: four flag
         * words, c_line and c_cc[19], 36 bytes. glibc's tcgetattr passes
         * exactly that on its stack, so a byte more is a smashed canary. */
        unsigned char term[64];
        for (int i = 0; i < 64; i++)
            term[i] = 0xAA;
        r = sys3(SYS_ioctl, tty, 0x5401, term);
        int end = 0;
        for (int i = 0; i < 64; i++)
            if (term[i] != 0xAA)
                end = i + 1;
        check("ioctl TCGETS writes 36 bytes", r == 0 && end <= 36 && term[36] == 0xAA, end);
        r = sys3(SYS_ioctl, tty, 0x5402, term);
        check("ioctl TCSETS", r == 0, r);
        sys1(SYS_close, tty);
    }
}

static void test_proc(void) {
    i64 n = slurp("/proc/self/status");
    check("/proc/self/status", n > 0 && has(buf, n, "\nPid:\t"), n);
    n = slurp("/proc/self/stat");
    check("/proc/self/stat", n > 0 && has(buf, n, " (c6worker) R "), n);
    n = slurp("/proc/meminfo");
    check("/proc/meminfo", n > 0 && has(buf, n, "MemTotal:"), n);
    n = slurp("/proc/cpuinfo");
    check("/proc/cpuinfo", n > 0 && has(buf, n, "processor\t: 0"), n);
    n = slurp("/proc/mounts");
    check("/proc/mounts", n > 0 && has(buf, n, "proc /proc proc"), n);
    n = slurp("/proc/self/mountinfo");
    check("/proc/self/mountinfo", n > 0 && has(buf, n, " /proc rw"), n);
    check("/proc lists its processes", lists("/proc", "1"), 0);
    n = slurp("/proc/uptime");
    check("/proc/uptime", n > 0 && has(buf, n, "."), n);
    n = slurp("/proc/self/maps");
    check("/proc/self/maps", n > 0 && has(buf, n, "[stack]"), n);
    check("/sys/fs/cgroup is a directory", mode_is("/sys/fs/cgroup", 0040000), 0);
    i64 r = sys2(SYS_open, "/sys/fs/cgroup/cpu.max", 0);
    check("/sys/fs/cgroup is empty", r == -ENOENT, r);
}

/* A control buffer that runs off the end of the address space carries no
   descriptor either way, and breaks nothing. */
static void test_control_buffer(void) {
    int pair[2] = {-1, -1};
    i64 r = sys4(SYS_socketpair, 1, 1, 0, pair);
    check("a stream pair", r == 0, r);
    char byte = 'x';
    u64 iov[2] = {(u64)&byte, 1};
    u64 msg[7] = {0, 0, (u64)iov, 1, (u64)-8L, 64, 0};
    r = sys3(SYS_sendmsg, pair[0], msg, 0);
    check("sendmsg with a control buffer past the end", r == -EFAULT, r);
    struct { u64 size; int level; int type; int fd; int pad; } rights = {20, 1, 1, pair[0], 0};
    msg[4] = (u64)&rights;
    msg[5] = sizeof rights;
    r = sys3(SYS_sendmsg, pair[0], msg, 0);
    check("sendmsg with a descriptor", r == 1, r);
    msg[4] = (u64)-8L;
    msg[5] = 64;
    r = sys3(SYS_recvmsg, pair[1], msg, 0);
    check("recvmsg with a control buffer past the end", r == 1 && (msg[6] & 8) != 0, r);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
}

#define SYS_recvmmsg 299
#define SYS_sendmmsg 307
#define ENOTSOCK 88
#define MSG_DONTWAIT 0x40
#define MSG_WAITFORONE 0x10000

struct mmsghdr_raw {
    u64 msg[7];
    u32 len;
    u32 pad;
};

/* An entry of an mmsghdr vector naming one iovec. */
static void batch_entry(struct mmsghdr_raw *m, u64 *iov, char *base, u64 len) {
    iov[0] = (u64)base;
    iov[1] = len;
    for (int i = 0; i < 7; i++)
        m->msg[i] = 0;
    m->msg[2] = (u64)iov;
    m->msg[3] = 1;
    m->len = 0xFFFFFFFFu;
}

/* sendmmsg and recvmmsg move a vector of messages, each count in its
   entry's msg_len, and refuse what Linux refuses, in its order. */
static void test_batch_calls(void) {
    int pair[2] = {-1, -1};
    i64 r = sys4(SYS_socketpair, 1, 2, 0, pair);
    check("a datagram pair", r == 0, r);
    char one[] = "onetwo", two[] = "three";
    u64 iov[2][2], room[3][2];
    struct mmsghdr_raw out[2], in[3];
    batch_entry(&out[0], iov[0], one, 6);
    batch_entry(&out[1], iov[1], two, 5);
    r = sys4(SYS_sendmmsg, pair[0], out, 2, 0);
    check("sendmmsg sends both", r == 2 && out[0].len == 6 && out[1].len == 5, r);
    char got[3][8] = {{0}};
    for (int i = 0; i < 3; i++)
        batch_entry(&in[i], room[i], got[i], sizeof got[i]);
    u64 limit[2] = {1, 0};
    r = sys5(SYS_recvmmsg, pair[1], in, 2, 0, limit);
    check("recvmmsg takes both", r == 2 && in[0].len == 6 && in[1].len == 5, r);
    check("in order", got[0][0] == 'o' && got[0][5] == 'o' && got[1][0] == 't' && got[1][4] == 'e', 0);
    check("and holds the time left", limit[0] * 1000000000 + limit[1] <= 1000000000 && limit[1] < 1000000000, (i64)limit[1]);
    r = sys5(SYS_recvmmsg, pair[1], in, 2, MSG_DONTWAIT, 0);
    check("recvmmsg with nothing waiting", r == -EAGAIN, r);
    r = sys4(SYS_sendmmsg, pair[0], out, 1, 0);
    check("sendmmsg of one", r == 1, r);
    r = sys5(SYS_recvmmsg, pair[1], in, 3, MSG_WAITFORONE, 0);
    check("MSG_WAITFORONE takes what there is", r == 1 && in[0].len == 6, r);
    r = sys4(SYS_sendmmsg, pair[0], out, 0, 0);
    check("an empty vector sends nothing", r == 0, r);
    r = sys4(SYS_sendmmsg, -1, out, 1, 0);
    check("sendmmsg on no descriptor", r == -EBADF, r);
    i64 file = sys2(SYS_open, "/proc/self/status", 0);
    r = sys4(SYS_sendmmsg, file, out, 1, 0);
    check("sendmmsg on a file", r == -ENOTSOCK, r);
    r = sys5(SYS_recvmmsg, file, in, 1, 0, 0);
    check("recvmmsg on a file", r == -ENOTSOCK, r);
    sys1(SYS_close, file);
    r = sys4(SYS_sendmmsg, pair[0], (u64)-8L, 1, 0);
    check("sendmmsg of a vector past the end", r == -EFAULT, r);
    sys4(SYS_sendmmsg, pair[0], out, 1, 0);
    r = sys5(SYS_recvmmsg, pair[1], (u64)-8L, 1, 0, 0);
    check("recvmmsg into a vector past the end", r == -EFAULT, r);
    u64 bad[2] = {1, (u64)-1L};
    r = sys5(SYS_recvmmsg, pair[1], in, 1, 0, bad);
    check("recvmmsg with a negative tv_nsec", r == -EINVAL, r);
    r = sys5(SYS_recvmmsg, pair[1], in, 1, 0, (u64)-8L);
    check("recvmmsg with a timeout past the end", r == -EFAULT, r);
    r = sys5(SYS_recvmmsg, -1, in, 1, 0, bad);
    check("the timeout is checked before the descriptor", r == -EINVAL, r);
    r = sys5(SYS_recvmmsg, pair[1], in, 1, 0, 0);
    check("the message the refusals left", r == 1 && in[0].len == 6, r);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
}

/* What path calls say of a link they may not follow, of a name below a
   file, and of an open file given no path. */
static void test_paths(void) {
    const char *file = "/tmp/c6-file";
    const char *dirlink = "/tmp/c6-dirlink";
    i64 fd = sys3(SYS_open, file, 0101, 0644);
    check("make a file", fd >= 0, fd);
    i64 r = sys2(SYS_symlink, "/tmp", dirlink);
    check("link to a directory", r == 0, r);
    r = sys3(SYS_open, dirlink, 0400000, 0);
    check("O_NOFOLLOW refuses a link", r == -ELOOP, r);
    r = sys3(SYS_open, dirlink, 010000000 | 0200000 | 0400000, 0);
    check("O_PATH O_DIRECTORY O_NOFOLLOW is no directory", r == -ENOTDIR, r);
    r = sys4(SYS_fchmodat2, AT_FDCWD, file, 0600, 0x100);
    check("fchmodat2 without following changes a file", r == 0, r);
    r = sys4(SYS_fchmodat2, AT_FDCWD, dirlink, 0600, 0x100);
    check("and refuses a link", r == -EOPNOTSUPP, r);
    r = sys4(SYS_utimensat, fd, 0, 0, 0);
    check("utimensat of an open file", r == 0, r);
    r = sys4(SYS_utimensat, AT_FDCWD, 0, 0, 0);
    check("utimensat of nothing", r == -EFAULT, r);
    r = sys4(SYS_utimensat, AT_FDCWD, "/tmp", 0, 0);
    check("utimensat of a directory", r == 0, r);
    r = sys3(SYS_open, "/tmp/c6-file/below", 0, 0);
    check("open below a file", r == -ENOTDIR, r);
    r = sys2(SYS_mkdir, "/tmp/c6-file/below", 0755);
    check("mkdir below a file", r == -ENOTDIR, r);
    r = sys3(SYS_execve, "/tmp", 0, 0);
    check("exec of a directory", r == -EACCES, r);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, file);
    sys1(SYS_unlink, dirlink);
}

/* One file has one inode number however it is named: GNU cp stats the
   source, opens it, fstats the descriptor and refuses when they differ. */
static void test_link_inodes(void) {
    const char *file = "/tmp/c6-ino";
    const char *link = "/tmp/c6-ino-link";
    const char *dirlink = "/tmp/c6-ino-dir";
    u64 by_name[18], by_link[18], by_fd[18], through_dir[18];
    i64 fd = sys3(SYS_open, file, 0101, 0644);
    check("make a file to link", fd >= 0, fd);
    sys1(SYS_close, fd);
    i64 r = sys2(SYS_symlink, "c6-ino", link);
    check("a relative link to it", r == 0, r);
    r = sys2(SYS_symlink, "/tmp", dirlink);
    check("a link to its directory", r == 0, r);
    sys2(SYS_stat, file, by_name);
    r = sys2(SYS_stat, link, by_link);
    check("stat through a link is the file's inode", r == 0 && by_link[1] == by_name[1], (i64)by_link[1]);
    fd = sys3(SYS_open, link, 0, 0);
    r = sys2(SYS_fstat, fd, by_fd);
    check("fstat of what a link opened is stat's inode", r == 0 && by_fd[1] == by_link[1], (i64)by_fd[1]);
    sys1(SYS_close, fd);
    r = sys2(SYS_stat, "/tmp/c6-ino-dir/c6-ino", through_dir);
    check("a link in a directory gives the same inode", r == 0 && through_dir[1] == by_name[1], (i64)through_dir[1]);
    sys1(SYS_unlink, link);
    sys1(SYS_unlink, dirlink);
    sys1(SYS_unlink, file);
}

static char *limits_column(char *at, const char *text, i64 width) {
    i64 n = 0;
    for (; text[n] != 0; n++) {
        *at++ = text[n];
    }
    for (; n < width; n++) {
        *at++ = ' ';
    }
    return at;
}

static char *limits_value(char *at, u64 value) {
    if (value == ~0UL) {
        return limits_column(at, "unlimited", 21);
    }
    char digits[21];
    i64 first = 20;
    digits[20] = 0;
    do {
        digits[--first] = (char)('0' + value % 10);
        value /= 10;
    } while (value != 0);
    return limits_column(at, digits + first, 21);
}

/* Whether the limits file in buf[0..n) is, byte for byte, what getrlimit
   says laid out as Linux does. */
static int limits_match(i64 n) {
    static const char *const rows[16][2] = {
        {"Max cpu time", "seconds"}, {"Max file size", "bytes"},
        {"Max data size", "bytes"}, {"Max stack size", "bytes"},
        {"Max core file size", "bytes"}, {"Max resident set", "bytes"},
        {"Max processes", "processes"}, {"Max open files", "files"},
        {"Max locked memory", "bytes"}, {"Max address space", "bytes"},
        {"Max file locks", "locks"}, {"Max pending signals", "signals"},
        {"Max msgqueue size", "bytes"}, {"Max nice priority", ""},
        {"Max realtime priority", ""}, {"Max realtime timeout", "us"},
    };
    static char want[2048];
    char *at = limits_column(want, "Limit", 26);
    at = limits_column(at, "Soft Limit", 21);
    at = limits_column(at, "Hard Limit", 21);
    at = limits_column(at, "Units", 10);
    *at++ = '\n';
    for (i64 i = 0; i < 16; i++) {
        u64 lim[2] = {0, 0};
        sys2(SYS_getrlimit, i, lim);
        at = limits_column(at, rows[i][0], 26);
        at = limits_value(at, lim[0]);
        at = limits_value(at, lim[1]);
        if (rows[i][1][0] != 0) {
            at = limits_column(at, rows[i][1], 10);
        }
        *at++ = '\n';
    }
    *at = 0;
    return n == at - want && has(buf, n, want);
}

/* A child lowers its own limits; its parent reads them by its pid. */
static void test_proc_limits(void) {
    i64 n = slurp("/proc/self/limits");
    check("/proc/self/limits is getrlimit's, as Linux lays it out", limits_match(n), n);
    int ready[2];
    int go[2];
    char byte = 0;
    sys1(SYS_pipe, ready);
    sys1(SYS_pipe, go);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        u64 files[2] = {77, 88};
        u64 stack[2] = {1048576, 1048576};
        sys4(SYS_prlimit64, 0, 7, files, 0);
        sys4(SYS_prlimit64, 0, 3, stack, 0);
        int ok = limits_match(slurp("/proc/self/limits"));
        sys3(SYS_write, ready[1], &byte, 1);
        sys3(SYS_read, go[0], &byte, 1);
        sys1(SYS_exit, ok ? 0 : 1);
    }
    sys3(SYS_read, ready[0], &byte, 1);
    char path[40];
    char *at = limits_column(path, "/proc/", 6);
    at = limits_value(at, (u64)child);
    while (at[-1] == ' ') {
        at--;
    }
    at = limits_column(at, "/limits", 7);
    *at = 0;
    n = slurp(path);
    check("/proc/<pid>/limits is that process's own",
          n > 0 && has(buf, n, "Max open files            77                   88                   files     \n")
              && has(buf, n, "Max stack size            1048576              1048576              bytes     \n"), n);
    n = slurp("/proc/self/limits");
    check("and not the reader's", limits_match(n) && !has(buf, n, "Max open files            77 "), n);
    sys3(SYS_write, go[1], &byte, 1);
    int status = -1;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("the child reads the limits it set", status == 0, status);
    for (int i = 0; i < 2; i++) {
        sys1(SYS_close, ready[i]);
        sys1(SYS_close, go[i]);
    }
}

/* A /proc file ends where its first read ended, though its text has grown
   since: a reader that reads until 0 gets one text and no stray tail. */
static void test_proc_text_ends_once(void) {
    char was[16];
    char got[64];
    sys2(SYS_prctl, 16, was);
    sys2(SYS_prctl, 15, "short");
    i64 fd = sys2(SYS_open, "/proc/self/comm", 0);
    i64 n = sys3(SYS_read, fd, got, sizeof(got));
    check("/proc/self/comm is the name", n == 6 && has(got, n, "short\n"), n);
    sys2(SYS_prctl, 15, "much-longer");
    n = sys3(SYS_read, fd, got, sizeof(got));
    check("its end stays its end once the name has grown", n == 0, n);
    n = sys4(SYS_pread64, fd, got, sizeof(got), 0);
    check("a pread of its start gives the new name", n == 12 && has(got, n, "much-longer\n"), n);
    sys3(SYS_lseek, fd, 0, 0);
    n = sys3(SYS_read, fd, got, sizeof(got));
    check("and so does a read after a seek there", n == 12 && has(got, n, "much-longer\n"), n);
    n = sys3(SYS_read, fd, got, sizeof(got));
    check("which ends where the new name does", n == 0, n);
    sys2(SYS_prctl, 15, "longest-of-all");
    sys3(SYS_lseek, fd, 5, 0);
    n = sys3(SYS_read, fd, got, sizeof(got));
    check("a seek past the start reads the text as it is now", n == 10 && has(got, n, "st-of-all\n"), n);
    sys1(SYS_close, fd);
    sys2(SYS_prctl, 15, was);
}

/* Read `fd` from where it is to its end, `piece` bytes a read, onto the end
   of `text`, which holds `n` bytes of its `cap`. The bytes it holds then. */
static i64 read_pieces(i64 fd, char *text, i64 n, i64 cap, i64 piece) {
    while (n + piece <= cap) {
        i64 r = sys3(SYS_read, fd, text + n, piece);
        if (r <= 0) {
            break;
        }
        n += r;
    }
    return n;
}

/* A reader whose buffer is smaller than a /proc text gets one text, made at
   its first read, through whichever descriptor it reads the rest. */
static void test_proc_text_is_one_snapshot(void) {
    char was[16];
    char got[64];
    sys2(SYS_prctl, 16, was);
    sys2(SYS_prctl, 15, "first-name");
    i64 fd = sys2(SYS_open, "/proc/self/comm", 0);
    i64 n = sys3(SYS_read, fd, got, 4);
    sys2(SYS_prctl, 15, "2nd");
    n += sys3(SYS_read, fd, got + n, 4);
    sys2(SYS_prctl, 15, "the-third-name");
    n = read_pieces(fd, got, n, sizeof(got), 4);
    check("/proc/self/comm in pieces is one name", n == 11 && has(got, n, "first-name\n"), n);

    sys3(SYS_lseek, fd, 0, 0);
    n = sys3(SYS_read, fd, got, 4);
    sys2(SYS_prctl, 15, "fourth");
    i64 copy = sys1(SYS_dup, fd);
    sys1(SYS_close, fd);
    n = read_pieces(copy, got, n, sizeof(got), 4);
    check("a dup reads the rest of it", n == 15 && has(got, n, "the-third-name\n"), n);

    sys3(SYS_lseek, copy, 0, 0);
    n = sys3(SYS_read, copy, got, 4);
    sys2(SYS_prctl, 15, "the-fifth-name");
    int go[2];
    sys1(SYS_pipe, go);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys3(SYS_read, go[0], got + 32, 1);
        n = read_pieces(copy, got, n, 32, 4);
        sys1(SYS_exit, n == 7 && has(got, n, "fourth\n") ? 0 : 1);
    }
    sys1(SYS_close, copy);
    sys3(SYS_write, go[1], "", 1);
    int status = -1;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("so does a forked child, its parent's closed", status == 0, status);
    sys1(SYS_close, go[0]);
    sys1(SYS_close, go[1]);

    fd = sys2(SYS_open, "/proc/self/comm", 0);
    n = sys3(SYS_read, fd, got, 4);
    sys2(SYS_prctl, 15, "THE-SIXTH-NAME");
    sys4(SYS_pread64, fd, got + 32, 4, 0);
    n = read_pieces(fd, got, n, 32, 4);
    check("a pread elsewhere ends the snapshot", n == 15 && has(got, n, "the-SIXTH-NAME\n"), n);
    sys1(SYS_close, fd);
    sys2(SYS_prctl, 15, was);
}

/* Whether each line of the `n` bytes at `text` starts with a hex address
   above the line before's. */
static int rows_ascend(const char *text, i64 n) {
    u64 last = 0;
    i64 i = 0;
    while (i < n) {
        u64 lo = 0;
        i64 digits = 0;
        for (; i < n && text[i] != '-'; i++, digits++) {
            char c = text[i];
            int digit = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
            if (digit < 0) {
                return 0;
            }
            lo = lo * 16 + (u64)digit;
        }
        if (digits < 8 || lo <= last) {
            return 0;
        }
        last = lo;
        while (i < n && text[i] != '\n') {
            i++;
        }
        i++;
    }
    return 1;
}

/* /proc/self/maps in pieces is whole rows: a mapping gone from above the
   reader's place moves nothing, and one new below it is there to read. The
   addresses are above lx's stack, which a list in order has before them. */
static void test_proc_maps_goes_on_at_a_row(void) {
    static char text[8192];
    char *gone = (char *)sys6(SYS_mmap, 0x540000000, 4096, PROT_RW, MAP_FIXED | MAP_PRIVATE | MAP_ANON, -1, 0);
    char *kept = (char *)sys6(SYS_mmap, 0x550000000, 4096, PROT_RW, MAP_FIXED | MAP_PRIVATE | MAP_ANON, -1, 0);
    i64 fd = sys2(SYS_open, "/proc/self/maps", 0);
    i64 n = 0;
    while (n + 7 <= (i64)sizeof(text) && !has(text, n, "540000000-540001000 rw-p 00000000 00:00 0")) {
        i64 r = sys3(SYS_read, fd, text + n, 7);
        if (r <= 0) {
            break;
        }
        n += r;
    }
    sys2(SYS_munmap, gone, 4096);
    char *fresh = (char *)sys6(SYS_mmap, 0x560000000, 4096, PROT_RW, MAP_FIXED | MAP_PRIVATE | MAP_ANON, -1, 0);
    check("the maps rows' own mappings",
          (i64)gone == 0x540000000 && (i64)kept == 0x550000000 && (i64)fresh == 0x560000000, (i64)gone);
    n = read_pieces(fd, text, n, sizeof(text), 7);
    check("/proc/self/maps in pieces is whole rows in order", n > 0 && rows_ascend(text, n), n);
    check("with the one mapped before it was read",
          has(text, n, "\n550000000-550001000 rw-p 00000000 00:00 0"), n);
    check("and one mapped since", has(text, n, "\n560000000-560001000 rw-p 00000000 00:00 0"), n);
    sys1(SYS_close, fd);
    sys2(SYS_munmap, kept, 4096);
    sys2(SYS_munmap, fresh, 4096);
}

/* A thread's children, a byte a read, are those one read gives. */
static void test_proc_children_in_pieces(void) {
    char whole[64];
    char got[64];
    i64 children[2];
    int go[2];
    sys1(SYS_pipe, go);
    for (int i = 0; i < 2; i++) {
        children[i] = sys0(SYS_fork);
        if (children[i] == 0) {
            sys1(SYS_close, go[1]);
            sys3(SYS_read, go[0], got, 1);
            sys1(SYS_exit, 0);
        }
    }
    i64 fd = sys2(SYS_open, "/proc/thread-self/children", 0);
    i64 n = sys3(SYS_read, fd, whole, sizeof(whole) - 1);
    whole[n > 0 ? n : 0] = 0;
    sys3(SYS_lseek, fd, 0, 0);
    i64 pieces = read_pieces(fd, got, 0, sizeof(got), 1);
    check("children a byte at a time are those of one read",
          n >= 4 && pieces == n && has(got, pieces, whole), pieces);
    sys1(SYS_close, fd);
    sys1(SYS_close, go[1]);
    sys1(SYS_close, go[0]);
    int status;
    for (int i = 0; i < 2; i++) {
        sys4(SYS_wait4, children[i], &status, 0, 0);
    }
}

static void test_limits(void) {
    u64 lim[2] = {0, 0};
    i64 r = sys2(SYS_getrlimit, 7, lim);
    check("getrlimit nofile", r == 0 && lim[0] > 0, (i64)lim[0]);
    r = sys4(SYS_prlimit64, 0, 3, 0, lim);
    check("prlimit64 stack", r == 0 && lim[0] > 0, r);
    test_proc_limits();
    test_proc_text_ends_once();
    test_proc_text_is_one_snapshot();
    test_proc_maps_goes_on_at_a_row();
    test_proc_children_in_pieces();
    u64 cpus = 0;
    r = sys3(SYS_sched_getaffinity, 0, 8, &cpus);
    check("sched_getaffinity", r == 8 && cpus == 1, r);
}

struct iovec64 {
    void *base;
    u64 len;
};

/* struct kernel_sigaction: the handler and restorer as addresses
 * (SIG_DFL 0, SIG_IGN 1), the flags and the mask. */
struct ksigaction {
    u64 handler;
    u64 flags;
    u64 restorer;
    u64 mask;
};

#define SA_RESTORER 0x04000000
#define SA_RESTART 0x10000000
#define SA_SIGINFO 0x4
#define SA_RESETHAND 0x80000000

/* The return path of a signal handler: rt_sigreturn. */
void c6_restore(void);
__asm__(".text\n.globl c6_restore\nc6_restore:\n mov $15, %eax\n syscall\n");

static int usr2_seen;

static void on_usr2(int sig) {
    (void)sig;
    usr2_seen = 1;
}

/* What nginx and python do at startup beyond the container calls. */
static void test_startup(void) {
    i64 fd = sys2(SYS_open, "/proc/self/exe", 0);
    check("open own binary", fd >= 0, fd);
    char got[4] = {0, 0, 0, 0};
    i64 r = sys6(SYS_pread64, fd, (i64)got, 3, 1, 0, 0);
    check("pread64 at an offset", r == 3 && has(got, 3, "ELF"), r);
    r = sys3(SYS_read, fd, got, 1);
    check("pread64 keeps the position", r == 1 && got[0] == 0x7f, got[0]);
    char a[2], b[1];
    struct iovec64 two[2] = {{a, 2}, {b, 1}};
    r = sys4(SYS_preadv, fd, two, 2, 1);
    check("preadv", r == 3 && a[0] == 'E' && a[1] == 'L' && b[0] == 'F', r);
    r = sys3(SYS_readv, fd, two, 2);
    check("readv at the position", r == 3 && a[0] == 'E' && b[0] == 'F', r);
    sys1(SYS_close, fd);
    i64 ev = sys2(SYS_eventfd2, 0, 0);
    u64 one = 1;
    r = sys4(SYS_pwrite64, ev, &one, 8, 0);
    check("pwrite64 on an eventfd is ESPIPE", r == -ESPIPE, r);
    struct iovec64 v = {&one, 8};
    r = sys6(SYS_pwritev2, ev, (i64)&v, 1, -1, 0, 0);
    check("pwritev2 at the position", r == 8, r);
    check("fcntl F_SETOWN", sys3(SYS_fcntl, ev, 8, sys0(SYS_getpid)) == 0, 0);
    sys1(SYS_close, ev);
    int ends[2];
    sys1(SYS_pipe, ends);
    int on = 1;
    r = sys3(SYS_ioctl, ends[0], 0x5452, &on);
    check("ioctl FIOASYNC", r == 0, r);
    char byte[1];
    r = sys3(SYS_ioctl, ends[0], FIONBIO, &on);
    check("ioctl FIONBIO on a pipe", r == 0, r);
    r = sys3(SYS_read, ends[0], byte, 1);
    check("a FIONBIO pipe would block", r == -EAGAIN, r);
    int pair[2];
    r = sys4(SYS_socketpair, 1, 1, 0, (i64)pair);
    check("socketpair", r == 0, r);
    r = sys3(SYS_ioctl, pair[0], FIONBIO, &on);
    check("ioctl FIONBIO on a socketpair end", r == 0, r);
    r = sys3(SYS_read, pair[0], byte, 1);
    check("a FIONBIO socketpair end would block", r == -EAGAIN, r);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);

    i64 m = sys6(SYS_mmap, 0, 8192, 3, 0x22, -1, 0);
    check("mmap two pages", m > 0, m);
    char *p = (char *)m;
    p[0] = 0x55;
    p[4096] = 0x55;
    check("madvise hugepage", sys3(SYS_madvise, m, 8192, 14) == 0, 0);
    r = sys3(SYS_madvise, m, 4096, 4);
    check("madvise dontneed zeroes", r == 0 && p[0] == 0 && p[4096] == 0x55, r);
    r = sys4(SYS_mremap, m, 8192, 4096, 0);
    check("mremap shrinks in place", r == m, r);
    sys2(SYS_munmap, m, 4096);

    u64 ctx = 0;
    r = sys2(SYS_io_setup, 32, &ctx);
    check("io_setup probe answers", r == -ENOSYS || r == 0, r);
    r = sys2(SYS_pidfd_open, sys0(SYS_getpid), 0);
    check("pidfd_open probe answers", r == -ENOSYS || r >= 0, r);
    /* As glibc registers each thread: a 32-byte area and its signature. */
    static u64 rseq_area[4] __attribute__((aligned(32)));
    r = sys4(SYS_rseq, (i64)rseq_area, 32, 0, 0x53053053);
    check("rseq probe answers", r == -ENOSYS || r == 0, r);

    struct ksigaction act = {(u64)on_usr2, SA_RESTORER, (u64)c6_restore, 0};
    r = sys4(SYS_rt_sigaction, 12, &act, 0, 8);
    check("sigaction SIGUSR2", r == 0, r);
    u64 block = 1UL << (12 - 1);
    sys4(SYS_rt_sigprocmask, 0, &block, 0, 8);
    sys2(SYS_kill, sys0(SYS_getpid), 12);
    u64 none = 0;
    r = sys2(SYS_rt_sigsuspend, &none, 8);
    check("rt_sigsuspend takes the pending signal", r == -EINTR, r);
    check("rt_sigsuspend ran the handler", usr2_seen == 1, usr2_seen);
    u64 still = 0;
    sys4(SYS_rt_sigprocmask, 0, 0, &still, 8);
    check("rt_sigsuspend restores the mask", (still & block) != 0, (i64)still);
    i64 n = slurp("/proc/sys/vm/overcommit_memory");
    check("/proc/sys/vm/overcommit_memory", n == 2 && buf[0] == '0', n);
}

static volatile int usr1_count;

static void on_usr1(int sig) {
    (void)sig;
    usr1_count++;
}

static volatile int info_signo, info_code, info_pid;

/* A SA_SIGINFO handler: siginfo is si_signo, si_errno, si_code, then the
 * sender's pid at byte 16. */
static void on_info(int sig, void *info, void *uc) {
    (void)sig;
    (void)uc;
    int *words = (int *)info;
    info_signo = words[0];
    info_code = words[2];
    info_pid = words[4];
}

/* Install `handler` for `sig` with `flags`, as musl's sigaction does. */
static i64 set_handler(int sig, u64 handler, u64 flags) {
    struct ksigaction act = {handler, flags | SA_RESTORER, (u64)c6_restore, 0};
    return sys4(SYS_rt_sigaction, sig, &act, 0, 8);
}

static void set_default(int sig) {
    struct ksigaction act = {0, 0, 0, 0};
    sys4(SYS_rt_sigaction, sig, &act, 0, 8);
}

/* The wait status of `child`, once it ends. */
static int status_of(i64 child) {
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return status;
}

#define SYS_rt_tgsigqueueinfo 297
#define RLIMIT_CORE 4
#define RLIMIT_SIGPENDING 11
#define SI_QUEUE (-1)
#define SIGQUIT 3
#define SIGRTMIN_K 32
#define SIGUSR1 10
#define CORE_BIT 0x80

/* A child that blocks every signal and sends itself each once, as LTP's
   sighold02 does: one siginfo per signal fits. A real-time signal from
   kill(2) with no room left still goes, without its siginfo; once
   RLIMIT_SIGPENDING is 0, tgkill of one fails with EAGAIN (tgkill02).
   The exit status is the first wrong step, 0 when all are right. */
static int queue_child(void) {
    u64 all = ~(u64)0;
    sys4(SYS_rt_sigprocmask, 0, &all, 0, 8);
    i64 me = sys0(SYS_getpid);
    for (int sig = 1; sig <= 64; sig++) {
        if (sig == 9 || sig == 19) {
            continue;
        }
        if (sys2(SYS_kill, me, sig) != 0) {
            return 1;
        }
    }
    for (int i = 0; i < 8; i++) {
        if (sys2(SYS_kill, me, SIGRTMIN_K) != 0) {
            return 2;
        }
    }
    u64 none[2] = {0, 0};
    if (sys4(SYS_prlimit64, 0, RLIMIT_SIGPENDING, none, 0) != 0) {
        return 3;
    }
    if (sys3(SYS_tgkill, me, sys0(SYS_gettid), SIGRTMIN_K + 1) != -EAGAIN) {
        return 4;
    }
    return 0;
}

/* A child killed by SIGQUIT under RLIMIT_CORE `core`: its wait status. */
static int quit_status(u64 core) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        u64 lim[2] = {core, ~(u64)0};
        sys4(SYS_prlimit64, 0, RLIMIT_CORE, lim, 0);
        sys2(SYS_kill, sys0(SYS_getpid), SIGQUIT);
        sys1(SYS_exit, 99);
    }
    return status_of(child);
}

static void test_signal_queue(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, queue_child());
    }
    int status = status_of(child);
    check("every signal queues once, then RLIMIT_SIGPENDING", status == 0, status);

    info_signo = 0;
    set_handler(SIGUSR1, (u64)on_info, SA_SIGINFO);
    u64 usr1 = (u64)1 << (SIGUSR1 - 1);
    sys4(SYS_rt_sigprocmask, 1, &usr1, 0, 8);
    i64 info[16] = {0};
    int *words = (int *)info;
    words[0] = SIGUSR1;
    words[2] = SI_QUEUE;
    i64 r = sys4(SYS_rt_tgsigqueueinfo, sys0(SYS_getpid), sys0(SYS_gettid), SIGUSR1, info);
    check("rt_tgsigqueueinfo to this thread",
          r == 0 && info_signo == SIGUSR1 && info_code == SI_QUEUE, r);
    i64 other = sys0(SYS_fork);
    if (other == 0) {
        for (;;) {
            sys0(SYS_pause);
        }
    }
    words[2] = 0;
    r = sys4(SYS_rt_tgsigqueueinfo, other, other, SIGUSR1, info);
    check("rt_tgsigqueueinfo claims kill's code only to itself", r == -EPERM, r);
    sys2(SYS_kill, other, 9);
    status_of(other);
    set_default(SIGUSR1);

    int dumped = quit_status(4096);
    check("SIGQUIT dumps core under RLIMIT_CORE",
          (dumped & 0x7f) == SIGQUIT && (dumped & CORE_BIT) != 0, dumped);
    int plain = quit_status(0);
    check("and not at 0", plain == SIGQUIT, plain);
}

/* lx keeps no extended attributes, so each call answers as Linux 7.0 does
   on ramfs, which has none. Bad pointers, names, flags, paths and fds come
   first, in Linux's order; then a list is empty, get/set/remove are
   EOPNOTSUPP, and the namespace rules of xattr_permission() hold. */
#define SYS_setxattr 188
#define SYS_lsetxattr 189
#define SYS_fsetxattr 190
#define SYS_getxattr 191
#define SYS_lgetxattr 192
#define SYS_fgetxattr 193
#define SYS_listxattr 194
#define SYS_llistxattr 195
#define SYS_flistxattr 196
#define SYS_removexattr 197
#define SYS_lremovexattr 198
#define SYS_fremovexattr 199
#define SYS_splice 275
#define SYS_copy_file_range 326

/* The non-root answers, in a child that drops to nobody: the index of the
   first wrong one as its exit status, 0 when all are right. `file` is
   root's, 0644, in root's sticky /tmp; `secret` is root's, 0600. */
static int xattr_unprivileged(const char *file, const char *secret) {
    sys1(SYS_setuid, 65534);
    i64 want[] = {-ENODATA, -EOPNOTSUPP, -EPERM, -EPERM, -EPERM,
                  -EACCES, -EOPNOTSUPP, -EACCES, -EACCES, -EPERM, -EOPNOTSUPP, 0};
    i64 got[] = {
        sys4(SYS_getxattr, file, "trusted.x", buf, 64),
        sys4(SYS_getxattr, file, "security.x", buf, 64),
        sys5(SYS_setxattr, file, "trusted.x", "v", 1, 0),
        sys5(SYS_setxattr, file, "security.x", "v", 1, 0),
        sys2(SYS_removexattr, file, "security.x"),
        sys5(SYS_setxattr, file, "user.x", "v", 1, 0),
        sys4(SYS_getxattr, file, "user.x", buf, 64),
        sys2(SYS_removexattr, file, "x"),
        sys4(SYS_getxattr, secret, "user.x", buf, 64),
        sys5(SYS_setxattr, "/tmp", "user.x", "v", 1, 0),
        sys4(SYS_getxattr, "/tmp", "user.x", buf, 64),
        sys3(SYS_listxattr, secret, buf, 64),
    };
    for (int i = 0; i < (int)(sizeof want / sizeof want[0]); i++) {
        if (got[i] != want[i]) {
            return i + 1;
        }
    }
    return 0;
}

static void test_xattr(void) {
    const char *file = "/tmp/c6-xattr";
    const char *link = "/tmp/c6-xattr-link";
    const char *dangling = "/tmp/c6-xattr-dangling";
    const char *secret = "/tmp/c6-xattr-secret";
    char name256[257];
    void *bad = (void *)1;
    for (int i = 0; i < 256; i++) {
        name256[i] = 'a';
    }
    name256[0] = 'u', name256[1] = 's', name256[2] = 'e', name256[3] = 'r', name256[4] = '.';
    name256[256] = 0;
    i64 fd = sys3(SYS_open, file, 0102, 0644);
    check("xattr: make a file", fd >= 0, fd);
    sys2(SYS_symlink, "c6-xattr", link);
    sys2(SYS_symlink, "c6-xattr-none", dangling);
    int fds[2] = {-1, -1};
    sys1(SYS_pipe, fds);
    i64 root = sys0(SYS_getuid) == 0;

    i64 r = sys4(SYS_getxattr, file, "user.x", buf, 64);
    check("getxattr is not supported", r == -EOPNOTSUPP, r);
    r = sys4(SYS_getxattr, "/tmp", "user.x", 0, 0);
    check("getxattr of a directory, asking the size", r == -EOPNOTSUPP, r);
    r = sys4(SYS_getxattr, link, "user.x", buf, 64);
    check("getxattr follows a link", r == -EOPNOTSUPP, r);
    r = sys4(SYS_lgetxattr, link, "user.x", buf, 64);
    check("lgetxattr of a link has no user value", r == -ENODATA, r);
    r = sys4(SYS_lgetxattr, link, "security.x", buf, 64);
    check("lgetxattr security of a link", r == -EOPNOTSUPP, r);
    r = sys4(SYS_fgetxattr, fd, "user.x", buf, 64);
    check("fgetxattr is not supported", r == -EOPNOTSUPP, r);
    r = sys4(SYS_fgetxattr, fds[0], "user.x", buf, 64);
    check("fgetxattr of a pipe has no user value", r == -ENODATA, r);
    r = sys4(SYS_getxattr, file, "user.x", bad, 64);
    check("getxattr never writes the value", r == -EOPNOTSUPP, r);
    r = sys4(SYS_getxattr, "/tmp/c6-xattr-none", "user.x", buf, 64);
    check("getxattr of a missing file", r == -ENOENT, r);
    r = sys4(SYS_getxattr, dangling, "user.x", buf, 64);
    check("getxattr through a dangling link", r == -ENOENT, r);
    r = sys4(SYS_lgetxattr, dangling, "user.x", buf, 64);
    check("lgetxattr of a dangling link", r == -ENODATA, r);
    r = sys4(SYS_getxattr, "/tmp/c6-xattr/below", "user.x", buf, 64);
    check("getxattr below a file", r == -ENOTDIR, r);
    r = sys4(SYS_getxattr, "", "user.x", buf, 64);
    check("getxattr of an empty path", r == -ENOENT, r);
    r = sys4(SYS_getxattr, bad, "user.x", buf, 64);
    check("getxattr of a bad path", r == -EFAULT, r);
    r = sys4(SYS_getxattr, "/tmp/c6-xattr-none", bad, buf, 64);
    check("a bad name comes before a missing file", r == -EFAULT, r);
    r = sys4(SYS_getxattr, "/tmp/c6-xattr-none", "", buf, 64);
    check("an empty name comes before a missing file", r == -ERANGE, r);
    r = sys4(SYS_getxattr, file, name256, buf, 64);
    check("a 256-byte name", r == -ERANGE, r);
    name256[255] = 0;
    r = sys4(SYS_getxattr, file, name256, buf, 64);
    check("a 255-byte name", r == -EOPNOTSUPP, r);
    r = sys4(SYS_fgetxattr, 999, "user.x", buf, 64);
    check("fgetxattr of a closed fd", r == -EBADF, r);
    r = sys4(SYS_fgetxattr, 999, bad, buf, 64);
    check("a bad name comes before a bad fd", r == -EFAULT, r);

    r = sys3(SYS_listxattr, file, buf, 64);
    check("listxattr is empty", r == 0, r);
    r = sys3(SYS_listxattr, "/tmp", 0, 0);
    check("listxattr of a directory, asking the size", r == 0, r);
    r = sys3(SYS_listxattr, file, bad, 64);
    check("listxattr never writes the list", r == 0, r);
    r = sys3(SYS_llistxattr, dangling, buf, 64);
    check("llistxattr of a dangling link", r == 0, r);
    r = sys3(SYS_flistxattr, fds[0], buf, 64);
    check("flistxattr of a pipe", r == 0, r);
    r = sys3(SYS_listxattr, dangling, buf, 64);
    check("listxattr through a dangling link", r == -ENOENT, r);
    r = sys3(SYS_listxattr, bad, buf, 64);
    check("listxattr of a bad path", r == -EFAULT, r);
    r = sys3(SYS_flistxattr, 999, buf, 64);
    check("flistxattr of a closed fd", r == -EBADF, r);

    r = sys5(SYS_setxattr, file, "user.x", "v", 1, 0);
    check("setxattr is not supported", r == -EOPNOTSUPP, r);
    r = sys5(SYS_setxattr, file, "user.x", "v", 1, 3);
    check("setxattr with both flags", r == -EOPNOTSUPP, r);
    r = sys5(SYS_setxattr, "/tmp/c6-xattr-none", "user.x", "v", 1, 4);
    check("an unknown flag comes before a missing file", r == -EINVAL, r);
    r = sys5(SYS_setxattr, "/tmp/c6-xattr-none", "user.x", buf, 65537, 0);
    check("a value past 64 KiB comes before a missing file", r == -E2BIG, r);
    r = sys5(SYS_setxattr, "/tmp/c6-xattr-none", "user.x", bad, 8, 0);
    check("a bad value comes before a missing file", r == -EFAULT, r);
    r = sys5(SYS_setxattr, file, "user.x", 0, 0, 0);
    check("setxattr of an empty value", r == -EOPNOTSUPP, r);
    r = sys5(SYS_setxattr, "/tmp/c6-xattr-none", "user.x", "v", 1, 0);
    check("setxattr of a missing file", r == -ENOENT, r);
    r = sys5(SYS_lsetxattr, link, "user.x", "v", 1, 0);
    check("lsetxattr user of a link", r == -EPERM, r);
    r = sys5(SYS_fsetxattr, fd, "user.x", "v", 1, 0);
    check("fsetxattr is not supported", r == -EOPNOTSUPP, r);
    r = sys5(SYS_fsetxattr, fds[1], "user.x", "v", 1, 0);
    check("fsetxattr user of a pipe", r == -EPERM, r);
    r = sys5(SYS_fsetxattr, 999, "user.x", "v", 1, 0);
    check("fsetxattr of a closed fd", r == -EBADF, r);
    r = sys5(SYS_setxattr, file, "trusted.x", "v", 1, 0);
    check("setxattr trusted", r == (root ? -EOPNOTSUPP : -EPERM), r);

    r = sys2(SYS_removexattr, file, "user.x");
    check("removexattr is not supported", r == -EOPNOTSUPP, r);
    r = sys2(SYS_removexattr, "/tmp/c6-xattr-none", "user.x");
    check("removexattr of a missing file", r == -ENOENT, r);
    r = sys2(SYS_removexattr, file, "");
    check("removexattr of an empty name", r == -ERANGE, r);
    r = sys2(SYS_lremovexattr, link, "user.x");
    check("lremovexattr user of a link", r == -EPERM, r);
    r = sys2(SYS_fremovexattr, fd, "user.x");
    check("fremovexattr is not supported", r == -EOPNOTSUPP, r);
    r = sys2(SYS_fremovexattr, 999, "user.x");
    check("fremovexattr of a closed fd", r == -EBADF, r);

    if (root) {
        i64 child = sys0(SYS_fork);
        if (child == 0) {
            sys1(SYS_close, sys3(SYS_open, secret, 0102, 0600));
            sys1(SYS_exit, xattr_unprivileged(file, secret));
        }
        int status = status_of(child);
        check("xattr: nobody's namespaces and permissions", status == 0, status);
        sys1(SYS_unlink, secret);
    }
    sys1(SYS_close, fds[0]);
    sys1(SYS_close, fds[1]);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, link);
    sys1(SYS_unlink, dangling);
    sys1(SYS_unlink, file);
}

#define SYS_access 21
#define SYS_lstat 6
#define SYS_fchdir 81
#define SYS_faccessat 269
#define SYS_statfs 137
#define SYS_rmdir 84
#define SEARCH_TOP "/tmp/c6-search"
#define SEARCH_SHUT SEARCH_TOP "/shut"

/* Nobody's answers through SEARCH_SHUT, a directory of root's it may read
   and write but not search, in a child that drops to nobody: the index of
   the first wrong one as its exit status, 0 when all are right. `shut_fd`
   is SEARCH_SHUT, opened by root. A name in it is refused before it is
   looked up, so a missing one is EACCES too; naming SEARCH_SHUT itself, or
   a link to it without following the link, needs only its parents. A `..`
   leaving it is a name looked up in it too. */
static int search_unprivileged(i64 shut_fd) {
    sys1(SYS_setuid, 65534);
    const char *file = SEARCH_SHUT "/file";
    i64 want[] = {-EACCES, -EACCES, -EACCES, -EACCES, -EACCES, -EACCES, -EACCES, -EACCES,
                  -EACCES, -EACCES, -EACCES, -EACCES, -EACCES, 0, 0, -EACCES, 0, 0, -EACCES};
    i64 got[] = {
        sys2(SYS_access, file, 0),
        sys4(SYS_faccessat, AT_FDCWD, file, 0, 0),
        sys2(SYS_stat, file, buf),
        sys2(SYS_lstat, file, buf),
        sys3(SYS_open, file, 0, 0),
        sys3(SYS_open, SEARCH_SHUT "/missing", 0, 0),
        sys2(SYS_statfs, file, buf),
        sys2(SYS_truncate, file, 0),
        sys1(SYS_rmdir, SEARCH_SHUT "/sub"),
        sys3(SYS_readlink, SEARCH_SHUT "/link", buf, 64),
        sys1(SYS_chdir, SEARCH_SHUT),
        sys1(SYS_fchdir, shut_fd),
        sys2(SYS_stat, SEARCH_TOP "/to-file", buf),
        sys2(SYS_lstat, SEARCH_TOP "/to-file", buf),
        sys2(SYS_stat, SEARCH_SHUT, buf),
        sys2(SYS_access, SEARCH_TOP "/to-shut/file", 0),
        sys2(SYS_access, SEARCH_TOP, 0),
        sys1(SYS_chdir, SEARCH_TOP),
        sys2(SYS_lstat, SEARCH_SHUT "/../to-file", buf),
    };
    for (int i = 0; i < (int)(sizeof want / sizeof want[0]); i++) {
        if (got[i] != want[i]) {
            return i + 1;
        }
    }
    return 0;
}

/* Path lookup needs search (x) permission on every directory on the way,
   and chdir on the directory itself; root needs none. */
static void test_search_permission(void) {
    sys2(SYS_mkdir, SEARCH_TOP, 0777);
    sys2(SYS_chmod, SEARCH_TOP, 0777);
    sys2(SYS_mkdir, SEARCH_SHUT, 0777);
    sys2(SYS_mkdir, SEARCH_SHUT "/sub", 0777);
    sys1(SYS_close, sys3(SYS_open, SEARCH_SHUT "/file", 0102, 0666));
    sys2(SYS_symlink, "file", SEARCH_SHUT "/link");
    sys2(SYS_symlink, "shut/file", SEARCH_TOP "/to-file");
    sys2(SYS_symlink, "shut", SEARCH_TOP "/to-shut");
    i64 r = sys2(SYS_chmod, SEARCH_SHUT, 0666);
    check("search: a directory nobody may not search", r == 0, r);
    r = sys2(SYS_stat, SEARCH_SHUT "/file", buf);
    check("search: root needs no search permission", r == 0, r);
    i64 shut_fd = sys3(SYS_open, SEARCH_SHUT, 0200000, 0);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, search_unprivileged(shut_fd));
    }
    int status = status_of(child);
    check("search: nobody reaches nothing through an unsearchable directory", status == 0, status);
    sys1(SYS_close, shut_fd);
    sys2(SYS_chmod, SEARCH_SHUT, 0777);
    sys1(SYS_unlink, SEARCH_SHUT "/link");
    sys1(SYS_unlink, SEARCH_SHUT "/file");
    sys1(SYS_rmdir, SEARCH_SHUT "/sub");
    sys1(SYS_rmdir, SEARCH_SHUT);
    sys1(SYS_unlink, SEARCH_TOP "/to-file");
    sys1(SYS_unlink, SEARCH_TOP "/to-shut");
    sys1(SYS_rmdir, SEARCH_TOP);
}

#define SYS_umask 95
#define RLIMIT_FSIZE 1
#define SIGXFSZ 25
#define LOOP_TOP "/tmp/c6-loop"
#define LOOP_NAME "/c6-loop"
#define LOOP_DEEP "/tmp/c6-deep"

static char long_path[4097];

/* LOOP_TOP and `repeats` LOOP_NAMEs, each a link back to LOOP_TOP, then
   `tail`, in long_path. */
static const char *loop_path(int repeats, const char *tail) {
    char *at = long_path;
    for (const char *s = LOOP_TOP; *s; s++) *at++ = *s;
    for (int i = 0; i < repeats; i++) {
        for (const char *s = LOOP_NAME; *s; s++) *at++ = *s;
    }
    for (const char *s = tail; *s; s++) *at++ = *s;
    *at = 0;
    return long_path;
}

/* The answers on paths past lx's own guest path: the index of the first
   wrong one, 0 when all are right. */
static int long_path_answers(void) {
    i64 want[] = {-ELOOP, -ELOOP, 0, 0, -ENOENT, 0, -ENAMETOOLONG};
    i64 got[7];
    got[0] = sys2(SYS_stat, loop_path(43, ""), buf);
    got[1] = sys2(SYS_lstat, loop_path(43, ""), buf);
    got[2] = sys2(SYS_stat, loop_path(30, ""), buf);
    /* LOOP_TOP/up is a link to LOOP_DEEP/inner: `..` leaves the target. */
    got[3] = sys2(SYS_stat, loop_path(30, "/up/../marker"), buf);
    got[4] = sys2(SYS_stat, loop_path(30, "/marker"), buf);
    /* 4095 bytes and the NUL name `/`; 4096 bytes without one, nothing. */
    long_path[0] = '/';
    for (int i = 1; i < 4095; i += 2) {
        long_path[i] = '.';
        long_path[i + 1] = '/';
    }
    long_path[4095] = 0;
    got[5] = sys2(SYS_stat, long_path, buf);
    for (int i = 0; i < 4096; i++) long_path[i] = 'a';
    long_path[4096] = 0;
    got[6] = sys2(SYS_stat, long_path, buf);
    for (int i = 0; i < 7; i++) {
        if (got[i] != want[i]) {
            return i + 1;
        }
    }
    return 0;
}

#define SHORT_TOP "/tmp/s"
#define SHORT_DEPTH 92 /* SHORT_TOP's two names and these: 94 lookups in 190 bytes */
#define WALK_ROUNDS 5

/* `d/..` to PATH_MAX, in long_path: 23 links, two lookups each, so that the
   path is past lx's guest path even with its `..`s folded, then `/d/..`
   (one lookup each) to 4095 bytes, some 780 lookups. It names LOOP_TOP. */
static void path_max_path(void) {
    char *at = long_path;
    loop_path(23, "");
    while (*at) at++;
    while (at + 5 < long_path + 4095) {
        for (const char *s = "/d/.."; *s; s++) *at++ = *s;
    }
    *at = 0;
}

/* The slowest short walk: SHORT_TOP and SHORT_DEPTH directories `a`, each
   in the last, one lookup per name. */
static char short_path[192];
static void short_walk_path(void) {
    char *at = short_path;
    for (const char *s = SHORT_TOP; *s; s++) *at++ = *s;
    for (int i = 0; i < SHORT_DEPTH; i++) {
        *at++ = '/';
        *at++ = 'a';
    }
    *at = 0;
}

/* Make (`make` 1) or remove (0) SHORT_TOP and its SHORT_DEPTH `a`s, each
   directory the path up to one of its slashes. */
static void short_tree(int make) {
    int top = sizeof(SHORT_TOP) - 1;
    short_walk_path();
    for (int i = 0; i <= SHORT_DEPTH; i++) {
        int depth = make ? i : SHORT_DEPTH - i;
        char *cut = short_path + top + 2 * depth;
        char keep = *cut;
        *cut = 0;
        if (make) {
            sys2(SYS_mkdir, short_path, 0755);
        } else {
            sys1(SYS_rmdir, short_path);
        }
        *cut = keep;
    }
}

static i64 elapsed_us(const u64 *start, const u64 *end) {
    return (i64)(end[0] - start[0]) * 1000000 + (i64)(end[1] / 1000) - (i64)(start[1] / 1000);
}

/* How long stat of `path` takes, in us; -1 when it fails. */
static i64 timed_stat(const char *path) {
    u64 start[2], end[2];
    sys2(SYS_clock_gettime, 1, start);
    i64 r = sys2(SYS_stat, path, buf);
    sys2(SYS_clock_gettime, 1, end);
    return r == 0 ? elapsed_us(start, end) : -1;
}

static void sort_us(i64 *v, int n) {
    for (int i = 1; i < n; i++) {
        for (int j = i; j > 0 && v[j - 1] > v[j]; j--) {
            i64 t = v[j];
            v[j] = v[j - 1];
            v[j - 1] = t;
        }
    }
}

/* The slowest short and long walks, as nobody, timed in turn WALK_ROUNDS
   times so host load falls on both alike; prints each median. The exit
   status is 0 when every stat named its directory. */
static int worst_walks(void) {
    i64 shorts[WALK_ROUNDS], longs[WALK_ROUNDS];
    short_walk_path();
    path_max_path();
    for (int i = 0; i < WALK_ROUNDS; i++) {
        shorts[i] = timed_stat(short_path);
        longs[i] = timed_stat(long_path);
        if (shorts[i] < 0 || longs[i] < 0) {
            return 1;
        }
    }
    sort_us(shorts, WALK_ROUNDS);
    sort_us(longs, WALK_ROUNDS);
    out("c6: short paths: worst walk took ");
    out_num(shorts[WALK_ROUNDS / 2]);
    out(" us\n");
    out("c6: long paths: worst walk took ");
    out_num(longs[WALK_ROUNDS / 2]);
    out(" us\n");
    return 0;
}

/* `d/..` to PATH_MAX names LOOP_TOP, as on Linux. The exit status is 0
   when it does. */
static int path_max_walk(void) {
    u64 top[18];
    if (sys2(SYS_stat, LOOP_TOP, top)) return 1;
    path_max_path();
    u64 *st = (u64 *)buf;
    if (sys2(SYS_stat, long_path, buf)) return 2;
    return st[1] == top[1] ? 0 : 3;
}

/* A path longer than lx keeps is walked, its links and `..`s as Linux
   takes them: LTP's loop of 43 links is ELOOP, for root and for nobody.
   Root's pass runs it, as root makes the tree and forks nobody. */
static void test_long_paths(void) {
    i64 uid = sys0(SYS_getuid);
    check("long paths: run as root", uid == 0, uid);
    if (uid != 0) {
        return;
    }
    sys2(SYS_mkdir, LOOP_TOP, 0777);
    sys2(SYS_symlink, ".." LOOP_NAME, LOOP_TOP LOOP_NAME);
    sys2(SYS_mkdir, LOOP_DEEP, 0777);
    sys2(SYS_mkdir, LOOP_DEEP "/inner", 0777);
    sys1(SYS_close, sys3(SYS_open, LOOP_DEEP "/marker", 0102, 0644));
    sys2(SYS_symlink, LOOP_DEEP "/inner", LOOP_TOP "/up");
    int wrong = long_path_answers();
    check("long paths: root", wrong == 0, wrong);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_setuid, 65534);
        sys1(SYS_exit, long_path_answers());
    }
    int status = status_of(child);
    check("long paths: nobody", status == 0, status);
    sys2(SYS_mkdir, LOOP_TOP "/d", 0777);
    short_tree(1);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_setuid, 65534);
        sys1(SYS_exit, worst_walks());
    }
    status = status_of(child);
    check("long paths: the slowest walks name their directories", status == 0, status);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_setuid, 65534);
        sys1(SYS_exit, path_max_walk());
    }
    status = status_of(child);
    check("long paths: `d/../` to PATH_MAX names its directory", status == 0, status);
    short_tree(0);
    sys1(SYS_rmdir, LOOP_TOP "/d");
    sys1(SYS_unlink, LOOP_TOP "/up");
    sys1(SYS_unlink, LOOP_TOP LOOP_NAME);
    sys1(SYS_rmdir, LOOP_TOP);
    sys1(SYS_unlink, LOOP_DEEP "/marker");
    sys1(SYS_rmdir, LOOP_DEEP "/inner");
    sys1(SYS_rmdir, LOOP_DEEP);
}

/* mkdir keeps the sticky bit, which the umask never takes. */
static void test_sticky_mkdir(void) {
    const char *dir = "/tmp/c6-sticky";
    i64 old = sys1(SYS_umask, 022);
    i64 r = sys2(SYS_mkdir, dir, 01777);
    u64 st[18];
    i64 got = r == 0 ? sys2(SYS_stat, dir, st) : r;
    i64 mode = got == 0 ? (i64)(st[3] & 07777) : got;
    check("mkdir 01777 under umask 022 is 01755", mode == 01755, mode);
    sys1(SYS_rmdir, dir);
    sys1(SYS_umask, old);
}

#define SYS_chown 92
#define SYS_setgid 106
#define FCHMOD_DIR "/tmp/c6-fchmod"
#define FCHMOD_MOVED "/tmp/c6-fchmod-moved"
#define FCHMOD_FILE "/tmp/c6-fchmod-file"
/* /home is the storage pool in lx/calls' machine; /tmp is Harland's RAM
   tree. A moved directory is found differently in each. */
#define FCHMOD_POOL_DIR "/home/c6-fchmod"
#define FCHMOD_POOL_MOVED "/home/c6-fchmod-moved"
#define FCHMOD_GROUP 12346          /* a group nobody is not in */


/* The set-id, sticky and access bits of the file `fd` has open, or the
   errno. */
static i64 fd_mode(i64 fd) {
    u64 st[18];
    i64 r = sys2(SYS_fstat, fd, st);
    return r < 0 ? r : (i64)(st[3] & 07777);
}

static i64 path_mode(const char *path) {
    u64 st[18];
    i64 r = sys2(SYS_stat, path, st);
    return r < 0 ? r : (i64)(st[3] & 07777);
}

/* nobody, owning a directory of a group it is not in: fchmod to 043777
   (S_IFDIR with 03777, as fchmod05 asks) keeps all but set-group-ID, and
   fstat says so. */
static int fchmod_unprivileged(void) {
    sys2(SYS_setgroups, 0, 0);
    sys1(SYS_setgid, 65534);
    sys1(SYS_setuid, 65534);
    i64 fd = sys3(SYS_open, FCHMOD_DIR, 0200000, 0);
    i64 want[] = {0, 01777};
    i64 got[2];
    got[0] = sys2(SYS_fchmod, fd, 043777);
    got[1] = fd_mode(fd);
    sys1(SYS_close, fd);
    return first_wrong("fchmod by nobody", got, want, 2);
}

/* fchmod of a directory fd sets the directory's mode, and fstat of the fd
   shows it (fchmod04). */
static void test_fchmod_dir(void) {
    i64 old = sys1(SYS_umask, 022);
    sys2(SYS_mkdir, FCHMOD_DIR, 0755);
    i64 fd = sys3(SYS_open, FCHMOD_DIR, 0200000, 0);
    i64 want[] = {0, 01777};
    i64 got[2];
    got[0] = sys2(SYS_fchmod, fd, 01777);
    got[1] = fd_mode(fd);
    sys1(SYS_close, fd);
    int wrong = first_wrong("fchmod of a directory fd", got, want, 2);
    check("fchmod of a directory fd: fstat agrees", wrong == 0, wrong);
    sys1(SYS_rmdir, FCHMOD_DIR);
    sys1(SYS_umask, old);
}

/* Moved, a directory is still the one its fd changes: a new directory at
   its old name is left alone. */
static void test_fchmod_moved_dir(const char *dir, const char *moved, const char *name) {
    i64 old = sys1(SYS_umask, 022);
    sys2(SYS_mkdir, dir, 0755);
    i64 fd = sys3(SYS_open, dir, 0200000, 0);
    i64 want[] = {0, 0, 0, 0700, 0755, 0700};
    i64 got[6];
    got[0] = sys2(SYS_rename, dir, moved);
    got[1] = sys2(SYS_mkdir, dir, 0755);
    got[2] = sys2(SYS_fchmod, fd, 0700);
    got[3] = path_mode(moved);
    got[4] = path_mode(dir);
    got[5] = fd_mode(fd);
    sys1(SYS_close, fd);
    int wrong = first_wrong(name, got, want, 6);
    check(name, wrong == 0, wrong);
    sys1(SYS_rmdir, moved);
    sys1(SYS_rmdir, dir);
    sys1(SYS_umask, old);
}

/* A file made inside a directory after its open leaves it the fd's. */
static void test_fchmod_dir_after_create(void) {
    i64 old = sys1(SYS_umask, 022);
    sys2(SYS_mkdir, FCHMOD_DIR, 0755);
    i64 fd = sys3(SYS_open, FCHMOD_DIR, 0200000, 0);
    sys1(SYS_close, sys3(SYS_open, FCHMOD_DIR "/x", 0101, 0644));
    i64 want[] = {0, 0700, 0700};
    i64 got[3];
    got[0] = sys2(SYS_fchmod, fd, 0700);
    got[1] = path_mode(FCHMOD_DIR);
    got[2] = fd_mode(fd);
    sys1(SYS_close, fd);
    int wrong = first_wrong("fchmod after a create inside", got, want, 3);
    check("fchmod of a directory fd after a create inside it", wrong == 0, wrong);
    sys1(SYS_unlink, FCHMOD_DIR "/x");
    sys1(SYS_rmdir, FCHMOD_DIR);
    sys1(SYS_umask, old);
}

/* A write through another fd leaves the file the fd's. */
static void test_fchmod_file_after_another_write(void) {
    i64 old = sys1(SYS_umask, 022);
    i64 fd = sys3(SYS_open, FCHMOD_FILE, 0102, 0644);
    i64 other = sys2(SYS_open, FCHMOD_FILE, 01);
    i64 want[] = {1, 0, 0, 0600, 0600};
    i64 got[5];
    got[0] = sys3(SYS_write, other, "x", 1);
    got[1] = sys1(SYS_close, other);
    got[2] = sys2(SYS_fchmod, fd, 0600);
    got[3] = path_mode(FCHMOD_FILE);
    got[4] = fd_mode(fd);
    sys1(SYS_close, fd);
    int wrong = first_wrong("fchmod after another fd's write", got, want, 5);
    check("fchmod of a file fd after a write through another fd", wrong == 0, wrong);
    sys1(SYS_unlink, FCHMOD_FILE);
    sys1(SYS_umask, old);
}

/* nobody's directory in a group it is not in (fchmod05): root's row. */
static void test_fchmod_group(void) {
    sys2(SYS_mkdir, FCHMOD_DIR, 0755);
    sys3(SYS_chown, FCHMOD_DIR, 65534, FCHMOD_GROUP);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, fchmod_unprivileged());
    }
    int status = status_of(child);
    check("fchmod of a directory: nobody outside its group can't set set-group-ID", status == 0, status);
    sys1(SYS_rmdir, FCHMOD_DIR);
}

/* RLIMIT_FSIZE in a child: growing a file past it is EFBIG, with SIGXFSZ
   (ignored here); shrinking one already past it is not. The index of the
   first wrong answer as its exit status. */
static int file_size_answers(const char *file) {
    struct ksigaction ignore = {1, SA_RESTORER, (u64)c6_restore, 0};
    sys4(SYS_rt_sigaction, SIGXFSZ, &ignore, 0, 8);
    i64 fd = sys3(SYS_open, file, 0102, 0644);
    sys2(SYS_ftruncate, fd, 16384);
    u64 lim[2] = {8192, 8192};
    i64 want[] = {0, -EFBIG, -EFBIG, 0, 0, 0};
    i64 got[6];
    got[0] = sys4(SYS_prlimit64, 0, RLIMIT_FSIZE, lim, 0);
    got[1] = sys2(SYS_truncate, file, 32768);
    got[2] = sys2(SYS_ftruncate, fd, 32768);
    got[3] = sys2(SYS_ftruncate, fd, 12288);
    got[4] = sys2(SYS_truncate, file, 4096);
    got[5] = sys2(SYS_ftruncate, fd, 8192);
    sys1(SYS_close, fd);
    for (int i = 0; i < 6; i++) {
        if (got[i] != want[i]) {
            return i + 1;
        }
    }
    return 0;
}

#define SYS_fallocate 285

/* Growth past RLIMIT_FSIZE through a descriptor not open for writing:
   Linux refuses the descriptor first, ftruncate EINVAL and fallocate EBADF,
   and sends no SIGXFSZ, which here keeps its default action and would end
   the child. The index of the first wrong answer as its exit status. */
static int read_only_growth_answers(const char *file) {
    i64 fd = sys3(SYS_open, file, 0, 0);
    u64 lim[2] = {8192, 8192};
    sys4(SYS_prlimit64, 0, RLIMIT_FSIZE, lim, 0);
    i64 want[] = {-EINVAL, -EBADF};
    i64 got[2];
    got[0] = sys2(SYS_ftruncate, fd, 32768);
    got[1] = sys4(SYS_fallocate, fd, 0, 0, 32768);
    sys1(SYS_close, fd);
    for (int i = 0; i < 2; i++) {
        if (got[i] != want[i]) {
            return i + 1;
        }
    }
    return 0;
}

static void test_file_size_limit(void) {
    const char *file = "/tmp/c6-fsize";
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, file_size_answers(file));
    }
    int status = status_of(child);
    check("RLIMIT_FSIZE stops truncate growing a file", status == 0, status);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, read_only_growth_answers(file));
    }
    status = status_of(child);
    check("RLIMIT_FSIZE: a read-only fd is refused before SIGXFSZ", status == 0, status);
    sys1(SYS_unlink, file);
}

#define SYS_writev 20
#define SYS_sendfile 40
#define SYS_pwritev 296
#define O_APPEND_ 02000

static volatile int xfsz_count;

static void on_xfsz(int sig) {
    (void)sig;
    xfsz_count++;
}

/* RLIMIT_FSIZE on writes, in a child with the limit at 8192 and a handler
   counting SIGXFSZ: a write that starts below the limit is cut to end at
   it, one that starts at or past it is EFBIG with SIGXFSZ, and an empty
   one is 0 wherever it starts. sendfile writes a chunk at a time, so one
   that is cut also tries the next chunk at the limit and sends SIGXFSZ:
   six signals in all. `src` holds 4096 bytes. Only one descriptor is open
   for writing at a time: under lx a second open does not see the first's
   writes until it closes (cause 2 of #7312). Each wrong answer is printed
   with its index; the first one's index plus one is the exit status. */
static int write_size_answers(const char *file, const char *src) {
    set_handler(SIGXFSZ, (u64)on_xfsz, 0);
    i64 fd = sys3(SYS_open, file, 01102, 0644);
    i64 in = sys3(SYS_open, src, 0, 0);
    u64 lim[2] = {8192, 8192};
    sys4(SYS_prlimit64, 0, RLIMIT_FSIZE, lim, 0);
    struct iovec64 two[2] = {{buf, 3000}, {buf, 3000}};
    struct iovec64 pair[2] = {{buf, 1000}, {buf, 1000}};
    i64 want[] = {2048, -EFBIG, -EFBIG, 0, 192, -EFBIG, 4192, 1192, 0, 192, -EFBIG,
                  1192, -EFBIG, 0, 6};
    i64 got[15];
    got[0] = sys4(SYS_pwrite64, fd, buf, 4096, 6144);
    got[1] = sys4(SYS_pwrite64, fd, buf, 10, 8192);
    got[2] = sys4(SYS_pwrite64, fd, buf, 10, 9000);
    got[3] = sys4(SYS_pwrite64, fd, buf, 0, 9000);
    sys3(SYS_lseek, fd, 8000, 0);
    got[4] = sys3(SYS_write, fd, buf, 4096);
    got[5] = sys3(SYS_write, fd, buf, 1);
    sys3(SYS_lseek, fd, 4000, 0);
    got[6] = sys3(SYS_writev, fd, two, 2);
    got[7] = sys6(SYS_pwritev, fd, (i64)pair, 2, 7000, 0, 0);
    got[8] = sys2(SYS_ftruncate, fd, 8000);
    sys1(SYS_close, fd);
    i64 app = sys3(SYS_open, file, 01 | O_APPEND_, 0);
    got[9] = sys3(SYS_write, app, buf, 4096);
    got[10] = sys3(SYS_write, app, buf, 1);
    sys1(SYS_close, app);
    fd = sys3(SYS_open, file, 02, 0);
    sys3(SYS_lseek, fd, 7000, 0);
    got[11] = sys4(SYS_sendfile, fd, in, 0, 4096);
    got[12] = sys4(SYS_sendfile, fd, in, 0, 4096);
    struct stat64 st;
    got[13] = sys2(SYS_fstat, fd, &st) == 0 && st.size == 8192 ? 0 : 1;
    got[14] = xfsz_count;
    sys1(SYS_close, in);
    sys1(SYS_close, fd);
    return first_wrong("write size", got, want, 15);
}

/* A sendfile of `src`'s 4096 bytes from 7000 in `file`, with the limit at
   8192 and SIGXFSZ at its default action: the write is cut at the limit and
   the signal ends the process once the bytes are in the file. */
static void cut_sendfile(const char *file, const char *src) {
    i64 fd = sys3(SYS_open, file, 01102, 0644);
    i64 in = sys3(SYS_open, src, 0, 0);
    u64 lim[2] = {8192, 8192};
    sys4(SYS_prlimit64, 0, RLIMIT_FSIZE, lim, 0);
    sys3(SYS_lseek, fd, 7000, 0);
    sys4(SYS_sendfile, fd, in, 0, 4096);
}

static void test_write_size_limit(void) {
    const char *file = "/tmp/c6-wsize";
    const char *src = "/tmp/c6-wsrc";
    i64 fd = sys3(SYS_open, src, 01102, 0644);
    sys3(SYS_write, fd, buf, 4096);
    sys1(SYS_close, fd);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, write_size_answers(file, src));
    }
    int status = status_of(child);
    check("RLIMIT_FSIZE cuts writes at the limit and refuses them past it", status == 0, status);
    sys1(SYS_unlink, file);
    child = sys0(SYS_fork);
    if (child == 0) {
        cut_sendfile(file, src);
        sys1(SYS_exit, 0);
    }
    status = status_of(child);
    check("RLIMIT_FSIZE: SIGXFSZ ends a cut sendfile", (status & 0x7f) == SIGXFSZ, status);
    fd = sys3(SYS_open, file, 0, 0);
    struct stat64 st;
    int size_ok = sys2(SYS_fstat, fd, &st) == 0 && st.size == 8192;
    sys1(SYS_close, fd);
    check("RLIMIT_FSIZE: the cut bytes land first", size_ok, (int)st.size);
    fd = sys3(SYS_open, file, 01, 0);
    i64 wrote = sys4(SYS_pwrite64, fd, buf, 16, 0);
    sys1(SYS_close, fd);
    check("RLIMIT_FSIZE: the file takes writes after the kill", wrote == 16, (int)wrote);
    sys1(SYS_unlink, file);
    sys1(SYS_unlink, src);
}

#define O_PATH_ 010000000
#define SYS_fstatfs 138
#define SYS_openat 257
#define SYS_fchown 93
#define SYS_flock 73
#define SYS_fdatasync 75
#define F_DUPFD_ 0
#define F_SETFL_ 4
#define F_GETFD_ 1
#define F_SETFD_ 2
#define F_GETFL_ 3

/* An O_PATH descriptor names a file without opening it for anything: the
   calls that read, write or change the file refuse it with EBADF, ahead
   of their own checks (a bad buffer, a negative length), and so does a
   dup of it. The index of the first wrong answer, or 0. */
static int path_fd_refusals(i64 fd, i64 dir) {
    struct iovec64 one = {buf, 8};
    char names[64];
    i64 want = -EBADF;
    i64 dup = sys1(SYS_dup, fd);
    i64 got[] = {
        sys3(SYS_read, fd, buf, 8),
        sys3(SYS_read, fd, 0, 8),
        sys3(SYS_write, fd, buf, 8),
        sys4(SYS_pread64, fd, buf, 8, 0),
        sys4(SYS_pwrite64, fd, buf, 8, 0),
        sys3(SYS_readv, fd, &one, 1),
        sys3(SYS_writev, fd, &one, 1),
        sys4(SYS_fgetxattr, fd, "user.c6", buf, 64),
        sys3(SYS_flistxattr, fd, names, sizeof names),
        sys2(SYS_fchmod, fd, 0600),
        sys3(SYS_fchown, fd, -1, -1),
        sys1(SYS_fsync, fd),
        sys2(SYS_ftruncate, fd, 0),
        sys3(SYS_getdents64, dir, buf, sizeof buf),
        sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_PRIVATE, fd, 0),
        sys3(SYS_lseek, fd, 0, 0),
        sys4(SYS_fallocate, fd, 0, 0, 4096),
        sys2(SYS_flock, fd, 2),
        sys1(SYS_fdatasync, fd),
        sys4(SYS_fadvise64, fd, 0, 0, 0),
        sys3(SYS_ioctl, fd, FIONBIO, (i64)names),
        sys6(SYS_pwritev, fd, (i64)&one, 1, 0, 0, 0),
        sys4(SYS_sendfile, 1, fd, 0, 8),
        sys3(SYS_fcntl, fd, F_SETFL_, 0),
        sys3(SYS_read, dup, buf, 8),
    };
    sys1(SYS_close, dup);
    for (int i = 0; i < (int)(sizeof got / sizeof got[0]); i++) {
        if (got[i] != want) {
            return i + 1;
        }
    }
    return 0;
}

/* What still works on an O_PATH descriptor: fstat, fstatfs, the
   descriptor flags, F_GETFL (which reports O_PATH), dup, close, fchdir
   to a directory and use as the directory of an *at call. The index of
   the first wrong answer, or 0. */
static int path_fd_uses(i64 fd, i64 dir) {
    struct stat64 st;
    char fs[120];
    i64 dup = sys1(SYS_dup, fd);
    i64 above = sys3(SYS_fcntl, fd, F_DUPFD_, 20);
    i64 inner = sys4(SYS_openat, dir, "f", 0, 0);
    i64 flags = sys2(SYS_fcntl, fd, F_GETFL_);
    i64 got[] = {
        sys2(SYS_fstat, fd, &st) == 0 && st.size == 6 ? 0 : 1,
        sys2(SYS_fstatfs, fd, fs),
        sys3(SYS_fcntl, fd, F_SETFD_, 1),
        sys2(SYS_fcntl, fd, F_GETFD_) == 1 ? 0 : 1,
        flags >= 0 && (flags & O_PATH_) != 0 ? 0 : 1,
        dup >= 0 ? 0 : 1,
        sys1(SYS_close, dup),
        above >= 20 ? sys1(SYS_close, above) : 1,
        inner >= 0 && sys3(SYS_read, inner, buf, 8) == 6 ? 0 : 1,
        sys1(SYS_fchdir, dir),
    };
    sys1(SYS_chdir, "/");
    sys1(SYS_close, inner);
    for (int i = 0; i < (int)(sizeof got / sizeof got[0]); i++) {
        if (got[i] != 0) {
            return i + 1;
        }
    }
    return 0;
}

static void test_path_fds(void) {
    const char *dir_name = "/tmp/c6-opath";
    const char *file = "/tmp/c6-opath/f";
    sys2(SYS_mkdir, dir_name, 0755);
    i64 w = sys3(SYS_open, file, 01102, 0644);
    sys3(SYS_write, w, "opath\n", 6);
    sys1(SYS_close, w);
    i64 fd = sys3(SYS_open, file, O_PATH_, 0);
    i64 dir = sys3(SYS_open, dir_name, O_PATH_, 0);
    check("O_PATH opens a file and a directory", fd >= 0 && dir >= 0, fd < 0 ? fd : dir);
    int wrong = path_fd_refusals(fd, dir);
    check("O_PATH: read, write, xattrs, fchmod, mmap, lseek and the rest are EBADF", wrong == 0, wrong);
    wrong = path_fd_uses(fd, dir);
    check("O_PATH: fstat, fcntl, dup, fchdir and *at still work", wrong == 0, wrong);
    sys1(SYS_close, dir);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, file);
    sys1(SYS_rmdir, dir_name);
}

#define SYS_preadv2 327
#define EISDIR 21
#define EPIPE 32
#define ENOEXEC 8
#define SIGPIPE 13
#define O_DIRECTORY_ 0200000
#define F_GETLK_ 5
#define F_SETLK_ 6
#define IOV_MAX_ 1024
/* An address past the top of user space: no iovec may name it. */
#define KERNEL_HALF ((void *)-4096L)

/* What readv, writev, preadv, pwritev and their 2 forms refuse before they
   move a byte, as Linux does: a count past IOV_MAX or below zero, an
   iov_len above SSIZE_MAX (EINVAL, wherever it is in the array, ahead of
   any EFAULT), a segment past the top of user space (EFAULT), a negative
   offset (EINVAL; only the 2 forms take -1, as "the current position"),
   a descriptor that is not open for the direction (EBADF), a directory
   (EISDIR) and a pipe given an offset (ESPIPE). `fd` is open for reading
   and writing on a file of 4096 bytes. */
static int iovec_answers(i64 fd, i64 dir, i64 rd, i64 wr) {
    struct iovec64 one = {buf, 8};
    struct iovec64 huge = {buf, (u64)-1};
    struct iovec64 huge_second[2] = {{buf, 8}, {buf, (u64)-1}};
    struct iovec64 high = {KERNEL_HALF, 8};
    struct iovec64 high_then_huge[2] = {{KERNEL_HALF, 8}, {buf, (u64)-1}};
    struct iovec64 null_base = {0, 8};
    struct iovec64 empty_tail[3] = {{buf, 8}, {0, 0}, {0, 0}};
    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    i64 want[] = {-EINVAL, -EINVAL, -EINVAL, -EINVAL, 0, -EINVAL, -EINVAL, 8,
                  -EINVAL, -EFAULT, -EINVAL, -EFAULT, 8, -EISDIR, -EBADF,
                  -EBADF, -EBADF, -ESPIPE, -ESPIPE};
    i64 got[19];
    got[0] = sys3(SYS_readv, fd, &huge, 1);
    got[1] = sys3(SYS_writev, fd, huge_second, 2);
    got[2] = sys3(SYS_readv, fd, &one, -1);
    got[3] = sys3(SYS_writev, fd, &one, IOV_MAX_ + 1);
    got[4] = sys3(SYS_writev, fd, &one, 0);
    got[5] = sys5(SYS_preadv, fd, &one, 1, -1, 0);
    got[6] = sys5(SYS_pwritev, fd, &one, 1, -1, 0);
    sys3(SYS_lseek, fd, 0, 0);
    got[7] = sys6(SYS_preadv2, fd, (i64)&one, 1, -1, 0, 0);
    got[8] = sys6(SYS_pwritev2, fd, (i64)&one, 1, -2, 0, 0);
    got[9] = sys3(SYS_readv, fd, &high, 1);
    got[10] = sys3(SYS_writev, fd, high_then_huge, 2);
    sys3(SYS_lseek, fd, 0, 0);
    got[11] = sys3(SYS_readv, fd, &null_base, 1);
    got[12] = sys3(SYS_writev, fd, empty_tail, 3);
    got[13] = sys3(SYS_readv, dir, &one, 1);
    got[14] = sys3(SYS_writev, -1, &one, 1);
    got[15] = sys5(SYS_preadv, wr, &one, 1, 0, 0);
    got[16] = sys5(SYS_pwritev, rd, &one, 1, 0, 0);
    got[17] = sys5(SYS_preadv, ends[0], &one, 1, 0, 0);
    got[18] = sys5(SYS_pwritev, ends[1], &one, 1, 0, 0);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    return first_wrong("iovec", got, want, 19);
}

/* writev to a pipe whose reader has gone is EPIPE, with SIGPIPE (ignored
   here). The answer as the exit status: 0 for EPIPE. */
static int closed_pipe_writev(void) {
    struct ksigaction ignore = {1, SA_RESTORER, (u64)c6_restore, 0};
    sys4(SYS_rt_sigaction, SIGPIPE, &ignore, 0, 8);
    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    sys1(SYS_close, ends[0]);
    struct iovec64 one = {buf, 8};
    i64 r = sys3(SYS_writev, ends[1], &one, 1);
    return r == -EPIPE ? 0 : 1;
}

static void test_iovec_checks(void) {
    const char *file = "/tmp/c6-iov";
    const char *dir_name = "/tmp/c6-iov-dir";
    i64 fd = sys3(SYS_open, file, 01102, 0644);
    for (int i = 0; i < 4096; i += 8) {
        sys3(SYS_write, fd, "iovecs..", 8);
    }
    sys2(SYS_mkdir, dir_name, 0755);
    i64 dir = sys3(SYS_open, dir_name, O_DIRECTORY_, 0);
    i64 rd = sys3(SYS_open, file, 0, 0);
    i64 wr = sys3(SYS_open, file, 01, 0);
    int wrong = iovec_answers(fd, dir, rd, wr);
    check("iovec counts, lengths, offsets and segments refused as on Linux", wrong == 0, wrong);
    sys1(SYS_close, wr);
    sys1(SYS_close, rd);
    sys1(SYS_close, dir);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, file);
    sys1(SYS_rmdir, dir_name);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, closed_pipe_writev());
    }
    int status = -1;
    sys4(SYS_wait4, child, &status, 0, 0);
    check("writev to a pipe with no reader is EPIPE", status == 0, status);
}

struct flock64 {
    short type;
    short whence;
    i64 start;
    i64 len;
    int pid;
};

/* The record-lock calls read their struct flock before they look at the
   descriptor's file: a bad pointer is EFAULT even on standard output, and
   an l_whence that names no base is EINVAL. An unknown command is EINVAL
   and a bad descriptor EBADF. `fd` is open for writing on a file. */
static int lock_argument_answers(i64 fd) {
    struct flock64 bad_whence = {1, -1, 0, 0, 0};
    i64 want[] = {-EFAULT, -EFAULT, -EINVAL, -EINVAL, -EINVAL, -EBADF};
    i64 got[6];
    got[0] = sys3(SYS_fcntl, 1, F_SETLK_, 0);
    got[1] = sys3(SYS_fcntl, fd, F_SETLK_, 0);
    got[2] = sys3(SYS_fcntl, 1, F_SETLK_, &bad_whence);
    got[3] = sys3(SYS_fcntl, fd, F_SETLK_, &bad_whence);
    got[4] = sys3(SYS_fcntl, 1, 999, &bad_whence);
    got[5] = sys3(SYS_fcntl, -1, F_GETLK_, &bad_whence);
    return first_wrong("lock arguments", got, want, 6);
}

static void test_lock_arguments(void) {
    const char *file = "/tmp/c6-lockargs";
    i64 fd = sys3(SYS_open, file, 01102, 0644);
    int wrong = lock_argument_answers(fd);
    check("record-lock arguments refused as on Linux", wrong == 0, wrong);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, file);
}

#define LOCK_SH_ 1
#define LOCK_EX_ 2
#define LOCK_NB_ 4
#define LOCK_UN_ 8
#define SYS_setitimer 38
#define SIGALRM_ 14

/* A flock belongs to an open file (flock03, flock04): a dup or a forked
   child holds the parent's lock and may lock again, another open of the
   file conflicts with it even in the same process, and the lock goes with
   the last descriptor of the open file. */
static int flock_open_answers(const char *file) {
    i64 a = sys3(SYS_open, file, 0102, 0600);
    i64 d = sys1(SYS_dup, a);
    i64 b = sys3(SYS_open, file, 02, 0);
    i64 want[] = {0, 0, -EAGAIN, -EAGAIN, 0, -EAGAIN, 0, -EINVAL, 0};
    i64 got[9];
    got[0] = sys2(SYS_flock, a, LOCK_EX_ | LOCK_NB_);
    got[1] = sys2(SYS_flock, d, LOCK_EX_ | LOCK_NB_);
    got[2] = sys2(SYS_flock, b, LOCK_EX_ | LOCK_NB_);
    got[3] = sys2(SYS_flock, b, LOCK_SH_ | LOCK_NB_);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 own = sys3(SYS_open, file, 02, 0);
        int shares = sys2(SYS_flock, a, LOCK_EX_ | LOCK_NB_) == 0;
        int refused = sys2(SYS_flock, own, LOCK_EX_ | LOCK_NB_) == -EAGAIN;
        sys1(SYS_exit, (shares ? 0 : 1) | (refused ? 0 : 2));
    }
    got[4] = (status_of(child) >> 8) & 0xff;
    sys1(SYS_close, a);
    got[5] = sys2(SYS_flock, b, LOCK_EX_ | LOCK_NB_);
    sys1(SYS_close, d);
    got[6] = sys2(SYS_flock, b, LOCK_EX_ | LOCK_NB_);
    got[7] = sys2(SYS_flock, b, 16);
    got[8] = sys2(SYS_flock, b, LOCK_UN_);
    sys1(SYS_close, b);
    return first_wrong("flock open files", got, want, 9);
}

static void test_flock_open_files(void) {
    const char *file = "/tmp/c6-flock";
    int wrong = flock_open_answers(file);
    check("flock belongs to the open file", wrong == 0, wrong);
    sys1(SYS_unlink, file);
}

struct timeval64 {
    i64 sec;
    i64 usec;
};

struct itimerval64 {
    struct timeval64 interval;
    struct timeval64 value;
};

static volatile int flock_alarms;
static volatile i64 flock_go_fd;

static void on_flock_alarm(int sig) {
    (void)sig;
    flock_alarms++;
}

/* The handler lets the holder go, so the flock it interrupted is granted
   once it runs again. */
static void on_flock_alarm_release(int sig) {
    (void)sig;
    flock_alarms++;
    sys3(SYS_write, flock_go_fd, "g", 1);
}

/* A child that holds an exclusive flock on `file` through its own open
   until a byte arrives on go[1]. Its pid, once it holds the lock. */
static i64 flock_holder(const char *file, int *go) {
    int ready[2] = {-1, -1};
    sys1(SYS_pipe, ready);
    sys1(SYS_pipe, go);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 fd = sys3(SYS_open, file, 02, 0);
        char ok = sys2(SYS_flock, fd, LOCK_EX_ | LOCK_NB_) == 0 ? 'y' : 'n';
        sys3(SYS_write, ready[1], &ok, 1);
        char c;
        sys3(SYS_read, go[0], &c, 1);
        sys1(SYS_exit, 0);
    }
    char c = 'n';
    sys3(SYS_read, ready[0], &c, 1);
    sys1(SYS_close, ready[0]);
    sys1(SYS_close, ready[1]);
    return c == 'y' ? child : -1;
}

/* An alarm after 50ms, once. */
static void flock_alarm_soon(void) {
    struct itimerval64 soon = {{0, 0}, {0, 50000}};
    sys3(SYS_setitimer, 0, &soon, 0);
}

/* A blocking flock waits for the holder (flock07): a handler without
   SA_RESTART ends the wait with EINTR; under SA_RESTART the call runs
   again and is granted once the holder exits. */
static int flock_wait_answers(const char *file) {
    i64 fd = sys3(SYS_open, file, 0102, 0600);
    int go[2] = {-1, -1};
    i64 want[] = {1, -EINTR, 1, 0, 0, 1, 0};
    i64 got[7];
    i64 holder = flock_holder(file, go);
    got[0] = holder > 0;
    flock_alarms = 0;
    set_handler(SIGALRM_, (u64)on_flock_alarm, 0);
    flock_alarm_soon();
    got[1] = sys2(SYS_flock, fd, LOCK_EX_);
    got[2] = flock_alarms;
    sys3(SYS_write, go[1], "g", 1);
    got[3] = status_of(holder);
    sys1(SYS_close, go[0]);
    sys1(SYS_close, go[1]);
    holder = flock_holder(file, go);
    flock_go_fd = go[1];
    flock_alarms = 0;
    set_handler(SIGALRM_, (u64)on_flock_alarm_release, SA_RESTART);
    flock_alarm_soon();
    got[4] = sys2(SYS_flock, fd, LOCK_EX_);
    got[5] = flock_alarms;
    got[6] = status_of(holder);
    set_default(SIGALRM_);
    sys1(SYS_close, go[0]);
    sys1(SYS_close, go[1]);
    sys1(SYS_close, fd);
    return first_wrong("flock waits", got, want, 7);
}

static void test_flock_waits(void) {
    const char *file = "/tmp/c6-flock-wait";
    int wrong = flock_wait_answers(file);
    check("blocking flock waits, and a handler ends or restarts it", wrong == 0, wrong);
    sys1(SYS_unlink, file);
}

#define LOCK_ID_FILE "/tmp/c6-lockid"
#define LOCK_ID_MOVED "/tmp/c6-lockid-moved"
#define LOCK_ID_SYM "/tmp/c6-lockid-sym"
#define LOCK_ID_HARD "/tmp/c6-lockid-hard"

/* An exclusive, non-blocking flock through a fresh open of `name`. */
static i64 flock_fresh(const char *name, int creat) {
    i64 fd = sys3(SYS_open, name, creat ? 0102 : 02, 0600);
    if (fd < 0)
        return fd;
    i64 got = sys2(SYS_flock, fd, LOCK_EX_ | LOCK_NB_);
    sys1(SYS_close, fd);
    return got;
}

/* F_SETLK of a whole-file write lock through a fresh open of `name`. */
static i64 setlk_fresh(const char *name, int creat) {
    i64 fd = sys3(SYS_open, name, creat ? 0102 : 02, 0600);
    if (fd < 0)
        return fd;
    struct flock64 whole = {1, 0, 0, 0, 0};
    i64 got = sys3(SYS_fcntl, fd, F_SETLK_, &whole);
    sys1(SYS_close, fd);
    return got;
}

/* A child's F_SETLK of the locked file by each name it now has (bit set
   when granted), then of the new file at its first name (bit set when
   refused). */
static int setlk_identity_child(void) {
    int wrong = 0;
    wrong |= setlk_fresh(LOCK_ID_SYM, 0) != -EAGAIN ? 1 : 0;
    wrong |= setlk_fresh(LOCK_ID_HARD, 0) != -EAGAIN ? 2 : 0;
    wrong |= setlk_fresh(LOCK_ID_MOVED, 0) != -EAGAIN ? 4 : 0;
    wrong |= setlk_fresh(LOCK_ID_FILE, 1) != 0 ? 8 : 0;
    return wrong;
}

/* A lock names the file, not the name it was opened by: a symlink, a
   hard link and the file's name after a rename all reach the locked file
   and conflict; a new file at its old name, after an unlink or a rename,
   is another file and is granted, even in the process holding the lock. */
static int lock_identity_answers(void) {
    i64 want[] = {0, -EAGAIN, -EAGAIN, -EAGAIN, 0, 0, 0, 0};
    i64 got[8];
    i64 held = sys3(SYS_open, LOCK_ID_FILE, 0102, 0600);
    sys2(SYS_symlink, LOCK_ID_FILE, LOCK_ID_SYM);
    sys2(SYS_link, LOCK_ID_FILE, LOCK_ID_HARD);
    got[0] = sys2(SYS_flock, held, LOCK_EX_ | LOCK_NB_);
    got[1] = flock_fresh(LOCK_ID_SYM, 0);
    got[2] = flock_fresh(LOCK_ID_HARD, 0);
    sys2(SYS_rename, LOCK_ID_FILE, LOCK_ID_MOVED);
    got[3] = flock_fresh(LOCK_ID_MOVED, 0);
    got[4] = flock_fresh(LOCK_ID_FILE, 1);
    sys1(SYS_unlink, LOCK_ID_FILE);
    sys1(SYS_unlink, LOCK_ID_SYM);
    sys1(SYS_unlink, LOCK_ID_HARD);
    sys1(SYS_unlink, LOCK_ID_MOVED);
    got[5] = flock_fresh(LOCK_ID_MOVED, 1);
    sys1(SYS_close, held);
    sys1(SYS_unlink, LOCK_ID_MOVED);

    held = sys3(SYS_open, LOCK_ID_FILE, 0102, 0600);
    struct flock64 whole = {1, 0, 0, 0, 0};
    got[6] = sys3(SYS_fcntl, held, F_SETLK_, &whole);
    sys2(SYS_rename, LOCK_ID_FILE, LOCK_ID_MOVED);
    sys2(SYS_symlink, LOCK_ID_MOVED, LOCK_ID_SYM);
    sys2(SYS_link, LOCK_ID_MOVED, LOCK_ID_HARD);
    i64 child = sys0(SYS_fork);
    if (child == 0)
        sys1(SYS_exit, setlk_identity_child());
    got[7] = (status_of(child) >> 8) & 0xff;
    sys1(SYS_close, held);
    sys1(SYS_unlink, LOCK_ID_FILE);
    sys1(SYS_unlink, LOCK_ID_SYM);
    sys1(SYS_unlink, LOCK_ID_HARD);
    sys1(SYS_unlink, LOCK_ID_MOVED);
    return first_wrong("lock identity", got, want, 8);
}

static void test_lock_identity(void) {
    int wrong = lock_identity_answers();
    check("a lock names the file, not the name it was opened by", wrong == 0, wrong);
}

#define RANGES_FILE "/tmp/c6-ranges"
#define F_SETLKW_ 7
#define EDEADLK 35

static i64 set_range(i64 fd, int cmd, int type, i64 start, i64 len) {
    struct flock64 l = {(short)type, 0, start, len, 0};
    return sys3(SYS_fcntl, fd, cmd, &l);
}

/* The lock in the way of a write lock on [start, start + len), as
   type * 10000 + first byte * 100 + length. */
static i64 in_the_way(i64 fd, i64 start, i64 len) {
    struct flock64 l = {1, 0, start, len, 0};
    i64 r = sys3(SYS_fcntl, fd, F_GETLK_, &l);
    return r < 0 ? r : l.type * 10000 + l.start * 100 + l.len;
}

static int ranges_seen(i64 fd) {
    i64 want[] = {10005, 1005, 11510, 2510};
    i64 got[4];
    got[0] = in_the_way(fd, 0, 60);
    got[1] = in_the_way(fd, 10, 60);
    got[2] = in_the_way(fd, 15, 60);
    got[3] = in_the_way(fd, 25, 60);
    return first_wrong("split locks", got, want, 4);
}

/* A process with locks on [0,5) and [15,25) to write, [10,15) and [25,35) to
   read, taken out of order and split from one another: F_GETLK names the
   first in the way by its first byte. */
static void test_lock_ranges(void) {
    i64 fd = sys3(SYS_open, RANGES_FILE, 01102, 0644);
    set_range(fd, F_SETLK_, 0, 10, 25);
    set_range(fd, F_SETLK_, 1, 15, 10);
    set_range(fd, F_SETLK_, 1, 0, 5);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, ranges_seen(fd));
    }
    int status = status_of(child);
    check("F_GETLK names the first lock in the way", status == 0, status);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, RANGES_FILE);
}

/* A child that holds byte `own`, then waits for byte `next`. It says it has
   the first on `ready` and exits with 0 once it has the second. */
static i64 chain_child(i64 fd, i64 own, i64 next, i64 ready) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 r = set_range(fd, F_SETLK_, 1, own, 1);
        sys3(SYS_write, ready, "r", 1);
        if (r == 0) {
            r = set_range(fd, F_SETLKW_, 1, next, 1);
        }
        sys1(SYS_exit, r == 0 ? 0 : 1);
    }
    return child;
}

/* Byte 0 is this process's, and child i holds byte i and waits for the one
   before it. */
static void test_lock_deadlock(void) {
    i64 fd = sys3(SYS_open, RANGES_FILE, 01102, 0644);
    int ready[2] = {-1, -1};
    char c;
    sys1(SYS_pipe, ready);
    set_range(fd, F_SETLK_, 1, 0, 1);
    i64 first = chain_child(fd, 1, 0, ready[1]);
    sys3(SYS_read, ready[0], &c, 1);
    i64 second = chain_child(fd, 2, 1, ready[1]);
    sys3(SYS_read, ready[0], &c, 1);
    sleep_ms(100);
    i64 r = set_range(fd, F_SETLKW_, 1, 1, 1);
    check("F_SETLKW of two processes' locks is EDEADLK", r == -EDEADLK, r);
    r = set_range(fd, F_SETLKW_, 1, 2, 1);
    check("and so it is through a third", r == -EDEADLK, r);
    r = set_range(fd, F_SETLK_, 1, 2, 1);
    check("F_SETLK there is EAGAIN", r == -EAGAIN, r);
    r = set_range(fd, F_SETLKW_, 1, 3, 1);
    check("a free byte is no deadlock", r == 0, r);
    set_range(fd, F_SETLK_, 2, 0, 0);
    int one = status_of(first);
    int two = status_of(second);
    check("each waiter has its lock once the one before lets go", one == 0 && two == 0, one | two);
    r = set_range(fd, F_SETLKW_, 1, 0, 10);
    check("and the last process all of them", r == 0, r);
    sys1(SYS_close, ready[0]);
    sys1(SYS_close, ready[1]);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, RANGES_FILE);
}

/* A file no format takes is ENOEXEC, an empty one included; execve
   returns, so nothing is replaced. */
static void test_exec_no_format(void) {
    const char *empty = "/tmp/c6-exec-empty";
    const char *text = "/tmp/c6-exec-text";
    i64 fd = sys3(SYS_open, empty, 01102, 0755);
    sys1(SYS_close, fd);
    fd = sys3(SYS_open, text, 01102, 0755);
    sys3(SYS_write, fd, "no format\n", 10);
    sys1(SYS_close, fd);
    const char *argv[2] = {empty, 0};
    i64 r = sys3(SYS_execve, empty, argv, 0);
    check("execve of an empty file is ENOEXEC", r == -ENOEXEC, r);
    argv[0] = text;
    r = sys3(SYS_execve, text, argv, 0);
    check("execve of a file in no format is ENOEXEC", r == -ENOEXEC, r);
    sys1(SYS_unlink, empty);
    sys1(SYS_unlink, text);
}

#define SYS_getcwd 79
#define SYS_chown 92
#define SYS_setgid 106
#define O_NOATIME_ 01000000
#define F_SETLEASE_ 1024
#define F_GETLEASE_ 1025
#define FALLOC_FL_KEEP_SIZE_ 1
#define MODE_TOP "/tmp/c6-mode"
#define MODE_SGID MODE_TOP "/sgid"
#define SGID_GROUP 12345            /* a group nobody is not in */

/* The set-id and sticky bits and group of the file at `path`, packed as
   mode | gid << 16 so one answer says both; the errno when it isn't there. */
static i64 mode_and_group(const char *path) {
    u64 st[18];
    i64 r = sys2(SYS_stat, path, st);
    if (r < 0) {
        return r;
    }
    return (i64)(st[3] & 07777) | (i64)((st[4] & 0xffffffff) << 16);
}

/* Create `path` exclusively with `mode`: its mode_and_group. */
static i64 created(const char *path, i64 mode) {
    i64 fd = sys3(SYS_open, path, 0302, mode);
    if (fd < 0) {
        return fd;
    }
    sys1(SYS_close, fd);
    return mode_and_group(path);
}

/* Files nobody creates: set-group-ID kept in its own group, and in a
   set-group-ID directory of another group taken off a program (02777)
   but kept on a file its group can't run (02744). The mode asked for
   decides, before the umask: 02770 under umask 010 loses set-group-ID
   though the umask leaves its group no execute. */
static int creation_unprivileged(void) {
    sys2(SYS_setgroups, 0, 0);
    sys1(SYS_setgid, 65534);
    sys1(SYS_setuid, 65534);
    i64 want[] = {02755 | (65534L << 16), 0755 | ((i64)SGID_GROUP << 16),
                  02744 | ((i64)SGID_GROUP << 16), 0760 | ((i64)SGID_GROUP << 16)};
    i64 got[4];
    got[0] = created(MODE_TOP "/nobody-own", 02777);
    got[1] = created(MODE_SGID "/nobody-program", 02777);
    got[2] = created(MODE_SGID "/nobody-file", 02744);
    sys1(SYS_umask, 010);
    got[3] = created(MODE_SGID "/nobody-masked", 02770);
    return first_wrong("creation bits, nobody", got, want, 4);
}

/* A new file keeps the set-id and sticky bits it asks for, less the umask
   (open01, creat08, open10); in a set-group-ID directory it takes the
   directory's group, and root keeps set-group-ID there. */
static void test_creation_bits(void) {
    i64 old = sys1(SYS_umask, 022);
    sys2(SYS_mkdir, MODE_TOP, 0777);
    sys2(SYS_chmod, MODE_TOP, 0777);
    sys2(SYS_mkdir, MODE_SGID, 0777);
    sys3(SYS_chown, MODE_SGID, 0, SGID_GROUP);
    sys2(SYS_chmod, MODE_SGID, 02777);
    i64 want[] = {01444, 02755, 02755 | ((i64)SGID_GROUP << 16)};
    i64 got[3];
    got[0] = created(MODE_TOP "/sticky", 01444);
    got[1] = created(MODE_TOP "/root-program", 02777);
    got[2] = created(MODE_SGID "/root-program", 02777);
    int wrong = first_wrong("creation bits", got, want, 3);
    check("creation keeps set-id and sticky bits less the umask", wrong == 0, wrong);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, creation_unprivileged());
    }
    int status = status_of(child);
    check("creation: nobody loses set-group-ID only on another group's program", status == 0, status);
    const char *made[] = {MODE_TOP "/sticky", MODE_TOP "/root-program", MODE_TOP "/nobody-own",
                          MODE_SGID "/root-program", MODE_SGID "/nobody-program",
                          MODE_SGID "/nobody-file", MODE_SGID "/nobody-masked"};
    for (int i = 0; i < 7; i++) {
        sys1(SYS_unlink, made[i]);
    }
    sys1(SYS_rmdir, MODE_SGID);
    sys1(SYS_rmdir, MODE_TOP);
    sys1(SYS_umask, old);
}

/* 0 for a descriptor, which is closed; the errno otherwise. */
static i64 opened(i64 fd) {
    if (fd < 0) {
        return fd;
    }
    sys1(SYS_close, fd);
    return 0;
}

/* O_NOATIME as nobody: EPERM on root's file, after the permission check;
   granted on its own file and under O_PATH, which drops it (open02). */
static int noatime_unprivileged(const char *roots, const char *secret, const char *own) {
    sys1(SYS_setuid, 65534);
    i64 want[] = {-EPERM, -EACCES, 0, 0};
    i64 got[4];
    got[0] = opened(sys3(SYS_open, roots, O_NOATIME_, 0));
    got[1] = opened(sys3(SYS_open, secret, O_NOATIME_, 0));
    got[2] = opened(sys3(SYS_open, own, 0102 | O_NOATIME_, 0644));
    got[3] = opened(sys3(SYS_open, roots, O_PATH_ | O_NOATIME_, 0));
    sys1(SYS_unlink, own);
    return first_wrong("O_NOATIME, nobody", got, want, 4);
}

static void test_noatime(void) {
    const char *roots = "/tmp/c6-noatime";
    const char *secret = "/tmp/c6-noatime-secret";
    sys1(SYS_close, sys3(SYS_open, roots, 01102, 0644));
    sys1(SYS_close, sys3(SYS_open, secret, 01102, 0600));
    i64 r = opened(sys3(SYS_open, roots, O_NOATIME_, 0));
    check("O_NOATIME: root opens any file", r == 0, r);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, noatime_unprivileged(roots, secret, "/tmp/c6-noatime-own"));
    }
    int status = status_of(child);
    check("O_NOATIME: nobody only on its own file", status == 0, status);
    sys1(SYS_unlink, roots);
    sys1(SYS_unlink, secret);
}

/* A name that is there already is EEXIST to nobody too, though its
   directory lets it add none, which is what mkdir -p goes by (Linux's
   filename_create); a new name there is EACCES. */
#define NAMES_TOP "/tmp/c6-names"
static int taken_names_unprivileged(void) {
    sys1(SYS_setuid, 65534);
    i64 want[] = {-EEXIST, -EEXIST, -EEXIST, -EEXIST, -EACCES, -EACCES, -EACCES};
    i64 got[7];
    got[0] = sys2(SYS_mkdir, "/", 0755);
    got[1] = sys2(SYS_mkdir, NAMES_TOP "/dir", 0755);
    got[2] = sys2(SYS_symlink, "x", NAMES_TOP "/dir");
    got[3] = sys2(SYS_link, NAMES_TOP "/file", NAMES_TOP "/dangling");
    got[4] = sys2(SYS_mkdir, NAMES_TOP "/new", 0755);
    got[5] = sys2(SYS_symlink, "x", NAMES_TOP "/new");
    got[6] = sys2(SYS_link, NAMES_TOP "/file", NAMES_TOP "/new");
    return first_wrong("a name in root's directory", got, want, 7);
}

static void test_taken_names(void) {
    sys2(SYS_mkdir, NAMES_TOP, 0755);
    sys2(SYS_mkdir, NAMES_TOP "/dir", 0755);
    sys2(SYS_symlink, "nowhere", NAMES_TOP "/dangling");
    sys1(SYS_close, sys3(SYS_open, NAMES_TOP "/file", 01102, 0666));
    sys2(SYS_chmod, NAMES_TOP "/file", 0666);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, taken_names_unprivileged());
    }
    int status = status_of(child);
    check("a name already there is EEXIST before EACCES", status == 0, status);
    sys1(SYS_unlink, NAMES_TOP "/new");
    sys1(SYS_unlink, NAMES_TOP "/file");
    sys1(SYS_unlink, NAMES_TOP "/dangling");
    sys1(SYS_rmdir, NAMES_TOP "/dir");
    sys1(SYS_rmdir, NAMES_TOP);
}

/* The leases Linux refuses, as Linux refuses them (fcntl27): a read lease
   on a file open for writing, a release with none held, a lock type that
   is none, a directory, a pipe, an O_PATH descriptor. F_GETLEASE answers
   F_UNLCK. */
static int lease_answers(const char *file) {
    i64 rw = sys3(SYS_open, file, 02, 0);
    i64 wr = sys3(SYS_open, file, 01, 0);
    i64 rd = sys3(SYS_open, file, 0, 0);
    i64 dir = sys3(SYS_open, "/tmp", O_DIRECTORY_, 0);
    i64 path = sys3(SYS_open, file, O_PATH_, 0);
    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    i64 want[] = {-EAGAIN, -EAGAIN, -EAGAIN, -EINVAL, 2, -EINVAL, -EINVAL, -EBADF};
    i64 got[8];
    got[0] = sys3(SYS_fcntl, rw, F_SETLEASE_, 0);
    got[1] = sys3(SYS_fcntl, wr, F_SETLEASE_, 0);
    got[2] = sys3(SYS_fcntl, rd, F_SETLEASE_, 2);
    got[3] = sys3(SYS_fcntl, rd, F_SETLEASE_, 5);
    got[4] = sys3(SYS_fcntl, rd, F_GETLEASE_, 0);
    got[5] = sys3(SYS_fcntl, dir, F_SETLEASE_, 0);
    got[6] = sys3(SYS_fcntl, ends[0], F_SETLEASE_, 0);
    got[7] = sys3(SYS_fcntl, path, F_SETLEASE_, 0);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    sys1(SYS_close, path);
    sys1(SYS_close, dir);
    sys1(SYS_close, rd);
    sys1(SYS_close, wr);
    sys1(SYS_close, rw);
    return first_wrong("leases", got, want, 8);
}

/* Not the file's owner: EACCES before anything else. */
static int lease_unprivileged(const char *file) {
    sys1(SYS_setuid, 65534);
    i64 fd = sys3(SYS_open, file, 0, 0);
    i64 want[] = {-EACCES};
    i64 got[1];
    got[0] = sys3(SYS_fcntl, fd, F_SETLEASE_, 0);
    sys1(SYS_close, fd);
    return first_wrong("leases, nobody", got, want, 1);
}

static void test_leases(void) {
    const char *file = "/tmp/c6-lease";
    sys1(SYS_close, sys3(SYS_open, file, 01102, 0644));
    int wrong = lease_answers(file);
    check("leases Linux refuses are refused as on Linux", wrong == 0, wrong);
    sys1(SYS_unlink, file);
}

#define LEASE_FILE "/tmp/c6-lease-held"
#define SYS_rt_sigtimedwait 128
#define F_SETOWN_ 8
#define F_GETOWN_ 9
#define F_SETSIG_ 10
#define F_GETSIG_ 11
#define F_SETOWN_EX_ 15
#define F_GETOWN_EX_ 16
#define SIGIO_ 29
#define O_NONBLOCK_ 04000
#define LEASE_R 0
#define O_ASYNC_ 020000
#define LEASE_W 1
#define LEASE_NONE 2

static i64 lease(i64 fd, int type) {
    return sys3(SYS_fcntl, fd, F_SETLEASE_, type);
}

static i64 lease_now(i64 fd) {
    return sys3(SYS_fcntl, fd, F_GETLEASE_, 0);
}

/* The blocked signal that comes within `ms`, or a negative errno, with its
   siginfo in lease_info. */
static int lease_info[32];

static i64 lease_signal(i64 ms) {
    u64 mask = (1ul << (SIGIO_ - 1)) | (1ul << (SIGUSR1 - 1));
    struct timespec64 limit = {ms / 1000, ms % 1000 * 1000000};
    return sys4(SYS_rt_sigtimedwait, &mask, lease_info, &limit, 8);
}

static i64 lease_open(int flags) {
    return sys3(SYS_open, LEASE_FILE, flags, 0);
}

static int leases_granted(void) {
    i64 want[] = {0, 0, 0, 1, 0, 2, -EAGAIN, 0, 0, -EAGAIN, 0, 2, 0, -EAGAIN};
    i64 got[14];
    i64 a = lease_open(0);
    got[0] = lease(a, LEASE_R);
    got[1] = lease_now(a);
    got[2] = lease(a, LEASE_W);
    got[3] = lease_now(a);
    got[4] = lease(a, LEASE_NONE);
    got[5] = lease_now(a);
    i64 b = lease_open(0);
    got[6] = lease(a, LEASE_W);
    got[7] = lease(a, LEASE_R);
    got[8] = lease(b, LEASE_R);
    got[9] = lease(a, LEASE_W);
    sys1(SYS_close, b);
    i64 copy = sys1(SYS_dup, a);
    sys1(SYS_close, a);
    got[10] = lease_now(copy);
    sys1(SYS_close, copy);
    a = lease_open(0);
    got[11] = lease_now(a);
    sys1(SYS_close, a);
    a = lease_open(2);
    got[12] = lease(a, LEASE_W);
    got[13] = lease(a, LEASE_R);
    sys1(SYS_close, a);
    return first_wrong("leases granted", got, want, 14);
}

static int leases_broken(void) {
    i64 want[] = {-EAGAIN, SIGIO_, 2, -EAGAIN, -EAGAIN, 0, 1, 1, -EAGAIN, SIGUSR1, 1, 0, 1, 1, 0};
    i64 got[15];
    i64 a = lease_open(0);
    lease(a, LEASE_R);
    got[0] = lease_open(1 | O_NONBLOCK_);
    got[1] = lease_signal(1000);
    got[2] = lease_now(a);
    got[3] = lease_open(1 | O_NONBLOCK_);
    got[4] = lease_signal(20);              /* told once */
    got[5] = lease(a, LEASE_NONE);
    i64 w = lease_open(1 | O_NONBLOCK_);
    got[6] = w >= 0;
    sys1(SYS_close, w);
    got[7] = lease(a, LEASE_W) == 0 && sys3(SYS_fcntl, a, F_SETSIG_, SIGUSR1) == 0;
    got[8] = lease_open(O_NONBLOCK_);
    got[9] = lease_signal(1000);
    got[10] = lease_info[0] == SIGUSR1 && lease_info[6] == a;
    got[11] = lease_now(a);                 /* a reader leaves a read lease */
    i64 p = lease_open(O_PATH_);
    got[12] = p >= 0;
    sys1(SYS_close, p);
    got[13] = lease(a, LEASE_R) == 0;
    i64 r = lease_open(O_NONBLOCK_);
    got[14] = r < 0 ? r : 0;
    sys1(SYS_close, r);
    sys1(SYS_close, a);
    return first_wrong("leases broken", got, want, 15);
}

/* A child's open or truncate waits for this process to give up `held` for
   `given`. Bit 1: the signal, 2: what the lease is to become, 4: the
   child, 8: it did not wait. */
static int lease_wait(int held, int flags, int becomes, int given) {
    i64 a = lease_open(0);
    int done[2] = {-1, -1};
    int wrong = 0;
    sys1(SYS_pipe, done);
    lease(a, held);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_close, a);
        i64 r = flags < 0 ? sys2(SYS_truncate, LEASE_FILE, 0) : lease_open(flags);
        sys3(SYS_write, done[1], "d", 1);
        sys1(SYS_exit, r < 0);
    }
    wrong |= lease_signal(5000) != SIGIO_ ? 1 : 0;
    wrong |= lease_now(a) != becomes ? 2 : 0;
    sleep_ms(50);
    int waiting = 0;
    sys3(SYS_ioctl, done[0], FIONREAD, &waiting);
    wrong |= waiting != 0 ? 8 : 0;
    lease(a, given);
    wrong |= status_of(child) != 0 ? 4 : 0;
    sys1(SYS_close, done[0]);
    sys1(SYS_close, done[1]);
    sys1(SYS_close, a);
    return wrong;
}

struct own_ex {
    int type;
    int pid;
};

static int owners_kept(void) {
    i64 me = sys0(SYS_getpid);
    i64 want[] = {0, 1, 0, 1, -ESRCH, 1, 0, 1, -EINVAL, 0, 0, SIGUSR1, -EINVAL, 0, 0};
    i64 got[15];
    struct own_ex own = {9, 9};
    i64 a = lease_open(0);
    got[0] = sys3(SYS_fcntl, a, F_GETOWN_, 0);
    lease(a, LEASE_R);
    got[1] = sys3(SYS_fcntl, a, F_GETOWN_, 0) == me;
    lease(a, LEASE_NONE);
    i64 group = sys1(SYS_getpgid, 0);
    got[2] = sys3(SYS_fcntl, a, F_SETOWN_, -group);
    sys3(SYS_fcntl, a, F_GETOWN_EX_, &own);
    got[3] = own.type == 2 && own.pid == group;
    got[4] = sys3(SYS_fcntl, a, F_SETOWN_, 0x3ffffff);
    sys3(SYS_fcntl, a, F_GETOWN_EX_, &own);
    got[5] = own.type == 2 && own.pid == group;
    own.type = 0;
    own.pid = (int)me;
    got[6] = sys3(SYS_fcntl, a, F_SETOWN_EX_, &own);
    i64 copy = sys1(SYS_dup, a);
    own.type = 9;
    sys3(SYS_fcntl, copy, F_GETOWN_EX_, &own);
    got[7] = own.type == 0 && own.pid == me;
    own.type = 3;
    got[8] = sys3(SYS_fcntl, a, F_SETOWN_EX_, &own);
    got[9] = sys3(SYS_fcntl, a, F_GETSIG_, 0);
    got[10] = sys3(SYS_fcntl, a, F_SETSIG_, SIGUSR1);
    got[11] = sys3(SYS_fcntl, copy, F_GETSIG_, 0);
    got[12] = sys3(SYS_fcntl, a, F_SETSIG_, 65);
    got[13] = sys3(SYS_fcntl, a, F_SETOWN_, 0);
    got[14] = sys3(SYS_fcntl, a, F_GETOWN_, 0);
    sys1(SYS_close, copy);
    sys1(SYS_close, a);
    return first_wrong("owners", got, want, 15);
}

/* O_ASYNC: what happens at a pipe's other end signals this one's owner. */
static int pipe_signals(void) {
    i64 want[] = {0, 1, -EAGAIN, SIGIO_, SIGUSR1, 1, SIGUSR1, 1, -EAGAIN, SIGIO_, 0, -EAGAIN};
    i64 got[12];
    int p[2] = {-1, -1};
    i64 me = sys0(SYS_getpid);
    sys1(SYS_pipe, p);
    got[0] = sys3(SYS_fcntl, p[0], F_SETFL_, O_ASYNC_);
    got[1] = (sys3(SYS_fcntl, p[0], F_GETFL_, 0) & O_ASYNC_) != 0;
    sys3(SYS_write, p[1], "a", 1);
    got[2] = lease_signal(20);              /* no owner yet */
    sys3(SYS_fcntl, p[0], F_SETOWN_, me);
    sys3(SYS_write, p[1], "b", 1);
    got[3] = lease_signal(1000);
    sys3(SYS_fcntl, p[0], F_SETSIG_, SIGUSR1);
    sys3(SYS_write, p[1], "c", 1);
    got[4] = lease_signal(1000);
    got[5] = lease_info[2] == 1 && lease_info[4] == 0x41 && lease_info[6] == p[0];
    sys3(SYS_fcntl, p[1], F_SETFL_, O_ASYNC_);
    sys3(SYS_fcntl, p[1], F_SETOWN_, me);
    sys3(SYS_fcntl, p[1], F_SETSIG_, SIGUSR1);
    char c[8];
    sys3(SYS_read, p[0], c, 8);
    got[6] = lease_signal(1000);
    got[7] = lease_info[2] == 2 && lease_info[4] == 0x304 && lease_info[6] == p[1];
    got[8] = lease_signal(20);
    sys3(SYS_fcntl, p[0], F_SETSIG_, 0);
    sys1(SYS_close, p[1]);
    got[9] = lease_signal(1000);
    got[10] = sys3(SYS_fcntl, p[0], F_SETFL_, 0);
    sys1(SYS_close, p[0]);
    sys1(SYS_pipe, p);
    sys3(SYS_fcntl, p[0], F_SETOWN_, me);
    sys3(SYS_write, p[1], "d", 1);
    got[11] = lease_signal(20);             /* not asked for */
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    return first_wrong("pipe signals", got, want, 12);
}

/* F_SETLEASE: what is granted, and what breaks a lease. */
static void test_leases_held(void) {
    u64 both = (1ul << (SIGIO_ - 1)) | (1ul << (SIGUSR1 - 1));
    u64 before = 0;
    sys4(SYS_rt_sigprocmask, 0, &both, &before, 8);
    sys1(SYS_close, sys3(SYS_open, LEASE_FILE, 01102, 0644));
    int wrong = leases_granted();
    check("leases Linux grants", wrong == 0, wrong);
    wrong = leases_broken();
    check("an open that conflicts breaks a lease", wrong == 0, wrong);
    wrong = lease_wait(LEASE_W, 0, LEASE_R, LEASE_R);
    check("a reader waits for a write lease to become a read lease", wrong == 0, wrong);
    wrong = lease_wait(LEASE_W, 2, LEASE_NONE, LEASE_NONE);
    check("a writer waits for it to go", wrong == 0, wrong);
    wrong = lease_wait(LEASE_R, -1, LEASE_NONE, LEASE_NONE);
    check("so does a truncate for a read lease", wrong == 0, wrong);
    wrong = owners_kept();
    check("who a descriptor signals", wrong == 0, wrong);
    wrong = pipe_signals();
    check("a pipe under O_ASYNC signals its owner", wrong == 0, wrong);
    while (lease_signal(0) > 0) {
    }
    sys4(SYS_rt_sigprocmask, 2, &before, 0, 8);
    sys1(SYS_unlink, LEASE_FILE);
}

/* nobody may not lease root's file: root's row. */
static void test_lease_owner(void) {
    const char *file = "/tmp/c6-lease-owner";
    sys1(SYS_close, sys3(SYS_open, file, 01102, 0644));
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, lease_unprivileged(file));
    }
    int status = status_of(child);
    check("leases: nobody may not lease root's file", status == 0, status);
    sys1(SYS_unlink, file);
}

/* fallocate with FALLOC_FL_KEEP_SIZE succeeds and leaves the length; a
   descriptor not open for writing is EBADF before an end past the largest
   file is EFBIG; a mode bit Linux doesn't know is EOPNOTSUPP; mode 0
   still grows the file (fallocate02, fallocate03). */
static int keep_size_answers(const char *file) {
    i64 rw = sys3(SYS_open, file, 01102, 0644);
    i64 rd = sys3(SYS_open, file, 0, 0);
    i64 far = 0x7ffffffffffff000;
    u64 st[18];
    i64 want[] = {0, 0, -EBADF, -EBADF, -EFBIG, -EOPNOTSUPP, 0, 8192};
    i64 got[8];
    got[0] = sys4(SYS_fallocate, rw, FALLOC_FL_KEEP_SIZE_, 0, 4096);
    got[1] = sys2(SYS_fstat, rw, st) < 0 ? -1 : (i64)st[6];
    got[2] = sys4(SYS_fallocate, rd, FALLOC_FL_KEEP_SIZE_, 0, 4096);
    got[3] = sys4(SYS_fallocate, rd, FALLOC_FL_KEEP_SIZE_, far, 0x2000);
    got[4] = sys4(SYS_fallocate, rw, FALLOC_FL_KEEP_SIZE_, far, 0x2000);
    got[5] = sys4(SYS_fallocate, rw, 0x8000, 0, 4096);
    got[6] = sys4(SYS_fallocate, rw, 0, 0, 8192);
    got[7] = sys2(SYS_fstat, rw, st) < 0 ? -1 : (i64)st[6];
    sys1(SYS_close, rd);
    sys1(SYS_close, rw);
    return first_wrong("fallocate", got, want, 8);
}

static void test_fallocate_keep_size(void) {
    const char *file = "/tmp/c6-fallocate";
    int wrong = keep_size_answers(file);
    check("fallocate keep-size, descriptor and mode answers as on Linux", wrong == 0, wrong);
    sys1(SYS_unlink, file);
}

/* chdir through a link makes the link's target the working directory:
   getcwd names it, not the link (getcwd03). */
static void test_chdir_through_link(void) {
    const char *top = "/tmp/c6-cwd";
    const char *real = "/tmp/c6-cwd/real";
    const char *link = "/tmp/c6-cwd/link";
    sys2(SYS_mkdir, top, 0755);
    sys2(SYS_mkdir, real, 0755);
    sys2(SYS_symlink, "real", link);
    i64 back = sys3(SYS_open, ".", O_DIRECTORY_, 0);
    i64 r = sys1(SYS_chdir, link);
    char cwd[64];
    i64 n = r == 0 ? sys2(SYS_getcwd, cwd, sizeof cwd) : r;
    int same = n == 17;
    for (int i = 0; same && i < 17; i++) {
        same = cwd[i] == real[i];
    }
    check("chdir through a link: getcwd names its target", same, n);
    sys1(SYS_fchdir, back);
    sys1(SYS_close, back);
    sys1(SYS_unlink, link);
    sys1(SYS_rmdir, real);
    sys1(SYS_rmdir, top);
}

#define DOTDOT_TOP "/tmp/c6-dotdot"

/* `..` after a link is the parent of the link's target, not of the link:
   DOTDOT_TOP/l is a link to a/b, so l/.. is DOTDOT_TOP/a. */
static void test_dot_dot_after_link(void) {
    sys2(SYS_mkdir, DOTDOT_TOP, 0755);
    sys2(SYS_mkdir, DOTDOT_TOP "/a", 0755);
    sys2(SYS_mkdir, DOTDOT_TOP "/a/b", 0755);
    sys1(SYS_close, sys3(SYS_open, DOTDOT_TOP "/a/marker", 0102, 0644));
    sys2(SYS_symlink, "a/b", DOTDOT_TOP "/l");
    i64 r = sys2(SYS_stat, DOTDOT_TOP "/l/../marker", buf);
    check("dot-dot after a link: the target's parent holds the file", r == 0, r);
    r = sys2(SYS_stat, DOTDOT_TOP "/l/../a", buf);
    check("dot-dot after a link: not the link's parent", r == -ENOENT, r);
    i64 top = sys3(SYS_open, DOTDOT_TOP, O_DIRECTORY_, 0);
    i64 fd = sys4(SYS_openat, top, "l/../marker", 0, 0);
    check("dot-dot after a link: relative to a directory descriptor", fd >= 0, fd);
    sys1(SYS_close, fd);
    sys1(SYS_close, top);
    sys1(SYS_unlink, DOTDOT_TOP "/l");
    sys1(SYS_unlink, DOTDOT_TOP "/a/marker");
    sys1(SYS_rmdir, DOTDOT_TOP "/a/b");
    sys1(SYS_rmdir, DOTDOT_TOP "/a");
    sys1(SYS_rmdir, DOTDOT_TOP);
}

#define RELINK_TOP "/tmp/c6-relink"

/* The one byte of the file at `path`, or an errno. */
static i64 first_byte(const char *path) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    if (fd < 0) {
        return fd;
    }
    char byte = 0;
    i64 n = sys3(SYS_read, fd, &byte, 1);
    sys1(SYS_close, fd);
    return n == 1 ? byte : n;
}

static void put_byte(const char *path, const char *byte) {
    i64 fd = sys3(SYS_open, path, 0102, 0644);
    sys3(SYS_write, fd, byte, 1);
    sys1(SYS_close, fd);
}

/* A walk of a path says nothing of a later one: what a rename or a new link
   puts at a name, in the middle of a path or at its end, the next call
   finds. */
static void test_relinked_path(void) {
    sys2(SYS_mkdir, RELINK_TOP, 0755);
    sys2(SYS_mkdir, RELINK_TOP "/a", 0755);
    sys2(SYS_mkdir, RELINK_TOP "/b", 0755);
    put_byte(RELINK_TOP "/a/f", "a");
    put_byte(RELINK_TOP "/b/f", "b");
    sys2(SYS_mkdir, RELINK_TOP "/at", 0755);
    put_byte(RELINK_TOP "/at/f", "d");
    i64 r = first_byte(RELINK_TOP "/at/f");
    check("relinked path: a directory", r == 'd', r);
    sys2(SYS_rename, RELINK_TOP "/at", RELINK_TOP "/was");
    sys2(SYS_symlink, "a", RELINK_TOP "/at");
    r = first_byte(RELINK_TOP "/at/f");
    check("relinked path: a link made where the directory was", r == 'a', r);
    sys2(SYS_symlink, "b", RELINK_TOP "/new");
    sys2(SYS_rename, RELINK_TOP "/new", RELINK_TOP "/at");
    r = first_byte(RELINK_TOP "/at/f");
    check("relinked path: a link renamed over the link", r == 'b', r);
    sys2(SYS_symlink, "../a/f", RELINK_TOP "/new");
    sys2(SYS_rename, RELINK_TOP "/new", RELINK_TOP "/b/f");
    r = first_byte(RELINK_TOP "/at/f");
    check("relinked path: a link renamed over the file", r == 'a', r);
    r = sys3(SYS_open, RELINK_TOP "/at/f", 0400000, 0);
    check("relinked path: O_NOFOLLOW refuses the new link", r == -ELOOP, r);
    sys1(SYS_unlink, RELINK_TOP "/at");
    r = first_byte(RELINK_TOP "/at/f");
    check("relinked path: the link is gone", r == -ENOENT, r);
    sys1(SYS_unlink, RELINK_TOP "/was/f");
    sys1(SYS_unlink, RELINK_TOP "/b/f");
    sys1(SYS_unlink, RELINK_TOP "/a/f");
    sys1(SYS_rmdir, RELINK_TOP "/was");
    sys1(SYS_rmdir, RELINK_TOP "/b");
    sys1(SYS_rmdir, RELINK_TOP "/a");
    sys1(SYS_rmdir, RELINK_TOP);
}

static char slashes[4097];

/* A path of slashes names `/` at every length below PATH_MAX; at PATH_MAX
   bytes it has no room for its NUL and is ENAMETOOLONG. The first length
   that is refused, or 0. */
static int slash_paths(void) {
    for (int n = 1; n < 4096; n++) {
        slashes[n - 1] = '/';
        slashes[n] = 0;
        if (sys1(SYS_chdir, slashes) != 0) {
            return n;
        }
    }
    slashes[4095] = '/';
    slashes[4096] = 0;
    return sys1(SYS_chdir, slashes) == -ENAMETOOLONG ? 0 : 4096;
}

static void test_slash_paths(void) {
    int wrong = slash_paths();
    sys1(SYS_chdir, "/");
    check("chdir to 1 to 4095 slashes reaches /, 4096 is ENAMETOOLONG", wrong == 0, wrong);
}

#define SYS_mkdirat 258
#define DEEP_TOP "/tmp/c6-deep"
/* lx holds every guest path in GUEST_PATH_CAP bytes (lib/guestpath.ritz),
   a path reached through directory descriptors too, where Linux has no
   limit. 512 is far past a 129-level tree under /tmp, which
   ConfinedRoot.mkdir_all makes one name at a time. */
#define GUEST_PATH_CAP 512
/* Long names keep the tree to ten levels: each call walks every one. */
#define DEEP_NAME 50
static char deep[GUEST_PATH_CAP + 2];
static char deep_last[2 * (DEEP_NAME + 1) + 2];

/* Make DEEP_TOP/<name>/<name>/... one mkdirat and openat at a time, each
   relative to the directory before, while a whole name more leaves room
   for one more byte under the cap. The open descriptor of the deepest, or
   the errno of the call that failed. */
static i64 deep_tree(u64 *n) {
    *n = len(DEEP_TOP);
    for (u64 i = 0; i <= *n; i++) {
        deep[i] = DEEP_TOP[i];
    }
    char name[DEEP_NAME + 1];
    for (int i = 0; i < DEEP_NAME; i++) {
        name[i] = 'd';
    }
    name[DEEP_NAME] = 0;
    sys2(SYS_mkdir, deep, 0755);
    i64 dir = sys4(SYS_openat, AT_FDCWD, deep, O_DIRECTORY_, 0);
    while (dir >= 0 && *n + 2 * (DEEP_NAME + 1) < GUEST_PATH_CAP) {
        i64 made = sys3(SYS_mkdirat, dir, name, 0755);
        i64 next = made == 0 ? sys4(SYS_openat, dir, name, O_DIRECTORY_, 0) : made;
        sys1(SYS_close, dir);
        dir = next;
        if (dir >= 0) {
            deep[(*n)++] = '/';
            for (int i = 0; i < DEEP_NAME; i++) {
                deep[(*n)++] = 'd';
            }
            deep[*n] = 0;
        }
    }
    return dir;
}

/* deep_last set to `k` bytes of 'e'. */
static const char *last_name(u64 k) {
    for (u64 i = 0; i < k; i++) {
        deep_last[i] = 'e';
    }
    deep_last[k] = 0;
    return deep_last;
}

/* Remove `deep`'s directories, `n` bytes of it, deepest first. */
static void remove_deep_tree(u64 n) {
    while (n > len(DEEP_TOP)) {
        deep[n] = 0;
        sys1(SYS_rmdir, deep);
        n -= DEEP_NAME + 1;
    }
    deep[len(DEEP_TOP)] = 0;
    sys1(SYS_rmdir, deep);
}

/* Both sides of the cap, reached a name at a time: the last name that
   makes a 512-byte path is made and opened, one a byte longer is
   ENAMETOOLONG. */
static void test_guest_path_cap(void) {
    u64 n = 0;
    i64 dir = deep_tree(&n);
    check("a tree made a name at a time passes 400 bytes", dir >= 0 && n > 400, dir < 0 ? dir : (i64)n);
    u64 k = GUEST_PATH_CAP - n - 1;
    i64 fits = dir >= 0 ? sys3(SYS_mkdirat, dir, last_name(k), 0755) : dir;
    i64 opened = fits == 0 ? sys4(SYS_openat, dir, deep_last, O_DIRECTORY_, 0) : fits;
    check("a 512-byte path is made and opened under a descriptor", fits == 0 && opened >= 0, opened);
    i64 over = dir >= 0 ? sys3(SYS_mkdirat, dir, last_name(k + 1), 0755) : dir;
    check("a 513-byte path is ENAMETOOLONG", over == -ENAMETOOLONG, over);
    sys1(SYS_close, opened);
    sys1(SYS_close, dir);
    if (fits == 0) {
        u64 at = n;
        deep[at++] = '/';
        for (u64 i = 0; i < k; i++) {
            deep[at++] = 'e';
        }
        deep[at] = 0;
        sys1(SYS_rmdir, deep);
        deep[n] = 0;
    }
    remove_deep_tree(n);
}

#define NAME_MAX 255
#define O_RDWR_CREAT 0102
static char long_name[64 + NAME_MAX + 2];

/* `dir` and a name of `n` bytes, in long_name. */
static const char *name_in(const char *dir, u64 n) {
    u64 at = len(dir);
    for (u64 i = 0; i < at; i++) {
        long_name[i] = dir[i];
    }
    long_name[at++] = '/';
    for (u64 i = 0; i < n; i++) {
        long_name[at++] = 'n';
    }
    long_name[at] = 0;
    return long_name;
}

/* The longest name a directory of `dir`'s file system holds is made; each
   call on one a byte longer is ENAMETOOLONG. */
static void test_name_max(const char *dir, const char *what) {
    i64 fits = sys3(SYS_open, name_in(dir, NAME_MAX), O_RDWR_CREAT, 0600);
    sys1(SYS_close, fits);
    i64 gone = sys1(SYS_unlink, long_name);
    i64 wrong = fits < 0 ? fits : gone;
    name_in(dir, NAME_MAX + 1);
    i64 got[] = {
        sys2(SYS_stat, long_name, buf), sys3(SYS_open, long_name, 0, 0),
        sys3(SYS_open, long_name, O_RDWR_CREAT, 0600), sys1(SYS_chdir, long_name),
        sys1(SYS_unlink, long_name), sys3(SYS_execve, long_name, 0, 0),
    };
    for (u64 i = 0; i < sizeof(got) / sizeof(got[0]); i++) {
        if (wrong == 0 && got[i] != -ENAMETOOLONG) {
            wrong = got[i] ? got[i] : -1;
        }
    }
    check(what, wrong == 0, wrong);
}

#define RACE_TOP "/tmp/c6-race"
#define RACE_NAME 60
#define RACE_DEPTH 4
#define RACE_ROUNDS 200
#define O_WRONLY_CREAT_TRUNC 01101
static char race_name[RACE_NAME + 1];

/* `dst` set to `a` then `b`, its length. */
static u64 race_join(char *dst, const char *a, const char *b) {
    u64 n = 0;
    for (u64 i = 0; a[i] != 0; i++) {
        dst[n++] = a[i];
    }
    for (u64 i = 0; b[i] != 0; i++) {
        dst[n++] = b[i];
    }
    dst[n] = 0;
    return n;
}

/* RACE_TOP/<side>/<name>/.../f holding `side` once per byte of `body`, and
   RACE_TOP/l<side> a relative link to its directory: a target of about
   250 bytes, so a path through the link is longer than a short guest path
   and every walk of it reads the link from the host. */
static void race_side(const char *side, const char *body) {
    char dir[512];
    char target[512];
    char at[512];
    u64 n = race_join(dir, RACE_TOP "/", side);
    u64 t = race_join(target, side, "");
    sys2(SYS_mkdir, dir, 0755);
    for (int d = 0; d < RACE_DEPTH; d++) {
        dir[n++] = '/';
        target[t++] = '/';
        for (int i = 0; i < RACE_NAME; i++) {
            dir[n++] = race_name[i];
            target[t++] = race_name[i];
        }
        dir[n] = 0;
        target[t] = 0;
        sys2(SYS_mkdir, dir, 0755);
    }
    race_join(at, dir, "/f");
    i64 fd = sys3(SYS_open, at, O_WRONLY_CREAT_TRUNC, 0644);
    sys3(SYS_write, fd, body, len(body));
    sys1(SYS_close, fd);
    race_join(at, RACE_TOP "/l", side);
    sys2(SYS_symlink, target, at);
}

/* Remove race_side's tree for `side`, deepest first. */
static void race_clean(const char *side) {
    char dir[512];
    char at[512];
    race_join(at, RACE_TOP "/l", side);
    sys1(SYS_unlink, at);
    u64 n = race_join(dir, RACE_TOP "/", side);
    u64 ends[RACE_DEPTH + 1];
    ends[0] = n;
    for (int d = 1; d <= RACE_DEPTH; d++) {
        dir[n++] = '/';
        for (int i = 0; i < RACE_NAME; i++) {
            dir[n++] = race_name[i];
        }
        ends[d] = n;
    }
    dir[n] = 0;
    race_join(at, dir, "/f");
    sys1(SYS_unlink, at);
    for (int d = RACE_DEPTH; d >= 0; d--) {
        dir[ends[d]] = 0;
        sys1(SYS_rmdir, dir);
    }
}

/* Open RACE_TOP/x/../l<side>/f RACE_ROUNDS times and read it: the `..`
   makes lx walk the path, through the link, each time. The rounds that
   read anything but `body`. */
static i64 race_rounds(const char *side, const char *body) {
    char path[128];
    char got[8];
    race_join(path, RACE_TOP "/x/../l", side);
    race_join(path + len(path), "/f", "");
    i64 wrong = 0;
    for (int r = 0; r < RACE_ROUNDS; r++) {
        i64 fd = sys2(SYS_open, path, 0);
        i64 n = fd >= 0 ? sys3(SYS_read, fd, got, sizeof got) : fd;
        sys1(SYS_close, fd);
        int same = n == (i64)len(body);
        for (i64 i = 0; same && i < n; i++) {
            same = got[i] == body[i];
        }
        wrong += !same;
    }
    return wrong;
}

/* Two tasks walk two long paths through links at once, each to its own
   file: a walk's buffers are its vCPU's, and a host call that drops the
   kernel lock in the middle of one leaves them to it. */
static void test_concurrent_long_walks(void) {
    for (int i = 0; i < RACE_NAME; i++) {
        race_name[i] = 'n';
    }
    race_name[RACE_NAME] = 0;
    sys2(SYS_mkdir, RACE_TOP, 0755);
    sys2(SYS_mkdir, RACE_TOP "/x", 0755);
    race_side("a", "a");
    race_side("b", "bb");
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 wrong = race_rounds("b", "bb");
        sys1(SYS_exit, wrong > 255 ? 255 : wrong);
    }
    i64 mine = race_rounds("a", "a");
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    i64 theirs = (status >> 8) & 0xff;
    check("two tasks walking long paths through links at once each read their own file",
          child > 0 && mine == 0 && (status & 0x7f) == 0 && theirs == 0, mine * 1000 + theirs);
    race_clean("a");
    race_clean("b");
    sys1(SYS_rmdir, RACE_TOP "/x");
    sys1(SYS_rmdir, RACE_TOP);
}

#define COPY_BYTES 20000

static char copy_byte(i64 i) {
    return (char)(i * 7 + i / 251);
}

/* The first of `n` bytes of `fd` from `at` that is not the source's from
   `from` on; -1 when they all are. */
static i64 copy_differs(i64 fd, i64 at, i64 from, i64 n) {
    static char got[COPY_BYTES];
    i64 r = sys4(SYS_pread64, fd, got, n, at);
    if (r != n) {
        return 1000000 + r;
    }
    for (i64 i = 0; i < n; i++) {
        if (got[i] != copy_byte(from + i)) {
            return i;
        }
    }
    return -1;
}

/* copy_file_range moves whole ranges between files, at the offsets it is
   given or the descriptors' positions, and stops at the source's end. */
static void test_copy_range(void) {
    static char bytes[COPY_BYTES];
    for (i64 i = 0; i < COPY_BYTES; i++) {
        bytes[i] = copy_byte(i);
    }
    const char *from = "/tmp/c6-copy-in", *to = "/tmp/c6-copy-out";
    i64 in = sys3(SYS_open, from, 01102, 0644);
    i64 out_fd = sys3(SYS_open, to, 01102, 0644);
    sys3(SYS_write, in, bytes, COPY_BYTES);
    i64 at_in = 100, at_out = 5000;
    i64 r = sys6(SYS_copy_file_range, in, (i64)&at_in, out_fd, (i64)&at_out, 17000, 0);
    i64 differs = copy_differs(out_fd, 5000, 100, 17000);
    check("copy_file_range copies the range at its offsets", r == 17000 && differs == -1,
          r == 17000 ? differs : r);
    check("and moves them on", at_in == 17100 && at_out == 22000, at_in);
    i64 pos = sys3(SYS_lseek, in, 0, 1) - COPY_BYTES + sys3(SYS_lseek, out_fd, 0, 1);
    check("and leaves the descriptors' positions", pos == 0, pos);
    sys3(SYS_lseek, in, 19000, 0);
    sys3(SYS_lseek, out_fd, 0, 0);
    r = sys6(SYS_copy_file_range, in, 0, out_fd, 0, 9000, 0);
    differs = copy_differs(out_fd, 0, 19000, 1000);
    check("at the positions it copies to the source's end", r == 1000 && differs == -1,
          r == 1000 ? differs : r);
    pos = sys3(SYS_lseek, in, 0, 1) - COPY_BYTES + sys3(SYS_lseek, out_fd, 0, 1);
    check("and moves the positions", pos == 1000, pos);
    r = sys6(SYS_copy_file_range, in, 0, out_fd, 0, 9000, 0);
    check("and copies nothing there", r == 0, r);
    at_in = 0;
    at_out = 30000;
    r = sys6(SYS_copy_file_range, in, (i64)&at_in, in, (i64)&at_out, 4096, 0);
    differs = copy_differs(in, 30000, 0, 4096);
    check("one file's two ranges copy when they are apart", r == 4096 && differs == -1, r);

    int fds[2] = {-1, -1};
    sys1(SYS_pipe, fds);
    i64 dir = sys3(SYS_open, "/tmp", 0, 0);
    i64 reads = sys3(SYS_open, from, 0, 0);
    i64 writes = sys3(SYS_open, to, 1, 0);
    i64 appends = sys3(SYS_open, to, 02001, 0);
    i64 near = 10, low = 0, negative = -1;
    i64 want[] = {-EINVAL, -EINVAL, -EINVAL, -EISDIR, -EBADF, -EBADF, -EBADF, -EBADF, -EFAULT};
    i64 got[] = {
        sys6(SYS_copy_file_range, in, (i64)&low, in, (i64)&near, 11, 0),
        sys6(SYS_copy_file_range, in, 0, out_fd, 0, 8, 1),
        sys6(SYS_copy_file_range, in, 0, fds[1], 0, 8, 0),
        sys6(SYS_copy_file_range, dir, 0, out_fd, 0, 8, 0),
        sys6(SYS_copy_file_range, writes, (i64)&low, out_fd, 0, 8, 0),
        sys6(SYS_copy_file_range, in, (i64)&low, reads, 0, 8, 0),
        sys6(SYS_copy_file_range, in, (i64)&low, appends, 0, 8, 0),
        sys6(SYS_copy_file_range, -1, 0, out_fd, 0, 8, 0),
        sys6(SYS_copy_file_range, in, -4096L, out_fd, 0, 8, 0),
    };
    int wrong = 0;
    for (u64 i = 0; i < sizeof want / sizeof want[0]; i++) {
        wrong |= (got[i] != want[i]) << i;
    }
    check("copy_file_range refuses overlaps, flags, pipes, directories and closed ends",
          wrong == 0, wrong);
    r = sys6(SYS_copy_file_range, in, (i64)&negative, out_fd, 0, 8, 0);
    check("and a negative offset", r < 0, r);
    sys1(SYS_close, fds[0]);
    sys1(SYS_close, fds[1]);
    sys1(SYS_close, dir);
    sys1(SYS_close, reads);
    sys1(SYS_close, writes);
    sys1(SYS_close, appends);
    sys1(SYS_close, in);
    sys1(SYS_close, out_fd);
    sys1(SYS_unlink, from);
    sys1(SYS_unlink, to);
}

/* SEEK_DATA and SEEK_HOLE over a file of data, a hole, data and a hole at
   `path`; `name` says which tree it is in. */
static void test_data_and_holes(const char *path, const char *name) {
    i64 fd = sys3(SYS_open, path, 01102, 0644);
    sys2(SYS_ftruncate, fd, 5 * 65536);
    sys4(SYS_pwrite64, fd, "one", 3, 0);
    sys4(SYS_pwrite64, fd, "two", 3, 2 * 65536);
    i64 size = 5 * 65536;
    i64 want[] = {0, 2, 2 * 65536, -ENXIO, 65537, size, -ENXIO, -ENXIO, -ENXIO, -EINVAL};
    i64 hole = sys3(SYS_lseek, fd, 0, 4);
    i64 got[] = {
        sys3(SYS_lseek, fd, 0, 3),
        sys3(SYS_lseek, fd, 2, 3),
        sys3(SYS_lseek, fd, 65536, 3),
        sys3(SYS_lseek, fd, 3 * 65536, 3),
        sys3(SYS_lseek, fd, 65537, 4),
        0,
        sys3(SYS_lseek, fd, size, 3),
        sys3(SYS_lseek, fd, size, 4),
        sys3(SYS_lseek, fd, -1, 3),
        sys3(SYS_lseek, fd, 0, 5),
    };
    sys4(SYS_pwrite64, fd, "end", 3, size - 3);
    got[5] = sys3(SYS_lseek, fd, size - 3, 4);
    int wrong = 0;
    for (u64 i = 0; i < sizeof want / sizeof want[0]; i++) {
        wrong |= (got[i] != want[i]) << i;
    }
    check(name, wrong == 0, wrong);
    check("the first hole starts past the first data", hole >= 3 && hole <= 65536, hole);
    i64 at = sys3(SYS_lseek, fd, 2 * 65536, 3);
    sys3(SYS_read, fd, buf, 3);
    check("and a read goes on from there", at == 2 * 65536 && buf[0] == 't' && buf[2] == 'o', at);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, path);
}

#define SYS_readlinkat_ 267

/* O_PATH with O_NOFOLLOW opens a link itself: fstat and an empty
   readlinkat answer for the link, and nothing reads through it. */
static void test_link_fd(void) {
    const char *link = "/tmp/c6-link-fd";
    sys1(SYS_unlink, link);
    sys2(SYS_symlink, "no-such-file", link);
    i64 fd = sys3(SYS_open, link, O_PATH_ | 0400000, 0);
    check("O_PATH O_NOFOLLOW opens a dangling link", fd >= 0, fd);
    struct stat64 st;
    i64 r = sys2(SYS_fstat, fd, &st);
    check("fstat of it is the link's", r == 0 && (st.mode & 0170000) == 0120000, r);
    r = sys4(SYS_readlinkat_, fd, "", buf, 64);
    check("readlinkat of an empty path reads it", r == 12 && has(buf, 12, "no-such-file"), r);
    r = sys3(SYS_read, fd, buf, 8);
    check("read of it is EBADF", r == -EBADF, r);
    r = sys3(SYS_fcntl, fd, 3, 0);
    check("F_GETFL says O_PATH", r >= 0 && (r & O_PATH_) != 0, r);
    i64 ep = sys1(SYS_epoll_create1, 0);
    r = epoll_add(ep, 1, fd, EPOLLIN, 0);
    check("epoll takes no watch of it: EBADF", r == -EBADF, r);
    sys1(SYS_close, ep);
    sys1(SYS_close, fd);
    r = sys3(SYS_open, link, O_PATH_, 0);
    check("O_PATH alone follows it", r == -ENOENT, r);
    i64 file = sys3(SYS_open, "/tmp", 0, 0);
    r = sys4(SYS_readlinkat_, file, "", buf, 64);
    check("readlinkat of an empty path on a directory fd", r == -ENOENT || r == -EINVAL, r);
    sys1(SYS_close, file);
    sys1(SYS_unlink, link);
}

/* The status of a child that runs `path` as argv and changes to `dir`
 * first when it is not 0. */
static int exec_status(const char *dir, const char *path, char **argv) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        char *envp[] = {0};
        if (dir != 0) {
            sys1(SYS_chdir, dir);
        }
        sys3(SYS_execve, path, argv, envp);
        sys1(SYS_exit, 9);
    }
    return status_of(child);
}

/* AT_EXECFN is the path execve was given, as given: not argv[0], not the
 * file /proc/self/exe names, not a script's interpreter. uutils calls
 * strlen on it unchecked. The child, `c6test execfn-is WANT`, compares. */
static void test_execfn(void) {
    char *self_argv[] = {"c6test", "execfn-is", "/proc/self/exe", 0};
    int status = exec_status(0, "/proc/self/exe", self_argv);
    check("AT_EXECFN names /proc/self/exe, not the program", status == 0, status);

    char self[128];
    i64 n = sys3(SYS_readlink, "/proc/self/exe", self, sizeof(self) - 16);
    check("readlink /proc/self/exe", n > 0, n);
    if (n <= 0) {
        return;
    }
    static char line[160];
    u64 at = 0;
    line[at++] = '#';
    line[at++] = '!';
    for (i64 i = 0; i < n; i++) {
        line[at++] = self[i];
    }
    const char *word = " execfn-is\n";
    for (u64 i = 0; word[i] != 0; i++) {
        line[at++] = word[i];
    }
    const char *script = "/tmp/c6-execfn";
    i64 fd = sys3(SYS_open, script, 0101, 0755);
    i64 w = sys3(SYS_write, fd, line, at);
    sys1(SYS_close, fd);
    check("write the script", w == (i64)at, w);
    /* The kernel hands the script its path as given: argv[2] is WANT. */
    char *abs_argv[] = {(char *)script, 0};
    status = exec_status(0, script, abs_argv);
    check("AT_EXECFN names the script, not its interpreter", status == 0, status);
    char *rel_argv[] = {"c6-execfn", 0};
    status = exec_status("/tmp", "./c6-execfn", rel_argv);
    check("AT_EXECFN is the path as given, not made absolute", status == 0, status);
    sys1(SYS_unlink, script);
}

#define LONG_EXEC_TOP "/tmp/c6-longexec"
#define LONG_EXEC_DEPTH 3

/* test_execfn's checks by a path over 192 bytes: a link to this program,
 * and a `#!` script that runs it, in LONG_EXEC_TOP/<name>/<name>/<name>.
 * The child, `c6test execfn-is WANT`, finds the path as given in argv[2]. */
static void test_execfn_long_paths(void) {
    char self[128];
    i64 n = sys3(SYS_readlink, "/proc/self/exe", self, sizeof(self) - 16);
    check("readlink /proc/self/exe", n > 0, n);
    if (n <= 0) {
        return;
    }
    self[n] = 0;
    char dir[256];
    u64 d = race_join(dir, LONG_EXEC_TOP, "");
    u64 ends[LONG_EXEC_DEPTH + 1];
    ends[0] = d;
    sys2(SYS_mkdir, dir, 0755);
    for (int k = 1; k <= LONG_EXEC_DEPTH; k++) {
        dir[d++] = '/';
        for (int i = 0; i < RACE_NAME; i++) {
            dir[d++] = 'e';
        }
        dir[d] = 0;
        ends[k] = d;
        sys2(SYS_mkdir, dir, 0755);
    }
    char prog[300];
    char script[300];
    race_join(prog, dir, "/prog");
    race_join(script, dir, "/script");
    i64 linked = sys2(SYS_symlink, self, prog);
    static char line[160];
    u64 at = race_join(line, "#!", self);
    at += race_join(line + at, " execfn-is\n", "");
    i64 fd = sys3(SYS_open, script, 0101, 0755);
    i64 w = sys3(SYS_write, fd, line, at);
    sys1(SYS_close, fd);
    check("a program and a script at paths over 192 bytes",
          len(prog) > 192 && linked == 0 && w == (i64)at, (i64)len(prog));
    char *prog_argv[] = {"c6test", "execfn-is", prog, 0};
    int status = exec_status(0, prog, prog_argv);
    check("execve by a path over 192 bytes, through a link, runs it", status == 0, status);
    char *script_argv[] = {script, 0};
    status = exec_status(0, script, script_argv);
    check("a #! script by a path over 192 bytes gets that path in argv", status == 0, status);
    sys1(SYS_unlink, script);
    sys1(SYS_unlink, prog);
    for (int k = LONG_EXEC_DEPTH; k >= 0; k--) {
        dir[ends[k]] = 0;
        sys1(SYS_rmdir, dir);
    }
}

/* Fork a child that waits 50 ms, sends SIGUSR1 to its parent, waits
 * 50 ms more and writes one byte to `fd`: the byte ends the parent's read
 * whether or not the signal did. */
static i64 poke_parent(i64 fd) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(50);
        sys2(SYS_kill, sys0(SYS_getppid), 10);
        sleep_ms(50);
        sys3(SYS_write, fd, "x", 1);
        sys1(SYS_exit, 0);
    }
    return child;
}

/* Caught signals run their handlers, as Linux runs them. The signalfd
 * checks leave SIGUSR1 blocked and one pending: ignoring it drops that
 * one, and it is unblocked before the first check. */
static void test_handlers(void) {
    struct ksigaction ignore = {1, SA_RESTORER, (u64)c6_restore, 0};
    sys4(SYS_rt_sigaction, 10, &ignore, 0, 8);
    u64 usr1 = 1UL << (10 - 1);
    sys4(SYS_rt_sigprocmask, 1, &usr1, 0, 8);
    usr1_count = 0;
    i64 r = set_handler(10, (u64)on_usr1, 0);
    i64 sent = sys2(SYS_kill, sys0(SYS_getpid), 10);
    check("a SIGUSR1 handler runs and returns", r == 0 && sent == 0 && usr1_count == 1, usr1_count);

    i64 child = sys0(SYS_fork);
    if (child == 0) {
        usr1_count = 0;
        set_handler(10, (u64)on_usr1, SA_RESETHAND);
        sys2(SYS_kill, sys0(SYS_getpid), 10);
        if (usr1_count != 1) {
            sys1(SYS_exit, 3);
        }
        sys2(SYS_kill, sys0(SYS_getpid), 10);
        sys1(SYS_exit, 4);
    }
    int status = status_of(child);
    check("SA_RESETHAND: the second SIGUSR1 kills", (status & 0x7f) == 10, status);

    int ends[2];
    sys1(SYS_pipe, ends);
    char got = 0;
    usr1_count = 0;
    set_handler(10, (u64)on_usr1, 0);
    child = poke_parent(ends[1]);
    r = sys3(SYS_read, ends[0], &got, 1);
    check("a handler interrupts a blocking read: EINTR", r == -EINTR && usr1_count == 1, r);
    status_of(child);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);

    sys1(SYS_pipe, ends);
    usr1_count = 0;
    set_handler(10, (u64)on_usr1, SA_RESTART);
    child = poke_parent(ends[1]);
    r = sys3(SYS_read, ends[0], &got, 1);
    check("SA_RESTART: the read runs again and gets the byte", r == 1 && got == 'x' && usr1_count == 1, r);
    status_of(child);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);

    usr1_count = 0;
    set_handler(10, (u64)on_usr1, 0);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys2(SYS_kill, sys0(SYS_getpid), 10);
        sys1(SYS_exit, usr1_count == 1 ? 0 : 5);
    }
    status = status_of(child);
    check("a fork child runs the handler it inherited", status == 0, status);
    set_default(10);

    child = sys0(SYS_fork);
    if (child == 0) {
        struct ksigaction ignore = {1, SA_RESTORER, (u64)c6_restore, 0};
        sys4(SYS_rt_sigaction, 10, &ignore, 0, 8);
        set_handler(12, (u64)on_usr2, 0);
        char *argv[] = {"c6test", "exec-check", 0};
        char *envp[] = {0};
        sys3(SYS_execve, "/proc/self/exe", argv, envp);
        sys1(SYS_exit, 9);
    }
    status = status_of(child);
    check("exec keeps an ignored signal and resets a caught one", status == 0, status);

    test_execfn();
    test_execfn_long_paths();

    set_handler(10, (u64)on_info, SA_SIGINFO);
    i64 me = sys0(SYS_getpid);
    sys2(SYS_kill, me, 10);
    check("SA_SIGINFO: the handler sees kill's signal, SI_USER and sender",
          info_signo == 10 && info_code == 0 && info_pid == me, info_pid);
    set_default(10);
}

#define SIGCHLD 17
#define SIGCONT 18
#define SIGSTOP 19
#define SA_NOCLDSTOP 1
#define SA_NOCLDWAIT 2
#define WUNTRACED 2
#define WCONTINUED 8
#define ECHILD 10
#define CLD_EXITED 1
#define CLD_KILLED 2
#define CLD_STOPPED 5
#define CLD_CONTINUED 6

/* What the last SIGCHLD handler run saw: si_code, si_pid and si_status
 * (byte 24 of siginfo), and how many runs there were. */
static volatile int chld_runs, chld_code, chld_pid, chld_status;

static void on_chld(int sig, void *info, void *uc) {
    (void)sig;
    (void)uc;
    int *words = (int *)info;
    chld_runs++;
    chld_code = words[2];
    chld_pid = words[4];
    chld_status = words[6];
}

static void chld_reset(void) {
    chld_runs = 0;
    chld_code = 0;
    chld_pid = 0;
    chld_status = 0;
}

/* Fork a child that exits with `code`, after `delay` ms. */
static i64 child_exiting(int code, int delay) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        if (delay > 0) {
            sleep_ms(delay);
        }
        sys1(SYS_exit, code);
    }
    return child;
}

/* Fork a child that stops itself and, once continued, exits with `code`. */
static i64 child_stopping(int code) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
        sys1(SYS_exit, code);
    }
    return child;
}

/* With SIGCHLD blocked, run its handler for the one pending, or the next
 * within 10 s. A blocked SIGCHLD pends once and keeps the first siginfo,
 * so a child that has gone on to exit does not hide its stop or continue. */
static void take_chld(void) {
    struct timespec64 limit = {10, 0};
    u64 none = 0;
    sys6(SYS_ppoll, 0, 0, (i64)&limit, (i64)&none, 8, 0);
}

/* SIGCHLD reaches the parent of a child that exits, is killed, stops or
 * continues, with its siginfo; an ignored SIGCHLD or SA_NOCLDWAIT leaves
 * no zombie. Each check ends with SIGCHLD at its default and unblocked. */
static void test_sigchld(void) {
    u64 chld = 1UL << (SIGCHLD - 1);

    chld_reset();
    set_handler(SIGCHLD, (u64)on_chld, SA_SIGINFO);
    i64 child = child_exiting(7, 0);
    int status = status_of(child);
    check("SIGCHLD handler: an exit is CLD_EXITED with si_pid and si_status",
          chld_runs == 1 && chld_code == CLD_EXITED && chld_pid == child && chld_status == 7, chld_status);

    chld_reset();
    child = sys0(SYS_fork);
    if (child == 0) {
        sys2(SYS_kill, sys0(SYS_getpid), 10);
        sys1(SYS_exit, 0);
    }
    status = status_of(child);
    check("SIGCHLD handler: a kill is CLD_KILLED with the signal",
          (status & 0x7f) == 10 && chld_code == CLD_KILLED && chld_pid == child && chld_status == 10, chld_code);

    chld_reset();
    sys4(SYS_rt_sigprocmask, 0, &chld, 0, 8);
    child = child_stopping(0);
    sys4(SYS_wait4, child, &status, WUNTRACED, 0);
    take_chld();
    check("SIGCHLD handler: a stop is CLD_STOPPED with the signal",
          chld_code == CLD_STOPPED && chld_pid == child && chld_status == SIGSTOP, chld_code);
    chld_reset();
    sys2(SYS_kill, child, SIGCONT);
    sys4(SYS_wait4, child, &status, WCONTINUED, 0);
    take_chld();
    check("SIGCHLD handler: a continue is CLD_CONTINUED",
          chld_code == CLD_CONTINUED && chld_pid == child && chld_status == SIGCONT, chld_code);
    status_of(child);
    sys4(SYS_rt_sigprocmask, 1, &chld, 0, 8);

    chld_reset();
    set_handler(SIGCHLD, (u64)on_chld, SA_SIGINFO | SA_NOCLDSTOP);
    sys4(SYS_rt_sigprocmask, 0, &chld, 0, 8);
    child = child_stopping(3);
    sys4(SYS_wait4, child, &status, WUNTRACED, 0);
    sys2(SYS_kill, child, SIGCONT);
    sys4(SYS_wait4, child, &status, WCONTINUED, 0);
    status_of(child);
    take_chld();
    check("SA_NOCLDSTOP: no SIGCHLD for a stop or a continue, one for the exit",
          chld_runs == 1 && chld_code == CLD_EXITED && chld_status == 3, chld_code);
    sys4(SYS_rt_sigprocmask, 1, &chld, 0, 8);

    chld_reset();
    set_handler(SIGCHLD, (u64)on_chld, SA_SIGINFO);
    sys4(SYS_rt_sigprocmask, 0, &chld, 0, 8);
    child = child_exiting(4, 50);
    u64 none = 0;
    i64 r = sys2(SYS_rt_sigsuspend, &none, 8);
    check("rt_sigsuspend wakes on a child's exit and runs the SIGCHLD handler",
          r == -EINTR && chld_runs == 1 && chld_pid == child && chld_status == 4, r);
    sys4(SYS_rt_sigprocmask, 1, &chld, 0, 8);
    status_of(child);

    sys4(SYS_rt_sigprocmask, 0, &chld, 0, 8);
    i64 sfd = sys4(SYS_signalfd4, -1, &chld, 8, 0);
    child = child_exiting(6, 0);
    unsigned char info[128];
    r = sys3(SYS_read, sfd, info, 128);
    int *word = (int *)info;
    check("signalfd: SIGCHLD reads CLD_EXITED, ssi_pid and ssi_status",
          r == 128 && word[0] == SIGCHLD && word[2] == CLD_EXITED && word[3] == child && word[10] == 6, word[10]);
    sys1(SYS_close, sfd);
    status_of(child);
    sys4(SYS_rt_sigprocmask, 1, &chld, 0, 8);

    set_default(SIGCHLD);
    child = child_exiting(0, 0);
    r = sys4(SYS_wait4, child, &status, 0, 0);
    check("SIGCHLD's default: the zombie waits for wait4", r == child, r);

    struct ksigaction ignore = {1, SA_RESTORER, (u64)c6_restore, 0};
    sys4(SYS_rt_sigaction, SIGCHLD, &ignore, 0, 8);
    child = child_exiting(0, 0);
    r = sys4(SYS_wait4, child, &status, 0, 0);
    check("SIGCHLD ignored: the child is reaped, wait4 is ECHILD", r == -ECHILD, r);

    chld_reset();
    set_handler(SIGCHLD, (u64)on_chld, SA_SIGINFO | SA_NOCLDWAIT);
    child = child_exiting(0, 0);
    r = sys4(SYS_wait4, child, &status, 0, 0);
    check("SA_NOCLDWAIT: the handler runs, wait4 is ECHILD", r == -ECHILD && chld_runs == 1, r);
    set_default(SIGCHLD);
}

/* After the exec in test_handlers: exit 0 when SIGUSR1 is still ignored
 * and SIGUSR2's handler is back to the default. */
static int exec_check(void) {
    struct ksigaction got = {0, 0, 0, 0};
    sys4(SYS_rt_sigaction, 10, 0, &got, 8);
    if (got.handler != 1) {
        return 1;
    }
    sys4(SYS_rt_sigaction, 12, 0, &got, 8);
    if (got.handler != 0) {
        return 2;
    }
    return 0;
}

/* Send descriptor `fd` over unix socket `to`. */
static i64 send_fd(int to, int fd) {
    char byte = 'x';
    u64 iov[2] = {(u64)&byte, 1};
    struct { u64 size; int level; int type; int fd; int pad; } rights = {20, 1, 1, fd, 0};
    u64 msg[7] = {0, 0, (u64)iov, 1, (u64)&rights, sizeof rights, 0};
    return sys3(SYS_sendmsg, to, msg, 0);
}

/* A socket that only its own message holds is freed: more rounds than the
 * guest has pipes. Then two that hold each other. */
static void test_sockets_sent_to_themselves(void) {
    i64 r = 0;
    int rounds = 0;
    for (; rounds < 100; rounds++) {
        int a[2] = {-1, -1};
        r = sys4(SYS_socketpair, 1, 1, 0, a);
        if (r != 0) {
            break;
        }
        r = send_fd(a[0], a[1]);
        sys1(SYS_close, a[0]);
        sys1(SYS_close, a[1]);
        if (r != 1) {
            break;
        }
    }
    check("100 sockets sent to themselves", rounds == 100, r);
    for (rounds = 0; rounds < 100; rounds++) {
        int a[2] = {-1, -1};
        int b[2] = {-1, -1};
        r = sys4(SYS_socketpair, 1, 1, 0, a);
        if (r == 0) {
            r = sys4(SYS_socketpair, 1, 1, 0, b);
        }
        if (r != 0 || send_fd(a[0], b[1]) != 1 || send_fd(b[0], a[1]) != 1) {
            break;
        }
        sys1(SYS_close, a[0]);
        sys1(SYS_close, a[1]);
        sys1(SYS_close, b[0]);
        sys1(SYS_close, b[1]);
    }
    check("100 pairs of sockets sent to each other", rounds == 100, r);
}

static void test_wait_and_priority(void) {
    int info[32];
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, 7);
    }
    i64 r = sys4(SYS_waitid, 1, child, info, 4 | 0x1000000);
    check("waitid WNOWAIT tells an exit", r == 0 && info[0] == 17 && info[2] == 1 && info[4] == child && info[6] == 7, r);
    r = sys4(SYS_waitid, 0, 0, info, 4);
    check("waitid reaps it", r == 0 && info[4] == child, r);
    r = sys4(SYS_waitid, 0, 0, info, 4);
    check("waitid with no child", r == -ECHILD, r);
    r = sys4(SYS_waitid, 0, 0, info, 1);
    check("waitid that waits for nothing", r == -EINVAL, r);

    child = sys0(SYS_fork);
    if (child == 0) {
        sys0(SYS_pause);
        sys1(SYS_exit, 1);
    }
    r = sys4(SYS_waitid, 1, child, info, 4 | 1);
    check("waitid WNOHANG while it runs", r == 0 && info[0] == 0 && info[4] == 0, r);
    r = sys2(SYS_getpriority, 0, child);
    check("getpriority of a child", r == 20, r);
    r = sys3(SYS_setpriority, 0, child, 5);
    i64 now = sys2(SYS_getpriority, 0, child);
    check("setpriority to 5", r == 0 && now == 15, now);
    r = sys1(SYS_getsid, child);
    check("getsid of a child", r == sys1(SYS_getsid, 0) && r > 0, r);
    r = sys2(SYS_kill, child, 9);
    r = sys4(SYS_waitid, 1, child, info, 4);
    check("waitid tells a kill in pause", r == 0 && info[2] == 2 && info[6] == 9, info[2]);

    static u64 stack[512];
    u64 flags = 17;
    __asm__ __volatile__(
        "syscall\n test %%rax, %%rax\n jnz 1f\n"
        "mov %%rsp, %%rdi\n sub %%rbx, %%rdi\n mov $60, %%eax\n syscall\n 1:"
        : "=a"(child)
        : "a"((u64)SYS_clone), "D"(flags), "S"(&stack[510]), "d"(0), "b"(&stack[510])
        : "rcx", "r11", "memory");
    r = sys4(SYS_waitid, 1, child, info, 4);
    check("clone gives the child its stack", child > 0 && r == 0 && info[6] == 0, info[6]);
}

/* Reads that lxk's read-ahead runs serve see every change lxk makes to the
 * file: a write through another descriptor or the same one, a truncate, and
 * a file renamed over the name. Each change lands on a page the reads before
 * it have already read ahead. */
#define RA_PAGE 4096

static void ra_fill(char *page, char c) {
    for (int i = 0; i < RA_PAGE; i++) {
        page[i] = c;
    }
}

/* The first byte of the next page `fd` reads; 0 at the end of the file, '?'
 * for a short read or an error. */
static char ra_next(i64 fd) {
    char page[RA_PAGE];
    page[0] = 0;
    i64 r = sys3(SYS_read, fd, page, RA_PAGE);
    if (r == 0) {
        return 0;
    }
    return r == RA_PAGE ? page[0] : '?';
}

/* Read `count` pages of `fd` in order from page `first`: how many begin as
 * ra_write_pages made them. */
static int ra_in_order(i64 fd, int first, int count, char base) {
    int seen = 0;
    for (int p = first; p < first + count; p++) {
        seen += ra_next(fd) == base + p;
    }
    return seen;
}

static void ra_write_pages(i64 fd, int pages, char base, int step) {
    char page[RA_PAGE];
    for (int p = 0; p < pages; p++) {
        ra_fill(page, (char)(base + p * step));
        sys3(SYS_write, fd, page, RA_PAGE);
    }
}

/* The first byte of page `page` of `path`, through a descriptor opened now. */
static char ra_page_of(const char *path, int page) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    sys3(SYS_lseek, fd, page * RA_PAGE, 0);
    char c = ra_next(fd);
    sys1(SYS_close, fd);
    return c;
}

static void test_read_ahead_coherence(void) {
    static const char path[] = "/tmp/c6-ra";
    static const char other[] = "/tmp/c6-ra-other";
    i64 w = sys3(SYS_open, path, 01102, 0644);
    check("read-ahead: a file of pages", w >= 0, w);
    ra_write_pages(w, 16, 'a', 1);
    i64 fd = sys3(SYS_open, path, 0, 0);
    int seen = ra_in_order(fd, 0, 3, 'a');
    sys4(SYS_pwrite64, w, "W", 1, 3 * RA_PAGE);
    char c = ra_next(fd);
    check("read-ahead: a write through another descriptor is read", seen == 3 && c == 'W', c);

    i64 writer = sys3(SYS_open, path, 01, 0);
    sys4(SYS_pwrite64, writer, "N", 1, 3 * RA_PAGE);
    sys1(SYS_close, writer);
    c = ra_page_of(path, 3);
    check("read-ahead: a page written through another descriptor is read anew once reopened",
          c == 'N', c);

    seen = ra_in_order(fd, 4, 2, 'a');
    i64 r = sys2(SYS_ftruncate, w, 6 * RA_PAGE);
    c = ra_next(fd);
    check("read-ahead: a page truncated away is gone", seen == 2 && r == 0 && c == 0, c);

    sys3(SYS_lseek, w, 0, 0);
    seen = ra_in_order(w, 0, 3, 'a');
    sys4(SYS_pwrite64, w, "V", 1, 3 * RA_PAGE);
    c = ra_next(w);
    check("read-ahead: a write through the same descriptor is read", seen == 3 && c == 'V', c);

    i64 o = sys3(SYS_open, other, 01102, 0644);
    ra_write_pages(o, 8, 'Z', 0);
    sys1(SYS_close, o);
    i64 old = sys3(SYS_open, path, 0, 0);
    seen = ra_in_order(old, 0, 3, 'a');
    r = sys2(SYS_rename, other, path);
    i64 fresh = sys3(SYS_open, path, 0, 0);
    sys3(SYS_lseek, fresh, 3 * RA_PAGE, 0);
    c = ra_next(fresh);
    check("read-ahead: a file renamed over the name is read anew", seen == 3 && r == 0 && c == 'Z', c);
    c = ra_next(old);
    check("read-ahead: a descriptor on the replaced file reads its own bytes", c == 'V', c);
    sys1(SYS_close, fresh);
    sys1(SYS_close, old);
    sys1(SYS_close, fd);
    sys1(SYS_close, w);
    sys1(SYS_unlink, path);
}

/* Reads at the position that lxk's read-ahead runs serve move it in lxk
 * alone. Each row reads some pages in order, then uses the position in one
 * other way, which must see it where the reads left it. */
#define POS_PAGES 40

/* The child of a fork reads the next page of `fd`: its first byte. */
static int ra_child_next(i64 fd) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, ra_next(fd));
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return (status >> 8) & 0xff;
}

static void test_read_position_shared(const char *path) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    int seen = ra_in_order(fd, 0, 3, '0');
    i64 twin = sys1(SYS_dup, fd);
    char c = ra_next(twin);
    char d = ra_next(fd);
    check("position: a dup reads on from it and moves it", seen == 3 && c == '3' && d == '4', c);

    c = ra_child_next(fd);
    d = ra_next(fd);
    check("position: a forked child reads on from it and moves it", c == '5' && d == '6', c);

    i64 own = sys3(SYS_open, path, 0, 0);
    c = ra_next(own);
    d = ra_next(fd);
    check("position: another open has its own", c == '0' && d == '7', c);
    sys1(SYS_close, own);

    sys1(SYS_close, fd);
    c = ra_next(twin);
    check("position: a dup keeps it when the first descriptor closes", c == '8', c);
    sys1(SYS_close, twin);

    fd = sys3(SYS_open, path, 0, 0);
    c = ra_next(fd);
    check("position: a descriptor's number opened again starts at 0", c == '0', c);
    sys1(SYS_close, fd);
}

static void test_read_position_seeks(const char *path) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    int seen = ra_in_order(fd, 0, 3, '0');
    i64 r = sys3(SYS_lseek, fd, 0, 1);
    check("position: lseek tells it", seen == 3 && r == 3 * RA_PAGE, r);
    r = sys3(SYS_lseek, fd, RA_PAGE, 1);
    char c = ra_next(fd);
    check("position: lseek moves on from it", r == 4 * RA_PAGE && c == '4', r);
    r = sys3(SYS_lseek, fd, -6 * RA_PAGE, 1);
    c = ra_next(fd);
    check("position: a refused lseek leaves it", r == -22 && c == '5', r);
    r = sys3(SYS_lseek, fd, -RA_PAGE, 2);
    c = ra_next(fd);
    check("position: lseek from the end moves it", r == (POS_PAGES - 1) * RA_PAGE
          && c == '0' + POS_PAGES - 1, r);

    sys3(SYS_lseek, fd, 0, 0);
    seen = ra_in_order(fd, 0, 2, '0');
    char page[RA_PAGE];
    r = sys4(SYS_pread64, fd, page, RA_PAGE, 9 * RA_PAGE);
    c = ra_next(fd);
    check("position: pread leaves it", seen == 2 && r == RA_PAGE && page[0] == '9' && c == '2', c);
    sys1(SYS_close, fd);
}

/* A read of a whole run goes to the host itself, at the host's position. */
static void test_read_position_large(const char *path) {
    static char big[32 * RA_PAGE];
    i64 fd = sys3(SYS_open, path, 0, 0);
    int seen = ra_in_order(fd, 0, 2, '0');
    i64 r = sys3(SYS_read, fd, big, sizeof big);
    char c = ra_next(fd);
    check("position: a large read starts at it and moves it",
          seen == 2 && r == (i64)sizeof big && big[0] == '2' && c == '0' + 34, big[0]);
    sys1(SYS_close, fd);
}

static void test_read_position_writes(void) {
    static const char path[] = "/tmp/c6-pos-w";
    i64 fd = sys3(SYS_open, path, 01102, 0644);
    ra_write_pages(fd, 8, 'a', 1);
    sys3(SYS_lseek, fd, 0, 0);
    int seen = ra_in_order(fd, 0, 2, 'a');
    i64 r = sys3(SYS_write, fd, "W", 1);
    i64 at = sys3(SYS_lseek, fd, 0, 1);
    char page[RA_PAGE];
    sys4(SYS_pread64, fd, page, RA_PAGE, 2 * RA_PAGE);
    check("position: a write goes at it and moves it",
          seen == 2 && r == 1 && at == 2 * RA_PAGE + 1 && page[0] == 'W' && page[1] == 'c', at);
    sys1(SYS_close, fd);

    i64 app = sys3(SYS_open, path, 02 | O_APPEND_, 0);
    at = sys3(SYS_lseek, app, 0, 1);
    seen = ra_in_order(app, 0, 2, 'a');
    check("position: an O_APPEND open starts at 0", at == 0 && seen == 2, at);
    r = sys3(SYS_write, app, "E", 1);
    at = sys3(SYS_lseek, app, 0, 1);
    sys4(SYS_pread64, app, page, 1, 8 * RA_PAGE);
    check("position: an O_APPEND write goes at the end and leaves it there",
          seen == 2 && r == 1 && at == 8 * RA_PAGE + 1 && page[0] == 'E', at);
    sys3(SYS_lseek, app, 3 * RA_PAGE, 0);
    char c = ra_next(app);
    check("position: an O_APPEND descriptor reads where it seeks", c == 'd', c);
    sys1(SYS_close, app);
    sys1(SYS_unlink, path);
}

static void test_read_position_copy(const char *path) {
    static const char to[] = "/tmp/c6-pos-c";
    i64 fd = sys3(SYS_open, path, 0, 0);
    i64 out = sys3(SYS_open, to, 01102, 0644);
    int seen = ra_in_order(fd, 0, 2, '0');
    i64 r = sys6(SYS_copy_file_range, fd, 0, out, 0, RA_PAGE, 0);
    char page[RA_PAGE];
    page[0] = 0;
    sys4(SYS_pread64, out, page, RA_PAGE, 0);
    char c = ra_next(fd);
    check("position: copy_file_range reads at it and moves it",
          seen == 2 && r == RA_PAGE && page[0] == '2' && c == '3', c);
    sys1(SYS_close, out);
    sys1(SYS_close, fd);

    /* Pages 2 on, from the position, to page 0 and then onto themselves. */
    i64 w = sys3(SYS_open, to, 01102, 0644);
    ra_write_pages(w, 4, 'a', 1);
    i64 in = sys3(SYS_open, to, 0, 0);
    seen = ra_in_order(in, 0, 2, 'a');
    i64 onto = 2 * RA_PAGE;
    i64 met = sys6(SYS_copy_file_range, in, 0, w, (i64)&onto, RA_PAGE, 0);
    i64 start = 0;
    r = sys6(SYS_copy_file_range, in, 0, w, (i64)&start, RA_PAGE, 0);
    check("position: copy_file_range compares ranges from it",
          seen == 2 && met == -EINVAL && r == RA_PAGE, r);
    sys1(SYS_close, in);
    sys1(SYS_close, w);
    sys1(SYS_unlink, to);
}

/* The start of the lock another process holds on `fd`'s file, in pages. */
static int ra_child_lock_page(i64 fd) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct flock64 held = {1, 0, 0, 0, 0};
        i64 r = sys3(SYS_fcntl, fd, F_GETLK_, &held);
        sys1(SYS_exit, r == 0 ? held.start / RA_PAGE : 99);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return (status >> 8) & 0xff;
}

/* A child that may write ten bytes past page 2: how many of a hundred
 * written at `fd`'s position go. */
static int ra_child_limited_write(i64 fd) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        u64 lim[2] = {2 * RA_PAGE + 10, 2 * RA_PAGE + 10};
        sys4(SYS_prlimit64, 0, RLIMIT_FSIZE, lim, 0);
        char text[100] = {0};
        sys1(SYS_exit, sys3(SYS_write, fd, text, sizeof text));
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return (status >> 8) & 0xff;
}

static void test_read_position_limits(const char *path) {
    i64 fd = sys3(SYS_open, path, 02, 0);
    int seen = ra_in_order(fd, 0, 2, '0');
    struct flock64 here = {1, 1, 0, 1, 0};
    i64 r = sys3(SYS_fcntl, fd, F_SETLK_, &here);
    int page = ra_child_lock_page(fd);
    check("position: a lock from it starts there", seen == 2 && r == 0 && page == 2, page);
    int wrote = ra_child_limited_write(fd);
    check("position: RLIMIT_FSIZE counts from it", wrote == 10, wrote);
    sys1(SYS_close, fd);
}

static void test_read_position_sendfile(const char *path) {
    static const char to[] = "/tmp/c6-pos-s";
    i64 fd = sys3(SYS_open, path, 0, 0);
    i64 out = sys3(SYS_open, to, 01102, 0644);
    int seen = ra_in_order(fd, 0, 2, '0');
    i64 r = sys4(SYS_sendfile, out, fd, 0, RA_PAGE);
    char page[RA_PAGE];
    page[0] = 0;
    sys4(SYS_pread64, out, page, RA_PAGE, 0);
    char c = ra_next(fd);
    check("position: sendfile reads at it and moves it",
          seen == 2 && r == RA_PAGE && page[0] == '2' && c == '3', c);

    /* The target's position is the one its own reads left. */
    ra_write_pages(out, 3, 'p', 1);
    sys3(SYS_lseek, out, 0, 0);
    c = ra_next(out);
    r = sys4(SYS_sendfile, out, fd, 0, RA_PAGE);
    sys4(SYS_pread64, out, page, RA_PAGE, RA_PAGE);
    check("position: sendfile writes at the target's", c == '2' && r == RA_PAGE && page[0] == '4',
          page[0]);
    sys1(SYS_close, out);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, to);
}

#define SYS_io_uring_setup 425
#define SYS_io_uring_enter 426
#define RING_OFF_CQ 0x8000000
#define RING_OFF_SQES 0x10000000
#define RING_READ 22

static u32 *ring_word(char *ring, u32 at) {
    return (u32 *)(ring + at);
}

/* A one-entry io_uring reads `n` bytes at `fd`'s own position into `to`: the
 * completion's result. struct io_uring_params gives the offsets, in words. */
static i64 ring_read_here(i64 fd, char *to, i64 n) {
    u32 params[30] = {0};
    i64 ring = sys2(SYS_io_uring_setup, 1, params);
    if (ring < 0) {
        return ring;
    }
    char *asked = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, 0);
    char *done = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, RING_OFF_CQ);
    u64 *sqe = (u64 *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, RING_OFF_SQES);
    const u32 *sq = params + 10;
    const u32 *cq = params + 20;
    i64 got = -1;
    if ((i64)asked > 0 && (i64)done > 0 && (i64)sqe > 0) {
        sqe[0] = RING_READ | ((u64)fd << 32);
        sqe[1] = (u64)-1;
        sqe[2] = (u64)to;
        sqe[3] = (u64)n;
        *ring_word(asked, sq[6]) = 0;
        *(volatile u32 *)ring_word(asked, sq[1]) = 1;
        sys6(SYS_io_uring_enter, ring, 1, 1, 1, 0, 0);
        got = *(volatile int *)(done + cq[5] + 8);
    }
    sys2(SYS_munmap, asked, RA_PAGE);
    sys2(SYS_munmap, done, RA_PAGE);
    sys2(SYS_munmap, sqe, RA_PAGE);
    sys1(SYS_close, ring);
    return got;
}

/* struct io_uring_getevents_arg: what io_uring_enter's argument points at
   under IORING_ENTER_EXT_ARG. */
struct ring_limit {
    u64 sigmask;
    u32 sigmask_size;
    u32 pad;
    u64 timespec;
};
#define RING_GETEVENTS 1
#define RING_EXT_ARG 8
#define RING_FEAT_EXT_ARG (1u << 8)

static i64 ms_since(const struct timespec64 *then) {
    struct timespec64 now;
    sys2(SYS_clock_gettime, 1, &now);
    return (now.sec - then->sec) * 1000 + (now.nsec - then->nsec) / 1000000;
}

/* Enter `ring` with `submit` entries and wait `ms` at most for one
   completion. */
static i64 ring_wait(i64 ring, i64 submit, i64 ms) {
    struct timespec64 t = {ms / 1000, (ms % 1000) * 1000000};
    struct ring_limit limit = {0, 0, 0, (u64)&t};
    return sys6(SYS_io_uring_enter, ring, submit, 1, RING_GETEVENTS | RING_EXT_ARG, (i64)&limit, sizeof(limit));
}

/* io_uring_enter's bounded wait. */
static void test_ring_wait_ends(void) {
    u32 params[30] = {0};
    i64 ring = sys2(SYS_io_uring_setup, 1, params);
    char *asked = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, 0);
    char *done = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, RING_OFF_CQ);
    u64 *sqe = (u64 *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, ring, RING_OFF_SQES);
    if (ring < 0 || (i64)asked <= 0 || (i64)done <= 0 || (i64)sqe <= 0) {
        check("ring wait: a ring", 0, ring);
        return;
    }
    const u32 *sq = params + 10;
    const u32 *cq = params + 20;
    check("ring wait: the ring says it takes a limit", (params[5] & RING_FEAT_EXT_ARG) != 0, params[5]);
    struct timespec64 start;
    sys2(SYS_clock_gettime, 1, &start);
    i64 r = ring_wait(ring, 0, 30);
    i64 took = ms_since(&start);
    check("ring wait: nothing by the limit is ETIME", r == -ETIME, r);
    check("ring wait: and not before it", took >= 30, took);
    r = ring_wait(ring, 0, 0);
    check("ring wait: a limit of nothing is ETIME at once", r == -ETIME, r);
    struct ring_limit limit = {0, 0, 0, 1};
    r = sys6(SYS_io_uring_enter, ring, 0, 1, RING_GETEVENTS | RING_EXT_ARG, (i64)&limit, sizeof(limit) - 8);
    check("ring wait: an argument of another size is EINVAL", r == -EINVAL, r);
    r = sys6(SYS_io_uring_enter, ring, 0, 1, RING_GETEVENTS | RING_EXT_ARG, (i64)&limit, sizeof(limit));
    check("ring wait: a limit that is not there is EFAULT", r == -EFAULT, r);
    r = sys6(SYS_io_uring_enter, -1, 0, 1, RING_GETEVENTS | RING_EXT_ARG, (i64)&limit, 0);
    check("ring wait: no ring is EBADF before either", r == -EBADF, r);
    sqe[0] = 0;
    *ring_word(asked, sq[6]) = 0;
    *(volatile u32 *)ring_word(asked, sq[1]) = 1;
    r = sys6(SYS_io_uring_enter, ring, 1, 1, RING_GETEVENTS | RING_EXT_ARG, (i64)&limit, 0);
    check("ring wait: an entry is submitted whatever the argument", r == 1, r);
    *(volatile u32 *)ring_word(done, cq[0]) = 1;

    int ends[2];
    char got = 0;
    sys1(SYS_pipe, ends);
    sqe[0] = RING_READ | ((u64)ends[0] << 32);
    sqe[1] = (u64)-1;
    sqe[2] = (u64)&got;
    sqe[3] = 1;
    *(volatile u32 *)ring_word(asked, sq[1]) = 2;
    sys2(SYS_clock_gettime, 1, &start);
    r = ring_wait(ring, 1, 30);
    took = ms_since(&start);
    check("ring wait: one that submits gives the count, not ETIME", r == 1, r);
    check("ring wait: also at the limit", took >= 30, took);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(30);
        sys3(SYS_write, ends[1], "!", 1);
        sys1(SYS_exit, 0);
    }
    sys2(SYS_clock_gettime, 1, &start);
    r = ring_wait(ring, 0, 20000);
    took = ms_since(&start);
    u32 second = 1 & *ring_word(done, cq[2]);
    check("ring wait: a completion ends it before the limit",
          r == 0 && took < 10000 && *(volatile int *)(done + cq[5] + second * 16 + 8) == 1 && got == '!', r);
    r = ring_wait(ring, 0, 20000);
    check("ring wait: one already there needs none", r == 0, r);
    int status;
    sys4(SYS_wait4, child, &status, 0, 0);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    sys2(SYS_munmap, asked, RA_PAGE);
    sys2(SYS_munmap, done, RA_PAGE);
    sys2(SYS_munmap, sqe, RA_PAGE);
    sys1(SYS_close, ring);
}

static void test_read_position_ring(const char *path) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    int seen = ra_in_order(fd, 0, 2, '0');
    static char page[RA_PAGE];
    i64 r = ring_read_here(fd, page, RA_PAGE);
    char c = ra_next(fd);
    check("position: an io_uring read starts at it and moves it",
          seen == 2 && r == RA_PAGE && page[0] == '2' && c == '3', r);
    sys1(SYS_close, fd);
}

static void test_directory_position(void) {
    static char list[RA_PAGE];
    i64 dir = sys3(SYS_open, "/tmp", O_DIRECTORY_, 0);
    i64 r = sys3(SYS_lseek, dir, 0, 0);
    i64 n;
    i64 listed = 0;
    while ((n = sys3(SYS_getdents64, dir, list, sizeof list)) > 0) {
        listed += n;
    }
    i64 at = sys3(SYS_lseek, dir, 0, 1);
    check("position: listing a directory moves it", r == 0 && listed > 0 && at > 0, at);
    sys1(SYS_close, dir);
}

static void test_read_position(void) {
    static const char path[] = "/tmp/c6-pos";
    i64 w = sys3(SYS_open, path, 01102, 0644);
    ra_write_pages(w, POS_PAGES, '0', 1);
    sys1(SYS_close, w);
    test_read_position_shared(path);
    test_read_position_seeks(path);
    test_read_position_large(path);
    test_read_position_writes();
    test_read_position_sendfile(path);
    test_read_position_copy(path);
    test_read_position_ring(path);
    test_read_position_limits(path);
    test_directory_position();
    sys1(SYS_unlink, path);
}

/* A page of initialised data that is a whole page of the file: lxk keeps
 * it in its page cache between execs and maps it copy-on-write. */
static volatile char kept_page[4096] __attribute__((aligned(4096))) = {1, 2, 3};

/* What a fresh exec of c6test finds first in kept_page. */
static int kept_byte(void) {
    return kept_page[0];
}

/* A fresh exec of c6test that stores into kept_page and exits. */
static int kept_store(void) {
    kept_page[0] = 6;
    return 0;
}

/* The exit code of `path` run with the word `mode`. */
static int run_mode(const char *path, char *mode) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        char *argv[] = {"c6test", mode, 0};
        char *envp[] = {0};
        sys3(SYS_execve, path, argv, envp);
        sys1(SYS_exit, 99);
    }
    return (status_of(child) >> 8) & 0xff;
}

/* The exit code of `path` run as `kept-byte`. */
static int kept_byte_of(const char *path) {
    return run_mode(path, "kept-byte");
}

/* Copy the file open on `from` to a new file at `to`: 0, or -1. */
static int copy_file_to(i64 from, const char *to) {
    static char chunk[65536];
    i64 out = sys3(SYS_open, to, 01101, 0755);
    if (out < 0) {
        return -1;
    }
    i64 n = 0;
    while ((n = sys3(SYS_read, from, chunk, sizeof chunk)) > 0) {
        if (sys3(SYS_write, out, chunk, n) != n) {
            n = -1;
            break;
        }
    }
    sys1(SYS_close, out);
    return n == 0 ? 0 : -1;
}

/* Where in the ELF file open on `fd` the byte loaded at `addr` lies: the
 * file offset, or -1 when no load holds it in the file. */
static i64 file_offset_of(i64 fd, u64 addr) {
    unsigned char head[64];
    if (sys4(SYS_pread64, fd, head, 64, 0) != 64) {
        return -1;
    }
    u64 phoff = *(u64 *)(head + 32);
    unsigned short phentsize = *(unsigned short *)(head + 54);
    unsigned short phnum = *(unsigned short *)(head + 56);
    for (unsigned short i = 0; i < phnum; i++) {
        unsigned char ph[56];
        if (sys4(SYS_pread64, fd, ph, 56, phoff + (u64)i * phentsize) != 56) {
            return -1;
        }
        u64 offset = *(u64 *)(ph + 8);
        u64 vaddr = *(u64 *)(ph + 16);
        u64 filesz = *(u64 *)(ph + 32);
        if (*(u32 *)ph == 1 && vaddr <= addr && addr < vaddr + filesz) {
            return (i64)(offset + (addr - vaddr));
        }
    }
    return -1;
}

/* Pages lxk keeps for the next exec of a program stay the file's: a store
 * through a mapping copies the page, for a fork's parent and child alike,
 * and a program rewritten on disk runs its new bytes. */
static void test_kept_program_pages(void) {
    int first = kept_page[0];
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        kept_page[0] = 7;
        sys1(SYS_exit, kept_page[0]);
    }
    kept_page[0] = 5;
    int theirs = (status_of(child) >> 8) & 0xff;
    int fresh = kept_byte_of("/proc/self/exe");
    check("kept pages: a parent and child each keep their own stores, and exec sees neither",
          first == 1 && theirs == 7 && kept_page[0] == 5 && fresh == 1, fresh);
    kept_page[0] = 1;
    int stored = run_mode("/proc/self/exe", "kept-store");
    fresh = kept_byte_of("/proc/self/exe");
    check("kept pages: a program's own store stays its own", stored == 0 && fresh == 1, fresh);

    static const char copy[] = "/tmp/c6-kept";
    i64 me = sys3(SYS_open, "/proc/self/exe", 0, 0);
    i64 at = file_offset_of(me, (u64)kept_page);
    int copied = copy_file_to(me, copy);
    sys1(SYS_close, me);
    int before = kept_byte_of(copy);
    i64 w = sys3(SYS_open, copy, 01, 0);
    i64 wrote = sys4(SYS_pwrite64, w, "\x09", 1, at);
    sys1(SYS_close, w);
    int after = kept_byte_of(copy);
    check("kept pages: a program rewritten between two execs runs its new bytes",
          at > 0 && copied == 0 && before == 1 && wrote == 1 && after == 9, after);
    sys1(SYS_unlink, copy);
}

static void test_file_calls(void) {
    static const char path[] = "/tmp/c6calls";
    i64 fd = sys3(SYS_open, path, 0102, 0644);
    check("a file to change", fd >= 0, fd);
    sys3(SYS_write, fd, "0123456789", 10);
    i64 r = sys4(SYS_fadvise64, fd, 0, 0, 3);
    check("fadvise on a file", r == 0, r);
    r = sys4(SYS_fadvise64, fd, 0, 0, 9);
    check("fadvise with no such advice", r == -EINVAL, r);
    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    r = sys4(SYS_fadvise64, ends[0], 0, 0, 3);
    check("fadvise on a pipe", r == -ESPIPE, r);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);

    /* 4 MiB of one shared mapping, stored to, then read from the file. */
    u64 bytes = 4 << 20;
    r = sys2(SYS_ftruncate, fd, bytes);
    volatile char *map = (volatile char *)sys6(SYS_mmap, 0, bytes, PROT_RW, MAP_SHARED, fd, 0);
    if ((i64)map > 0) {
        for (u64 at = 0; at < bytes; at += 4096) {
            map[at] = 'm';
        }
        r = sys3(SYS_msync, map, bytes, 4);
        u64 lost = 0;
        for (u64 at = 0; at < bytes; at += 4096) {
            char got = 0;
            sys4(SYS_pread64, fd, &got, 1, at);
            lost += got != 'm';
        }
        check("every page of a large shared mapping reaches the file", r == 0 && lost == 0, lost);
        sys2(SYS_munmap, map, bytes);
    } else {
        check("a large shared mapping", 0, (i64)map);
    }
    sys1(SYS_close, fd);

    u64 st[18];
    r = sys2(SYS_truncate, path, 4);
    sys2(SYS_stat, path, st);
    check("truncate by path", r == 0 && st[6] == 4, st[6]);
    r = sys2(SYS_truncate, "/tmp", 4);
    check("truncate a directory", r == -21, r);
    r = sys2(SYS_chmod, path, 06755);
    sys2(SYS_stat, path, st);
    check("chmod keeps the set-ID bits", r == 0 && (st[3] & 07777) == 06755, st[3] & 07777);
    sys1(SYS_unlink, path);
}

/* The first page of `fd`, shared. */
static volatile char *map_shared(i64 fd, i64 prot) {
    return (volatile char *)sys6(SYS_mmap, 0, 4096, prot, MAP_SHARED, fd, 0);
}

/* A new file at `path` holding one page of `fill`, open for both. */
static i64 page_file(const char *path, char fill) {
    static char page[4096];
    for (int i = 0; i < 4096; i++) {
        ((volatile char *)page)[i] = fill;
    }
    i64 fd = sys3(SYS_open, path, 0302, 0644); /* O_RDWR|O_CREAT|O_EXCL */
    sys4(SYS_pwrite64, fd, page, 4096, 0);
    return fd;
}

/* The byte the file holds at `at`. */
static i64 file_byte(i64 fd, i64 at) {
    char got = 0;
    i64 r = sys4(SYS_pread64, fd, &got, 1, at);
    return r == 1 ? got : r;
}

static i64 exit_code_of(i64 child) {
    int status = -1;
    sys4(SYS_wait4, child, &status, 0, 0);
    return status;
}

/* A store to a shared file mapping reaches the file, whichever process
 * made it and however the page came to be writable, and only a page that
 * was stored to is written back. */
static void test_shared_file_stores(void) {
    static const char path[] = "/tmp/c6shared";
    static const char next[] = "/tmp/c6shared.new";
    i64 fd = page_file(path, 'o');
    check("a file to share", fd >= 0, fd);

    volatile char *map = map_shared(fd, PROT_RW);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        map[0] = 'a';
        sys1(SYS_exit, sys3(SYS_msync, map, 4096, MS_SYNC) != 0);
    }
    i64 status = exit_code_of(child);
    i64 got = file_byte(fd, 0);
    check("a fork child's store and msync reach the file", status == 0 && got == 'a', got);

    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    child = sys0(SYS_fork);
    if (child == 0) {
        char go = 0;
        sys3(SYS_read, ends[0], &go, 1);
        map[1] = 'b';
        sys1(SYS_exit, 0);
    }
    sys2(SYS_munmap, map, 4096);
    sys3(SYS_write, ends[1], "g", 1);
    exit_code_of(child);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    got = file_byte(fd, 1);
    check("a child's store after the parent unmaps reaches the file", got == 'b', got);

    map = map_shared(fd, PROT_READ);
    i64 r = sys3(SYS_mprotect, map, 4096, PROT_RW);
    if (r == 0) {
        map[2] = 'c';
        r = sys3(SYS_msync, map, 4096, MS_SYNC);
    }
    got = file_byte(fd, 2);
    check("a store after mprotect allows it reaches the file", r == 0 && got == 'c', got);

    /* The page is clean now: neither exit nor munmap may write it. */
    child = sys0(SYS_fork);
    if (child == 0) {
        char seen = map[2];
        sys4(SYS_pwrite64, fd, "w", 1, 3);
        sys1(SYS_exit, seen != 'c');
    }
    status = exit_code_of(child);
    got = file_byte(fd, 3);
    check("a child's exit writes back no clean page", status == 0 && got == 'w', got);
    sys2(SYS_munmap, map, 4096);
    got = file_byte(fd, 3);
    check("munmap writes back no clean page", got == 'w', got);

    /* A system call's store is a store. It goes to a second mapping of the
     * page: lxk may reach the first one's page at the address the program
     * has it at, and its CPU would mark that store for it. */
    volatile char *other = map_shared(fd, PROT_RW);
    map = map_shared(fd, PROT_RW);
    sys1(SYS_pipe, ends);
    sys3(SYS_write, ends[1], "k", 1);
    r = sys3(SYS_read, ends[0], map + 4, 1);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    got = file_byte(fd, 4);
    check("a read into a shared mapping reaches the file", r == 1 && got == 'k', got);
    sys2(SYS_munmap, other, 4096);

    /* A mapping put over a shared one takes its place, not its pages. */
    map = map_shared(fd, PROT_RW);
    map[5] = 'f';
    r = sys6(SYS_mmap, (i64)map, 4096, PROT_RW, MAP_SHARED | MAP_ANON | MAP_FIXED, -1, 0);
    i64 fresh = map[5];
    sys2(SYS_munmap, map, 4096);
    got = file_byte(fd, 5);
    check("a mapping put over a shared one leaves the file alone",
          r == (i64)map && fresh == 0 && got == 'f', got);

    /* The exit itself writes the page: the child is not reaped yet. */
    map = map_shared(fd, PROT_RW);
    child = sys0(SYS_fork);
    if (child == 0) {
        map[6] = 'e';
        sys1(SYS_exit, 0);
    }
    int info[32];
    r = sys4(SYS_waitid, 1, child, info, 4 | 0x1000000); /* WEXITED | WNOWAIT */
    got = file_byte(fd, 6);
    check("an exited child's store is in the file before its parent waits", r == 0 && got == 'e', got);
    exit_code_of(child);
    sys2(SYS_munmap, map, 4096);

    /* A reader's mapping of the page outlives the writer's. The fsync lets
     * other opens see the file fd made. */
    sys1(SYS_fsync, fd);
    i64 ro = sys3(SYS_open, path, 0, 0);
    volatile char *reader = map_shared(ro, PROT_READ);
    i64 rw = sys3(SYS_open, path, 2, 0);
    map = map_shared(rw, PROT_RW);
    map[7] = 'v';
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, rw);
    rw = sys3(SYS_open, path, 0, 0);
    got = file_byte(rw, 7);
    check("a writer's store is in the file while a reader still maps it",
          got == 'v' && reader[7] == 'v', got);
    sys1(SYS_close, rw);
    sys2(SYS_munmap, reader, 4096);

    /* 10 MiB: two processes' worth is more than lxk's page cache holds. */
    u64 bytes = 10 << 20;
    sys2(SYS_ftruncate, fd, bytes);
    map = (volatile char *)sys6(SYS_mmap, 0, bytes, PROT_RW, MAP_SHARED, fd, 0);
    child = sys0(SYS_fork);
    if (child == 0) {
        map[bytes - 1] = 'z';
        sys1(SYS_exit, 0);
    }
    status = exit_code_of(child);
    got = file_byte(fd, bytes - 1);
    check("a fork shares a large file mapping", child > 0 && status == 0 && got == 'z', got);
    sys2(SYS_munmap, map, bytes);
    sys2(SYS_ftruncate, fd, 4096);

    volatile char *read_only = map_shared(ro, PROT_READ);
    r = sys3(SYS_mprotect, read_only, 4096, PROT_RW);
    check("mprotect cannot make a read-only file's shared page writable", r == -EACCES, r);
    sys2(SYS_munmap, read_only, 4096);
    sys1(SYS_close, ro);

    /* The name goes to a new file while the old one is still mapped. */
    map = map_shared(fd, PROT_RW);
    sys1(SYS_unlink, path);
    i64 second = page_file(path, 'n');
    volatile char *newer = map_shared(second, PROT_RW);
    got = newer[0];
    check("a file made again under a mapped file's name has its own pages", got == 'n', got);
    map[0] = 'x';
    volatile char *again = map_shared(fd, PROT_READ);
    got = again[0];
    check("a mapping of the unlinked file still shares its page", got == 'x', got);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, map, 4096);
    sys2(SYS_munmap, newer, 4096);
    got = file_byte(second, 0);
    check("the old file's stores stay out of the new one", got == 'n', got);
    sys1(SYS_close, fd);

    map = map_shared(second, PROT_RW);
    i64 third = page_file(next, 'r');
    r = sys2(SYS_rename, next, path);
    newer = map_shared(third, PROT_RW);
    got = newer[0];
    check("a file renamed over a mapped one has its own pages", r == 0 && got == 'r', got);
    i64 named = sys3(SYS_open, path, 2, 0);
    again = map_shared(named, PROT_READ);
    newer[0] = 's';
    got = again[0];
    check("a renamed file is one file under its new name", got == 's', got);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, newer, 4096);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, named);
    sys1(SYS_close, third);
    sys1(SYS_close, second);
    sys1(SYS_unlink, path);
}

/* A file goes by its new name once a directory above it is renamed, and a
 * new file at its old name is another file. */
static void test_shared_file_under_renamed_dir(void) {
    static const char top[] = "/tmp/c6maps";
    static const char moved[] = "/tmp/c6maps.moved";
    static const char old_name[] = "/tmp/c6maps/in/f";
    static const char new_name[] = "/tmp/c6maps.moved/in/f";
    sys2(SYS_mkdir, top, 0755);
    sys2(SYS_mkdir, "/tmp/c6maps/in", 0755);
    i64 fd = page_file(old_name, 'd');
    volatile char *map = map_shared(fd, PROT_RW);
    i64 r = sys2(SYS_rename, top, moved);
    i64 named = sys3(SYS_open, new_name, 2, 0);
    volatile char *again = map_shared(named, PROT_RW);
    map[0] = 'm';
    again[1] = 'q';
    check("a file under a renamed directory shares its pages under its new name",
          r == 0 && again[0] == 'm' && map[1] == 'q', again[0]);
    volatile char *later = map_shared(fd, PROT_RW);
    later[2] = 'k';
    check("a descriptor opened before the rename maps the same pages", again[2] == 'k', again[2]);

    sys2(SYS_mkdir, top, 0755);
    sys2(SYS_mkdir, "/tmp/c6maps/in", 0755);
    i64 fresh = page_file(old_name, 'z');
    volatile char *newer = map_shared(fresh, PROT_RW);
    i64 got = newer[0];
    check("a new file at the moved file's old name has its own pages", got == 'z', got);
    newer[3] = 'y';
    sys2(SYS_munmap, newer, 4096);
    got = file_byte(named, 3);
    check("the new file's stores stay out of the moved one", got == 'd', got);
    got = file_byte(fresh, 3);
    check("and reach the new file", got == 'y', got);

    sys2(SYS_munmap, later, 4096);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, fresh);
    sys1(SYS_close, named);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, old_name);
    sys1(SYS_unlink, new_name);
    sys1(SYS_rmdir, "/tmp/c6maps/in");
    sys1(SYS_rmdir, "/tmp/c6maps.moved/in");
    sys1(SYS_rmdir, top);
    sys1(SYS_rmdir, moved);
}

/* A file under a renamed directory with a second name outside it is still
 * one file by both names. */
static void test_linked_file_under_renamed_dir(void) {
    static const char top[] = "/tmp/c6link";
    static const char moved[] = "/tmp/c6link.moved";
    static const char outside[] = "/tmp/c6link.g";
    sys2(SYS_mkdir, top, 0755);
    sys2(SYS_mkdir, "/tmp/c6link/in", 0755);
    i64 fd = page_file("/tmp/c6link/in/f", 'd');
    sys2(SYS_link, "/tmp/c6link/in/f", outside);
    i64 r = sys2(SYS_rename, top, moved);
    i64 other = sys3(SYS_open, outside, 2, 0);
    volatile char *map = map_shared(fd, PROT_RW);
    volatile char *again = map_shared(other, PROT_RW);
    map[0] = 'm';
    check("a file's name outside a renamed directory maps the same pages",
          r == 0 && again[0] == 'm', again[0]);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, other);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, outside);
    sys1(SYS_unlink, "/tmp/c6link.moved/in/f");
    sys1(SYS_rmdir, "/tmp/c6link.moved/in");
    sys1(SYS_rmdir, moved);
}

/* A file whose name under a directory was unlinked, while another name
 * keeps it, is not the new file of that name once the directory is
 * renamed. */
static void test_unlinked_name_under_renamed_dir(void) {
    static const char top[] = "/tmp/c6stale";
    static const char moved[] = "/tmp/c6stale.moved";
    static const char inner[] = "/tmp/c6stale/in/f";
    static const char outside[] = "/tmp/c6stale.g";
    sys2(SYS_mkdir, top, 0755);
    sys2(SYS_mkdir, "/tmp/c6stale/in", 0755);
    i64 old = page_file(inner, 'o');
    sys2(SYS_link, inner, outside);
    sys1(SYS_unlink, inner);
    i64 fresh = page_file(inner, 'n');
    volatile char *first = map_shared(old, PROT_RW);
    volatile char *second = map_shared(fresh, PROT_RW);
    i64 r = sys2(SYS_rename, top, moved);
    sys2(SYS_munmap, first, 4096);
    sys2(SYS_munmap, second, 4096);
    volatile char *newer = map_shared(fresh, PROT_RW);
    volatile char *older = map_shared(old, PROT_RW);
    i64 got = newer[0];
    check("a renamed directory's new file keeps its own pages", r == 0 && got == 'n', got);
    got = older[0];
    check("and the unlinked name's file keeps its", got == 'o', got);
    sys2(SYS_munmap, older, 4096);
    sys2(SYS_munmap, newer, 4096);
    sys1(SYS_close, fresh);
    sys1(SYS_close, old);
    sys1(SYS_unlink, outside);
    sys1(SYS_unlink, "/tmp/c6stale.moved/in/f");
    sys1(SYS_rmdir, "/tmp/c6stale.moved/in");
    sys1(SYS_rmdir, moved);
}

/* A thread forks a child; the child outlives the thread. The child is the
 * process's: its getppid() is the process. While the thread lives,
 * __WNOTHREAD in main finds no child of main's own; once it has ended, the
 * child is main's, as Linux hands an ended thread's children to another
 * thread of the group. main's blocking wait4, which only the child's exit
 * can end, reaps it. Go forks on one thread and waits on another. */
#define CLONE_THREAD_FLAGS 0x50F00 /* VM, FS, FILES, SIGHAND, THREAD, SYSVSEM */
#define WNOTHREAD 0x20000000
#define WNOWAIT 0x01000000
static volatile i64 forked_child;
static volatile int forker_state; /* 1 forked, 2 told to end, 3 ending */
static i64 group_pid;
static u64 forker_stack[1024] __attribute__((aligned(16)));

static void forker(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(300);
        sys1(SYS_exit, sys0(SYS_getppid) == group_pid ? 7 : 8);
    }
    forked_child = child;
    forker_state = 1;
    for (int i = 0; i < 400 && forker_state != 2; i++) {
        sleep_ms(5);
    }
    forker_state = 3;
    sys1(SYS_exit, 0); /* this thread only */
}

/* Up to 2 s for the forker to reach `state`. */
static int forker_reached(int state) {
    for (int i = 0; i < 400 && forker_state != state; i++) {
        sleep_ms(5);
    }
    return forker_state == state;
}

static void test_a_threads_child(void) {
    group_pid = sys0(SYS_getpid);
    i64 tid;
    __asm__ __volatile__("syscall\n test %%rax, %%rax\n jnz 1f\n call *%%rbx\n ud2\n 1:"
                         : "=a"(tid)
                         : "a"((u64)SYS_clone), "D"((u64)CLONE_THREAD_FLAGS), "S"(&forker_stack[1024]),
                           "d"(0), "b"(forker)
                         : "rcx", "r11", "memory");
    check("a thread to fork from", tid > 0, tid);
    int forked = forker_reached(1);
    i64 child = forked_child;
    check("the thread forked", forked && child > 0, child);
    if (child <= 0) {
        return;
    }
    int info[32];
    i64 r = sys4(SYS_waitid, 1, child, info, 4 | 1 | WNOTHREAD);
    check("__WNOTHREAD: a living thread's child is not main's own", r == -ECHILD, r);
    forker_state = 2;
    int ended = forker_reached(3);
    sleep_ms(50);
    /* WNOWAIT: a child that has exited already stays for the wait4 below. */
    r = sys4(SYS_waitid, 1, child, info, 4 | 1 | WNOTHREAD | WNOWAIT);
    check("__WNOTHREAD: an ended thread's child is main's", ended && r == 0, r);
    int status = -1;
    r = sys4(SYS_wait4, child, &status, 0, 0);
    check("main's wait4 reaps the child another thread forked", r == child, r);
    check("the child's getppid is the process, not the thread", ((status >> 8) & 255) == 7, status);
    r = sys4(SYS_waitid, 0, 0, info, 4 | 1);
    check("no child is left after", r == -ECHILD, r);
}

/* When a child ends, the ends of the pipes and sockets it held close, and
 * the parent reads them to end of file. Started as Go's os/exec starts a
 * program, which is how terraform starts a provider: clone with CLONE_VM
 * and CLONE_VFORK, dup2 the pipe's write end onto fd 1 (and a listening
 * socket onto fd 3), exec. The parent watches each end edge-triggered, as
 * Go's poller does. A missed end of file is a failed check, not a hang. */
#define SYS_dup2 33
#define SYS_socket 41
#define SYS_connect 42
#define SYS_accept 43
#define SYS_bind 49
#define SYS_listen 50
#define SYS_exit_group 231
#define SYS_pipe2 293
#define EPOLLOUT 4u
#define EPOLLRDHUP 0x2000u
#define EPOLLET (1u << 31)

#define SYS_shutdown 48
#define SYS_getsockname 51
#define SYS_getpeername 52
#define SYS_setsockopt 54
#define SYS_accept4 288
#define EPROTONOSUPPORT 93
#define ESOCKTNOSUPPORT 94
#define ENOPROTOOPT 92
#define EAFNOSUPPORT 97
#define ENOTCONN 107

/* The socket calls refuse bad arguments with Linux's errno, in its order
   (LTP's accept01, getpeername01, getsockname01, getsockopt01,
   setsockopt01, shutdown02, socket01, socketpair01). */
static void test_socket_errnos(void) {
    i64 r = sys3(SYS_socket, 0, 1, 0);
    check("socket of no family", r == -EAFNOSUPPORT, r);
    r = sys3(SYS_socket, 2, 75, 0);
    check("socket of a type flag Linux has not", r == -EINVAL, r);
    r = sys3(SYS_socket, 2, 3, 0);
    check("a raw socket names a protocol", r == -EPROTONOSUPPORT, r);
    r = sys3(SYS_socket, 2, 1, 17);
    check("a UDP stream", r == -EPROTONOSUPPORT, r);
    r = sys3(SYS_socket, 2, 2, 6);
    check("a TCP datagram socket", r == -EPROTONOSUPPORT, r);
    r = sys3(SYS_socket, 2, 5, 0);
    check("inet SOCK_SEQPACKET", r == -ESOCKTNOSUPPORT, r);
    int fds[2] = {-1, -1};
    r = sys4(SYS_socketpair, 1, 1, 0, 0);
    check("socketpair into null", r == -EFAULT, r);
    r = sys4(SYS_socketpair, 1, 1, 0, 7);
    check("socketpair into an unaligned bad pointer", r == -EFAULT, r);
    r = sys4(SYS_socketpair, 0, 1, 0, 0);
    check("socketpair faults before the family", r == -EFAULT, r);
    r = sys4(SYS_socketpair, 2, 2, 17, fds);
    check("a UDP pair", r == -EOPNOTSUPP, r);
    r = sys4(SYS_socketpair, 2, 1, 6, fds);
    check("a TCP pair", r == -EOPNOTSUPP, r);
    r = sys4(SYS_socketpair, 2, 1, 1, fds);
    check("an ICMP stream pair", r == -EPROTONOSUPPORT, r);

    i64 udp = sys3(SYS_socket, 2, 2, 0);
    i64 tcp = sys3(SYS_socket, 2, 1, 0);
    unsigned char any[16] = {2, 0};
    r = sys3(SYS_bind, tcp, any, 16);
    check("a stream binds 0.0.0.0", udp >= 0 && tcp >= 0 && r == 0, r);
    r = sys3(SYS_accept, udp, 0, 0);
    check("accept on a datagram socket", r == -EOPNOTSUPP, r);
    r = sys3(SYS_accept, tcp, 0, 0);
    check("accept before listen", r == -EINVAL, r);
    r = sys4(SYS_accept4, tcp, 0, 0, 0x40);
    check("accept4 with a flag Linux has not", r == -EINVAL, r);

    unsigned char name[16];
    int len = 16, wrong = -1, none = 0;
    r = sys3(SYS_getsockname, tcp, 0, &len);
    check("getsockname into null", r == -EFAULT, r);
    r = sys3(SYS_getsockname, tcp, name, 0);
    check("getsockname with no length", r == -EFAULT, r);
    r = sys3(SYS_getsockname, tcp, name, 1);
    check("getsockname with a bad length pointer", r == -EFAULT, r);
    r = sys3(SYS_getsockname, tcp, name, &wrong);
    check("getsockname of a negative length", r == -EINVAL, r);
    r = sys3(SYS_getsockname, tcp, 0, &none);
    check("getsockname of no bytes into null", r == 0 && none == 16, r);
    r = sys3(SYS_getpeername, tcp, name, &len);
    check("getpeername unconnected", r == -ENOTCONN, r);

    r = sys4(SYS_socketpair, 1, 1, 0, fds);
    check("a stream pair", r == 0, r);
    len = 16;
    name[0] = name[1] = 0xFF;
    r = sys3(SYS_getpeername, fds[0], name, &len);
    check("a pair's peer is unnamed", r == 0 && len == 2 && name[0] == 1 && name[1] == 0, r);
    r = sys3(SYS_getpeername, fds[0], name, &wrong);
    check("getpeername of a negative length", r == -EINVAL, r);
    r = sys3(SYS_getpeername, fds[0], -1L, &len);
    check("getpeername into a bad pointer", r == -EFAULT, r);
    r = sys3(SYS_accept, fds[0], 0, 0);
    check("accept on a pair", r == -EINVAL, r);

    int val = 1, vlen = 4;
    r = sys5(SYS_getsockopt, tcp, 500, 10, &val, &vlen);
    check("getsockopt at no level", r == -EOPNOTSUPP, r);
    r = sys5(SYS_getsockopt, tcp, 17, 10, &val, &vlen);
    check("getsockopt at UDP's level on TCP", r == -EOPNOTSUPP, r);
    r = sys5(SYS_getsockopt, tcp, 0, -1, &val, &vlen);
    check("getsockopt of no IP option", r == -ENOPROTOOPT, r);
    r = sys5(SYS_getsockopt, tcp, 6, -1, &val, &vlen);
    check("getsockopt of no TCP option", r == -ENOPROTOOPT, r);
    r = sys5(SYS_getsockopt, tcp, 1, 10, 0, &vlen);
    check("getsockopt into null", r == -EFAULT, r);
    r = sys5(SYS_getsockopt, tcp, 1, 10, &val, 0);
    check("getsockopt with no length", r == -EFAULT, r);
    r = sys5(SYS_getsockopt, tcp, 1, 10, &val, &wrong);
    check("getsockopt of a negative length", r == -EINVAL, r);
    r = sys5(SYS_getsockopt, fds[0], 0, 1, &val, &vlen);
    check("a pair has no IP options", r == -EOPNOTSUPP, r);
    val = 7;
    r = sys5(SYS_getsockopt, fds[0], 1, 10, &val, &vlen);
    check("a pair's SO_OOBINLINE reads 0", r == 0 && val == 0 && vlen == 4, r);

    val = 1;
    r = sys5(SYS_setsockopt, tcp, 500, 10, &val, 4);
    check("setsockopt at no level", r == -ENOPROTOOPT, r);
    r = sys5(SYS_setsockopt, tcp, 17, 10, &val, 4);
    check("setsockopt at UDP's level on TCP", r == -ENOPROTOOPT, r);
    r = sys5(SYS_setsockopt, tcp, 0, -1, &val, 4);
    check("setsockopt of no IP option", r == -ENOPROTOOPT, r);
    r = sys5(SYS_setsockopt, tcp, 6, -1, &val, 4);
    check("setsockopt of no TCP option", r == -ENOPROTOOPT, r);
    r = sys5(SYS_setsockopt, tcp, 1, 10, 0, 4);
    check("setsockopt from null", r == -EFAULT, r);
    r = sys5(SYS_setsockopt, tcp, 1, 10, &val, 0);
    check("setsockopt of no bytes", r == -EINVAL, r);
    r = sys5(SYS_setsockopt, tcp, 1, 10, &val, -1);
    check("setsockopt of a negative length", r == -EINVAL, r);
    r = sys5(SYS_setsockopt, tcp, 1, 999, &val, 0);
    check("setsockopt's length before its name", r == -EINVAL, r);

    r = sys2(SYS_shutdown, tcp, -1);
    check("shutdown of no direction", r == -EINVAL, r);
    r = sys2(SYS_shutdown, tcp, 2);
    check("shutdown unconnected", r == -ENOTCONN, r);
    r = sys2(SYS_shutdown, udp, 1);
    check("shutdown of an unconnected datagram socket", r == -ENOTCONN, r);
    sys1(SYS_close, fds[0]);
    sys1(SYS_close, fds[1]);
    sys1(SYS_close, tcp);
    sys1(SYS_close, udp);
}

#define SYS_sendto 44
#define SYS_recvfrom 45
#define EPROTOTYPE 91
#define EADDRINUSE 98
#define ECONNREFUSED 111

struct sun_raw {
    unsigned short family;
    char path[108];
};

/* `name` as a sockaddr_un in `a`, a path or an abstract name: its length. */
static int unix_addr(struct sun_raw *a, const char *name, int abstract) {
    char *raw = (char *)a;
    for (unsigned i = 0; i < sizeof *a; i++)
        raw[i] = 0;
    a->family = 1;
    int n = 0;
    for (; name[n]; n++)
        a->path[abstract + n] = name[n];
    return 3 + n;
}

/* True when the `len` bytes at `got` are the name `want`, `want_len` long. */
static int same_name(const struct sun_raw *got, int len, const struct sun_raw *want, int want_len) {
    if (len != want_len)
        return 0;
    const char *g = (const char *)got, *w = (const char *)want;
    for (int i = 0; i < len; i++)
        if (g[i] != w[i])
            return 0;
    return 1;
}

static i64 sock_type(i64 fd) {
    int v = -1, vlen = 4;
    i64 r = sys5(SYS_getsockopt, fd, 1, 3, &v, &vlen);
    return r < 0 ? r : v;
}

/* AF_UNIX SOCK_DGRAM sockets made by socket(): named by a path or an
   abstract name, each datagram from its sender's name, which a reply goes
   to, and refused as Linux refuses (LTP's bind05 and connect03). */
static void test_unix_datagrams(void) {
    const char *pa = "/tmp/c6-dgram-a", *pb = "/tmp/c6-dgram-b";
    const char *pl = "/tmp/c6-unix-listen", *pn = "/tmp/c6-unix-idle";
    sys1(SYS_unlink, pa);
    sys1(SYS_unlink, pb);
    sys1(SYS_unlink, pl);
    sys1(SYS_unlink, pn);
    struct sun_raw a, b, ab, none, got;
    int alen = unix_addr(&a, pa, 0), blen = unix_addr(&b, pb, 0);
    int ablen = unix_addr(&ab, "c6-dgram", 1), nonelen = unix_addr(&none, "c6-nobody", 1);
    i64 x = sys3(SYS_socket, 1, 2 | 0x80000, 0);
    i64 y = sys3(SYS_socket, 1, 2, 0);
    i64 z = sys3(SYS_socket, 1, 2, 0);
    check("unix datagram sockets", x >= 0 && y >= 0 && z >= 0, x < 0 ? x : y < 0 ? y : z);
    i64 r = sys3(SYS_bind, x, &a, alen);
    check("a unix datagram socket binds a path", r == 0, r);
    r = sys3(SYS_bind, x, &b, blen);
    check("and only once", r == -EINVAL, r);
    r = sys3(SYS_bind, y, &a, alen);
    check("a taken path", r == -EADDRINUSE, r);
    r = sys3(SYS_bind, y, &ab, ablen);
    check("a unix datagram socket binds an abstract name", r == 0, r);
    r = sys3(SYS_bind, z, &ab, ablen);
    check("a taken abstract name", r == -EADDRINUSE, r);
    int len = sizeof got;
    r = sys3(SYS_getsockname, y, &got, &len);
    check("getsockname gives the abstract name", r == 0 && same_name(&got, len, &ab, ablen), r);
    len = sizeof got;
    r = sys3(SYS_getsockname, x, &got, &len);
    check("and the path with its NUL", r == 0 && same_name(&got, len, &a, alen), r);

    char buf[16] = {0};
    r = sys6(SYS_sendto, y, (i64)"ping", 4, 0, (i64)&a, alen);
    check("sendto a path", r == 4, r);
    len = sizeof got;
    r = sys6(SYS_recvfrom, x, (i64)buf, sizeof buf, MSG_DONTWAIT, (i64)&got, (i64)&len);
    check("recvfrom names the sender", r == 4 && buf[0] == 'p' && same_name(&got, len, &ab, ablen), r);
    r = sys6(SYS_sendto, x, (i64)"pong!", 5, 0, (i64)&got, len);
    check("a reply goes to the sender's name", r == 5, r);
    len = sizeof got;
    r = sys6(SYS_recvfrom, y, (i64)buf, sizeof buf, MSG_DONTWAIT, (i64)&got, (i64)&len);
    check("and comes from the path", r == 5 && buf[4] == '!' && same_name(&got, len, &a, alen), r);
    r = sys6(SYS_sendto, z, (i64)"anon", 4, 0, (i64)&ab, ablen);
    len = sizeof got;
    i64 rr = sys6(SYS_recvfrom, y, (i64)buf, sizeof buf, MSG_DONTWAIT, (i64)&got, (i64)&len);
    check("an unbound sender has no address", r == 4 && rr == 4 && len == 0, len);
    r = sys6(SYS_sendto, z, (i64)"x", 1, 0, 0, 0);
    check("a send with no peer", r == -ENOTCONN, r);
    r = sys6(SYS_sendto, z, (i64)"x", 1, 0, (i64)&none, nonelen);
    check("a send to a name nothing holds", r == -ECONNREFUSED, r);

    r = sys3(SYS_connect, x, &ab, ablen);
    check("connect to an abstract name", r == 0, r);
    len = sizeof got;
    r = sys3(SYS_getpeername, x, &got, &len);
    check("getpeername gives it", r == 0 && same_name(&got, len, &ab, ablen), r);
    r = sys6(SYS_sendto, z, (i64)"x", 1, 0, (i64)&a, alen);
    check("a socket connected elsewhere hears only its peer", r == -EPERM, r);
    r = sys6(SYS_sendto, y, (i64)"y", 1, 0, (i64)&a, alen);
    check("its peer may send", r == 1, r);
    r = sys3(SYS_read, x, buf, sizeof buf);
    check("read takes it", r == 1 && buf[0] == 'y', r);
    r = sys3(SYS_write, x, "w", 1);
    check("write sends to the peer", r == 1, r);
    r = sys3(SYS_read, y, buf, sizeof buf);
    check("which reads it", r == 1 && buf[0] == 'w', r);
    r = sock_type(x);
    check("SO_TYPE of a unix datagram socket", r == 2, r);

    i64 s = sys3(SYS_socket, 1, 1, 0);
    struct sun_raw l, n;
    int llen = unix_addr(&l, pl, 0), nlen = unix_addr(&n, pn, 0);
    r = sys3(SYS_bind, s, &l, llen);
    i64 lr = sys2(SYS_listen, s, 4);
    check("a unix stream listens", r == 0 && lr == 0, r ? r : lr);
    r = sys3(SYS_connect, z, &l, llen);
    check("a datagram socket connects to no stream", r == -EPROTOTYPE, r);
    r = sys6(SYS_sendto, z, (i64)"x", 1, 0, (i64)&l, llen);
    check("nor sends to one", r == -EPROTOTYPE, r);
    i64 t = sys3(SYS_socket, 1, 1, 0);
    r = sys3(SYS_connect, t, &a, alen);
    check("a stream connects to no datagram socket", r == -EPROTOTYPE, r);
    i64 idle = sys3(SYS_socket, 1, 1, 0);
    r = sys3(SYS_bind, idle, &n, nlen);
    i64 cr = sys3(SYS_connect, t, &n, nlen);
    check("a stream that does not listen refuses", r == 0 && cr == -ECONNREFUSED, cr);
    r = sys3(SYS_connect, t, &none, nonelen);
    check("an abstract name nothing holds refuses", r == -ECONNREFUSED, r);
    r = sys2(SYS_shutdown, z, 1);
    check("shutdown of an unconnected unix socket", r == 0, r);
    i64 closed[] = {x, y, z, s, t, idle};
    for (unsigned i = 0; i < sizeof closed / sizeof closed[0]; i++)
        sys1(SYS_close, closed[i]);
    i64 w = sys3(SYS_socket, 1, 2, 0);
    r = sys3(SYS_bind, w, &ab, ablen);
    check("a closed socket's abstract name is free", r == 0, r);
    r = sys6(SYS_sendto, w, (i64)"x", 1, 0, (i64)&a, alen);
    check("a send to a closed socket's path", r == -ECONNREFUSED, r);
    sys1(SYS_close, w);
    sys1(SYS_unlink, pa);
    sys1(SYS_unlink, pl);
    sys1(SYS_unlink, pn);
}

/* AF_UNIX SOCK_SEQPACKET: a connection that keeps each message whole
   (LTP's bind04). */
static void test_unix_seqpacket(void) {
    struct sun_raw at, got;
    int atlen = unix_addr(&at, "c6-seqpacket", 1);
    i64 srv = sys3(SYS_socket, 1, 5, 0);
    i64 r = sys3(SYS_bind, srv, &at, atlen);
    i64 lr = sys2(SYS_listen, srv, 4);
    check("a seqpacket socket binds and listens", srv >= 0 && r == 0 && lr == 0, srv < 0 ? srv : r ? r : lr);
    int alive = 1;
    sys5(SYS_setsockopt, srv, 1, 9, &alive, sizeof alive);
    i64 cli = sys3(SYS_socket, 1, 5, 0);
    r = sys3(SYS_connect, cli, &at, atlen);
    check("a seqpacket socket connects", r == 0, r);
    int len = sizeof got;
    i64 acc = sys3(SYS_accept, srv, &got, &len);
    check("and is accepted, unnamed", acc >= 0 && len == 2, acc);
    len = sizeof alive;
    r = sys5(SYS_getsockopt, acc, 1, 9, &alive, &len);
    check("without its unix listener's SO_KEEPALIVE", r == 0 && alive == 0, r ? r : alive);
    r = sys6(SYS_sendto, cli, (i64)"first", 5, 0, 0, 0);
    i64 r2 = sys6(SYS_sendto, cli, (i64)"second", 6, 0, 0, 0);
    check("two messages", r == 5 && r2 == 6, r);
    char buf[16] = {0};
    r = sys3(SYS_read, acc, buf, 3);
    check("a short read takes part of one message", r == 3 && buf[2] == 'r', r);
    r = sys3(SYS_read, acc, buf, sizeof buf);
    check("and drops the rest of it", r == 6 && buf[0] == 's' && buf[5] == 'd', r);
    r = sock_type(cli);
    i64 ra = sock_type(acc);
    check("SO_TYPE of seqpacket sockets", r == 5 && ra == 5, r == 5 ? ra : r);
    len = sizeof got;
    r = sys3(SYS_getpeername, cli, &got, &len);
    check("the client's peer is the server's name", r == 0 && same_name(&got, len, &at, atlen), r);
    len = sizeof got;
    r = sys3(SYS_getsockname, acc, &got, &len);
    check("and so is the accepted socket's own", r == 0 && same_name(&got, len, &at, atlen), r);
    i64 st = sys3(SYS_socket, 1, 1, 0);
    r = sys3(SYS_connect, st, &at, atlen);
    check("an abstract name leads only to its own type", r == -ECONNREFUSED, r);
    r = sys3(SYS_bind, st, &at, atlen);
    check("so a stream may bind a seqpacket socket's", r == 0, r);
    r = sys3(SYS_write, acc, "r", 1);
    i64 back = sys3(SYS_read, cli, buf, sizeof buf);
    check("the server answers", r == 1 && back == 1 && buf[0] == 'r', back);
    sys1(SYS_close, cli);
    r = sys3(SYS_read, acc, buf, sizeof buf);
    check("a closed peer ends the connection", r == 0, r);
    sys1(SYS_close, acc);
    sys1(SYS_close, srv);
    sys1(SYS_close, st);
}
#define O_NONBLOCK 04000
#define O_CLOEXEC 02000000
#define CLONE_VM_VFORK 0x4111 /* CLONE_VM | CLONE_VFORK | SIGCHLD */
#define SIGKILL 9

static const char eof_sock[] = "/tmp/c6eof";

struct sockaddr_unix {
    unsigned short family;
    char path[108];
};

static i64 eof_addr(struct sockaddr_unix *at) {
    at->family = 1;
    u64 n = len(eof_sock);
    for (u64 i = 0; i <= n; i++) {
        at->path[i] = eof_sock[i];
    }
    return 2 + n + 1;
}

/* Read `fd` to end of file, watched by epoll as Go's poller watches it,
 * edge-triggered, for up to 3 s. The bytes read before it; -1 when epoll
 * never said it came: Go reads again only when epoll wakes it. */
static i64 read_to_eof(i64 fd) {
    char into[64];
    i64 got = 0;
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLOUT | EPOLLRDHUP | EPOLLET, 1);
    i64 deadline = now_ms() + 3000;
    for (;;) {
        i64 r = sys3(SYS_read, fd, into, sizeof into);
        if (r > 0) {
            got += r;
            continue;
        }
        if (r == 0 || r != -EAGAIN) {
            sys1(SYS_close, ep);
            return r == 0 ? got : r;
        }
        i64 left = deadline - now_ms();
        if (left <= 0) {
            sys1(SYS_close, ep);
            return -1;
        }
        struct epoll_event64 ev[4];
        if (sys4(SYS_epoll_wait, ep, ev, 4, left) <= 0) {
            sys1(SYS_close, ep);
            return -1;
        }
    }
}

/* c6test in `mode`, started as Go starts a program: `out` on fd 1, `err`
 * (or nothing, when -1) on fd 2, as os/exec's StdoutPipe and StderrPipe
 * place them. */
static i64 start_like_go(i64 out, i64 err, const char *mode) {
    static char self[] = "c6test";
    static char word[] = "eof-child";
    static char *envp[] = {0};
    char *argv[] = {self, word, (char *)mode, 0};
    static const char exe[] = "/proc/self/exe";
    i64 child;
    register i64 r12 __asm__("r12") = out;
    register i64 r13 __asm__("r13") = err;
    register i64 r14 __asm__("r14") = (i64)argv;
    register i64 r15 __asm__("r15") = (i64)exe;
    register i64 rbx __asm__("rbx") = (i64)envp;
    i64 flags = CLONE_VM_VFORK, stack = 0, ptid = 0;
    /* The child shares this stack until its exec, so it runs in here and
     * touches no memory. */
    __asm__ __volatile__(
        "syscall\n test %%rax, %%rax\n jnz 1f\n"
        "mov $33, %%eax\n mov %%r12, %%rdi\n mov $1, %%esi\n syscall\n"
        "mov $33, %%eax\n mov %%r13, %%rdi\n mov $2, %%esi\n syscall\n"
        "mov $59, %%eax\n mov %%r15, %%rdi\n mov %%r14, %%rsi\n mov %%rbx, %%rdx\n syscall\n"
        "mov $60, %%eax\n mov $127, %%edi\n syscall\n 1:"
        : "=a"(child), "+D"(flags), "+S"(stack), "+d"(ptid)
        : "a"((u64)SYS_clone), "r"(r12), "r"(r13), "r"(r14), "r"(r15), "r"(rbx)
        : "rcx", "r11", "r10", "r8", "memory");
    return child;
}

/* A thread that only waits: the child ends with it still in a call. */
static u64 idler_stack[512] __attribute__((aligned(16)));

static void idler(void) {
    for (;;) {
        sys0(SYS_pause);
    }
}

static void start_thread(u64 *stack_top, void (*body)(void)) {
    i64 tid;
    __asm__ __volatile__("syscall\n test %%rax, %%rax\n jnz 1f\n call *%%rbx\n ud2\n 1:"
                         : "=a"(tid)
                         : "a"((u64)SYS_clone), "D"((u64)CLONE_THREAD_FLAGS), "S"(stack_top), "d"(0),
                           "b"(body)
                         : "rcx", "r11", "memory");
}

/* The listening socket at eof_sock; its error when there is none. */
static i64 eof_listener(void) {
    struct sockaddr_unix at;
    i64 size = eof_addr(&at);
    sys1(SYS_unlink, eof_sock);
    i64 l = sys3(SYS_socket, 1, 1 | O_CLOEXEC, 0);
    i64 r = sys3(SYS_bind, l, &at, size);
    r = r == 0 ? sys2(SYS_listen, l, 4) : r;
    return r == 0 ? l : r;
}

/* "by a thread": a thread, not the leader, writes and ends the process,
 * while the leader waits in a futex, as a Go program's os.Exit runs. */
static volatile int never;

static void ender(void) {
    sleep_ms(20);
    sys3(SYS_write, 1, "hi", 2);
    sys1(SYS_exit_group, 0);
}

/* The exec'd child. "pipe" writes to fd 1 and ends; "thread" first starts
 * a thread; "linger" writes and waits to be killed; "by a thread" ends from
 * a thread. "serve" is a plugin as go-plugin's: it listens on eof_sock,
 * says so on fd 1, accepts, writes to the connection and ends with a
 * thread; "serve-linger" waits for its kill. "inherited" accepts on the
 * listener it was given as fd 2. */
static int eof_child(const char *mode) {
    u64 n = len(mode);
    if (has(mode, n, "by a thread")) {
        start_thread(&idler_stack[512], ender);
        for (;;) {
            sys6(SYS_futex, (i64)&never, 0, 0, 0, 0, 0);
        }
    }
    int serve = has(mode, n, "serve");
    int inherited = has(mode, n, "inherited");
    if (has(mode, n, "thread") || serve || inherited) {
        start_thread(&idler_stack[512], idler);
        sleep_ms(20);
    }
    i64 to = 1;
    if (serve) {
        i64 l = eof_listener();
        sys3(SYS_write, 1, "L", 1);
        to = sys3(SYS_accept, l, 0, 0);
    } else if (inherited) {
        to = sys3(SYS_accept, 2, 0, 0);
    }
    sys3(SYS_write, to, "hi", 2);
    if (has(mode, n, "linger")) {
        for (;;) {
            sys0(SYS_pause);
        }
    }
    sys1(SYS_exit_group, 0);
    return 0;
}

/* Go's Process.Wait without a pidfd, on a thread of its own as Go's wait
 * runs: waitid WEXITED|WNOWAIT until the child can be reaped, then wait4
 * with a rusage. */
static u64 waiter_stack[512] __attribute__((aligned(16)));
static volatile i64 go_wait_child;
static volatile i64 go_wait_status;
static volatile int go_wait_done;

static void go_waiter(void) {
    int info[32];
    u64 usage[18];
    int status = -1;
    i64 r = sys6(SYS_waitid, 1, go_wait_child, (i64)info, 4 | WNOWAIT, 0, 0);
    if (r == 0) {
        r = sys4(SYS_wait4, go_wait_child, &status, 0, usage);
    }
    go_wait_status = r == go_wait_child ? status : -2;
    go_wait_done = 1;
    sys1(SYS_exit, 0);
}

/* Up to 3 s for Go's wait of `child`; the status it reaped, or -1. */
static i64 go_wait(i64 child) {
    go_wait_child = child;
    go_wait_done = 0;
    start_thread(&waiter_stack[512], go_waiter);
    for (int i = 0; i < 300 && !go_wait_done; i++) {
        sleep_ms(10);
    }
    return go_wait_done ? go_wait_status : -1;
}

/* "<case>: <what>", the name of a check of one case. */
static char eof_name[96];

static const char *eof_check(const char *name, const char *what) {
    u64 at = 0;
    for (const char *p = name; *p != 0 && at < 40; p++) {
        eof_name[at++] = *p;
    }
    eof_name[at++] = ':';
    eof_name[at++] = ' ';
    for (const char *p = what; *p != 0 && at < sizeof eof_name - 1; p++) {
        eof_name[at++] = *p;
    }
    eof_name[at] = 0;
    return eof_name;
}

/* Up to 3 s for one byte on `fd`, watched by epoll; the byte or -1. */
static i64 read_one(i64 fd) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLRDHUP | EPOLLET, 1);
    char c = 0;
    i64 r = -EAGAIN;
    for (i64 deadline = now_ms() + 3000; r == -EAGAIN && now_ms() < deadline;) {
        r = sys3(SYS_read, fd, &c, 1);
        if (r == -EAGAIN) {
            struct epoll_event64 ev[4];
            if (sys4(SYS_epoll_wait, ep, ev, 4, deadline - now_ms()) <= 0) {
                break;
            }
        }
    }
    sys1(SYS_close, ep);
    return r == 1 ? c : -1;
}

static void eof_reaped(const char *name, i64 child, int kill) {
    i64 status = go_wait(child);
    check(eof_check(name, "Go's wait reaps the child"), status == (kill ? SIGKILL : 0), status);
}

/* A child's stdout and stderr pipes read to end of file once it has ended
 * as `mode` does. go-plugin reads a plugin's stderr to its end before it
 * waits for the plugin. */
static void eof_on_a_pipe(const char *name, const char *mode, int kill) {
    int out[2] = {-1, -1};
    int err[2] = {-1, -1};
    sys2(SYS_pipe2, out, O_CLOEXEC | O_NONBLOCK);
    sys2(SYS_pipe2, err, O_CLOEXEC | O_NONBLOCK);
    i64 child = start_like_go(out[1], err[1], mode);
    sys1(SYS_close, out[1]);
    sys1(SYS_close, err[1]);
    if (kill) {
        sleep_ms(200);
        sys2(SYS_kill, child, SIGKILL);
    }
    i64 got = read_to_eof(err[0]);
    check(eof_check(name, "its stderr reads to end of file"), got == 0, got);
    got = read_to_eof(out[0]);
    check(eof_check(name, "its stdout reads to end of file"), got == 2, got);
    eof_reaped(name, child, kill);
    sys1(SYS_close, out[0]);
    sys1(SYS_close, err[0]);
}

/* A plugin as terraform starts one: it listens and says so on its stdout
 * pipe, the parent connects. Once it has ended, both the connection and
 * the pipe read to end of file. */
static void eof_on_a_socket(const char *name, const char *mode, int kill) {
    int ends[2] = {-1, -1};
    sys2(SYS_pipe2, ends, O_CLOEXEC | O_NONBLOCK);
    i64 child = start_like_go(ends[1], -1, mode);
    sys1(SYS_close, ends[1]);
    i64 said = read_one(ends[0]);
    check(eof_check(name, "the plugin says it listens"), said == 'L', said);
    struct sockaddr_unix at;
    i64 size = eof_addr(&at);
    i64 s = sys3(SYS_socket, 1, 1 | O_CLOEXEC | O_NONBLOCK, 0);
    i64 r = sys3(SYS_connect, s, &at, size);
    check(eof_check(name, "connected"), r == 0, r);
    if (kill) {
        sleep_ms(200);
        sys2(SYS_kill, child, SIGKILL);
    }
    i64 got = read_to_eof(s);
    check(eof_check(name, "the connection reads to end of file"), got == 2, got);
    got = read_to_eof(ends[0]);
    check(eof_check(name, "its stdout reads to end of file"), got == 0, got);
    eof_reaped(name, child, kill);
    sys1(SYS_close, s);
    sys1(SYS_close, ends[0]);
    sys1(SYS_unlink, eof_sock);
}

/* A listener handed to the child as fd 2 still listens once the parent
 * has closed its own descriptor of it: the child's is the same socket. */
static void eof_on_an_inherited_listener(void) {
    const char *name = "inherited listener";
    i64 l = eof_listener();
    check(eof_check(name, "listening"), l >= 0, l);
    i64 child = start_like_go(1, l, "inherited");
    sys1(SYS_close, l);
    struct sockaddr_unix at;
    i64 size = eof_addr(&at);
    i64 s = sys3(SYS_socket, 1, 1 | O_CLOEXEC | O_NONBLOCK, 0);
    i64 r = sys3(SYS_connect, s, &at, size);
    check(eof_check(name, "connected"), r == 0, r);
    i64 got = read_to_eof(s);
    check(eof_check(name, "the connection reads to end of file"), got == 2, got);
    if (r != 0) {
        sys2(SYS_kill, child, SIGKILL);
    }
    eof_reaped(name, child, r != 0);
    sys1(SYS_close, s);
    sys1(SYS_unlink, eof_sock);
}

/* A watch outlives its descriptor only while its file does. The parent
 * watches its pipe's read end, forks, and closes that end without a DEL;
 * the child's copy, left at its number or moved onto `at`, is the file's
 * last. Once the child has exited the file is gone and so is the watch:
 * epoll_wait finds nothing, and the number takes a new watch. */
static void watch_ends_with_its_file(const char *name, i64 at) {
    int p[2] = {-1, -1};
    int go[2] = {-1, -1};
    sys2(SYS_pipe2, p, O_CLOEXEC);
    sys2(SYS_pipe2, go, O_CLOEXEC);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, p[0], EPOLLIN, 1);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        if (at >= 0) {
            sys2(SYS_dup2, p[0], at);
            sys1(SYS_close, p[0]);
        }
        char c = 0;
        sys3(SYS_read, go[0], &c, 1);
        sys1(SYS_exit, 0);
    }
    i64 number = p[0];
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    sys3(SYS_write, go[1], "g", 1);
    i64 status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    struct epoll_event64 got[4];
    i64 n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check(eof_check(name, "epoll_wait finds nothing"), n == 0, n);
    int q[2] = {-1, -1};
    sys2(SYS_pipe2, q, O_CLOEXEC);
    sys2(SYS_dup2, q[0], number);
    i64 a = epoll_add(ep, 1, number, EPOLLIN, 2);
    check(eof_check(name, "its number takes a new watch"), a == 0, a);
    n = sys4(SYS_epoll_wait, ep, got, 4, 0);
    check(eof_check(name, "and the new file is quiet"), n == 0, n);
    sys1(SYS_close, number);
    sys1(SYS_close, q[0]);
    sys1(SYS_close, q[1]);
    sys1(SYS_close, go[0]);
    sys1(SYS_close, go[1]);
    sys1(SYS_close, ep);
}

static void test_watch_ends_with_its_file(void) {
    watch_ends_with_its_file("watch, child's copy", -1);
    watch_ends_with_its_file("watch, child's copy on 1", 1);
}

/* What `ep` reports within `ms`: the first event's bits, 0 when it times
 * out, or an errno. */
static i64 edge_wait(i64 ep, i64 ms) {
    struct epoll_event64 got[4] = {{0, 0}};
    i64 n = sys4(SYS_epoll_wait, ep, got, 4, ms);
    return n > 0 ? (i64)got[0].events : n;
}

/* Longer than a report takes to come, and the wait of a row that wants none. */
#define EDGE_SOON 2000
#define EDGE_NONE 50
/* What Go's netpoller asks of every socket and pipe. */
#define EPOLL_GO (EPOLLIN | EPOLLOUT | EPOLLRDHUP | EPOLLET)
#define EPOLLHUP_ 0x10u

/* A connected, nonblocking TCP pair over 127.0.0.1. */
static void tcp_pair(int *pair) {
    unsigned char at[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    int size = sizeof at;
    i64 l = sys3(SYS_socket, 2, 1 | O_CLOEXEC, 0);
    sys3(SYS_bind, l, at, sizeof at);
    sys2(SYS_listen, l, 1);
    sys3(SYS_getsockname, l, at, &size);
    pair[0] = (int)sys3(SYS_socket, 2, 1 | O_CLOEXEC, 0);
    sys3(SYS_connect, pair[0], at, sizeof at);
    pair[1] = (int)sys4(SYS_accept4, l, 0, 0, O_CLOEXEC | O_NONBLOCK);
    sys3(SYS_fcntl, pair[0], 4, O_NONBLOCK);
    sys1(SYS_close, l);
}

/* An edge-triggered watch of `pair[0]`, connected to `pair[1]`, says each
 * thing once: that it is writable, that data came, though what came before
 * is unread, and that the other end closed. Closes both. */
static void edges_of_a_stream(const char *name, int *pair) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 r = epoll_add(ep, 1, pair[0], EPOLL_GO, 1);
    check(eof_check(name, "an edge-triggered watch"), r == 0, r);
    r = edge_wait(ep, EDGE_SOON);
    check(eof_check(name, "an idle stream is writable"), r > 0 && (r & EPOLLOUT) != 0 && (r & EPOLLIN) == 0, r);
    r = edge_wait(ep, EDGE_NONE);
    check(eof_check(name, "and is so once"), r == 0, r);
    for (int i = 0; i < 2; i++) {
        sys3(SYS_write, pair[1], "a", 1);
        r = edge_wait(ep, EDGE_SOON);
        check(eof_check(name, i == 0 ? "data came" : "more came, the first unread"), r > 0 && (r & EPOLLIN) != 0, r);
        r = edge_wait(ep, EDGE_NONE);
        check(eof_check(name, "said once"), r == 0, r);
    }
    char into[8];
    r = sys3(SYS_read, pair[0], into, sizeof into);
    check(eof_check(name, "both bytes are read"), r == 2, r);
    sys3(SYS_write, pair[1], "a", 1);
    r = edge_wait(ep, EDGE_SOON);
    check(eof_check(name, "data came after the read"), r > 0 && (r & EPOLLIN) != 0, r);
    sys1(SYS_close, pair[1]);
    r = edge_wait(ep, EDGE_SOON);
    check(eof_check(name, "the other end closed"), r > 0 && (r & (EPOLLIN | EPOLLHUP_ | EPOLLRDHUP)) != 0, r);
    r = edge_wait(ep, EDGE_NONE);
    check(eof_check(name, "said once too"), r == 0, r);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, ep);
}

/* A stream whose writer filled it reports room when the reader makes some. */
static void edge_of_room(const char *name, i64 from, i64 to) {
    static char block[4096];
    i64 r = 0;
    for (int i = 0; i < 4096 && r >= 0; i++) {
        r = sys3(SYS_write, to, block, sizeof block);
    }
    check(eof_check(name, "is full"), r == -EAGAIN, r);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, to, EPOLLOUT | EPOLLET, 1);
    r = edge_wait(ep, EDGE_NONE);
    check(eof_check(name, "a full one is not writable"), r == 0, r);
    do {
        r = sys3(SYS_read, from, block, sizeof block);
    } while (r > 0);
    r = edge_wait(ep, EDGE_SOON);
    check(eof_check(name, "room after it was full"), r == EPOLLOUT, r);
    r = edge_wait(ep, EDGE_NONE);
    check(eof_check(name, "room is said once"), r == 0, r);
    sys1(SYS_close, ep);
}

static void test_edges_of_streams(void) {
    int p[2] = {-1, -1};
    tcp_pair(p);
    edges_of_a_stream("edge, tcp", p);
    sys4(SYS_socketpair, 1, 1 | O_CLOEXEC | O_NONBLOCK, 0, p);
    edges_of_a_stream("edge, socketpair", p);
    sys2(SYS_pipe2, p, O_CLOEXEC | O_NONBLOCK);
    edge_of_room("edge, pipe", p[0], p[1]);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    sys4(SYS_socketpair, 1, 1 | O_CLOEXEC | O_NONBLOCK, 0, p);
    edge_of_room("edge, socketpair", p[1], p[0]);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
}

/* A datagram that comes while another waits is news too. */
static void test_edges_of_datagrams(void) {
    unsigned char at[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    int size = sizeof at;
    i64 to = sys3(SYS_socket, 2, 2 | O_CLOEXEC | O_NONBLOCK, 0);
    i64 from = sys3(SYS_socket, 2, 2 | O_CLOEXEC, 0);
    sys3(SYS_bind, to, at, sizeof at);
    sys3(SYS_getsockname, to, at, &size);
    sys3(SYS_connect, from, at, sizeof at);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, to, EPOLL_GO, 1);
    edge_wait(ep, EDGE_NONE);
    for (int i = 0; i < 2; i++) {
        sys3(SYS_write, from, "a", 1);
        i64 r = edge_wait(ep, EDGE_SOON);
        check(eof_check("edge, udp", i == 0 ? "a datagram came" : "another came, the first unread"),
              r > 0 && (r & EPOLLIN) != 0, r);
        r = edge_wait(ep, EDGE_NONE);
        check(eof_check("edge, udp", "said once"), r == 0, r);
    }
    sys1(SYS_close, from);
    sys1(SYS_close, to);
    sys1(SYS_close, ep);
}

/* A listener says each connection once, whether or not one still waits. */
static void test_edges_of_a_listener(void) {
    unsigned char at[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    int size = sizeof at;
    i64 l = sys3(SYS_socket, 2, 1 | O_CLOEXEC | O_NONBLOCK, 0);
    sys3(SYS_bind, l, at, sizeof at);
    sys2(SYS_listen, l, 4);
    sys3(SYS_getsockname, l, at, &size);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, l, EPOLLIN | EPOLLET, 1);
    i64 dialer[2];
    for (int i = 0; i < 2; i++) {
        dialer[i] = sys3(SYS_socket, 2, 1 | O_CLOEXEC, 0);
        sys3(SYS_connect, dialer[i], at, sizeof at);
        i64 r = edge_wait(ep, EDGE_SOON);
        check(eof_check("edge, listener", i == 0 ? "a connection came" : "another came, the first waiting"),
              r == EPOLLIN, r);
        r = edge_wait(ep, EDGE_NONE);
        check(eof_check("edge, listener", "said once"), r == 0, r);
    }
    sys1(SYS_close, dialer[0]);
    sys1(SYS_close, dialer[1]);
    sys1(SYS_close, l);
    sys1(SYS_close, ep);
}

/* Each write of an eventfd is news, read or not, as Go's netpollBreak
 * needs. EPOLL_CTL_MOD, and a DEL and ADD, say again what is ready;
 * EPOLLONESHOT stops all news until a MOD; a level-triggered watch repeats. */
static void test_edges_of_an_eventfd(void) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 fd = sys2(SYS_eventfd2, 0, 0x800);
    u64 one = 1;
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLET, 1);
    for (int i = 0; i < 2; i++) {
        sys3(SYS_write, fd, &one, 8);
        i64 r = edge_wait(ep, EDGE_SOON);
        check(i == 0 ? "edge: an eventfd written" : "edge: written again, unread", r == EPOLLIN, r);
        r = edge_wait(ep, EDGE_NONE);
        check("edge: said once", r == 0, r);
    }
    epoll_add(ep, 3, fd, EPOLLIN | EPOLLET, 1);
    i64 r = edge_wait(ep, EDGE_SOON);
    check("edge: EPOLL_CTL_MOD says what is ready", r == EPOLLIN, r);
    r = edge_wait(ep, EDGE_NONE);
    check("edge: once", r == 0, r);
    epoll_add(ep, 2, fd, 0, 0);
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLET, 1);
    r = edge_wait(ep, EDGE_SOON);
    check("edge: a new watch says what is ready", r == EPOLLIN, r);
    epoll_add(ep, 3, fd, EPOLLIN | EPOLLET | EPOLLONESHOT, 1);
    r = edge_wait(ep, EDGE_SOON);
    check("edge: a one-shot watch reports", r == EPOLLIN, r);
    sys3(SYS_write, fd, &one, 8);
    r = edge_wait(ep, EDGE_NONE);
    check("edge: and a write does not rearm it", r == 0, r);
    epoll_add(ep, 3, fd, EPOLLIN, 1);
    for (int i = 0; i < 3; i++) {
        r = edge_wait(ep, EDGE_SOON);
        check("level: unread is reported each time", r == EPOLLIN, r);
    }
    /* Two are ready and the caller takes one: the other is not lost. */
    i64 other = sys2(SYS_eventfd2, 1, 0x800);
    epoll_add(ep, 3, fd, EPOLLIN | EPOLLET, 1);
    epoll_add(ep, 1, other, EPOLLIN | EPOLLET, 2);
    struct epoll_event64 got[2] = {{0, 0}};
    i64 n = sys4(SYS_epoll_wait, ep, got, 1, EDGE_SOON);
    i64 m = sys4(SYS_epoll_wait, ep, got + 1, 1, EDGE_SOON);
    check("edge: what did not fit is reported next", n == 1 && m == 1 && got[0].data + got[1].data == 3, m);
    r = edge_wait(ep, EDGE_NONE);
    check("edge: and then nothing", r == 0, r);
    sys1(SYS_close, other);
    sys1(SYS_close, fd);
    sys1(SYS_close, ep);
}

/* A periodic timer nobody reads is news once; read, it is again. */
static void test_edges_of_a_timer(void) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 fd = sys2(SYS_timerfd_create, 1, 0x800);
    struct itimerspec64 every = {{0, 10000000}, {0, 10000000}};
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLET, 1);
    sys4(SYS_timerfd_settime, fd, 0, &every, 0);
    for (int i = 0; i < 2; i++) {
        i64 r = edge_wait(ep, EDGE_SOON);
        check("edge: a timer fired", r == EPOLLIN, r);
        r = edge_wait(ep, EDGE_NONE);
        check("edge: said once until it is read", r == 0, r);
        u64 fired = 0;
        sys3(SYS_read, fd, &fired, 8);
    }
    sys1(SYS_close, fd);
    sys1(SYS_close, ep);
}

/* News brings all that is ready with it, what was told before too. */
static void test_edge_reports_all_that_is_ready(void) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 fd = sys2(SYS_eventfd2, 0, 0x800);
    u64 one = 1;
    epoll_add(ep, 1, fd, EPOLLIN | EPOLLOUT | EPOLLET, 1);
    i64 r = edge_wait(ep, EDGE_SOON);
    check("edge: an eventfd has room", r == EPOLLOUT, r);
    sys3(SYS_write, fd, &one, 8);
    r = edge_wait(ep, EDGE_SOON);
    check("edge: a write reports its room again", r == (EPOLLIN | EPOLLOUT), r);
    r = edge_wait(ep, EDGE_NONE);
    check("edge: and both once", r == 0, r);
    sys1(SYS_close, fd);
    sys1(SYS_close, ep);
}

/* An instance watched by another is readable while a watch of its own is
 * ready; an edge-triggered watch of it hears of each change inside once. */
static void test_edges_of_an_instance(void) {
    i64 outer = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 inner = sys1(SYS_epoll_create1, O_CLOEXEC);
    int p[2];
    sys2(SYS_pipe2, p, 0x800);
    epoll_add(inner, 1, p[0], EPOLLIN, 1);
    epoll_add(outer, 1, inner, EPOLLIN | EPOLLET, 2);
    i64 r = edge_wait(outer, EDGE_NONE);
    check("edge, instance: nothing is ready inside", r == 0, r);
    for (int i = 0; i < 2; i++) {
        sys3(SYS_write, p[1], "a", 1);
        r = edge_wait(outer, EDGE_SOON);
        check("edge, instance: a write to a pipe inside", r == EPOLLIN, r);
        r = edge_wait(outer, EDGE_NONE);
        check("edge, instance: said once", r == 0, r);
    }
    r = edge_wait(inner, EDGE_NONE);
    check("edge, instance: the one inside still tells", r == EPOLLIN, r);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    sys1(SYS_close, inner);
    sys1(SYS_close, outer);
}

/* What always answers at once takes no watch, which is how Go learns to
 * read it without its poller. */
static void test_epoll_refuses_files(void) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    static const char *const names[] = {"/proc/self/exe", "/tmp", "/dev/null", "/proc/self/status"};
    for (u64 i = 0; i < sizeof names / sizeof *names; i++) {
        i64 fd = sys3(SYS_open, names[i], O_CLOEXEC, 0);
        i64 r = epoll_add(ep, 1, fd, EPOLLIN, 1);
        check(eof_check("epoll refuses", names[i]), fd >= 0 && r == -EPERM, r);
        sys1(SYS_close, fd);
    }
    i64 fd = sys2(SYS_memfd_create, "c6", 1);
    i64 r = epoll_add(ep, 1, fd, EPOLLIN, 1);
    check("epoll refuses a memfd", r == -EPERM, r);
    sys1(SYS_close, fd);
    sys1(SYS_close, ep);
}

/* A Go program that starts plugins watches tens of descriptors. */
#define MANY_WATCHES 60

static void test_epoll_many_watches(void) {
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    i64 fds[MANY_WATCHES];
    i64 bad = 0;
    for (int i = 0; i < MANY_WATCHES; i++) {
        fds[i] = sys2(SYS_eventfd2, 0, 0x800);
        i64 r = epoll_add(ep, 1, fds[i], EPOLLIN | EPOLLET, i);
        bad = r < 0 ? r : bad;
    }
    check("epoll watches sixty descriptors", bad == 0, bad);
    u64 one = 1;
    sys3(SYS_write, fds[MANY_WATCHES - 1], &one, 8);
    struct epoll_event64 got[4] = {{0, 0}};
    i64 n = sys4(SYS_epoll_wait, ep, got, 4, EDGE_SOON);
    check("epoll reports the last of them", n == 1 && got[0].data == MANY_WATCHES - 1, n);
    for (int i = 0; i < MANY_WATCHES; i++) {
        sys1(SYS_close, fds[i]);
    }
    sys1(SYS_close, ep);
}

/* Go's netpoller with one idle connection: each wait runs to its timeout. */
static void test_epoll_idle_loop(void) {
    int p[2] = {-1, -1};
    tcp_pair(p);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, p[0], EPOLL_GO, 1);
    i64 calls = 0;
    struct epoll_event64 got[4];
    for (i64 end = now_ms() + 1000; now_ms() < end; calls++) {
        sys6(SYS_epoll_pwait, ep, (i64)got, 4, 100, 0, 8);
    }
    out("c6: epoll_pwait calls in 1 s beside an idle connection: ");
    out_num(calls);
    out("\n");
    check("epoll sleeps beside an idle connection", calls <= 12, calls);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    sys1(SYS_close, ep);
}

/* The write races the wait: the thread writes as soon as the last round is
 * answered, while the waiter goes back to epoll_wait. Every write is one
 * report. The eventfd is never read, so only its edges can wake the wait. */
#define EDGE_ROUNDS 1000

static int race_fd;
static int race_go[2];
static u64 racer_stack[512];

static void racer(void) {
    u64 one = 1;
    char c;
    while (sys3(SYS_read, race_go[0], &c, 1) == 1) {
        sys3(SYS_write, race_fd, &one, 8);
    }
    sys1(SYS_exit, 0);
}

static void test_epoll_race(void) {
    race_fd = (int)sys2(SYS_eventfd2, 0, 0x800);
    sys2(SYS_pipe2, race_go, O_CLOEXEC);
    i64 ep = sys1(SYS_epoll_create1, O_CLOEXEC);
    epoll_add(ep, 1, race_fd, EPOLLIN | EPOLLET, 1);
    start_thread(&racer_stack[512], racer);
    i64 rounds = 0;
    while (rounds < EDGE_ROUNDS) {
        sys3(SYS_write, race_go[1], "g", 1);
        if (edge_wait(ep, EDGE_SOON) != EPOLLIN) {
            break;
        }
        rounds++;
    }
    check("edge: no write is lost against a wait", rounds == EDGE_ROUNDS, rounds);
    i64 r = edge_wait(ep, EDGE_NONE);
    check("edge: nor told twice", r == 0, r);
    sys1(SYS_close, race_go[1]);
    sleep_ms(20);
    sys1(SYS_close, race_go[0]);
    sys1(SYS_close, race_fd);
    sys1(SYS_close, ep);
}

/* A wait under way hears of a watch another thread adds, and of a timer it
 * arms. Go adds each new connection while a thread sits in epoll_pwait. */
static int late_ep;
static int late_fd;
static int late_timer;

static void late_adder(void) {
    sleep_ms(50);
    epoll_add(late_ep, 1, late_fd, EPOLLIN | EPOLLET, 1);
    sleep_ms(100);
    struct itimerspec64 soon = {{0, 0}, {0, 1000000}};
    sys4(SYS_timerfd_settime, late_timer, 0, &soon, 0);
    sys1(SYS_exit, 0);
}

static void test_epoll_changed_under_a_wait(void) {
    late_ep = (int)sys1(SYS_epoll_create1, O_CLOEXEC);
    late_fd = (int)sys2(SYS_eventfd2, 1, 0x800);
    late_timer = (int)sys2(SYS_timerfd_create, 1, 0x800);
    epoll_add(late_ep, 1, late_timer, EPOLLIN | EPOLLET, 2);
    start_thread(&racer_stack[512], late_adder);
    struct epoll_event64 got[2] = {{0, 0}};
    i64 n = sys4(SYS_epoll_wait, late_ep, got, 2, EDGE_SOON);
    check("epoll: a wait hears of a watch added under it", n == 1 && got[0].data == 1, n);
    n = sys4(SYS_epoll_wait, late_ep, got, 2, EDGE_SOON);
    check("epoll: and of a timer armed under it", n == 1 && got[0].data == 2, n);
    sleep_ms(20);
    sys1(SYS_close, late_timer);
    sys1(SYS_close, late_fd);
    sys1(SYS_close, late_ep);
}

static void test_epoll_edges(void) {
    test_edges_of_streams();
    test_edges_of_datagrams();
    test_edges_of_a_listener();
    test_edges_of_an_eventfd();
    test_edges_of_a_timer();
    test_edge_reports_all_that_is_ready();
    test_edges_of_an_instance();
    test_epoll_refuses_files();
    test_epoll_many_watches();
    test_epoll_idle_loop();
    test_epoll_race();
    test_epoll_changed_under_a_wait();
}

static void test_eof_after_a_child(void) {
    eof_on_a_pipe("exit", "pipe", 0);
    eof_on_a_pipe("exit with a thread", "thread", 0);
    eof_on_a_pipe("killed", "linger", 1);
    eof_on_a_pipe("ended by a thread", "by a thread", 0);
    eof_on_a_socket("plugin", "serve", 0);
    eof_on_a_socket("plugin killed", "serve-linger", 1);
    eof_on_an_inherited_listener();
}

/* The type and permission bits of `path`, or an errno. */
static i64 mode_of(const char *path) {
    u64 st[18];
    i64 r = sys2(SYS_stat, path, st);
    return r < 0 ? r : (i64)(st[3] & 0xFFFFFFFF);
}

#define O_WR 1
#define O_RDWR_ 2
#define O_NB 04000
#define S_FIFO 010000
#define FIFO "/tmp/c6fifo"

struct pollfd64 {
    int fd;
    short events;
    short revents;
};

/* poll's revents for `fd` now. */
static i64 ready_now(i64 fd, short events) {
    struct pollfd64 p = {(int)fd, events, 0};
    i64 r = sys3(SYS_poll, &p, 1, 0);
    return r < 0 ? r : p.revents;
}

/* The exit status of a child that ended by itself, else -1. */
static int exit_of(i64 child) {
    int status = -1;
    sys4(SYS_wait4, child, &status, 0, 0);
    return (status & 127) == 0 ? (status >> 8) & 255 : -1;
}

#define EINPROGRESS 115
#define EMSGSIZE 90
#define SOCK_NB 04000
#define POLL_IN 1

/* poll's answer for `fd` within `ms`: 1 when one of `events` came. */
static i64 ready_within(i64 fd, short events, i64 ms) {
    struct pollfd64 p = {(int)fd, events, 0};
    return sys3(SYS_poll, &p, 1, ms);
}

struct msghdr64 {
    void *name;
    u64 namelen;
    struct iovec64 *iov;
    u64 iovlen;
    void *control;
    u64 controllen;
    int flags;
};

/* What recvmsg refuses on connected TCP socket `fd` before it reads, in
   Linux's order (LTP's recvmsg01). Nothing has been sent, so none waits. */
static void recvmsg_refusals(i64 fd) {
    char buf[8];
    unsigned char from[16];
    struct iovec64 one = {buf, sizeof buf};
    struct msghdr64 m = {from, 0xFFFFFFFFu, &one, 1, 0, 0, 0};
    i64 r = sys3(SYS_recvmsg, fd, &m, -1);
    check("recvmsg with a negative name length", r == -EINVAL, r);
    struct msghdr64 many = {0, 0, &one, (u64)-1, 0, 0, 0};
    r = sys3(SYS_recvmsg, fd, &many, 0);
    check("recvmsg with more than UIO_MAXIOV iovecs", r == -EMSGSIZE, r);
    struct msghdr64 plain = {0, 0, &one, 1, 0, 0, 0};
    r = sys3(SYS_recvmsg, fd, &plain, 1);
    check("recvmsg MSG_OOB with no urgent data", r == -EINVAL, r);
    r = sys3(SYS_recvmsg, fd, &plain, 0x2000);
    check("recvmsg MSG_ERRQUEUE with an empty queue", r == -EAGAIN, r);
}

/* A connect or a datagram to 0.0.0.0 reaches the guest itself, as on
   Linux: LTP's connect01 and recvmsg01 dial what getsockname gives a
   listener bound to 0.0.0.0. Nonblocking, so a lost connection is a
   failed row, not a hung run. */
static void test_dial_any_host(void) {
    unsigned char at[16] = {2, 0};
    int len = 16;
    i64 srv = sys3(SYS_socket, 2, 1, 0);
    i64 r = sys3(SYS_bind, srv, at, 16);
    i64 lr = sys2(SYS_listen, srv, 4);
    i64 nr = sys3(SYS_getsockname, srv, at, &len);
    int ported = (at[2] | at[3]) != 0 && at[4] == 0;
    check("a stream listens on 0.0.0.0, port 0", srv >= 0 && r == 0 && lr == 0 && nr == 0 && ported,
          srv < 0 ? srv : r ? r : lr ? lr : nr);
    i64 cli = sys3(SYS_socket, 2, 1 | SOCK_NB, 0);
    r = sys3(SYS_connect, cli, at, 16);
    check("a connect to 0.0.0.0 and the listener's port", r == 0 || r == -EINPROGRESS, r);
    i64 pr = ready_within(srv, POLL_IN, 2000);
    i64 acc = pr == 1 ? sys3(SYS_accept, srv, 0, 0) : -1;
    check("reaches the guest's own listener", pr == 1 && acc >= 0, pr == 1 ? acc : pr);
    recvmsg_refusals(cli);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    sys1(SYS_close, srv);
    i64 late = sys3(SYS_socket, 2, 1, 0);
    r = sys3(SYS_connect, late, at, 16);
    check("a connect to 0.0.0.0 with no listener", r == -ECONNREFUSED, r);
    sys1(SYS_close, late);

    unsigned char lo[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    unsigned char to[16] = {2, 0};
    len = 16;
    i64 rx = sys3(SYS_socket, 2, 2 | SOCK_NB, 0);
    r = sys3(SYS_bind, rx, lo, 16);
    nr = sys3(SYS_getsockname, rx, lo, &len);
    to[2] = lo[2];
    to[3] = lo[3];
    i64 tx = sys3(SYS_socket, 2, 2, 0);
    i64 sent = sys6(SYS_sendto, tx, (i64)"any", 3, 0, (i64)to, 16);
    check("a datagram to 0.0.0.0 goes", r == 0 && nr == 0 && sent == 3, r ? r : nr ? nr : sent);
    char buf[8] = {0};
    pr = ready_within(rx, POLL_IN, 2000);
    i64 got = pr == 1 ? sys6(SYS_recvfrom, rx, (i64)buf, sizeof buf, 0, 0, 0) : pr;
    check("to the socket on 127.0.0.1 and its port", got == 3 && buf[0] == 'a', got);
    sys1(SYS_close, tx);
    sys1(SYS_close, rx);
}

#define AF_INET6_ 10
#define STREAM_ 1
#define DGRAM_ 2
#define ENETUNREACH 101
#define EADDRNOTAVAIL 99

/* A sockaddr of either family, port in network order at 2, as both have it. */
struct inet_name {
    unsigned char raw[28];
    int len;
};

static struct inet_name name4(unsigned char first, const struct inet_name *port_of) {
    struct inet_name n = {{2, 0, 0, 0, first, 0, 0, first ? 1 : 0}, 16};
    if (port_of) {
        n.raw[2] = port_of->raw[2];
        n.raw[3] = port_of->raw[3];
    }
    return n;
}

/* `::` or `::1` by `last`. */
static struct inet_name name6(unsigned char last, const struct inet_name *port_of) {
    struct inet_name n = {{AF_INET6_, 0}, 28};
    n.raw[23] = last;
    if (port_of) {
        n.raw[2] = port_of->raw[2];
        n.raw[3] = port_of->raw[3];
    }
    return n;
}

/* ::ffff:127.0.0.1 */
static struct inet_name name_mapped(const struct inet_name *port_of) {
    struct inet_name n = name6(1, port_of);
    n.raw[18] = 0xff;
    n.raw[19] = 0xff;
    n.raw[20] = 127;
    return n;
}

static int same_addr(const struct inet_name *a, const struct inet_name *b) {
    int same = a->len == b->len;
    for (int i = 0; i < b->len; i++) {
        same = same && a->raw[i] == b->raw[i];
    }
    return same;
}

static i64 bind_name(i64 fd, const struct inet_name *n) {
    return sys3(SYS_bind, fd, n->raw, n->len);
}

static struct inet_name own_name(i64 fd) {
    struct inet_name n = {{0}, 28};
    sys3(SYS_getsockname, fd, n.raw, &n.len);
    return n;
}

/* A new socket of `family` and `kind`, V6ONLY when `only`. Nonblocking, so
   a lost connection or datagram is a failed row, not a hung run. */
static i64 new_inet(int family, int kind, int only) {
    i64 fd = sys3(SYS_socket, family, kind | SOCK_NB, 0);
    if (only) {
        sys6(SYS_setsockopt, fd, 41, 26, (i64)&only, 4, 0);
    }
    return fd;
}

/* connect(2) from a new socket of `family` to `to`: 0, or its errno. The
   socket goes to `*fd`, unless that is null. */
static i64 dial(int family, const struct inet_name *to, i64 *fd) {
    i64 c = sys3(SYS_socket, family, STREAM_, 0);
    i64 r = sys3(SYS_connect, c, to->raw, to->len);
    if (fd) {
        *fd = c;
    } else {
        sys1(SYS_close, c);
    }
    return r;
}

/* Accept the connection waiting on `srv`: its descriptor, its peer's name. */
static i64 accept_named(i64 srv, struct inet_name *peer) {
    i64 pr = ready_within(srv, POLL_IN, 2000);
    peer->len = 28;
    return pr == 1 ? sys3(SYS_accept, srv, peer->raw, &peer->len) : pr == 0 ? -EAGAIN : pr;
}

/* A datagram from a new socket of `family` to `to`: the bytes `rx` then
   reads, its sender in `from`, or -EAGAIN when it never comes. */
static i64 datagram_reaches(int family, const struct inet_name *to, i64 rx, struct inet_name *from) {
    char buf[8];
    i64 tx = new_inet(family, DGRAM_, 0);
    i64 r = sys6(SYS_sendto, tx, (i64)"six", 3, 0, (i64)to->raw, to->len);
    from->len = 28;
    if (r == 3) {
        ready_within(rx, POLL_IN, 200);
        r = sys6(SYS_recvfrom, rx, (i64)buf, sizeof buf, 0, (i64)from->raw, (i64)&from->len);
    }
    sys1(SYS_close, tx);
    return r;
}

/* LTP's recvmsg02: datagrams between two sockets bound to [::1]:0. */
static void loop6_datagrams(void) {
    struct inet_name any_port = name6(1, 0);
    i64 rx = new_inet(AF_INET6_, DGRAM_, 0);
    i64 tx = new_inet(AF_INET6_, DGRAM_, 0);
    i64 r = bind_name(rx, &any_port);
    i64 r2 = bind_name(tx, &any_port);
    struct inet_name at = own_name(rx);
    struct inet_name sender = own_name(tx);
    struct inet_name want = name6(1, &at);
    check("bind [::1]:0", r == 0 && r2 == 0, r ? r : r2);
    check("its name is [::1] and a port", same_addr(&at, &want) && (at.raw[2] | at.raw[3]) != 0, at.len);
    r = sys6(SYS_sendto, tx, (i64)"over v6 loopback", 16, 0, (i64)at.raw, at.len);
    check("a datagram to [::1] goes", r == 16, r);
    char buf[8] = {0};
    struct inet_name from = {{0}, 28};
    struct iovec64 one = {buf, 5};
    struct msghdr64 m = {from.raw, 28, &one, 1, 0, 0, 0};
    r = ready_within(rx, POLL_IN, 2000) == 1 ? sys3(SYS_recvmsg, rx, &m, 2) : -EAGAIN;
    from.len = (int)m.namelen;
    check("recvmsg MSG_PEEK takes what fits", r == 5 && buf[0] == 'o' && buf[3] == 'r', r);
    check("from the sender's [::1] and port", same_addr(&from, &sender), from.len);
    sys1(SYS_close, tx);
    sys1(SYS_close, rx);
}

/* A listener on [::1], and who it shares its port with. */
static void loop6_stream(void) {
    struct inet_name any_port = name6(1, 0);
    i64 srv = new_inet(AF_INET6_, STREAM_, 0);
    i64 r = bind_name(srv, &any_port);
    r = r ? r : sys2(SYS_listen, srv, 4);
    struct inet_name at = own_name(srv);
    struct inet_name four = name4(127, &at);
    struct inet_name mapped = name_mapped(&at);
    struct inet_name any6 = name6(0, &at);
    check("a stream listens on [::1]", r == 0, r);
    r = dial(2, &four, 0);
    check("127.0.0.1 does not reach it", r == -ECONNREFUSED, r);
    r = dial(AF_INET6_, &mapped, 0);
    check("nor does ::ffff:127.0.0.1", r == -ECONNREFUSED, r);
    i64 cli = -1;
    r = dial(AF_INET6_, &at, &cli);
    struct inet_name peer;
    i64 acc = accept_named(srv, &peer);
    struct inet_name cli_name = own_name(cli);
    struct inet_name acc_name = own_name(acc);
    check("[::1] does", r == 0 && acc >= 0, r ? r : acc);
    check("both ends are [::1]", same_addr(&peer, &cli_name) && peer.raw[23] == 1 && same_addr(&acc_name, &at),
          peer.len);
    char buf[4] = {0};
    sys3(SYS_write, cli, "v6", 2);
    r = sys3(SYS_read, acc, buf, sizeof buf);
    check("bytes cross [::1]", r == 2 && buf[0] == 'v' && buf[1] == '6', r);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    r = dial(AF_INET6_, &any6, &cli);
    acc = accept_named(srv, &peer);
    check("a connect to [::] is one to [::1]", r == 0 && acc >= 0, r ? r : acc);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    i64 beside = new_inet(2, STREAM_, 0);
    r = bind_name(beside, &four);
    check("127.0.0.1 binds the same port", r == 0, r);
    sys1(SYS_close, beside);
    beside = new_inet(AF_INET6_, STREAM_, 0);
    r = bind_name(beside, &any6);
    check("[::] does not", r == -EADDRINUSE, r);
    sys1(SYS_close, beside);
    beside = new_inet(AF_INET6_, STREAM_, 1);
    r = bind_name(beside, &any6);
    check("nor [::] with V6ONLY", r == -EADDRINUSE, r);
    sys1(SYS_close, beside);
    sys1(SYS_close, srv);
}

/* Listeners on every address: which loopback reaches each. */
static void any6_streams(void) {
    struct inet_name any_port = name6(0, 0);
    struct inet_name peer;
    int on = 1;
    i64 only = new_inet(AF_INET6_, STREAM_, 1);
    i64 r = bind_name(only, &any_port);
    r = r ? r : sys2(SYS_listen, only, 4);
    struct inet_name at = own_name(only);
    struct inet_name four = name4(127, &at);
    struct inet_name six = name6(1, &at);
    check("a V6ONLY stream listens on [::]", r == 0, r);
    r = dial(2, &four, 0);
    check("127.0.0.1 does not reach V6ONLY", r == -ECONNREFUSED, r);
    i64 cli = -1;
    r = dial(AF_INET6_, &six, &cli);
    i64 acc = accept_named(only, &peer);
    check("[::1] reaches V6ONLY", r == 0 && acc >= 0 && peer.raw[23] == 1, r ? r : acc);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    sys1(SYS_close, only);

    i64 dual = new_inet(AF_INET6_, STREAM_, 0);
    sys6(SYS_setsockopt, dual, 1, 9, (i64)&on, 4, 0);
    r = bind_name(dual, &any_port);
    r = r ? r : sys2(SYS_listen, dual, 4);
    at = own_name(dual);
    four = name4(127, &at);
    six = name6(1, &at);
    struct inet_name mapped = name_mapped(&at);
    i64 r4 = dial(2, &four, &cli);
    acc = accept_named(dual, &peer);
    struct inet_name acc_name = own_name(acc);
    check("127.0.0.1 reaches [::]", r == 0 && r4 == 0 && acc >= 0, r ? r : r4 ? r4 : acc);
    check("as ::ffff:127.0.0.1, at ::ffff:127.0.0.1", peer.raw[20] == 127 && same_addr(&acc_name, &mapped), peer.len);
    int kept = 0;
    int size = 4;
    sys6(SYS_getsockopt, acc, 1, 9, (i64)&kept, (i64)&size, 0);
    check("an accepted socket has its listener's options", kept == 1, kept);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    r = dial(AF_INET6_, &six, &cli);
    acc = accept_named(dual, &peer);
    acc_name = own_name(acc);
    check("[::1] reaches [::]", r == 0 && acc >= 0, r ? r : acc);
    check("as [::1], at [::1]", peer.raw[23] == 1 && peer.raw[20] == 0 && same_addr(&acc_name, &six), peer.len);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    sys1(SYS_close, dual);

    i64 v4 = new_inet(2, STREAM_, 0);
    struct inet_name any4 = name4(0, 0);
    r = bind_name(v4, &any4);
    r = r ? r : sys2(SYS_listen, v4, 4);
    at = own_name(v4);
    six = name6(1, &at);
    r4 = dial(AF_INET6_, &six, 0);
    check("[::1] does not reach 0.0.0.0", r == 0 && r4 == -ECONNREFUSED, r ? r : r4);
    six = name6(0, &at);
    r4 = dial(AF_INET6_, &six, 0);
    check("nor does [::]", r4 == -ECONNREFUSED, r4);
    sys1(SYS_close, v4);
}

/* Datagram sockets on every address. */
static void any6_datagrams(void) {
    struct inet_name any_port = name6(0, 0);
    struct inet_name from;
    i64 dual = new_inet(AF_INET6_, DGRAM_, 0);
    i64 r = bind_name(dual, &any_port);
    struct inet_name at = own_name(dual);
    struct inet_name four = name4(127, &at);
    struct inet_name six = name6(1, &at);
    check("a datagram socket on [::]:0 has a port", r == 0 && (at.raw[2] | at.raw[3]) != 0, r);
    r = datagram_reaches(AF_INET6_, &six, dual, &from);
    check("it hears [::1]", r == 3 && from.raw[23] == 1 && from.raw[20] == 0, r);
    r = datagram_reaches(2, &four, dual, &from);
    check("and 127.0.0.1, as ::ffff:127.0.0.1", r == 3 && from.raw[20] == 127, r);
    sys1(SYS_close, dual);

    /* The port by name now, which a guest with a network asks netd for. */
    dual = new_inet(AF_INET6_, DGRAM_, 0);
    r = bind_name(dual, &at);
    i64 heard = datagram_reaches(AF_INET6_, &six, dual, &from);
    check("so does one on a port by number", r == 0 && heard == 3, r ? r : heard);
    i64 same = new_inet(AF_INET6_, DGRAM_, 0);
    r = bind_name(same, &six);
    check("whose [::1] another cannot take", r == -EADDRINUSE, r);
    sys1(SYS_close, same);
    i64 pid = sys1(SYS_fork, 0);
    if (pid == 0) {
        sleep_ms(100);
        i64 tx = new_inet(AF_INET6_, DGRAM_, 0);
        sys6(SYS_sendto, tx, (i64)"late", 4, 0, (i64)six.raw, six.len);
        sys1(SYS_exit, 0);
    }
    i64 pr = ready_within(dual, POLL_IN, 2000);
    char buf[8];
    r = pr == 1 ? sys6(SYS_recvfrom, dual, (i64)buf, sizeof buf, 0, 0, 0) : pr;
    check("a poll waits for a datagram to [::1]", r == 4, r);
    sys4(SYS_wait4, pid, 0, 0, 0);
    sys1(SYS_close, dual);

    i64 only = new_inet(AF_INET6_, DGRAM_, 1);
    r = bind_name(only, &any_port);
    at = own_name(only);
    six = name6(1, &at);
    four = name4(127, &at);
    heard = datagram_reaches(AF_INET6_, &six, only, &from);
    check("V6ONLY hears [::1]", r == 0 && heard == 3, r ? r : heard);
    r = datagram_reaches(2, &four, only, &from);
    check("and no IPv4", r == -EAGAIN, r);
    sys1(SYS_close, only);

    i64 v4 = new_inet(2, DGRAM_, 0);
    struct inet_name any4 = name4(0, 0);
    r = bind_name(v4, &any4);
    at = own_name(v4);
    four = name4(127, &at);
    six = name6(1, &at);
    heard = datagram_reaches(2, &four, v4, &from);
    check("0.0.0.0 hears 127.0.0.1", r == 0 && heard == 3, r ? r : heard);
    r = datagram_reaches(AF_INET6_, &six, v4, &from);
    check("and not [::1]", r == -EAGAIN, r);
    sys1(SYS_close, v4);
}

/* What a datagram socket's name is as it sends and connects, and whom a
   connected one hears. */
static void datagram_names(void) {
    struct inet_name port9 = name6(1, 0);
    port9.raw[3] = 9;
    struct inet_name from;
    i64 fd = new_inet(AF_INET6_, DGRAM_, 0);
    i64 r = sys6(SYS_sendto, fd, (i64)"x", 1, 0, (i64)port9.raw, port9.len);
    struct inet_name at = own_name(fd);
    struct inet_name want = name6(0, &at);
    check("a first send binds [::] and a port", r == 1 && same_addr(&at, &want) && (at.raw[2] | at.raw[3]) != 0, r);
    r = sys3(SYS_connect, fd, port9.raw, port9.len);
    at = own_name(fd);
    want = name6(1, &at);
    check("a connect to [::1] names it [::1]", r == 0 && same_addr(&at, &want), r);
    r = datagram_reaches(AF_INET6_, &at, fd, &from);
    check("a connected socket hears no stranger", r == -EAGAIN, r);
    sys1(SYS_close, fd);
}

/* Addresses a socket cannot reach from where it is bound, or at all: the
   guest's one IPv6 address is ::1. */
static void unreached6(void) {
    struct inet_name lo = name6(1, 0);
    struct inet_name mapped = name_mapped(0);
    struct inet_name port9 = name6(1, 0);
    port9.raw[3] = 9;
    struct inet_name mapped9 = name_mapped(&port9);
    for (int kind = STREAM_; kind <= DGRAM_; kind++) {
        i64 fd = new_inet(AF_INET6_, kind, 0);
        bind_name(fd, &lo);
        i64 r = sys3(SYS_connect, fd, mapped9.raw, mapped9.len);
        check("from [::1] to IPv4", r == -ENETUNREACH, r);
        sys1(SYS_close, fd);
        fd = new_inet(AF_INET6_, kind, 0);
        bind_name(fd, &mapped);
        r = sys3(SYS_connect, fd, port9.raw, port9.len);
        check("from an IPv4 address to [::1]", r == -EAFNOSUPPORT, r);
        sys1(SYS_close, fd);
        fd = new_inet(AF_INET6_, kind, 1);
        r = sys3(SYS_connect, fd, mapped9.raw, mapped9.len);
        check("from V6ONLY to IPv4", r == -ENETUNREACH, r);
        struct inet_name far = port9;
        far.raw[8] = 0x20;
        far.raw[9] = 0x01;
        r = sys3(SYS_connect, fd, far.raw, far.len);
        check("to 2001::1", r == -ENETUNREACH, r);
        far.raw[8] = 0xfe;
        far.raw[9] = 0x80;
        r = sys3(SYS_connect, fd, far.raw, far.len);
        check("to fe80::1 with no scope", r == -EINVAL, r);
        sys1(SYS_close, fd);
        fd = new_inet(AF_INET6_, kind, 0);
        r = bind_name(fd, &far);
        check("a bind to fe80::1 with no scope", r == -EINVAL, r);
        far.raw[8] = 0xfd;
        far.raw[9] = 0;
        r = bind_name(fd, &far);
        check("a bind to fd00::1", r == -EADDRNOTAVAIL, r);
        sys1(SYS_close, fd);
    }
}

/* A call's limit, SO_RCVTIMEO or SO_SNDTIMEO, on sockets the guest itself is
   both ends of. */
#define SO_RCVTIMEO_ 20
#define SO_SNDTIMEO_ 21
static void limit_calls(i64 fd, int option, i64 ms) {
    struct timeval64 limit = {ms / 1000, (ms % 1000) * 1000};
    sys5(SYS_setsockopt, fd, 1, option, &limit, sizeof limit);
}

static void limit_receives(i64 fd, i64 ms) {
    limit_calls(fd, SO_RCVTIMEO_, ms);
}

/* A listener on 127.0.0.1, named in `at`. */
static i64 inet_listener(struct inet_name *at) {
    struct inet_name any = name4(127, 0);
    i64 srv = new_inet(2, STREAM_, 0);
    bind_name(srv, &any);
    sys2(SYS_listen, srv, 8);
    *at = own_name(srv);
    return srv;
}

/* One byte from `fd`. Linux interrupts a receive with a limit to tear down a
   ring closed just before: that one is asked again. */
static i64 receive_one(i64 fd, char *got) {
    i64 r;
    do {
        r = sys6(SYS_recvfrom, fd, (i64)got, 1, 0, 0, 0);
    } while (r == -EINTR);
    return r;
}

static void receive_ends(const char *what, i64 fd) {
    char got;
    struct timespec64 start;
    limit_receives(fd, 40);
    sys2(SYS_clock_gettime, 1, &start);
    i64 r = receive_one(fd, &got);
    i64 took = ms_since(&start);
    check(what, r == -EAGAIN && took >= 40, r == -EAGAIN ? took : r);
}

static void test_receive_limit(void) {
    struct inet_name at;
    i64 srv = inet_listener(&at);
    i64 cli = -1;
    i64 r = dial(2, &at, &cli);
    check("receive limit: a connection", r == 0, r);
    receive_ends("receive limit: EAGAIN on one not accepted yet", cli);
    i64 acc = sys4(SYS_accept4, srv, 0, 0, 0);
    receive_ends("receive limit: and on an accepted one", acc);
    /* Another task that never sleeps does not hold it up. */
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        for (;;) {
            sys0(SYS_getpid);
        }
    }
    receive_ends("receive limit: and beside a busy task", acc);
    int status;
    sys2(SYS_kill, child, 9);
    sys4(SYS_wait4, child, &status, 0, 0);
    char got = 0;
    struct iovec64 iov = {&got, 1};
    u64 msg[7] = {0, 0, (u64)&iov, 1, 0, 0, 0};
    r = sys3(SYS_recvmsg, acc, msg, 0);
    check("receive limit: recvmsg has it too", r == -EAGAIN, r);
    sys3(SYS_write, cli, "x", 1);
    r = sys6(SYS_recvfrom, acc, (i64)&got, 1, 0, 0, 0);
    check("receive limit: what is there comes", r == 1 && got == 'x', r);
    static char bulk[4096];
    struct timespec64 start;
    limit_calls(cli, SO_SNDTIMEO_, 40);
    do {
        sys2(SYS_clock_gettime, 1, &start);
        r = sys3(SYS_write, cli, bulk, sizeof bulk);
    } while (r > 0);
    i64 took = ms_since(&start);
    check("send limit: EAGAIN when there is no room", r == -EAGAIN && took >= 40, r == -EAGAIN ? took : r);
    sys1(SYS_close, cli);
    sys1(SYS_close, acc);
    sys1(SYS_close, srv);
}

/* An io_uring of eight entries, and the completions it has given. */
struct ring {
    i64 fd;
    char *asked, *done;
    u64 *sqe;
    u32 params[30];
    u32 queued, seen;
};
struct ring_end {
    int got;
    u64 data;
    int res;
    u32 flags;
};
#define RING_TIMEOUT 11
#define RING_ACCEPT 13
#define RING_RECV 27
#define RING_MULTISHOT 1
#define RING_MORE 2

static int ring_open(struct ring *r) {
    u32 *p = r->params;
    for (int i = 0; i < 30; i++) {
        p[i] = 0;
    }
    r->queued = r->seen = 0;
    r->fd = sys2(SYS_io_uring_setup, 8, p);
    r->asked = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, r->fd, 0);
    r->done = (char *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, r->fd, RING_OFF_CQ);
    r->sqe = (u64 *)sys6(SYS_mmap, 0, RA_PAGE, 3, 0x8001, r->fd, RING_OFF_SQES);
    return r->fd >= 0 && (i64)r->asked > 0 && (i64)r->done > 0 && (i64)r->sqe > 0;
}

static void ring_shut(struct ring *r) {
    sys2(SYS_munmap, r->asked, RA_PAGE);
    sys2(SYS_munmap, r->done, RA_PAGE);
    sys2(SYS_munmap, r->sqe, RA_PAGE);
    sys1(SYS_close, r->fd);
}

/* Submit one entry. */
static i64 ring_ask(struct ring *r, int op, int prio, i64 fd, const void *addr, u64 len, u32 flags, u64 data) {
    u32 slot = r->queued & 7;
    u64 *e = r->sqe + slot * 8;
    for (int i = 0; i < 8; i++) {
        e[i] = 0;
    }
    e[0] = (u64)op | ((u64)prio << 16) | ((u64)fd << 32);
    e[2] = (u64)addr;
    e[3] = len | ((u64)flags << 32);
    e[4] = data;
    *(ring_word(r->asked, r->params[16]) + slot) = slot;
    *(volatile u32 *)ring_word(r->asked, r->params[11]) = ++r->queued;
    return sys6(SYS_io_uring_enter, r->fd, 1, 0, 0, 0, 0);
}

/* The next completion, waited for at most `ms`. */
static struct ring_end ring_next(struct ring *r, i64 ms) {
    struct ring_end end = {0, 0, 0, 0};
    const u32 *cq = r->params + 20;
    volatile u32 *tail = ring_word(r->done, cq[1]);
    if (*tail == r->seen) {
        ring_wait(r->fd, 0, ms);
    }
    if (*tail == r->seen) {
        return end;
    }
    char *e = r->done + cq[5] + (r->seen & *ring_word(r->done, cq[2])) * 16;
    end.got = 1;
    end.data = *(u64 *)e;
    end.res = *(int *)(e + 8);
    end.flags = *(u32 *)(e + 12);
    *(volatile u32 *)ring_word(r->done, cq[0]) = ++r->seen;
    return end;
}

#define SOON 10000

static void ring_receives(void) {
    struct ring r;
    struct inet_name at;
    i64 srv = inet_listener(&at);
    i64 cli = -1;
    dial(2, &at, &cli);
    i64 acc = sys4(SYS_accept4, srv, 0, 0, 0);
    char got = 0;
    if (!ring_open(&r) || acc < 0) {
        check("ring recv: a ring and a connection", 0, acc);
        return;
    }
    ring_ask(&r, RING_RECV, 0, acc, &got, 1, MSG_DONTWAIT, 1);
    struct ring_end e = ring_next(&r, SOON);
    check("ring recv: MSG_DONTWAIT does not wait", e.got && e.res == -EAGAIN, e.res);
    ring_ask(&r, RING_RECV, 0, acc, &got, 1, 0, 2);
    e = ring_next(&r, 30);
    check("ring recv: with nothing there it waits", !e.got, e.res);
    sys3(SYS_write, cli, "a", 1);
    e = ring_next(&r, SOON);
    check("ring recv: and ends with the bytes", e.got && e.data == 2 && e.res == 1 && got == 'a', e.res);
    ring_ask(&r, RING_READ, 0, acc, &got, 1, 0, 3);
    e = ring_next(&r, 30);
    check("ring read: on a socket it waits too", !e.got, e.res);
    sys3(SYS_write, cli, "b", 1);
    e = ring_next(&r, SOON);
    check("ring read: and ends with the bytes", e.got && e.res == 1 && got == 'b', e.res);
    sys3(SYS_fcntl, acc, F_SETFL_, O_NONBLOCK);
    ring_ask(&r, RING_READ, 0, acc, &got, 1, 0, 4);
    e = ring_next(&r, 30);
    check("ring read: on a nonblocking one it still waits", !e.got, e.res);
    sys3(SYS_write, cli, "c", 1);
    e = ring_next(&r, SOON);
    check("ring read: and ends there too", e.got && e.res == 1 && got == 'c', e.res);
    sys3(SYS_fcntl, acc, F_SETFL_, 0);

    ring_ask(&r, RING_RECV, 0, acc, &got, 1, 0, 5);
    sys2(SYS_shutdown, acc, 2);
    e = ring_next(&r, SOON);
    check("ring recv: shutdown ends it with 0", e.got && e.data == 5 && e.res == 0, e.res);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);

    dial(2, &at, &cli);
    acc = sys4(SYS_accept4, srv, 0, 0, 0);
    ring_ask(&r, RING_RECV, 0, acc, &got, 1, 0, 6);
    sys1(SYS_close, acc);
    e = ring_next(&r, 30);
    check("ring recv: a close of the descriptor leaves it waiting", !e.got, e.res);
    sys3(SYS_write, cli, "d", 1);
    e = ring_next(&r, SOON);
    check("ring recv: for the bytes", e.got && e.data == 6 && e.res == 1 && got == 'd', e.res);
    limit_receives(cli, 5000);
    i64 n = receive_one(cli, &got);
    check("ring recv: then the connection ends", n == 0, n);
    sys1(SYS_close, cli);

    dial(2, &at, &cli);
    acc = sys4(SYS_accept4, srv, 0, 0, 0);
    ring_ask(&r, RING_RECV, 0, acc, &got, 1, 0, 7);
    sys1(SYS_close, acc);
    ring_shut(&r);
    limit_receives(cli, 5000);
    n = receive_one(cli, &got);
    check("ring recv: a close of the ring drops it", n == 0, n);
    sys1(SYS_close, cli);

    dial(2, &at, &cli);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct ring own;
        ring_open(&own);
        sys1(SYS_close, cli);
        acc = sys4(SYS_accept4, srv, 0, 0, 0);
        ring_ask(&own, RING_RECV, 0, acc, &got, 1, 0, 8);
        ring_ask(&own, RING_ACCEPT, RING_MULTISHOT, srv, 0, 0, 0, 9);
        sys1(SYS_exit, 0);
    }
    limit_receives(cli, 5000);
    n = receive_one(cli, &got);
    check("ring recv: an exit drops it", n == 0, n);
    int status;
    sys4(SYS_wait4, child, &status, 0, 0);
    sys1(SYS_close, cli);
    dial(2, &at, &cli);
    acc = sys4(SYS_accept4, srv, 0, 0, 0);
    check("ring accept: and it", acc >= 0, acc);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    sys1(SYS_close, srv);
}

static void ring_accepts(void) {
    struct ring r;
    struct inet_name at;
    i64 srv = inet_listener(&at);
    i64 cli = -1, other = -1;
    if (!ring_open(&r)) {
        check("ring accept: a ring", 0, r.fd);
        return;
    }
    ring_ask(&r, RING_ACCEPT, 0, srv, 0, 0, 0, 1);
    struct ring_end e = ring_next(&r, 30);
    check("ring accept: with nobody there it waits", !e.got, e.res);
    dial(2, &at, &cli);
    e = ring_next(&r, SOON);
    check("ring accept: for one connection", e.got && e.res >= 0 && !(e.flags & RING_MORE), e.res);
    sys1(SYS_close, e.res);
    sys1(SYS_close, cli);

    ring_ask(&r, RING_ACCEPT, RING_MULTISHOT, srv, 0, 0, 0, 2);
    e = ring_next(&r, 30);
    check("ring accept: a multishot one waits", !e.got, e.res);
    dial(2, &at, &cli);
    dial(2, &at, &other);
    for (int i = 0; i < 2; i++) {
        e = ring_next(&r, SOON);
        check("ring accept: for each connection, and goes on",
              e.got && e.data == 2 && e.res >= 0 && (e.flags & RING_MORE), e.res);
        char got = 0;
        sys3(SYS_write, i ? other : cli, "m", 1);
        i64 n = sys3(SYS_read, e.res, &got, 1);
        check("ring accept: in the order they came", n == 1 && got == 'm', n);
        sys1(SYS_close, e.res);
    }
    sys1(SYS_close, cli);
    sys1(SYS_close, other);
    ring_shut(&r);
    sys1(SYS_close, srv);
    /* Linux takes a closed ring down behind the close's back. */
    i64 refused = 0;
    for (int i = 0; i < 500 && refused != -ECONNREFUSED; i++) {
        refused = dial(2, &at, 0);
        sleep_ms(refused == -ECONNREFUSED ? 0 : 10);
    }
    check("ring accept: a close of the ring drops it", refused == -ECONNREFUSED, refused);

    ring_open(&r);
    srv = inet_listener(&at);
    sys3(SYS_fcntl, srv, F_SETFL_, O_NONBLOCK);
    ring_ask(&r, RING_ACCEPT, 0, srv, 0, 0, 0, 3);
    e = ring_next(&r, 30);
    check("ring accept: on a nonblocking listener it waits too", !e.got, e.res);
    sys1(SYS_close, srv);
    ring_shut(&r);
}

static void ring_timers(void) {
    struct ring r;
    if (!ring_open(&r)) {
        check("ring timeout: a ring", 0, r.fd);
        return;
    }
    struct timespec64 brief = {0, 40 * 1000000}, later = {0, 90 * 1000000}, bad = {0, -1}, start;
    sys2(SYS_clock_gettime, 1, &start);
    ring_ask(&r, RING_TIMEOUT, 0, -1, &later, 1, 0, 1);
    ring_ask(&r, RING_TIMEOUT, 0, -1, &brief, 1, 0, 2);
    brief.nsec = 0;
    i64 n = sys6(SYS_io_uring_enter, r.fd, 0, 1, RING_GETEVENTS, 0, 0);
    i64 took = ms_since(&start);
    struct ring_end e = ring_next(&r, 0);
    check("ring timeout: the nearer one ends first, with ETIME",
          n == 0 && e.got && e.data == 2 && e.res == -ETIME, e.res);
    check("ring timeout: and not before its time", took >= 40, took);
    e = ring_next(&r, SOON);
    took = ms_since(&start);
    check("ring timeout: then the other", e.got && e.data == 1 && e.res == -ETIME, e.res);
    check("ring timeout: in its time", took >= 90 && took < SOON, took);
    ring_ask(&r, RING_TIMEOUT, 0, -1, &bad, 1, 0, 3);
    e = ring_next(&r, SOON);
    check("ring timeout: no such time is EINVAL", e.got && e.res == -EINVAL, e.res);
    ring_ask(&r, RING_TIMEOUT, 0, -1, (void *)1, 1, 0, 4);
    e = ring_next(&r, SOON);
    check("ring timeout: nor one that is not there", e.got && e.res == -EFAULT, e.res);
    ring_shut(&r);
}

/* Entries that wait, as Linux's ring has them: pending until they can end. */
static void test_ring_entries_wait(void) {
    ring_receives();
    ring_accepts();
    ring_timers();
}

static void test_v6_loopback(void) {
    loop6_datagrams();
    loop6_stream();
    any6_streams();
    any6_datagrams();
    datagram_names();
    unreached6();
}

#define SOL_IP_ 0
#define IP_ADD_MEMBERSHIP_ 35
#define IP_DROP_MEMBERSHIP_ 36
#define MCAST_JOIN_GROUP_ 42
#define MCAST_LEAVE_GROUP_ 45
#define GROUP_REQ_BYTES 136
#define LO_INDEX 1
#define ENOBUFS 105
#define EPROTO 71

/* A struct group_req for IPv4 group a.b.c.d on interface `index`: the
   index, padding, then a sockaddr_storage holding a sockaddr_in. */
static void group_req(unsigned char *gr, u32 index, int a, int b, int c, int d) {
    for (int i = 0; i < GROUP_REQ_BYTES; i++)
        gr[i] = 0;
    gr[0] = index & 0xFF;
    gr[8] = 2;
    gr[12] = a;
    gr[13] = b;
    gr[14] = c;
    gr[15] = d;
}

/* setsockopt's answer for group request `gr` of `len` bytes. */
static i64 group_call(i64 fd, int name, unsigned char *gr, i64 len) {
    return sys5(SYS_setsockopt, fd, SOL_IP_, name, (i64)gr, len);
}

/* Multicast groups belong to the socket that joined them, as on Linux:
   MCAST_JOIN_GROUP and MCAST_LEAVE_GROUP refuse what ip_mc_join_group and
   ip_mc_leave_group refuse, and an accepted socket has joined nothing (LTP's
   accept02, the CVE-2017-8890 regression). */
static void test_multicast_groups(void) {
    unsigned char gr[GROUP_REQ_BYTES];
    i64 srv = sys3(SYS_socket, 2, 1, 0);
    group_req(gr, LO_INDEX, 239, 1, 2, 3);
    i64 r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("a stream joins a group on lo", r == 0, r);
    r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("joining a group twice", r == -EADDRINUSE, r);
    r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES - 1);
    check("a short group_req", r == -EINVAL, r);
    gr[8] = 10;
    r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("an IPv6 group on SOL_IP", r == -EINVAL, r);
    group_req(gr, LO_INDEX, 10, 1, 2, 3);
    r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("joining an address that is no group", r == -EINVAL, r);
    group_req(gr, 99, 239, 1, 2, 4);
    r = group_call(srv, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("joining on an interface there is not", r == -ENODEV, r);
    r = group_call(srv, MCAST_LEAVE_GROUP_, gr, GROUP_REQ_BYTES);
    check("leaving on an interface there is not", r == -EADDRNOTAVAIL, r);

    unsigned char at[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    int len = 16;
    sys3(SYS_bind, srv, at, 16);
    sys2(SYS_listen, srv, 1);
    sys3(SYS_getsockname, srv, at, &len);
    i64 cli = sys3(SYS_socket, 2, 1 | SOCK_NB, 0);
    sys3(SYS_connect, cli, at, 16);
    i64 pr = ready_within(srv, POLL_IN, 2000);
    i64 acc = pr == 1 ? sys3(SYS_accept, srv, 0, 0) : -1;
    group_req(gr, LO_INDEX, 239, 1, 2, 3);
    r = acc >= 0 ? group_call(acc, MCAST_LEAVE_GROUP_, gr, GROUP_REQ_BYTES) : acc;
    check("an accepted socket has joined no group", r == -EADDRNOTAVAIL, r);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    r = group_call(srv, MCAST_LEAVE_GROUP_, gr, GROUP_REQ_BYTES);
    check("the listener leaves its group", r == 0, r);
    r = group_call(srv, MCAST_LEAVE_GROUP_, gr, GROUP_REQ_BYTES);
    check("leaving a group it left", r == -EADDRNOTAVAIL, r);
    sys1(SYS_close, srv);

    i64 udp = sys3(SYS_socket, 2, 2, 0);
    i64 joined = 0;
    for (int i = 0; i < 20; i++) {
        group_req(gr, LO_INDEX, 239, 2, 0, i);
        if (group_call(udp, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES) == 0)
            joined++;
    }
    group_req(gr, LO_INDEX, 239, 2, 0, 20);
    r = group_call(udp, MCAST_JOIN_GROUP_, gr, GROUP_REQ_BYTES);
    check("twenty groups, then no more", joined == 20 && r == -ENOBUFS, joined == 20 ? r : joined);
    sys1(SYS_close, udp);

    /* ip_mreqn: the group, an interface address, an interface index; and
       ip_mreq, the first two alone. */
    udp = sys3(SYS_socket, 2, 2, 0);
    unsigned char mreqn[12] = {239, 3, 0, 1, 0, 0, 0, 0, LO_INDEX, 0, 0, 0};
    r = sys5(SYS_setsockopt, udp, SOL_IP_, IP_ADD_MEMBERSHIP_, (i64)mreqn, 12);
    check("IP_ADD_MEMBERSHIP by index", r == 0, r);
    unsigned char mreq[8] = {239, 3, 0, 1, 127, 0, 0, 1};
    r = sys5(SYS_setsockopt, udp, SOL_IP_, IP_DROP_MEMBERSHIP_, (i64)mreq, 8);
    check("IP_DROP_MEMBERSHIP by lo's address", r == 0, r);
    r = sys5(SYS_setsockopt, udp, SOL_IP_, IP_DROP_MEMBERSHIP_, (i64)mreq, 7);
    check("a short ip_mreq", r == -EINVAL, r);
    sys1(SYS_close, udp);
    i64 tcp = sys3(SYS_socket, 2, 1, 0);
    r = sys5(SYS_setsockopt, tcp, SOL_IP_, IP_ADD_MEMBERSHIP_, (i64)mreqn, 12);
    check("IP_ADD_MEMBERSHIP on a stream", r == -EPROTO, r);
    sys1(SYS_close, tcp);
}

#define IP_FREEBIND_ 15

/* bind takes only an address the guest has, as on Linux: every address,
   loopback, a multicast group, broadcast, or any with IP_FREEBIND (LTP's
   bind01). The address is checked before an earlier bind is. */
static void test_bind_local_only(void) {
    unsigned char far[16] = {2, 0, 0, 0, 10, 255, 254, 253};
    i64 udp = sys3(SYS_socket, 2, 2, 0);
    i64 r = sys3(SYS_bind, udp, far, 16);
    check("a datagram binds no address the guest has not", r == -EADDRNOTAVAIL, r);
    i64 tcp = sys3(SYS_socket, 2, 1, 0);
    r = sys3(SYS_bind, tcp, far, 16);
    check("nor does a stream", r == -EADDRNOTAVAIL, r);
    unsigned char lo[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    sys3(SYS_bind, tcp, lo, 16);
    r = sys3(SYS_bind, tcp, far, 16);
    check("a bound stream: the address first", r == -EADDRNOTAVAIL, r);
    sys1(SYS_close, tcp);
    unsigned char group[16] = {2, 0, 0, 0, 239, 1, 2, 3};
    r = sys3(SYS_bind, udp, group, 16);
    check("a datagram binds a multicast group", r == 0, r);
    sys1(SYS_close, udp);
    udp = sys3(SYS_socket, 2, 2, 0);
    unsigned char all[16] = {2, 0, 0, 0, 255, 255, 255, 255};
    r = sys3(SYS_bind, udp, all, 16);
    check("a datagram binds the broadcast address", r == 0, r);
    sys1(SYS_close, udp);
    tcp = sys3(SYS_socket, 2, 1, 0);
    int on = 1;
    i64 fr = sys5(SYS_setsockopt, tcp, SOL_IP_, IP_FREEBIND_, (i64)&on, 4);
    r = sys3(SYS_bind, tcp, far, 16);
    check("IP_FREEBIND binds any address", fr == 0 && r == 0, fr ? fr : r);
    sys1(SYS_close, tcp);
}

#define SO_PEERCRED_ 17
#define ENOPROTOOPT_ 92
#define SYS_getgid_ 104
#define CRED_SOCK "/tmp/c6cred"
#define NO_ID 0xFFFFFFFFu

/* The struct ucred of SO_PEERCRED on `fd`, or the errno in pid. */
struct ucred_ {
    int pid;
    u32 uid;
    u32 gid;
};

static struct ucred_ peer_cred(i64 fd) {
    struct ucred_ c = {0, 0, 0};
    int len = sizeof c;
    i64 r = sys5(SYS_getsockopt, fd, 1, SO_PEERCRED_, (i64)&c, (i64)&len);
    if (r < 0 || len != sizeof c)
        c.pid = r < 0 ? (int)r : -len;
    return c;
}

/* SO_PEERCRED names the process at the other end as Linux records it: a
   client's, at connect, for the accepted socket; the listener's, at listen,
   for the client; the caller's for both ends of a socketpair. A socket with
   no such peer reads pid 0 and ids of -1 (LTP's getsockopt02). */
static void test_peer_creds(void) {
    i64 me = sys0(SYS_getpid);
    u32 uid = (u32)sys0(SYS_getuid);
    u32 gid = (u32)sys0(SYS_getgid_);
    unsigned char sun[110] = {1, 0};
    const char *path = CRED_SOCK;
    for (int i = 0; path[i]; i++)
        sun[2 + i] = path[i];
    sys1(SYS_unlink, CRED_SOCK);
    i64 srv = sys3(SYS_socket, 1, 1, 0);
    struct ucred_ c = peer_cred(srv);
    check("an unconnected unix socket has no peer", c.pid == 0 && c.uid == NO_ID && c.gid == NO_ID, c.pid);
    int one = 1;
    i64 set = sys5(SYS_setsockopt, srv, 1, SO_PEERCRED_, (i64)&one, 4);
    check("SO_PEERCRED is read-only", set == -ENOPROTOOPT_, set);
    sys3(SYS_bind, srv, sun, sizeof sun);
    sys2(SYS_listen, srv, 1);
    c = peer_cred(srv);
    check("a unix listener names itself", c.pid == me && c.uid == uid && c.gid == gid, c.pid);
    int gate[2];
    sys1(SYS_pipe, gate);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_close, gate[1]);
        i64 fd = sys3(SYS_socket, 1, 1, 0);
        i64 r = sys3(SYS_connect, fd, sun, sizeof sun);
        struct ucred_ theirs = peer_cred(fd);
        char wait;
        sys3(SYS_read, gate[0], &wait, 1);
        int ok = r == 0 && theirs.pid == me && theirs.uid == uid && theirs.gid == gid;
        sys1(SYS_exit, ok ? 0 : 1);
    }
    sys1(SYS_close, gate[0]);
    i64 acc = sys3(SYS_accept, srv, 0, 0);
    c = peer_cred(acc);
    check("an accepted socket's peer is the client", acc >= 0 && c.pid == child && c.uid == uid && c.gid == gid,
          acc < 0 ? acc : c.pid);
    sys1(SYS_close, gate[1]);
    int st = exit_of(child);
    check("the client's peer is the listener", st == 0, st);
    sys1(SYS_close, acc);
    sys1(SYS_close, srv);
    sys1(SYS_unlink, CRED_SOCK);

    int pair[2];
    i64 r = sys4(SYS_socketpair, 1, 1, 0, pair);
    c = peer_cred(pair[1]);
    check("a socketpair's peer is its maker", r == 0 && c.pid == me && c.uid == uid && c.gid == gid, r ? r : c.pid);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
    i64 tcp = sys3(SYS_socket, 2, 1, 0);
    c = peer_cred(tcp);
    check("a stream of IP has no peer to name", c.pid == 0 && c.uid == NO_ID, c.pid);
    sys1(SYS_close, tcp);
}

#define MSG_MORE_ 0x8000
#define MSG_DONTWAIT_ 0x40

/* What a nonblocking read of `fd` gives now. */
static i64 read_now(i64 fd, char *buf, i64 room) {
    return sys6(SYS_recvfrom, fd, (i64)buf, room, MSG_DONTWAIT_, 0, 0);
}

/* MSG_MORE holds what it sends until a send without it, as on Linux: a
   stream's bytes, and a datagram's, which the next send ends (LTP's
   send02). A stream's held bytes go at its shutdown. */
static void test_msg_more(void) {
    char buf[64];
    unsigned char at[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    int len = 16;
    i64 srv = sys3(SYS_socket, 2, 1, 0);
    sys3(SYS_bind, srv, at, 16);
    sys2(SYS_listen, srv, 1);
    sys3(SYS_getsockname, srv, at, &len);
    i64 cli = sys3(SYS_socket, 2, 1, 0);
    i64 r = sys3(SYS_connect, cli, at, 16);
    i64 acc = sys3(SYS_accept, srv, 0, 0);
    check("a loopback stream for MSG_MORE", r == 0 && acc >= 0, r ? r : acc);
    sys6(SYS_sendto, cli, (i64)"0123456789abcdef", 16, MSG_MORE_, 0, 0);
    r = read_now(acc, buf, sizeof buf);
    check("a stream holds a MSG_MORE send", r == -EAGAIN, r);
    sys6(SYS_sendto, cli, (i64)"!", 1, 0, 0, 0);
    i64 pr = ready_within(acc, POLL_IN, 2000);
    r = pr == 1 ? read_now(acc, buf, sizeof buf) : pr;
    check("and the next send takes it", r == 17 && buf[0] == '0' && buf[16] == '!', r);
    sys6(SYS_sendto, cli, (i64)"tail", 4, MSG_MORE_, 0, 0);
    sys2(SYS_shutdown, cli, 1);
    pr = ready_within(acc, POLL_IN, 2000);
    r = pr == 1 ? read_now(acc, buf, sizeof buf) : pr;
    i64 end = read_now(acc, buf + 8, 8);
    check("shutdown sends the held bytes", r == 4 && buf[0] == 't' && end == 0, r == 4 ? end : r);
    sys1(SYS_close, acc);
    sys1(SYS_close, cli);
    sys1(SYS_close, srv);

    unsigned char lo[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    len = 16;
    i64 rx = sys3(SYS_socket, 2, 2, 0);
    sys3(SYS_bind, rx, lo, 16);
    sys3(SYS_getsockname, rx, lo, &len);
    i64 tx = sys3(SYS_socket, 2, 2, 0);
    sys3(SYS_connect, tx, lo, 16);
    sys6(SYS_sendto, tx, (i64)"0123456789abcdef", 16, MSG_MORE_, 0, 0);
    r = read_now(rx, buf, sizeof buf);
    check("a datagram holds a MSG_MORE send", r == -EAGAIN, r);
    sys6(SYS_sendto, tx, (i64)"!", 1, 0, 0, 0);
    pr = ready_within(rx, POLL_IN, 2000);
    r = pr == 1 ? read_now(rx, buf, sizeof buf) : pr;
    check("and the next send ends one datagram", r == 17 && buf[16] == '!', r);
    sys6(SYS_sendto, tx, (i64)"ab", 2, MSG_MORE_, (i64)lo, 16);
    sys6(SYS_sendto, tx, (i64)"c", 1, 0, (i64)lo, 16);
    pr = ready_within(rx, POLL_IN, 2000);
    r = pr == 1 ? read_now(rx, buf, sizeof buf) : pr;
    check("sendto with MSG_MORE", r == 3 && buf[2] == 'c', r);
    sys1(SYS_close, tx);
    sys1(SYS_close, rx);
}

static void test_fifo_file(void) {
    sys1(SYS_unlink, FIFO);
    i64 r = sys3(SYS_mknod, FIFO, S_FIFO | 0622, 0);
    check("mknod makes a FIFO", r == 0, r);
    r = sys3(SYS_mknod, FIFO, S_FIFO | 0622, 0);
    check("mknod over a name", r == -EEXIST, r);
    u64 st[18];
    r = sys2(SYS_stat, FIFO, st);
    check("a FIFO's stat", r == 0 && (st[3] & 0170000) == S_FIFO && st[6] == 0, st[3] & 0xFFFFFFFF);
    r = sys2(SYS_chmod, FIFO, 0600);
    i64 mode = mode_of(FIFO);
    check("a FIFO's chmod", r == 0 && mode == (S_FIFO | 0600), mode);
    r = sys2(SYS_truncate, FIFO, 0);
    check("truncate of a FIFO", r == -EINVAL, r);
    r = sys3(SYS_open, FIFO, O_WR | O_NB, 0);
    check("a FIFO with no reader refuses a nonblocking writer", r == -ENXIO, r);

    i64 rd = sys3(SYS_open, FIFO, O_NB, 0);
    check("a nonblocking reader opens alone", rd >= 0, rd);
    r = ready_now(rd, 1);
    check("no hangup before the first writer", r == 0, r);
    char got[8];
    r = sys3(SYS_read, rd, got, sizeof got);
    check("a FIFO with no writer reads its end", r == 0, r);
    i64 wr = sys3(SYS_open, FIFO, O_WR | 01000, 0); /* O_TRUNC */
    check("a writer joins the reader", wr >= 0, wr);
    r = sys3(SYS_read, rd, got, sizeof got);
    check("an empty FIFO with a writer would block", r == -EAGAIN, r);
    /* A second reader, blocking: O_NONBLOCK belongs to each open. */
    i64 rd2 = sys3(SYS_open, FIFO, 0, 0);
    r = sys2(SYS_fcntl, rd2, 3);
    check("each open has its own O_NONBLOCK", rd2 >= 0 && (r & O_NB) == 0, r);
    r = sys2(SYS_fcntl, rd, 3);
    check("and keeps it", (r & O_NB) != 0, r);
    r = sys3(SYS_write, wr, "abc", 3);
    i64 k = sys3(SYS_read, rd2, got, sizeof got);
    check("one FIFO, two opens", r == 3 && k == 3 && got[0] == 'a' && got[2] == 'c', k);
    i64 wr2 = sys1(SYS_dup, wr);
    sys1(SYS_close, wr);
    r = ready_now(rd, 1);
    check("a dup keeps the writer", r == 0, r);
    sys1(SYS_close, wr2);
    r = ready_now(rd, 1);
    check("the last writer's close hangs up", (r & 16) != 0, r);

    u64 open_st[18];
    r = sys2(SYS_fstat, rd, open_st);
    check("fstat of a FIFO is its file's", r == 0 && open_st[1] == st[1] && (open_st[3] & 0xFFFFFFFF) == (S_FIFO | 0600),
          open_st[3] & 0xFFFFFFFF);
    r = sys2(SYS_fchmod, rd, 0640);
    mode = mode_of(FIFO);
    check("fchmod of a FIFO", r == 0 && mode == (S_FIFO | 0640), mode);
    r = sys3(SYS_lseek, rd, 0, 0);
    check("a FIFO does not seek", r == -ESPIPE, r);
    r = sys1(SYS_fsync, rd);
    check("fsync of a FIFO", r == -EINVAL, r);

    sys2(SYS_link, FIFO, FIFO "2");
    wr = sys3(SYS_open, FIFO "2", O_WR | O_NB, 0);
    check("a hard link is the same FIFO", wr >= 0, wr);
    sys1(SYS_close, wr);
    sys2(SYS_rename, FIFO "2", FIFO "3");
    sys1(SYS_unlink, FIFO);
    wr = sys3(SYS_open, FIFO "3", O_WR | O_NB, 0);
    check("and so is a renamed one", wr >= 0, wr);
    sys1(SYS_close, wr);
    sys1(SYS_unlink, FIFO "3");
    sys3(SYS_mknod, FIFO "3", S_FIFO | 0600, 0);
    wr = sys3(SYS_open, FIFO "3", O_WR | O_NB, 0);
    check("a new FIFO is not the unlinked one", wr == -ENXIO, wr);
    sys1(SYS_unlink, FIFO "3");
    sys1(SYS_close, rd);
    sys1(SYS_close, rd2);
}

static void on_alarm(int sig) { (void)sig; }

/* open(2)'s rendezvous, and the ends a dead or interrupted opener gives up. */
static void test_fifo_opens(void) {
    sys1(SYS_unlink, FIFO);
    sys3(SYS_mknod, FIFO, S_FIFO | 0600, 0);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(100);
        i64 wr = sys3(SYS_open, FIFO, O_WR, 0);
        i64 w = sys3(SYS_write, wr, "hi", 2);
        sys1(SYS_exit, w == 2 ? 3 : 4);
    }
    char got[8];
    i64 rd = sys3(SYS_open, FIFO, 0, 0);
    i64 r = sys3(SYS_read, rd, got, sizeof got);
    check("a reader waits for its writer", rd >= 0 && r == 2 && got[1] == 'i', r);
    r = sys3(SYS_read, rd, got, sizeof got);
    int code = exit_of(child);
    check("and reads the end after it", r == 0 && code == 3, code);
    sys1(SYS_close, rd);

    child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(100);
        i64 brief = sys3(SYS_open, FIFO, O_NB, 0);
        sys1(SYS_exit, brief >= 0 ? 5 : 6);
    }
    i64 wr = sys3(SYS_open, FIFO, O_WR, 0);
    code = exit_of(child);
    check("a writer waits for its reader, however brief", wr >= 0 && code == 5, wr);
    sys1(SYS_close, wr);

    /* A killed opener leaves no end behind. */
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, sys3(SYS_open, FIFO, 0, 0));
    }
    sleep_ms(100);
    wr = sys3(SYS_open, FIFO, O_WR | O_NB, 0);
    check("a waiting reader counts as one", wr >= 0, wr);
    sys1(SYS_close, wr);
    exit_of(child);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, sys3(SYS_open, FIFO, 0, 0));
    }
    sleep_ms(100);
    sys2(SYS_kill, child, 9);
    exit_of(child);
    wr = sys3(SYS_open, FIFO, O_WR | O_NB, 0);
    check("a killed one does not", wr == -ENXIO, wr);

    /* Nor does one a signal interrupts. */
    i64 me = sys0(SYS_getpid);
    set_handler(14, (u64)on_alarm, 0);
    child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(100);
        sys2(SYS_kill, me, 14);
        sys1(SYS_exit, 0);
    }
    rd = sys3(SYS_open, FIFO, 0, 0);
    exit_of(child);
    set_default(14);
    check("a signal ends a waiting open", rd == -EINTR, rd);
    wr = sys3(SYS_open, FIFO, O_WR | O_NB, 0);
    check("and gives its end back", wr == -ENXIO, wr);

    i64 both = sys3(SYS_open, FIFO, O_RDWR_, 0);
    r = sys3(SYS_write, both, "xyz", 3);
    i64 k = sys3(SYS_read, both, got, sizeof got);
    check("one open of both ends talks to itself", both >= 0 && r == 3 && k == 3, k);
    int kind = 0;
    int kind_len = 4;
    r = sys6(SYS_getsockopt, both, 1, 3, (i64)&kind, (i64)&kind_len, 0);
    check("and is no socket", r == -88, r);
    r = ready_now(both, 1 | 4);
    check("it polls writable and not readable", r == 4, r);
    sys1(SYS_close, both);
    rd = sys3(SYS_open, FIFO, O_NB, 0);
    r = sys3(SYS_read, rd, got, sizeof got);
    check("its last close empties the FIFO", r == 0, r);
    sys1(SYS_close, rd);
    sys1(SYS_unlink, FIFO);
}

/* mknod's other types. A device node needs CAP_MKNOD. */
#define NODE "/tmp/c6node"
static void test_nodes(void) {
    sys1(SYS_unlink, NODE);
    i64 r = sys3(SYS_mknod, NODE, 0600, 0);
    i64 mode = mode_of(NODE);
    check("mknod of no type makes a file", r == 0 && mode == (0100000 | 0600), mode);
    sys1(SYS_unlink, NODE);
    r = sys3(SYS_mknod, NODE, 0140000 | 0600, 0);
    mode = mode_of(NODE);
    check("mknod makes a socket nobody serves", r == 0 && mode == (0140000 | 0600), mode);
    r = sys3(SYS_open, NODE, 0, 0);
    check("which does not open", r == -ENXIO, r);
    sys1(SYS_unlink, NODE);
    r = sys3(SYS_mknod, NODE, 0040000 | 0600, 0);
    check("mknod makes no directory", r == -EPERM, r);
    r = sys3(SYS_mknod, NODE, 0030000 | 0600, 0);
    check("nor a type there is not", r == -EINVAL, r);
    r = sys3(SYS_mknod, NODE, 0020000 | 0666, 0x105);
    if (sys0(SYS_getuid) != 0) {
        check("a device node needs privilege", r == -EPERM, r);
        return;
    }
    u64 st[18];
    sys2(SYS_stat, NODE, st);
    check("mknod makes a device node", r == 0 && (st[3] & 0170000) == 0020000 && st[5] == 0x105, st[5]);
    char got[4] = {1, 1, 1, 1};
    i64 fd = sys3(SYS_open, NODE, 0, 0);
    r = sys3(SYS_read, fd, got, 4);
    check("node 1:5 is /dev/zero", r == 4 && got[3] == 0, r);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, NODE);
}

#define SYS_setsid 112
#define SYS_setpgid 109
#define ENOTTY 25
#define TCGETS 0x5401
#define TCSETS 0x5402
#define TIOCSCTTY 0x540E
#define TIOCGPGRP 0x540F
#define TIOCSPGRP 0x5410
#define TIOCGWINSZ 0x5413
#define TIOCSWINSZ 0x5414
#define TIOCNOTTY 0x5422
#define TIOCGSID 0x5429
#define TIOCGPTN 0x80045430
#define TIOCSPTLCK 0x40045431
#define TIOCGPTPEER 0x5441
#define O_NOCTTY_ 0400

struct ktermios {
    u32 iflag, oflag, cflag, lflag;
    unsigned char line;
    unsigned char cc[19];
};

/* A terminal: its two ends, and the slave's path. */
struct pty {
    i64 master;
    i64 slave;
    int number;
    char path[16];
};

/* A new terminal with its slave unlocked and not yet open. */
static i64 pty_new(struct pty *p) {
    p->slave = -1;
    p->master = sys3(SYS_open, "/dev/ptmx", O_RDWR_ | O_NOCTTY_, 0);
    if (p->master < 0) {
        return p->master;
    }
    i64 r = sys3(SYS_ioctl, p->master, TIOCGPTN, &p->number);
    int zero = 0;
    if (r == 0) {
        r = sys3(SYS_ioctl, p->master, TIOCSPTLCK, &zero);
    }
    const char *dir = "/dev/pts/";
    int n = 0;
    while (dir[n] != 0) {
        p->path[n] = dir[n];
        n++;
    }
    if (p->number >= 100) {
        p->path[n++] = (char)('0' + p->number / 100);
    }
    if (p->number >= 10) {
        p->path[n++] = (char)('0' + p->number / 10 % 10);
    }
    p->path[n++] = (char)('0' + p->number % 10);
    p->path[n] = 0;
    return r;
}

/* That, and its slave open: not as the caller's controlling terminal. */
static i64 pty_pair(struct pty *p) {
    i64 r = pty_new(p);
    if (r < 0) {
        return r;
    }
    p->slave = sys3(SYS_open, p->path, O_RDWR_ | O_NOCTTY_, 0);
    return p->slave;
}

static void pty_close(struct pty *p) {
    sys1(SYS_close, p->slave);
    sys1(SYS_close, p->master);
}

/* A read of `fd` that must give exactly `want`. */
static int reads(i64 fd, const char *want) {
    char got[64];
    i64 n = sys3(SYS_read, fd, got, sizeof got);
    if (n != (i64)len(want)) {
        return 0;
    }
    for (i64 i = 0; i < n; i++) {
        if (got[i] != want[i]) {
            return 0;
        }
    }
    return 1;
}

static void type(i64 fd, const char *text) { sys3(SYS_write, fd, text, len(text)); }

/* The signal that ended `child`, 0 if none did. */
static i64 killer_of(i64 child) {
    int status = 0;
    sys4(SYS_wait4, child, &status, 0, 0);
    return status & 127;
}

static void test_pty_names(void) {
    i64 m = sys3(SYS_open, "/dev/ptmx", O_RDWR_ | O_NOCTTY_, 0);
    int number = -1;
    i64 r = sys3(SYS_ioctl, m, TIOCGPTN, &number);
    check("/dev/ptmx opens a new terminal", m >= 0 && r == 0 && number >= 0, r);
    sys1(SYS_close, m);
    struct pty p;
    r = pty_new(&p);
    int one = 1;
    sys3(SYS_ioctl, p.master, TIOCSPTLCK, &one);
    r = sys3(SYS_open, p.path, O_RDWR_ | O_NOCTTY_, 0);
    check("a locked slave does not open", r == -EIO, r);
    int zero = 0;
    sys3(SYS_ioctl, p.master, TIOCSPTLCK, &zero);
    p.slave = sys3(SYS_open, p.path, O_RDWR_ | O_NOCTTY_, 0);
    check("an unlocked one does", p.slave >= 0, p.slave);
    u64 st[18];
    u64 fst[18];
    r = sys2(SYS_stat, p.path, st);
    check("a slave is device 136:N", r == 0 && (st[3] & 0170000) == 0020000 && st[5] == (u64)(0x8800 | p.number), st[5]);
    r = sys2(SYS_fstat, p.slave, fst);
    check("its fstat agrees", r == 0 && fst[1] == st[1] && fst[0] == st[0] && fst[5] == st[5], fst[1]);
    check("/dev/pts lists it", lists("/dev/pts", p.path + 9), p.number);
    r = sys2(SYS_chmod, p.path, 0600);
    check("chmod of a slave", r == 0 && (mode_of(p.path) & 07777) == 0600, mode_of(p.path));
    struct pty q;
    r = pty_pair(&q);
    check("two terminals have two numbers", r >= 0 && q.number != p.number, q.number);
    pty_close(&q);
    r = sys3(SYS_ioctl, p.master, TIOCGPTPEER, O_RDWR_ | O_NOCTTY_);
    type(p.master, "x\n");
    check("TIOCGPTPEER opens the slave", r >= 0 && reads(r, "x\n"), r);
    sys1(SYS_close, r);
    sys1(SYS_close, p.master);
    r = sys3(SYS_open, p.path, O_RDWR_ | O_NOCTTY_, 0);
    check("a closed master's slave has no name", r == -ENOENT || r == -EIO, r);
    sys1(SYS_close, p.slave);
}

static void test_pty_lines(void) {
    struct pty p;
    i64 r = pty_pair(&p);
    type(p.master, "hix\177\r");
    check("a typed line is read edited", r >= 0 && reads(p.slave, "hi\n"), r);
    check("and echoed", reads(p.master, "hix\b \b\r\n"), 0);
    type(p.slave, "a\nb");
    check("output newlines go as CR LF", reads(p.master, "a\r\nb"), 0);
    type(p.master, "ab\004\004");
    check("^D ends a line with no newline", reads(p.slave, "ab"), 0);
    check("and an empty one is the end", reads(p.slave, ""), 0);
    r = ready_now(p.slave, 1 | 4);
    check("poll of an idle slave", r == 4, r);
    type(p.master, "z");
    r = ready_now(p.slave, 1 | 4);
    check("half a line is not readable", r == 4, r);
    type(p.master, "\n");
    r = ready_now(p.slave, 1 | 4);
    check("a line is", r == 5, r);
    reads(p.slave, "z\n");

    struct ktermios t;
    r = sys3(SYS_ioctl, p.slave, TCGETS, &t);
    check("a terminal's first attributes", r == 0 && t.iflag == 0x500 && t.oflag == 5 && t.lflag == 0x8a3b && t.cc[4] == 4, t.lflag);
    t.lflag = 0;
    t.iflag = 0;
    t.oflag = 0;
    t.cc[5] = 1;
    t.cc[6] = 0;
    r = sys3(SYS_ioctl, p.master, TCSETS, &t);
    i64 before = now_ms();
    int nothing = reads(p.slave, "");
    i64 took = now_ms() - before;
    check("VTIME ends a read of nothing", r == 0 && nothing && took >= 90, took);
    t.cc[5] = 0;
    t.cc[6] = 1;
    sys3(SYS_ioctl, p.slave, TCSETS, &t);
    while (ready_now(p.master, 1) & 1) {
        char junk[64];
        sys3(SYS_read, p.master, junk, sizeof junk);
    }
    type(p.master, "\003\r");
    check("a raw terminal reads what is typed", reads(p.slave, "\003\r"), 0);
    r = ready_now(p.master, 1);
    check("and echoes none of it", r == 0, r);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(50);
        type(p.master, "late");
        sys1(SYS_exit, 0);
    }
    check("a read waits for its byte", reads(p.slave, "late"), 0);
    exit_of(child);

    sys3(SYS_fcntl, p.slave, 4, O_NB | O_RDWR_);
    char got[8];
    r = sys3(SYS_read, p.slave, got, sizeof got);
    check("a nonblocking read of nothing", r == -EAGAIN, r);
    type(p.slave, "bye");
    sys1(SYS_close, p.slave);
    r = ready_now(p.master, 1);
    check("the last slave's close hangs up", (r & 16) != 0, r);
    check("behind what it wrote", reads(p.master, "bye"), 0);
    r = sys3(SYS_read, p.master, got, sizeof got);
    check("then the master reads EIO", r == -EIO, r);
    sys1(SYS_close, p.master);
}

/* A child that leads a session on `p`, and opens its /dev/tty. */
static i64 on_terminal(struct pty *p) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_close, p->master);
        sys0(SYS_setsid);
        sys3(SYS_ioctl, p->slave, TIOCSCTTY, 0);
    }
    return child;
}

static volatile int winches;
static void on_winch(int sig) {
    (void)sig;
    winches++;
}

static void test_controlling_terminal(void) {
    struct pty p;
    pty_pair(&p);
    int group = 0;
    i64 r = sys3(SYS_ioctl, p.slave, TIOCGPGRP, &group);
    check("a terminal not the caller's has no group for it", r == -ENOTTY, r);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 me = sys0(SYS_setsid);
        int g = 0, s = 0;
        int code = sys3(SYS_open, "/dev/tty", O_RDWR_, 0) == -ENXIO ? 0 : 1;
        if (code == 0 && sys3(SYS_ioctl, p.slave, TIOCSCTTY, 0) != 0) {
            code = 2;
        }
        i64 tty = sys3(SYS_open, "/dev/tty", O_RDWR_, 0);
        if (code == 0 && (tty < 0 || sys3(SYS_write, tty, "own", 3) != 3)) {
            code = 3;
        }
        if (code == 0 && (sys3(SYS_ioctl, tty, TIOCGPGRP, &g) != 0 || g != me)) {
            code = 4;
        }
        if (code == 0 && (sys3(SYS_ioctl, tty, TIOCGSID, &s) != 0 || s != me)) {
            code = 5;
        }
        i64 kid = sys0(SYS_fork);
        if (kid == 0) {
            sys1(SYS_exit, sys3(SYS_open, "/dev/tty", O_RDWR_, 0) >= 0 ? 0 : 1);
        }
        if (exit_of(kid) != 0 && code == 0) {
            code = 6;
        }
        set_handler(1, 1, 0); /* TIOCNOTTY hangs up the leader's own group */
        if (code == 0 && sys3(SYS_ioctl, tty, TIOCNOTTY, 0) != 0) {
            code = 7;
        }
        if (code == 0 && sys3(SYS_open, "/dev/tty", O_RDWR_, 0) != -ENXIO) {
            code = 8;
        }
        if (code == 0 && (sys3(SYS_open, p.path, O_RDWR_, 0) < 0 || sys3(SYS_open, "/dev/tty", O_RDWR_, 0) < 0)) {
            code = 9; /* a session leader's plain open takes the terminal */
        }
        sys1(SYS_exit, code);
    }
    int code = exit_of(child);
    check("a session takes and leaves its terminal", code == 0, code);
    check("/dev/tty is that terminal", reads(p.master, "own"), 0);

    child = on_terminal(&p);
    if (child == 0) {
        type(p.slave, "up");
        sys1(SYS_pause, 0);
        sys1(SYS_exit, 0);
    }
    reads(p.master, "up");
    r = sys3(SYS_ioctl, p.slave, TIOCSCTTY, 0);
    check("another session's terminal is not for taking", r == -EPERM, r);
    type(p.master, "\003");
    r = killer_of(child);
    check("^C ends the foreground group", r == 2, r);

    reads(p.master, "^C");
    child = on_terminal(&p);
    if (child == 0) {
        set_handler(28, (u64)on_winch, 0);
        type(p.slave, "up");
        while (winches == 0) {
            sleep_ms(5);
        }
        unsigned short size[4] = {0, 0, 0, 0};
        sys3(SYS_ioctl, p.slave, TIOCGWINSZ, size);
        sys1(SYS_exit, size[0] == 41 && size[1] == 99 ? 0 : 1);
    }
    reads(p.master, "up");
    unsigned short size[4] = {41, 99, 0, 0};
    sys3(SYS_ioctl, p.master, TIOCSWINSZ, size);
    code = exit_of(child);
    check("a new window size is told to the foreground", code == 0, code);

    child = on_terminal(&p);
    if (child == 0) {
        type(p.slave, "up");
        sys1(SYS_pause, 0);
        sys1(SYS_exit, 0);
    }
    reads(p.master, "up");
    sys1(SYS_close, p.master);
    r = killer_of(child);
    check("the master's close hangs up the session", r == 1, r);
    r = ready_now(p.slave, 1);
    check("poll says the slave is hung up", (r & 16) != 0, r);
    check("which reads its end", reads(p.slave, ""), 0);
    r = sys3(SYS_write, p.slave, "x", 1);
    check("and takes no writes", r == -EIO, r);
    sys1(SYS_close, p.slave);
}

/* A leader with a background child that reads the terminal. */
static int job_control(i64 slave) {
    i64 job = sys0(SYS_fork);
    if (job == 0) {
        sys2(SYS_setpgid, 0, 0);
        sys1(SYS_exit, reads(slave, "go\n") ? 7 : 8);
    }
    int status = 0;
    sys4(SYS_wait4, job, &status, 2, 0); /* WUNTRACED */
    if (status != ((21 << 8) | 0x7f)) {
        return 1; /* SIGTTIN stops it */
    }
    int group = (int)job;
    if (sys3(SYS_ioctl, slave, TIOCSPGRP, &group) != 0) {
        return 2;
    }
    type(slave, "fg");
    sys2(SYS_kill, -job, 18);
    if (exit_of(job) != 7) {
        return 3; /* its read goes on after the continue */
    }
    group = (int)sys0(SYS_getpid);
    set_handler(22, 1, 0); /* SIGTTOU: a background tcsetpgrp */
    if (sys3(SYS_ioctl, slave, TIOCSPGRP, &group) != 0) {
        return 4;
    }
    group = 1;
    i64 r = sys3(SYS_ioctl, slave, TIOCSPGRP, &group);
    return r == -EPERM || r == -ESRCH ? 0 : 5;
}

static void test_job_control(void) {
    struct pty p;
    pty_pair(&p);
    i64 child = on_terminal(&p);
    if (child == 0) {
        sys1(SYS_exit, job_control(p.slave));
    }
    sys1(SYS_close, p.slave);
    reads(p.master, "fg");
    type(p.master, "go\n");
    int code = exit_of(child);
    check("a background read stops until the group is foreground", code == 0, code);
    sys1(SYS_close, p.master);

    pty_pair(&p);
    i64 ends[2];
    sys1(SYS_pipe, ends);
    int *fds = (int *)ends;
    child = on_terminal(&p);
    if (child == 0) {
        if (sys0(SYS_fork) == 0) {
            sys1(SYS_pause, 0);
            sys1(SYS_exit, 0);
        }
        sleep_ms(20);
        sys1(SYS_exit, 0);
    }
    sys1(SYS_close, fds[1]);
    exit_of(child);
    char got[4];
    i64 r = sys3(SYS_read, fds[0], got, sizeof got); /* ends with the orphan */
    check("a leader's exit hangs up its foreground group", r == 0, r);
    sys1(SYS_close, fds[0]);
    pty_close(&p);
}

#define SYS_lseek 8
#define SYS_brk 12
#define SYS_mincore 27
#define SYS_mlock 149
#define SYS_munlock 150
#define SYS_mlockall 151
#define SYS_munlockall 152
#define SYS_mlock2 325
#define ENOMEM 12
#define PAGE 4096
#define PROT_NONE 0
#define PROT_WRITE 2
#define MAP_SHARED_VALIDATE 3
#define MAP_NONBLOCK 0x10000
#define MAP_32BIT 0x40
#define MAP_GROWSDOWN 0x100
#define MAP_LOCKED 0x2000
#define MAP_FIXED_NOREPLACE 0x100000
#define MADV_WIPEONFORK 18
#define MADV_KEEPONFORK 19
#define MLOCK_ONFAULT 1
#define MREMAP_MAYMOVE 1
#define MREMAP_FIXED 2

/* `pages` private anonymous pages where the kernel puts them, or -errno. */
static char *anon(i64 pages, i64 prot, i64 flags) {
    return (char *)sys6(SYS_mmap, 0, pages * PAGE, prot, MAP_PRIVATE | MAP_ANON | flags, -1, 0);
}

static char *anon_at(char *at, i64 pages, i64 prot, i64 flags) {
    return (char *)sys6(SYS_mmap, (i64)at, pages * PAGE, prot, MAP_PRIVATE | MAP_ANON | flags, -1, 0);
}

/* `pages` pages of address space nothing maps. */
static char *hole(i64 pages) {
    char *at = anon(pages, PROT_NONE, 0);
    sys2(SYS_munmap, at, pages * PAGE);
    return at;
}

static char whole[262144];
static i64 whole_len;

/* All of `path` into `whole`: a newline before it, so that every line
 * follows one, and a NUL after. */
static void read_all(const char *path) {
    i64 fd = sys2(SYS_open, path, 0);
    whole[0] = '\n';
    whole_len = 1;
    i64 n;
    while ((n = sys3(SYS_read, fd, whole + whole_len, sizeof(whole) - 1 - whole_len)) > 0) {
        whole_len += n;
    }
    whole[whole_len] = 0;
    sys1(SYS_close, fd);
}

/* What follows the first `key` at or after `from`, or null. */
static char *after(char *from, const char *key) {
    u64 n = len(key);
    for (char *p = from; *p != 0; p++) {
        u64 i = 0;
        while (i < n && p[i] == key[i]) {
            i++;
        }
        if (i == n) {
            return p + n;
        }
    }
    return 0;
}

/* The number after `key`, skipping blanks; -1 when it is not there. */
static i64 number_after(char *from, const char *key) {
    char *p = from == 0 ? 0 : after(from, key);
    if (p == 0) {
        return -1;
    }
    while (*p == ' ' || *p == '\t') {
        p++;
    }
    i64 v = 0;
    while (*p >= '0' && *p <= '9') {
        v = v * 10 + (*p++ - '0');
    }
    return v;
}

static i64 locked_kb(void) {
    read_all("/proc/self/status");
    return number_after(whole, "\nVmLck:");
}

/* The text from the permissions on of the row of `path` starting at `at`. */
static char *row_at(const char *path, char *at) {
    char key[20];
    int n = 0;
    int started = 0;
    key[n++] = '\n';
    for (int shift = 60; shift >= 0; shift -= 4) {
        int digit = (int)(((u64)at >> shift) & 15);
        if (digit != 0 || shift < 32) {
            started = 1;
        }
        if (started) {
            key[n++] = "0123456789abcdef"[digit];
        }
    }
    key[n++] = '-';
    key[n] = 0;
    read_all(path);
    char *p = after(whole, key);
    return p == 0 ? 0 : after(p, " ");
}

/* How many of `pages` pages at `at` mincore calls resident, or -errno. */
static i64 resident(char *at, i64 pages) {
    unsigned char vec[16];
    i64 r = sys3(SYS_mincore, at, pages * PAGE, vec);
    if (r != 0) {
        return r;
    }
    i64 n = 0;
    for (i64 i = 0; i < pages; i++) {
        n += vec[i] & 1;
    }
    return n;
}

static void test_break_is_exact(void) {
    i64 first = sys1(SYS_brk, 0);
    i64 want = ((first + 4095) & -4096) + 4 * PAGE + 100;
    i64 r = sys1(SYS_brk, want);
    check("brk ends at the byte asked for", r == want, r - want);
    volatile char *last = (volatile char *)((want & -4096) - PAGE);
    *last = 'x';
    sys1(SYS_brk, want - 3 * PAGE);
    i64 now = sys1(SYS_brk, 0);
    check("a smaller break is taken", now == want - 3 * PAGE, now - want);
    sys1(SYS_brk, want);
    check("the heap grows back as zeros", *last == 0, *last);
    sys1(SYS_brk, first);
}

static void test_mmap_calls(void) {
    i64 fd = page_file("/tmp/c6map", 'm');
    volatile char *map = map_shared(fd, PROT_READ);
    i64 at = sys3(SYS_lseek, fd, 0, 1);
    check("mmap leaves the file's position", at == 0 && map[0] == 'm', at);
    sys2(SYS_munmap, map, PAGE);

    i64 r = sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED_VALIDATE | 0x400, fd, 0);
    check("MAP_SHARED_VALIDATE refuses an unknown flag", r == -EOPNOTSUPP, r);
    r = sys6(SYS_mmap, 0x700000000, PAGE, PROT_RW, MAP_SHARED_VALIDATE | MAP_FIXED_NOREPLACE, fd, 0);
    check("and MAP_FIXED_NOREPLACE", r == -EOPNOTSUPP, r);
    r = sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED_VALIDATE | MAP_NONBLOCK, fd, 0);
    check("but takes MAP_NONBLOCK", r > 0, r);
    sys2(SYS_munmap, r, PAGE);
    r = sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED | 0x400, fd, 0);
    check("MAP_SHARED ignores it", mapped((char *)r), r);
    sys2(SYS_munmap, r, PAGE);
    map = (volatile char *)sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED_VALIDATE, fd, 0);
    if (mapped((char *)map)) {
        map[0] = 'v';
        sys2(SYS_munmap, map, PAGE);
    }
    check("MAP_SHARED_VALIDATE shares", file_byte(fd, 0) == 'v', (i64)map);
    r = sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED_VALIDATE | MAP_ANON, -1, 0);
    check("MAP_SHARED_VALIDATE is for files", r == -EINVAL, r);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "/tmp/c6map");
    r = sys6(SYS_mmap, 0, PAGE, PROT_WRITE, MAP_SHARED, fd, 0);
    check("mmap of a closed descriptor", r == -EBADF, r);
    r = sys6(SYS_mmap, 0, 0, PROT_WRITE, MAP_SHARED, fd, 0);
    check("mmap of nothing of a closed descriptor", r == -EBADF, r);
}

static void test_fixed_mappings(void) {
    char *at = hole(8);
    char *got = anon_at(at + PAGE, 2, PROT_RW, MAP_FIXED);
    check("MAP_FIXED in free space", got == at + PAGE, (i64)got);
    if (got != at + PAGE) {
        return;
    }
    got[0] = 'a';
    got[PAGE] = 'b';
    sys2(SYS_mlock, got, 2 * PAGE);
    i64 before = locked_kb();
    char *over = anon_at(at + 2 * PAGE, 3, PROT_RW, MAP_FIXED);
    check("MAP_FIXED over the end of a mapping",
          over == at + 2 * PAGE && got[0] == 'a' && over[0] == 0 && over[2 * PAGE] == 0, (i64)over);
    i64 lost = before - locked_kb();
    check("MAP_FIXED unlocks what it replaces", lost == 4, lost);

    got = anon_at(at, 2, PROT_RW, MAP_FIXED_NOREPLACE);
    check("MAP_FIXED_NOREPLACE keeps what is there", got == (char *)-EEXIST && at[PAGE] == 'a', (i64)got);
    got = anon_at(at, 1, PROT_RW, MAP_FIXED_NOREPLACE);
    check("MAP_FIXED_NOREPLACE in free space", got == at, (i64)got);
    sys2(SYS_munmap, at, 8 * PAGE);

    i64 r = (i64)anon_at(at + 1, 1, PROT_RW, MAP_FIXED);
    check("MAP_FIXED at an odd address", r == -EINVAL, r);

    char *low = anon(4, PROT_RW, MAP_32BIT);
    check("MAP_32BIT maps below 2 GiB", mapped(low) && (u64)low + 4 * PAGE <= 0x80000000ul, (i64)low);
    sys2(SYS_munmap, low, 4 * PAGE);
    r = (i64)anon(0x80000, PROT_NONE, MAP_32BIT);
    check("MAP_32BIT has no 2 GiB hole", r == -ENOMEM, r);
}

static void test_growing_down(void) {
    char *at = hole(600);
    char *top = anon_at(at + 590 * PAGE, 4, PROT_RW, MAP_FIXED | MAP_GROWSDOWN);
    check("a MAP_GROWSDOWN mapping", top == at + 590 * PAGE, (i64)top);
    if (top != at + 590 * PAGE) {
        return;
    }
    volatile char *below = top - 20 * PAGE;
    i64 sig = touch_dies_of(below);
    check("a fault below it grows it", sig == 0, sig);
    if (sig != 0) {
        return;
    }
    *below = 'g';
    check("what grew is memory", *below == 'g' && top[-PAGE] == 0, *below);
    anon_at(at + 400 * PAGE, 1, PROT_RW, MAP_FIXED);
    sig = touch_dies_of(at + 660 * PAGE - 256 * PAGE + PAGE);
    check("it keeps its gap to the mapping below", sig == 11, sig);
    sys2(SYS_munmap, at, 600 * PAGE);
    sig = touch_dies_of(top);
    check("munmap ends it", sig == 11, sig);
}

static void test_resident_and_locked(void) {
    char *map = anon(4, PROT_RW, 0);
    i64 n = resident(map, 4);
    check("mincore of untouched pages", n == 0, n);
    ((volatile char *)map)[PAGE] = 1;
    n = resident(map, 4);
    check("mincore of a touched page", n == 1, n);
    i64 before = locked_kb();
    check("status counts locked memory", before == 0, before);
    i64 r = sys2(SYS_mlock, map + 2 * PAGE + 1, PAGE);
    check("mlock brings its pages in", r == 0 && resident(map, 4) == 3, r);
    n = locked_kb();
    check("VmLck is what mlock locked", n == 8, n);
    r = sys3(SYS_mlock2, map, PAGE, MLOCK_ONFAULT);
    n = resident(map, 4);
    check("MLOCK_ONFAULT brings nothing in", r == 0 && n == 3, n);
    r = sys3(SYS_mincore, map + 1, PAGE, buf);
    check("mincore at an odd address", r == -EINVAL, r);
    r = sys3(SYS_mincore, map, PAGE, 8);
    check("mincore into no memory", r == -EFAULT, r);
    r = sys3(SYS_mincore, map, 0, 0);
    check("mincore of nothing", r == 0, r);

    char *info = row_at("/proc/self/smaps", map + 2 * PAGE);
    i64 rss = number_after(info, "\nRss:");
    i64 locked = number_after(info, "\nLocked:");
    check("smaps counts a mapping's pages", rss == 8 && locked == 8, rss * 1000 + locked);
    sys2(SYS_munmap, map, 4 * PAGE);
    n = locked_kb();
    check("munmap unlocks", n == 0, n);
    r = resident(map, 4);
    check("mincore of unmapped memory", r == -ENOMEM, r);

    map = (char *)sys6(SYS_mmap, 0, 3 * PAGE, PROT_RW, MAP_SHARED | MAP_ANON, -1, 0);
    n = resident(map, 3);
    check("mincore of untouched shared pages", n == 0, n);
    ((volatile char *)map)[0] = 1;
    n = resident(map, 3);
    check("mincore of a touched shared page", n == 1, n);
    sys2(SYS_mlock, map, 3 * PAGE);
    n = resident(map, 3);
    check("mlock brings shared pages in", n == 3, n);
    sys2(SYS_munmap, map, 3 * PAGE);

    map = anon(256, PROT_RW, MAP_LOCKED);
    n = locked_kb();
    check("MAP_LOCKED locks its mapping", n == 1024, n);
    n = resident(map + 200 * PAGE, 4);
    check("MAP_LOCKED brings its pages in", n == 4, n);
    u64 entry[2] = {0, 0};
    i64 fd = sys2(SYS_open, "/proc/self/pagemap", 0);
    sys3(SYS_lseek, fd, (u64)map / PAGE * 8, 0);
    r = sys3(SYS_read, fd, entry, 16);
    check("pagemap shows a present page", r == 16 && (entry[0] >> 63) == 1 && (entry[1] >> 63) == 1, r);
    sys2(SYS_munmap, map, 256 * PAGE);
    entry[0] = ~0ul;
    r = sys4(SYS_pread64, fd, entry, 8, (u64)map / PAGE * 8);
    check("pagemap shows an absent page", r == 8 && (entry[0] >> 63) == 0, r);
    r = sys4(SYS_pread64, fd, entry, 8, 4);
    check("pagemap at half an entry", r == -EINVAL, r);
    sys1(SYS_close, fd);

    r = sys1(SYS_mlockall, 3);
    n = locked_kb();
    check("mlockall shows in VmLck", r == 0 && n > 0, n);
    sys0(SYS_munlockall);
    n = locked_kb();
    check("munlockall unlocks all", n == 0, n);
}

static int perms_are(char *at, const char *want) {
    char *row = row_at("/proc/self/maps", at);
    if (row == 0) {
        return 0;
    }
    for (int i = 0; i < 4; i++) {
        if (row[i] != want[i]) {
            return 0;
        }
    }
    return 1;
}

static void test_maps_permissions(void) {
    char *map = anon(6, PROT_NONE, 0);
    anon_at(map + PAGE, 1, PROT_WRITE, MAP_FIXED);
    sys6(SYS_mmap, (i64)map + 2 * PAGE, PAGE, PROT_READ | 4, MAP_SHARED | MAP_ANON | MAP_FIXED, -1, 0);
    sys6(SYS_mmap, (i64)map + 3 * PAGE, PAGE, PROT_RW, MAP_SHARED | MAP_ANON | MAP_FIXED, -1, 0);
    anon_at(map + 4 * PAGE, 1, 7, MAP_FIXED);
    check("maps: no access", perms_are(map, "---p"), 0);
    check("maps: write only", perms_are(map + PAGE, "-w-p"), 0);
    check("maps: shared code", perms_are(map + 2 * PAGE, "r-xs"), 0);
    check("maps: shared data", perms_are(map + 3 * PAGE, "rw-s"), 0);
    check("maps: every access", perms_are(map + 4 * PAGE, "rwxp"), 0);
    sys3(SYS_mprotect, map + 4 * PAGE, PAGE, PROT_READ);
    check("maps: after mprotect", perms_are(map + 4 * PAGE, "r--p"), 0);
    sys2(SYS_munmap, map, 6 * PAGE);
}

/* What a fork's child finds at `p`. */
static i64 child_sees(volatile char *p) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, *p);
    }
    return exit_code_of(child) >> 8;
}

static void test_wipe_on_fork(void) {
    char *map = anon(3, PROT_RW, 0);
    map[0] = 'a';
    map[PAGE] = 'b';
    map[2 * PAGE] = 'c';
    i64 r = sys3(SYS_madvise, map + PAGE, PAGE, MADV_WIPEONFORK);
    i64 got = child_sees(map + PAGE);
    check("MADV_WIPEONFORK: a child sees zeros", r == 0 && got == 0, got);
    check("the parent keeps its page", map[PAGE] == 'b', map[PAGE]);
    got = child_sees(map) + child_sees(map + 2 * PAGE);
    check("the pages beside it are copied", got == 'a' + 'c', got);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        map[PAGE] = 'd';
        sys1(SYS_exit, (int)child_sees(map + PAGE));
    }
    got = exit_code_of(child);
    check("a child's child sees zeros too", got == 0, got);
    sys3(SYS_madvise, map + PAGE, PAGE, MADV_KEEPONFORK);
    got = child_sees(map + PAGE);
    check("MADV_KEEPONFORK: a child sees the page", got == 'b', got);
    sys3(SYS_madvise, map, PAGE, MADV_WIPEONFORK);
    anon_at(map, 1, PROT_RW, MAP_FIXED);
    map[0] = 'n';
    got = child_sees(map);
    check("a new mapping there is copied", got == 'n', got);
    sys2(SYS_munmap, map, 3 * PAGE);
    map = (char *)sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED | MAP_ANON, -1, 0);
    r = sys3(SYS_madvise, map, PAGE, MADV_WIPEONFORK);
    check("MADV_WIPEONFORK of shared memory", r == -EINVAL, r);
    sys2(SYS_munmap, map, PAGE);
}

static char *remap(char *at, i64 old, i64 pages, i64 flags, char *to) {
    return (char *)sys6(SYS_mremap, (i64)at, old * PAGE, pages * PAGE, flags, (i64)to, 0);
}

static void test_mremap(void) {
    char *room = hole(16);
    char *map = anon_at(room, 2, PROT_RW, MAP_FIXED);
    map[0] = '1';
    map[PAGE] = '2';
    char *got = remap(map, 2, 4, 0, 0);
    check("mremap grows into free space", got == map && map[PAGE] == '2' && map[3 * PAGE] == 0, (i64)got);
    anon_at(room + 4 * PAGE, 1, PROT_READ, MAP_FIXED);
    got = remap(map, 4, 6, 0, 0);
    check("mremap may not move", got == (char *)-ENOMEM, (i64)got);
    got = remap(map, 4, 6, MREMAP_MAYMOVE, 0);
    check("mremap moves to grow",
          mapped(got) && got != map && got[0] == '1' && got[PAGE] == '2' && got[5 * PAGE] == 0, (i64)got);
    i64 sig = touch_dies_of(map);
    check("the old place is unmapped", sig == 11, sig);
    if (!mapped(got)) {
        return;
    }

    char *to = room + 8 * PAGE;
    anon_at(to, 1, PROT_RW, MAP_FIXED)[0] = 'z';
    sys3(SYS_mprotect, got, PAGE, PROT_READ);
    char *was = got;
    got = remap(was, 1, 1, MREMAP_MAYMOVE | MREMAP_FIXED, to);
    check("MREMAP_FIXED replaces what is there", got == to && to[0] == '1', (i64)got);
    check("a moved page keeps its protection", perms_are(to, "r--p"), 0);
    got = remap(was + PAGE, 5, 1, MREMAP_MAYMOVE | MREMAP_FIXED, to + 2 * PAGE);
    check("MREMAP_FIXED shrinks as it moves",
          got == to + 2 * PAGE && got[0] == '2' && resident(was + PAGE, 5) == -ENOMEM, (i64)got);

    got = remap(to, 1, 1, MREMAP_FIXED, to + PAGE);
    check("MREMAP_FIXED needs MREMAP_MAYMOVE", got == (char *)-EINVAL, (i64)got);
    got = remap(to, 1, 1, MREMAP_MAYMOVE | MREMAP_FIXED, to);
    check("mremap onto itself", got == (char *)-EINVAL, (i64)got);
    got = remap(to, 1, 0, MREMAP_MAYMOVE, 0);
    check("mremap to nothing", got == (char *)-EINVAL, (i64)got);
    sys2(SYS_munmap, room, 16 * PAGE);
    got = remap(room, 1, 2, MREMAP_MAYMOVE, 0);
    check("mremap of unmapped memory", got == (char *)-EFAULT, (i64)got);
}

static void test_mremap_of_a_shared_file(void) {
    i64 fd = page_file("/tmp/c6remap", 'r');
    sys2(SYS_ftruncate, fd, 4 * PAGE);
    char *map = (char *)sys6(SYS_mmap, 0, 2 * PAGE, PROT_RW, MAP_SHARED, fd, 0);
    char *got = remap(map, 2, 4, MREMAP_MAYMOVE, 0);
    check("mremap grows a shared file mapping", mapped(got) && got[0] == 'r', (i64)got);
    if (mapped(got)) {
        got[PAGE] = 'x';
        got[3 * PAGE] = 'y';
        sys3(SYS_msync, got, 4 * PAGE, MS_SYNC);
        i64 seen = file_byte(fd, PAGE) * 1000 + file_byte(fd, 3 * PAGE);
        check("its stores reach the file", seen == 'x' * 1000 + 'y', seen);
        map = remap(got + 3 * PAGE, 1, 1, MREMAP_MAYMOVE | MREMAP_FIXED, got);
        if (mapped(map)) {
            map[1] = 'q';
        }
        sys2(SYS_munmap, got, 4 * PAGE);
        seen = file_byte(fd, 3 * PAGE + 1) * 1000 + file_byte(fd, 0);
        check("a moved page still writes its place in the file", seen == 'q' * 1000 + 'r', seen);
    }
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "/tmp/c6remap");
}

/* More pages of one file than lxk keeps a host descriptor each for. */
#define CROWD 2100

/* Map page `at` of the file at `path`, shared, by a descriptor of its own
   that is closed again. */
static char *map_and_close(const char *path, i64 at) {
    i64 fd = sys2(SYS_open, path, O_RDWR_);
    if (fd < 0) {
        return (char *)fd;
    }
    char *map = (char *)sys6(SYS_mmap, 0, PAGE, PROT_RW, MAP_SHARED, fd, at * PAGE);
    sys1(SYS_close, fd);
    return map;
}

static i64 byte_at(const char *path, i64 at) {
    i64 fd = sys2(SYS_open, path, O_RDWR_);
    i64 got = file_byte(fd, at);
    sys1(SYS_close, fd);
    return got;
}

/* Whether a name in directory `dir` has `part` in it. */
static int lists_part(const char *dir, const char *part) {
    static char dents[4096];
    int found = 0;
    i64 n;
    i64 fd = sys2(SYS_open, dir, O_DIRECTORY_);
    while ((n = sys3(SYS_getdents64, fd, dents, sizeof dents)) > 0) {
        found |= has(dents, n, part);
    }
    sys1(SYS_close, fd);
    return found;
}

/* A mapping holds its file, not a descriptor: past the crowd's, a store
   still reaches a file that was unlinked, moved or grown, and nothing lxk
   keeps to reach it by shows in, or holds back, its directory. */
static void test_more_shared_mappings_than_descriptors(void) {
    static const char crowd[] = "/tmp/c6crowd";
    i64 fd = page_file(crowd, 'c');
    i64 r = sys2(SYS_ftruncate, fd, (i64)CROWD * PAGE);
    sys1(SYS_close, fd);
    char *maps = (char *)0x500000000;
    i64 made = 0;
    while (r == 0 && made < CROWD) {
        fd = sys2(SYS_open, crowd, O_RDWR_);
        r = sys6(SYS_mmap, (i64)maps + made * PAGE, PAGE, PROT_RW, MAP_SHARED | MAP_FIXED, fd, made * PAGE);
        sys1(SYS_close, fd);
        if (r != (i64)maps + made * PAGE) {
            break;
        }
        maps[made * PAGE] = 'm';
        made += 1;
        r = 0;
    }
    check("a page mapped by each of 2100 closed descriptors", made == CROWD, made == CROWD ? made : r);
    if (made != CROWD) {
        return;
    }

    sys2(SYS_mkdir, "/tmp/c6park", 0755);
    sys1(SYS_close, page_file("/tmp/c6park/gone", 'g'));
    char *gone = map_and_close("/tmp/c6park/gone", 0);
    check("one more mapping", mapped(gone), (i64)gone);
    if (!mapped(gone)) {
        return;
    }
    u64 st[18];
    sys2(SYS_stat, "/tmp/c6park/gone", st);
    check("its file has one link", st[2] == 1, st[2]);
    check("its directory lists the file alone",
          lists("/tmp/c6park", "gone") && !lists_part("/tmp/c6park", ".lx-"), 0);
    sys2(SYS_link, "/tmp/c6park/gone", "/tmp/c6kept");
    sys1(SYS_unlink, "/tmp/c6park/gone");
    r = sys1(SYS_rmdir, "/tmp/c6park");
    check("rmdir of its emptied directory", r == 0, r);
    gone[1] = 'k';
    r = sys3(SYS_msync, gone, PAGE, MS_SYNC);
    i64 seen = byte_at("/tmp/c6kept", 1);
    check("a store after it reaches the file's other name", r == 0 && seen == 'k', seen);
    check("nor does the directory above list more", !lists_part("/tmp", ".lx-"), 0);
    sys2(SYS_munmap, gone, PAGE);
    sys1(SYS_unlink, "/tmp/c6kept");

    sys2(SYS_mkdir, "/tmp/c6over", 0755);
    sys1(SYS_close, page_file("/tmp/c6over/gone", 'g'));
    gone = map_and_close("/tmp/c6over/gone", 0);
    sys1(SYS_unlink, "/tmp/c6over/gone");
    sys2(SYS_mkdir, "/tmp/c6from", 0755);
    sys1(SYS_close, page_file("/tmp/c6from/f", 'f'));
    char *moved = map_and_close("/tmp/c6from/f", 0);
    r = sys2(SYS_rename, "/tmp/c6from", "/tmp/c6over");
    check("rename of a directory over an emptied one", r == 0, r);
    moved[2] = 'v';
    sys2(SYS_munmap, moved, PAGE);
    seen = byte_at("/tmp/c6over/f", 2);
    check("a store after a rename reaches the moved file", seen == 'v', seen);
    gone[0] = 'x';
    r = sys2(SYS_munmap, gone, PAGE);
    check("munmap of the file with no name", r == 0, r);

    r = sys2(SYS_truncate, "/tmp/c6over/f", 2 * PAGE);
    char *grown = map_and_close("/tmp/c6over/f", 0);
    grown = r == 0 ? remap(grown, 1, 2, MREMAP_MAYMOVE, 0) : (char *)r;
    check("mremap grows such a mapping", mapped(grown) && grown[2] == 'v', (i64)grown);
    if (mapped(grown)) {
        grown[PAGE] = 'w';
        sys2(SYS_munmap, grown, 2 * PAGE);
        seen = byte_at("/tmp/c6over/f", PAGE);
        check("and its new page is the file's", seen == 'w', seen);
    }
    sys1(SYS_unlink, "/tmp/c6over/f");
    r = sys1(SYS_rmdir, "/tmp/c6over");
    check("rmdir once no mapping is left", r == 0, r);

    r = sys2(SYS_munmap, maps, (i64)CROWD * PAGE);
    i64 lost = -1;
    fd = sys2(SYS_open, crowd, O_RDWR_);
    for (i64 i = 0; i < CROWD && lost < 0; i++) {
        if (file_byte(fd, i * PAGE) != 'm') {
            lost = i;
        }
    }
    sys1(SYS_close, fd);
    check("every page's store reached the file", r == 0 && lost < 0, lost);
    sys1(SYS_unlink, crowd);
}

static volatile u64 nowhere = 8;

static void touch_nothing(void) {
    *(volatile char *)nowhere = 1;
}

/* A process one of whose threads faults is one child that died of it. Run
 * while c6test has no other: as the guest's pid 1 it adopts orphans. */
static void test_a_threads_fault(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 tid;
        __asm__ __volatile__("syscall\n test %%rax, %%rax\n jnz 1f\n call *%%rbx\n ud2\n 1:"
                             : "=a"(tid)
                             : "a"((u64)SYS_clone), "D"((u64)CLONE_THREAD_FLAGS), "S"(&forker_stack[1024]),
                               "d"(0), "b"(touch_nothing)
                             : "rcx", "r11", "memory");
        for (;;) {
            sleep_ms(1000);
        }
    }
    int status = -1;
    i64 r = sys4(SYS_wait4, -1, &status, 0, 0);
    check("a thread's fault ends its process", r == child && (status & 0x7f) == 11, status);
    status = -1;
    r = sys4(SYS_wait4, -1, &status, 0, 0);
    check("which its parent hears of once", r == -ECHILD, r);
}

/* "c6: <pass>done <passed>/<checks>"; 0 when every check passed. */
static int tally(const char *pass) {
    out("c6: ");
    out(pass);
    out("done ");
    out_num(passed);
    out("/");
    out_num(checks);
    out("\n");
    return passed == checks ? 0 : 1;
}

#define SYS_chroot_ 161
#define JAIL "/tmp/c6-jail"

/* 0 when getcwd answers `want`. */
static int cwd_is_not(const char *want) {
    char at[128];
    i64 r = sys2(SYS_getcwd, at, sizeof at);
    return r == (i64)len(want) + 1 && has(at, len(want), want) ? 0 : 1;
}

static i64 opens(const char *path) {
    i64 fd = sys3(SYS_open, path, 0, 0);
    if (fd >= 0) {
        sys1(SYS_close, fd);
        return 0;
    }
    return fd;
}

/* In a child whose working directory is /tmp: which answers under a chroot
   differ from Linux's, a bit each. */
static int chroot_answers(void) {
    sys1(SYS_chdir, "/tmp");
    i64 want[] = {-ENOTDIR, -ENOENT, 0, 0, 0, 0, 0, 0, 0, -ENOENT, 0, 0, -EPERM};
    i64 got[] = {
        sys1(SYS_chroot_, JAIL "/in/f"),
        sys1(SYS_chroot_, JAIL "/none"),
        sys1(SYS_chroot_, "c6-jail"),
        cwd_is_not("(unreachable)/tmp"),
        opens("c6-jail/in/f"),
        opens("/in/f"),
        opens("/abs"),
        sys1(SYS_chdir, "/in"),
        cwd_is_not("/in"),
        opens("/tmp"),
        opens("../../../in/f"),
        sys1(SYS_setuid, 65534),
        sys1(SYS_chroot_, "/in"),
    };
    int wrong = 0;
    for (u64 i = 0; i < sizeof want / sizeof want[0]; i++) {
        wrong |= (got[i] != want[i]) << i;
    }
    if (wrong != 0) {
        out_num(wrong);
        out(" chroot answers\n");
    }
    return wrong != 0;
}

/* chroot moves `/`, for absolute paths, absolute links and `..`, and leaves
   the working directory outside. */
static void test_chroot(void) {
    sys2(SYS_mkdir, JAIL, 0755);
    sys2(SYS_mkdir, JAIL "/in", 0755);
    sys1(SYS_close, sys3(SYS_open, JAIL "/in/f", 0101, 0644));
    sys2(SYS_symlink, "/in/f", JAIL "/abs");
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, chroot_answers());
    }
    int status = status_of(child);
    check("chroot moves the root and leaves the working directory", status == 0, status);
    check("and only the task's own", opens(JAIL "/in/f") == 0, 0);
    sys1(SYS_unlink, JAIL "/abs");
    sys1(SYS_unlink, JAIL "/in/f");
    sys1(SYS_rmdir, JAIL "/in");
    sys1(SYS_rmdir, JAIL);
}

/* The rows only root can run: they make files for nobody, chown, or
   compare root's answers with nobody's. */
struct root_row {
    const char *name;
    void (*run)(void);
};

static const struct root_row root_rows[] = {
    {"search", test_search_permission},
    {"creation", test_creation_bits},
    {"noatime", test_noatime},
    {"taken-names", test_taken_names},
    {"lease-owner", test_lease_owner},
    {"fchmod-group", test_fchmod_group},
    {"chroot", test_chroot},
};

/* Run each of root_rows as root, naming it; otherwise name it skipped,
   for the suite's check to find in root's pass. */
static void root_only_rows(void) {
    int root = sys0(SYS_getuid) == 0;
    for (u64 i = 0; i < sizeof root_rows / sizeof root_rows[0]; i++) {
        out(root ? "c6: ran " : "c6: skipped ");
        out(root_rows[i].name);
        out(root ? " as root\n" : ": needs root\n");
        if (root) {
            root_rows[i].run();
        }
    }
}

/* The checks that need root, run apart: the rows only root can run, the
   memory calls, as lx lets no one else lock, and the long paths, whose
   tree root makes. */
#define SYS_capget_R 125
#define SYS_capset_R 126
#define SYS_clock_settime_R 227
#define SYS_clock_gettime_R 228
#define SYS_socket_R 41
#define SYS_mlock_R 149
#define SYS_setresuid_R 117
#define PR_SET_KEEPCAPS_R 8
#define CAP_V3_R 0x20080522u
#define CAP_FSETID_R 4
#define CAP_IPC_LOCK_R 14
#define CAP_NET_RAW_R 13
#define CAP_SYS_NICE_R 23
#define CAP_SYS_RESOURCE_R 24
#define CAP_SYS_TIME_R 25
#define CAP_MKNOD_R 27
#define RLIMIT_CORE_R 4
#define RLIMIT_MEMLOCK_R 8
#define S_IFCHR_R 0020000
#define S_ISGID_R 02000
#define CAP_USER 4242
#define O_RDWR_CREAT_TRUNC 01102

struct cap_header_r { u32 version; int pid; };
struct cap_data_r { u32 effective, permitted, inheritable; };

static char cap_node[] = "/tmp/c6-cap-node";
static char cap_file[] = "/tmp/c6-cap-file";

/* Each call needs one capability: 0 when it is allowed, else its errno. */
static int cap_settime(void) {
    struct timespec64 now = {0, 0};
    sys2(SYS_clock_gettime_R, 0, &now);
    return (int)-sys2(SYS_clock_settime_R, 0, &now);
}
static int cap_mknod(void) {
    i64 r = sys3(SYS_mknod, cap_node, S_IFCHR_R | 0600, (1 << 8) | 3);
    sys1(SYS_unlink, cap_node);
    return (int)-r;
}
static int cap_raw(void) {
    i64 fd = sys3(SYS_socket_R, 2, 3, 1);
    if (fd >= 0) {
        sys1(SYS_close, fd);
        return 0;
    }
    return (int)-fd;
}
static int cap_nice(void) {
    return (int)-sys3(SYS_setpriority, 0, 0, -1);
}
/* mlock with RLIMIT_MEMLOCK at 0, where only CAP_IPC_LOCK may lock. */
static int cap_mlock(void) {
    static char page[4096] __attribute__((aligned(4096)));
    u64 none[2] = {0, 0};
    sys4(SYS_prlimit64, 0, RLIMIT_MEMLOCK_R, none, 0);
    return (int)-sys2(SYS_mlock_R, page, 4096);
}
static int cap_rlimit(void) {
    u64 lower[2] = {0, 4096};
    sys4(SYS_prlimit64, 0, RLIMIT_CORE_R, lower, 0);
    u64 raise[2] = {0, 8192};
    return (int)-sys4(SYS_prlimit64, 0, RLIMIT_CORE_R, raise, 0);
}
/* chmod g+s of a file whose group the caller is not in: CAP_FSETID keeps
   the bit, else it is cleared; 0 when it stays. */
static int cap_fsetid(void) {
    sys2(SYS_chmod, cap_file, S_ISGID_R | 0644);
    u64 st[18];
    sys2(SYS_stat, cap_file, st);
    u32 mode = (u32)st[3];
    return (mode & S_ISGID_R) != 0 ? 0 : EPERM;
}

/* `op` in a child that keeps capability `cap` alone in its effective set,
   as root, or as user CAP_USER when `as_user`: its answer. */
static int with_cap_only(int cap, int as_user, int (*op)(void)) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct cap_header_r hdr = {CAP_V3_R, 0};
        struct cap_data_r data[2];
        sys2(SYS_capget_R, &hdr, data);
        if (as_user) {
            sys2(SYS_prctl, PR_SET_KEEPCAPS_R, 1);
            sys3(SYS_setresuid_R, CAP_USER, CAP_USER, CAP_USER);
        }
        data[0].effective = cap < 32 ? (1u << cap) : 0;
        data[1].effective = cap < 32 ? 0 : (1u << (cap - 32));
        if (sys2(SYS_capset_R, &hdr, data) != 0) {
            sys1(SYS_exit, 100);
        }
        sys1(SYS_exit, op());
    }
    return status_of(child) >> 8;
}

/* `op` with every capability the caller has but `cap`: its answer. */
static int without_cap(int cap, int (*op)(void)) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct cap_header_r hdr = {CAP_V3_R, 0};
        struct cap_data_r data[2];
        sys2(SYS_capget_R, &hdr, data);
        data[cap / 32].effective &= ~(1u << (cap % 32));
        if (sys2(SYS_capset_R, &hdr, data) != 0) {
            sys1(SYS_exit, 100);
        }
        sys1(SYS_exit, op());
    }
    return status_of(child) >> 8;
}

/* Root without a capability is refused what needs it, with Linux's errno;
   a user that holds it alone is let do it. */
static void test_capability_checks(void) {
    struct { const char *name; int cap; int (*op)(void); int refused; } rows[] = {
        {"CAP_SYS_TIME: clock_settime", CAP_SYS_TIME_R, cap_settime, EPERM},
        {"CAP_MKNOD: mknod of a device", CAP_MKNOD_R, cap_mknod, EPERM},
        {"CAP_NET_RAW: a raw socket", CAP_NET_RAW_R, cap_raw, EPERM},
        {"CAP_SYS_NICE: a lower nice", CAP_SYS_NICE_R, cap_nice, EACCES},
        {"CAP_IPC_LOCK: mlock with no limit", CAP_IPC_LOCK_R, cap_mlock, EPERM},
        {"CAP_SYS_RESOURCE: a raised hard limit", CAP_SYS_RESOURCE_R, cap_rlimit, EPERM},
    };
    for (unsigned i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
        int without = without_cap(rows[i].cap, rows[i].op);
        int with = with_cap_only(rows[i].cap, 1, rows[i].op);
        check(rows[i].name, without == rows[i].refused && with == 0, without * 1000 + with);
    }
    i64 fd = sys3(SYS_open, cap_file, O_RDWR_CREAT_TRUNC, 0644);
    sys1(SYS_close, fd);
    sys3(SYS_chown, cap_file, 0, CAP_USER + 1);
    int stripped = without_cap(CAP_FSETID_R, cap_fsetid);
    sys3(SYS_chown, cap_file, CAP_USER, CAP_USER + 1);
    int kept = with_cap_only(CAP_FSETID_R, 1, cap_fsetid);
    check("CAP_FSETID: chmod g+s outside the group", stripped == EPERM && kept == 0,
          stripped * 1000 + kept);
    sys1(SYS_unlink, cap_file);
}

#define SYS_ptrace_R 101
#define PTRACE_ATTACH_R 16
#define SIGKILL_R 9

/* A child that becomes user CAP_USER, keeping its permitted capabilities
   when `keep`. */
static void become_user(int keep) {
    if (keep) {
        sys2(SYS_prctl, PR_SET_KEEPCAPS_R, 1);
    }
    sys3(SYS_setresuid_R, CAP_USER, CAP_USER, CAP_USER);
}

/* PTRACE_ATTACH of `target` from a child that becomes user CAP_USER,
   keeping its permitted capabilities when `keep`: 0, or its errno. */
static int attach_as_user(i64 target, int keep) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        become_user(keep);
        sys1(SYS_exit, (int)-sys4(SYS_ptrace_R, PTRACE_ATTACH_R, target, 0, 0));
    }
    return status_of(child) >> 8;
}

/* cap_ptrace_access_check: a tracer with all the target's ids still needs
   each capability the target is permitted in its own permitted set (for
   PTRACE_ATTACH, effective or not), else CAP_SYS_PTRACE. */
static void test_trace_needs_the_targets_capabilities(void) {
    int ready[2];
    sys1(SYS_pipe, ready);
    i64 target = sys0(SYS_fork);
    if (target == 0) {
        become_user(1);
        sys3(SYS_write, ready[1], "u", 1);
        for (;;) {
            sys0(SYS_pause);
        }
    }
    char byte;
    sys3(SYS_read, ready[0], &byte, 1);
    sys1(SYS_close, ready[0]);
    sys1(SYS_close, ready[1]);
    int bare = attach_as_user(target, 0);
    int kept = attach_as_user(target, 1);
    sys2(SYS_kill, target, SIGKILL_R);
    status_of(target);
    check("ptrace: a tracer needs what its target is permitted", bare == EPERM && kept == 0,
          bare * 1000 + kept);
}

static void test_ipc_limits(void);

static int root_checks(void) {
    root_only_rows();
    test_long_paths();
    test_break_is_exact();
    test_mmap_calls();
    test_fixed_mappings();
    test_growing_down();
    test_resident_and_locked();
    test_maps_permissions();
    test_wipe_on_fork();
    test_mremap();
    test_mremap_of_a_shared_file();
    test_more_shared_mappings_than_descriptors();
    test_capability_checks();
    test_trace_needs_the_targets_capabilities();
    test_ipc_limits();
    return tally("root ");
}

#define ETXTBSY 26
#define WIDE_PAGE 4096
#define WIDE_LOADS 4

/* A program of four one-page loads spread over 768 MiB: its image ends past
 * 512 MiB, while its file is four pages. It checks the bytes at its start
 * (0x400180), middle (0x10001000) and end (0x30003fff), writes its start's
 * byte to stdout, waits for a byte on stdin, then checks a page it has not
 * touched (0x20002000), and exits with a bit for each byte that was wrong:
 *
 *     xor %ebx,%ebx; cmpb $'S',0x400180; setne %al; or %al,%bl
 *     cmpb $'M',0x10001000; setne %al; shl $1,%al; or %al,%bl
 *     cmpb $'E',0x30003fff; setne %al; shl $2,%al; or %al,%bl
 *     write(1, 0x400180, 1); read(0, -8(%rsp), 1)
 *     cmpb $'L',0x20002000; setne %al; shl $3,%al; or %al,%bl
 *     exit(%ebx)
 */
static const unsigned char wide_code[] = {
    0x31, 0xdb, 0x80, 0x3c, 0x25, 0x80, 0x01, 0x40, 0x00, 0x53, 0x0f, 0x95,
    0xc0, 0x08, 0xc3, 0x80, 0x3c, 0x25, 0x00, 0x10, 0x00, 0x10, 0x4d, 0x0f,
    0x95, 0xc0, 0xd0, 0xe0, 0x08, 0xc3, 0x80, 0x3c, 0x25, 0xff, 0x3f, 0x00,
    0x30, 0x45, 0x0f, 0x95, 0xc0, 0xc0, 0xe0, 0x02, 0x08, 0xc3, 0xb8, 0x01,
    0x00, 0x00, 0x00, 0xbf, 0x01, 0x00, 0x00, 0x00, 0xbe, 0x80, 0x01, 0x40,
    0x00, 0xba, 0x01, 0x00, 0x00, 0x00, 0x0f, 0x05, 0x31, 0xc0, 0x31, 0xff,
    0x48, 0x8d, 0x74, 0x24, 0xf8, 0xba, 0x01, 0x00, 0x00, 0x00, 0x0f, 0x05,
    0x80, 0x3c, 0x25, 0x00, 0x20, 0x00, 0x20, 0x4c, 0x0f, 0x95, 0xc0, 0xc0,
    0xe0, 0x03, 0x08, 0xc3, 0xb8, 0x3c, 0x00, 0x00, 0x00, 0x89, 0xdf, 0x0f,
    0x05
};

/* Write the wide program to `path`: its untouched page holds `late`, and its
 * last load starts at `last`. 0, or the open's errno. */
static i64 write_wide(const char *path, char late, u64 last) {
    static unsigned char file[WIDE_LOADS * WIDE_PAGE];
    const u64 vaddr[WIDE_LOADS] = {0x400000, 0x10001000, 0x20002000, last};
    for (u64 i = 0; i < sizeof file; i++) {
        file[i] = 0;
    }
    file[0] = 0x7f;
    file[1] = 'E';
    file[2] = 'L';
    file[3] = 'F';
    file[4] = 2;                                /* ELFCLASS64 */
    file[5] = 1;                                /* little-endian */
    file[6] = 1;                                /* EV_CURRENT */
    *(unsigned short *)(file + 16) = 2;         /* ET_EXEC */
    *(unsigned short *)(file + 18) = 62;        /* EM_X86_64 */
    *(u32 *)(file + 20) = 1;
    *(u64 *)(file + 24) = 0x400200;             /* e_entry: wide_code */
    *(u64 *)(file + 32) = 64;                   /* e_phoff */
    *(unsigned short *)(file + 52) = 64;
    *(unsigned short *)(file + 54) = 56;
    *(unsigned short *)(file + 56) = WIDE_LOADS;
    for (int i = 0; i < WIDE_LOADS; i++) {
        unsigned char *ph = file + 64 + 56 * i;
        *(u32 *)ph = 1;                         /* PT_LOAD */
        *(u32 *)(ph + 4) = 5;                   /* PF_R | PF_X */
        *(u64 *)(ph + 8) = (u64)i * WIDE_PAGE;
        *(u64 *)(ph + 16) = vaddr[i];
        *(u64 *)(ph + 24) = vaddr[i];
        *(u64 *)(ph + 32) = WIDE_PAGE;
        *(u64 *)(ph + 40) = WIDE_PAGE;
        *(u64 *)(ph + 48) = WIDE_PAGE;
    }
    file[0x180] = 'S';
    for (u64 i = 0; i < sizeof wide_code; i++) {
        file[0x200 + i] = wide_code[i];
    }
    file[WIDE_PAGE] = 'M';
    file[2 * WIDE_PAGE] = late;
    file[4 * WIDE_PAGE - 1] = 'E';
    i64 fd = sys3(SYS_open, path, 01101, 0755);
    if (fd < 0) {
        return fd;
    }
    i64 n = sys3(SYS_write, fd, file, sizeof file);
    sys1(SYS_close, fd);
    return n == (i64)sizeof file ? 0 : -1;
}

/* A program of a gibibyte and more loads as on Linux: its pages come from
 * its file as it touches them. Its file is not written while it runs
 * (ETXTBSY), and one put in its place leaves it the pages of the first.
 * One that runs into lx's stack, which Linux has elsewhere, answers ENOMEM. */
static void test_wide_program(void) {
    static const char path[] = "/tmp/c6-wide";
    static const char next[] = "/tmp/c6-wide-next";
    static const char far[] = "/tmp/c6-wide-far";
    int written = write_wide(path, 'L', 0x30003000) == 0 && write_wide(next, 'N', 0x30003000) == 0;
    int to_child[2] = {-1, -1};
    int from_child[2] = {-1, -1};
    sys1(SYS_pipe, to_child);
    sys1(SYS_pipe, from_child);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys2(SYS_dup2, to_child[0], 0);
        sys2(SYS_dup2, from_child[1], 1);
        const char *argv[2] = {path, 0};
        sys3(SYS_execve, path, argv, 0);
        sys1(SYS_exit, 99);
    }
    sys1(SYS_close, to_child[0]);
    sys1(SYS_close, from_child[1]);
    char ready = 0;
    i64 got = sys3(SYS_read, from_child[0], &ready, 1);
    check("wide program: an image ending 768 MiB in runs, its start, middle and end its file's",
          written && got == 1 && ready == 'S', got == 1 ? ready : got);
    i64 w = sys3(SYS_open, path, 01, 0);
    check("wide program: its file does not open for writing as it runs (ETXTBSY)", w == -ETXTBSY, w);
    if (w >= 0) {
        sys1(SYS_close, w);
    }
    i64 cut = sys2(SYS_truncate, path, 0);
    check("wide program: nor truncate", cut == -ETXTBSY, cut);
    i64 moved = sys2(SYS_rename, next, path);
    sys3(SYS_write, to_child[1], "g", 1);
    int status = status_of(child);
    check("wide program: a file put in its place leaves it the first file's pages",
          moved == 0 && status == 0, status);
    sys1(SYS_close, to_child[1]);
    sys1(SYS_close, from_child[0]);
    w = sys3(SYS_open, path, 01, 0);
    check("wide program: its file opens for writing once it has gone", w >= 0, w);
    if (w >= 0) {
        sys1(SYS_close, w);
    }
    i64 placed = write_wide(far, 'L', 0x80003000);
    const char *argv[2] = {far, 0};
    i64 r = sys3(SYS_execve, far, argv, 0);
    check("wide program: an image that runs into lx's stack, at 2 GiB, is ENOMEM", placed == 0 && r == -ENOMEM, r);
    sys1(SYS_unlink, path);
    sys1(SYS_unlink, next);
    sys1(SYS_unlink, far);
}

#define F_SETPIPE_SZ 1031
#define F_GETPIPE_SZ 1032
#define EBUSY 16
#define EMFILE 24
#define RLIMIT_NOFILE 7

static char pipe_bytes[131072];

/* A pipe holds 64 KiB, as on Linux. F_SETPIPE_SZ rounds up to a power of
 * two pages, and refuses a size below what the pipe holds (EBUSY), past
 * /proc/sys/fs/pipe-max-size (EPERM) and past 2 GiB (EINVAL). */
static void test_pipe_sizes(void) {
    int ends[2];
    sys2(SYS_pipe2, ends, O_NONBLOCK);
    i64 r = sys3(SYS_fcntl, ends[1], F_GETPIPE_SZ, 0);
    check("a pipe holds 64 KiB", r == 65536, r);
    i64 total = 0;
    for (r = 1; r > 0; total += r > 0 ? r : 0) {
        r = sys3(SYS_write, ends[1], pipe_bytes, 4096);
    }
    check("a nonblocking pipe fills to its size", total == 65536 && r == -EAGAIN, total);
    int queued = 0;
    r = sys3(SYS_ioctl, ends[0], FIONREAD, &queued);
    check("FIONREAD of a pipe", r == 0 && queued == 65536, queued);
    r = sys3(SYS_fcntl, ends[0], F_SETPIPE_SZ, 4096);
    check("F_SETPIPE_SZ below what the pipe holds", r == -EBUSY, r);
    r = sys3(SYS_fcntl, ends[1], F_SETPIPE_SZ, 65537);
    check("F_SETPIPE_SZ rounds up to a power of two pages", r == 131072, r);
    r = sys3(SYS_read, ends[0], pipe_bytes, sizeof(pipe_bytes));
    check("one read takes all a pipe holds", r == 65536, r);
    r = sys3(SYS_fcntl, ends[0], F_SETPIPE_SZ, 0);
    check("F_SETPIPE_SZ 0 is a page", r == 4096, r);
    r = sys3(SYS_write, ends[1], pipe_bytes, 8192);
    check("a write fills a one-page pipe", r == 4096, r);
    sys3(SYS_read, ends[0], pipe_bytes, 4096);
    i64 n = slurp("/proc/sys/fs/pipe-max-size");
    check("/proc/sys/fs/pipe-max-size", n == 8 && has(buf, n, "1048576\n"), n);
    r = sys3(SYS_fcntl, ends[1], F_SETPIPE_SZ, 1048576);
    check("F_SETPIPE_SZ to pipe-max-size", r == 1048576, r);
    r = sys3(SYS_fcntl, ends[1], F_SETPIPE_SZ, 1048577);
    check("F_SETPIPE_SZ past pipe-max-size", r == -EPERM, r);
    r = sys3(SYS_fcntl, ends[1], F_SETPIPE_SZ, (1UL << 31) + 1);
    check("F_SETPIPE_SZ past 2 GiB", r == -EINVAL, r);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    int pair[2];
    sys4(SYS_socketpair, 1, 1, 0, (i64)pair);
    r = sys3(SYS_fcntl, pair[0], F_GETPIPE_SZ, 0);
    check("F_GETPIPE_SZ of a socket", r == -EBADF, r);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
}

#define SYS_tee 276
#define SYS_epoll_pwait2 441
#define SPLICE_F_NONBLOCK 2
#define O_DIRECT 040000

static i64 splice(i64 in, i64 *in_off, i64 out_fd, i64 *out_off, u64 n, u64 flags) {
    return sys6(SYS_splice, in, (i64)in_off, out_fd, (i64)out_off, (i64)n, (i64)flags);
}

/* `path` made anew with `n` bytes of pipe_bytes, open for reading and
   writing. */
static i64 filled_file(const char *path, i64 n) {
    i64 fd = sys3(SYS_open, path, O_RDWR_CREAT_TRUNC, 0644);
    for (i64 i = 0; i < n; i++) {
        pipe_bytes[i] = (char)('a' + i % 26);
    }
    sys3(SYS_write, fd, pipe_bytes, n);
    sys3(SYS_lseek, fd, 0, 0);
    return fd;
}

/* What splice and tee refuse, in Linux's order. */
static void test_splice_refusals(void) {
    i64 fd = filled_file("/tmp/c6-splice", 100);
    i64 app = sys3(SYS_open, "/tmp/c6-splice", 02001, 0);
    i64 off = 0;
    i64 below = -1;
    int p[2];
    int q[2];
    sys2(SYS_pipe2, p, 0);
    sys2(SYS_pipe2, q, 0);
    sys3(SYS_write, p[1], "x", 1);
    i64 got[] = {
        splice(-1, 0, -1, 0, 0, 0),
        splice(fd, 0, p[1], 0, 1, 0x100),
        splice(-1, 0, p[1], 0, 1, 0),
        splice(fd, 0, fd, 0, 1, 0),
        splice(p[0], &off, fd, 0, 1, 0),
        splice(fd, 0, p[1], &off, 1, 0),
        splice(p[1], 0, fd, 0, 1, 0),
        splice(p[0], 0, app, 0, 1, 0),
        splice(p[0], 0, p[1], 0, 1, 0),
        splice(fd, &below, p[1], 0, 1, 0),
        splice(fd, (i64 *)8, p[1], 0, 1, 0),
        splice(q[0], 0, fd, 0, 1, SPLICE_F_NONBLOCK),
        sys4(SYS_tee, fd, p[1], 1, 0),
        sys4(SYS_tee, p[0], p[1], 1, 0),
        sys4(SYS_tee, q[0], p[1], 1, SPLICE_F_NONBLOCK),
    };
    i64 want[] = {
        0, -EINVAL, -EBADF, -EINVAL, -ESPIPE, -ESPIPE, -EBADF, -EINVAL,
        -EINVAL, -EINVAL, -EFAULT, -EAGAIN, -EINVAL, -EINVAL, -EAGAIN,
    };
    int wrong = first_wrong("splice", got, want, sizeof(got) / sizeof(got[0]));
    check("what splice and tee refuse", wrong == 0, wrong);
    i64 kept = sys3(SYS_read, p[0], buf, 9);
    check("a refused splice takes nothing", kept == 1, kept);
    sys1(SYS_close, fd);
    sys1(SYS_close, app);
    for (int i = 0; i < 2; i++) {
        sys1(SYS_close, p[i]);
        sys1(SYS_close, q[i]);
    }
    sys1(SYS_unlink, "/tmp/c6-splice");
}

/* Bytes from a file through a pipe to a file, at offsets and at positions;
   from pipe to pipe, and copied by tee. */
static void test_splice_moves(void) {
    i64 in = filled_file("/tmp/c6-splice", 20000);
    i64 to = filled_file("/tmp/c6-spliced", 0);
    int p[2];
    int q[2];
    sys2(SYS_pipe2, p, 0);
    sys2(SYS_pipe2, q, 0);
    i64 from_off = 5;
    i64 to_off = 100;
    i64 got[12];
    got[0] = splice(in, &from_off, p[1], 0, 10, 0);
    got[1] = from_off;
    got[2] = sys3(SYS_lseek, in, 0, 1);
    got[3] = splice(p[0], 0, to, &to_off, 4, 0);
    got[4] = to_off;
    got[5] = sys3(SYS_lseek, to, 0, 1);
    got[6] = splice(p[0], 0, to, 0, 100, 0);
    got[7] = sys3(SYS_lseek, to, 0, 1);
    got[8] = sys4(SYS_pread64, to, buf, 6, 0) == 6 && has(buf, 6, "jklmno");
    got[9] = splice(in, 0, p[1], 0, 3, 0);
    got[10] = sys4(SYS_tee, p[0], q[1], 9, 0);
    got[11] = splice(p[0], 0, q[1], 0, 2, 0);
    i64 want[] = {10, 15, 0, 4, 104, 0, 6, 6, 1, 3, 3, 2};
    int wrong = first_wrong("splice", got, want, 12);
    check("splices move offsets or positions", wrong == 0, wrong);
    i64 n = sys3(SYS_read, q[0], buf, 99);
    check("tee's bytes, then the spliced ones", n == 5 && has(buf, n, "abcab"), n);
    sys3(SYS_read, p[0], buf, 99);

    sys3(SYS_lseek, in, 0, 0);
    sys3(SYS_lseek, to, 0, 0);
    i64 total = 0;
    for (;;) {
        n = splice(in, 0, p[1], 0, 65536, 0);
        if (n <= 0) {
            break;
        }
        while (n > 0) {
            i64 w = splice(p[0], 0, to, 0, n, 0);
            if (w <= 0) {
                total = -1000000;
                break;
            }
            n -= w;
            total += w;
        }
    }
    i64 same = sys4(SYS_pread64, to, pipe_bytes, 20000, 0);
    for (i64 i = 0; i < 20000 && same == 20000; i++) {
        same = pipe_bytes[i] == (char)('a' + i % 26) ? same : i;
    }
    check("a file copied through a pipe", total == 20000 && same == 20000, same);
    sys1(SYS_close, in);
    sys1(SYS_close, to);
    for (int i = 0; i < 2; i++) {
        sys1(SYS_close, p[i]);
        sys1(SYS_close, q[i]);
    }
    sys1(SYS_unlink, "/tmp/c6-splice");
    sys1(SYS_unlink, "/tmp/c6-spliced");
}

/* A child writes "late" to `fd` a little later. */
static void write_late(i64 fd) {
    if (sys0(SYS_fork) == 0) {
        sleep_ms(50);
        sys3(SYS_write, fd, "late", 4);
        sys1(SYS_exit, 0);
    }
}

static void test_splice_waits(void) {
    int p[2];
    int q[2];
    int pair[2];
    sys2(SYS_pipe2, p, 0);
    sys2(SYS_pipe2, q, 0);
    sys4(SYS_socketpair, 1, 1, 0, (i64)pair);
    write_late(p[1]);
    i64 r = splice(p[0], 0, q[1], 0, 9, 0);
    check("a splice waits for a pipe's bytes", r == 4, r);
    sys4(SYS_wait4, -1, 0, 0, 0);
    r = splice(q[0], 0, pair[0], 0, 9, 0);
    check("a pipe spliced to a socket", r == 4, r);
    r = splice(pair[1], 0, p[1], 0, 9, 0);
    check("a socket spliced to a pipe", r == 4 && sys3(SYS_read, p[0], buf, 9) == 4, r);
    write_late(pair[0]);
    r = splice(pair[1], 0, p[1], 0, 9, 0);
    check("a splice waits for a socket's bytes", r == 4, r);
    sys4(SYS_wait4, -1, 0, 0, 0);
    r = splice(pair[1], 0, p[1], 0, 9, SPLICE_F_NONBLOCK);
    check("a nonblocking splice does not", r == -EAGAIN, r);
    sys1(SYS_close, p[1]);
    sys3(SYS_read, p[0], buf, 9);
    r = splice(p[0], 0, q[1], 0, 9, 0);
    check("a splice from an ended pipe", r == 0, r);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, q[0]);
    sys1(SYS_close, q[1]);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
}

/* O_DIRECT: a read takes one write, and drops what it has no room for. */
static void test_packet_pipe(void) {
    int p[2];
    i64 got[10];
    got[0] = sys2(SYS_pipe2, p, O_DIRECT | O_NONBLOCK);
    got[1] = sys3(SYS_fcntl, p[1], F_GETFL_, 0) & O_DIRECT;
    sys3(SYS_write, p[1], "abc", 3);
    sys3(SYS_write, p[1], "defg", 4);
    got[2] = sys3(SYS_read, p[0], buf, 2);
    got[3] = sys3(SYS_read, p[0], buf, 99);
    got[4] = sys3(SYS_write, p[1], pipe_bytes, 9000);
    got[5] = sys3(SYS_read, p[0], pipe_bytes, 9999);
    got[6] = sys3(SYS_read, p[0], pipe_bytes, 9999);
    got[7] = sys3(SYS_read, p[0], pipe_bytes, 9999);
    sys3(SYS_fcntl, p[1], F_SETFL_, O_NONBLOCK);
    sys3(SYS_write, p[1], "ab", 2);
    sys3(SYS_write, p[1], "c", 1);
    got[8] = sys3(SYS_read, p[0], buf, 99);
    got[9] = sys3(SYS_read, p[0], buf, 99);
    i64 want[] = {0, O_DIRECT, 2, 4, 9000, 4096, 4096, 808, 3, -EAGAIN};
    int wrong = first_wrong("packet pipe", got, want, 10);
    check("an O_DIRECT pipe keeps its writes apart", wrong == 0, wrong);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
}

/* A blocking write larger than the pipe returns once it is all in. */
static void test_whole_pipe_write(void) {
    int p[2];
    sys2(SYS_pipe2, p, 0);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_close, p[0]);
        i64 n = 0;
        for (int i = 0; i < 2 && n == i * 131072; i++) {
            n += sys3(SYS_write, p[1], pipe_bytes, 131072);
        }
        sys1(SYS_exit, n == 262144 ? 0 : 1);
    }
    sys1(SYS_close, p[1]);
    i64 total = 0;
    i64 n;
    while ((n = sys3(SYS_read, p[0], pipe_bytes, 5000)) > 0) {
        total += n;
    }
    int status = status_of(child);
    check("a blocking pipe write is whole", status == 0 && total == 262144, total);
    sys1(SYS_close, p[0]);
}

static void test_sendfile_arguments(void) {
    i64 in = filled_file("/tmp/c6-splice", 100);
    i64 to = sys3(SYS_open, "/tmp/c6-splice", 1, 0);
    i64 app = sys3(SYS_open, "/tmp/c6-splice", 02001, 0);
    i64 *fixed = (i64 *)sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_PRIVATE | MAP_ANON, -1, 0);
    int pair[2];
    sys4(SYS_socketpair, 1, 2 | O_NONBLOCK, 0, (i64)pair);
    while (sys3(SYS_write, pair[1], "a", 1) == 1) {
    }
    i64 got[] = {
        sys4(SYS_sendfile, -1, in, 0, 1),  sys4(SYS_sendfile, to, to, 0, 1),
        sys4(SYS_sendfile, to, -1, 0, 1),  sys4(SYS_sendfile, to, in, fixed, 1),
        sys4(SYS_sendfile, app, in, 0, 1), sys4(SYS_sendfile, pair[1], in, 0, 1),
        sys3(SYS_read, in, fixed, 1),
    };
    i64 want[] = {-EBADF, -EBADF, -EBADF, -EFAULT, -EINVAL, -EAGAIN, -EFAULT};
    int wrong = first_wrong("sendfile", got, want, 7);
    check("what sendfile refuses", wrong == 0, wrong);
    sys2(SYS_munmap, fixed, 4096);
    sys1(SYS_close, in);
    sys1(SYS_close, to);
    sys1(SYS_close, app);
    sys1(SYS_close, pair[0]);
    sys1(SYS_close, pair[1]);
    sys1(SYS_unlink, "/tmp/c6-splice");
}

/* Nesting, its refusals, edges, and epoll_pwait2. */
static void test_epoll_rules(void) {
    i64 ep = sys1(SYS_epoll_create1, 0);
    i64 inner = sys1(SYS_epoll_create1, 0);
    i64 file = sys3(SYS_open, "/tmp/c6-epoll", O_RDWR_CREAT_TRUNC, 0644);
    struct epoll_event64 *fixed =
        (struct epoll_event64 *)sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_PRIVATE | MAP_ANON, -1, 0);
    struct epoll_event64 ev[4];
    struct timespec64 soon = {0, 1000000};
    struct timespec64 bad = {0, 1000000000};
    int p[2];
    sys2(SYS_pipe2, p, 0);
    i64 got[14];
    got[0] = sys1(SYS_epoll_create1, -1);
    got[1] = epoll_add(ep, 1, file, EPOLLIN, 0);
    got[2] = epoll_add(ep, 1, ep, EPOLLIN, 0);
    got[3] = epoll_add(ep, 1, inner, EPOLLIN, 1);
    got[4] = epoll_add(inner, 1, ep, EPOLLIN, 0);
    got[5] = epoll_add(inner, 1, p[0], EPOLLIN | EPOLLET, 2);
    got[6] = sys6(SYS_epoll_pwait2, ep, (i64)ev, 4, (i64)&soon, 0, 8);
    got[7] = sys6(SYS_epoll_pwait2, ep, (i64)ev, 4, (i64)&bad, 0, 8);
    sys3(SYS_write, p[1], "a", 1);
    got[8] = sys4(SYS_epoll_wait, ep, ev, 4, 1000);
    got[9] = sys4(SYS_epoll_wait, inner, ev, 4, 0);
    got[10] = sys4(SYS_epoll_wait, inner, ev, 4, 0);
    sys3(SYS_write, p[1], "b", 1);
    got[11] = sys4(SYS_epoll_wait, inner, ev, 4, 0);
    sys3(SYS_write, p[1], "c", 1);
    got[12] = sys4(SYS_epoll_wait, inner, fixed, 4, 0);
    got[13] = sys4(SYS_epoll_wait, ep, ev, 0, 0);
    i64 want[] = {
        -EINVAL, -EPERM, -EINVAL, 0, -ELOOP, 0, 0, -EINVAL, 1, 1, 0, 1, -EFAULT, -EINVAL,
    };
    int wrong = first_wrong("epoll", got, want, 14);
    check("epoll nests, refuses and reports edges", wrong == 0, wrong);
    sys2(SYS_munmap, fixed, 4096);
    sys1(SYS_close, ep);
    sys1(SYS_close, inner);
    sys1(SYS_close, file);
    sys1(SYS_close, p[0]);
    sys1(SYS_close, p[1]);
    sys1(SYS_unlink, "/tmp/c6-epoll");
}

static int pipe_fds[4096];

/* Pipes until EMFILE, from descriptor `*count` on; the highest descriptor. */
static i64 pipes_until_full(int *count, i64 *err) {
    i64 highest = -1;
    for (;;) {
        int ends[2];
        *err = sys1(SYS_pipe, ends);
        if (*err != 0) {
            return highest;
        }
        pipe_fds[(*count)++] = ends[0];
        pipe_fds[(*count)++] = ends[1];
        highest = ends[1];
    }
}

/* As on Linux, a process starts with 1024 descriptors and may raise its
 * limit to 4096; pipes fill either. */
static void test_pipe_count(void) {
    u64 lim[2] = {0, 0};
    sys4(SYS_prlimit64, 0, RLIMIT_NOFILE, 0, lim);
    check("RLIMIT_NOFILE is 1024, 4096 hard", lim[0] == 1024 && lim[1] == 4096, (i64)lim[0]);
    int count = 0;
    i64 err = 0;
    i64 highest = pipes_until_full(&count, &err);
    check("pipes fill the soft limit", err == -EMFILE && highest >= 1022, highest);
    u64 raised[2] = {4096, 4096};
    i64 r = sys4(SYS_prlimit64, 0, RLIMIT_NOFILE, raised, 0);
    check("RLIMIT_NOFILE raised to the hard limit", r == 0, r);
    highest = pipes_until_full(&count, &err);
    check("pipes fill the raised limit", err == -EMFILE && highest >= 4094, highest);
    for (int i = 0; i < count; i++) {
        sys1(SYS_close, pipe_fds[i]);
    }
    sys4(SYS_prlimit64, 0, RLIMIT_NOFILE, lim, 0);
}

#define WAKE_PIPES 6    /* more than one call names to lxk (AWAIT_CAP) */
#define WAKE_LIMIT_MS 5000
#define POLL_OUT 4

static int wake_pipes[WAKE_PIPES][2];
static i64 wake_event;

/* Poll the first `count` wake_pipes and wake_event: 1 when one is ready. */
static int polls_one(int count) {
    struct pollfd64 p[WAKE_PIPES + 1];
    for (int i = 0; i < count; i++) {
        p[i] = (struct pollfd64){wake_pipes[i][0], POLL_IN, 0};
    }
    p[count] = (struct pollfd64){(int)wake_event, POLL_IN, 0};
    return sys3(SYS_poll, p, count + 1, -1) == 1;
}

/* Fill pipe 0 to the last byte. */
static void fill_wake_pipe(void) {
    sys3(SYS_fcntl, wake_pipes[0][1], F_SETPIPE_SZ, 4096);
    sys3(SYS_write, wake_pipes[0][1], pipe_bytes, 4096);
}

static int waits_to_read(void) {
    char byte;
    return sys3(SYS_read, wake_pipes[0][0], &byte, 1) == 1;
}

static int waits_for_the_end(void) {
    char byte;
    sys1(SYS_close, wake_pipes[0][1]);
    return sys3(SYS_read, wake_pipes[0][0], &byte, 1) == 0;
}

static int waits_to_write(void) {
    return sys3(SYS_write, wake_pipes[0][1], "x", 1) == 1;
}

static int polls_for_room(void) {
    struct pollfd64 p = {wake_pipes[0][1], POLL_OUT, 0};
    return sys3(SYS_poll, &p, 1, -1) == 1;
}

static int waits_for_a_count(void) {
    u64 count = 0;
    return sys3(SYS_read, wake_event, &count, 8) == 8;
}

/* The count is at its most, which leaves no room for one more. */
static int waits_to_count(void) {
    u64 most = ~0UL - 1, one = 1;
    sys3(SYS_write, wake_event, &most, 8);
    return sys3(SYS_write, wake_event, &one, 8) == 8;
}

static int polls_two(void) {
    return polls_one(2);
}

static int polls_all(void) {
    return polls_one(WAKE_PIPES);
}

static void write_first(i64 waiter) {
    (void)waiter;
    sys3(SYS_write, wake_pipes[0][1], "x", 1);
}

static void write_second(i64 waiter) {
    (void)waiter;
    sys3(SYS_write, wake_pipes[1][1], "x", 1);
}

static void write_last(i64 waiter) {
    (void)waiter;
    sys3(SYS_write, wake_pipes[WAKE_PIPES - 1][1], "x", 1);
}

/* A copy of the end closes first, which wakes nobody, then the end. */
static void close_writer(i64 waiter) {
    (void)waiter;
    i64 copy = sys1(SYS_dup, wake_pipes[0][1]);
    sys1(SYS_close, copy);
    sys1(SYS_close, wake_pipes[0][1]);
}

static void drain(i64 waiter) {
    (void)waiter;
    sys3(SYS_read, wake_pipes[0][0], pipe_bytes, 4096);
}

static void take_count(i64 waiter) {
    (void)waiter;
    u64 count;
    sys3(SYS_read, wake_event, &count, 8);
}

static void count_up(i64 waiter) {
    (void)waiter;
    u64 one = 1;
    sys3(SYS_write, wake_event, &one, 8);
}

/* The byte comes while the waiter is stopped. */
static void write_to_stopped(i64 waiter) {
    sys2(SYS_kill, waiter, SIGSTOP);
    sleep_ms(20);
    write_first(waiter);
    sleep_ms(20);
    sys2(SYS_kill, waiter, SIGCONT);
}

/* The status of `child` if it ends within WAKE_LIMIT_MS, else -1 and it is
 * killed: a lost wake fails its check, not the run. */
static int ends_in_time(i64 child) {
    int status = -1;
    for (i64 ms = 0; ms < WAKE_LIMIT_MS; ms += 5) {
        if (sys4(SYS_wait4, child, &status, 1, 0) == child) {
            return status;
        }
        sleep_ms(5);
    }
    sys2(SYS_kill, child, 9);
    sys4(SYS_wait4, child, &status, 0, 0);
    return -1;
}

/* Each call that waits for a pipe or an eventfd is woken by what it waits
 * for. */
static void test_wakes(void) {
    static const struct {
        const char *name;
        int full;       /* pipe 0 starts full */
        int (*wait)(void);
        void (*act)(i64);
    } rows[] = {
        {"a pipe's reader wakes for a byte", 0, waits_to_read, write_first},
        {"a pipe's reader wakes for the last writer's close", 0, waits_for_the_end, close_writer},
        {"a full pipe's writer wakes for room", 1, waits_to_write, drain},
        {"a poll for room wakes when a pipe is read", 1, polls_for_room, drain},
        {"an eventfd's reader wakes for a count", 0, waits_for_a_count, count_up},
        {"an eventfd's writer wakes when the count is taken", 0, waits_to_count, take_count},
        {"a poll wakes for its second pipe", 0, polls_two, write_second},
        {"a poll of pipes wakes for an eventfd", 0, polls_two, count_up},
        {"a poll of many pipes wakes for the last", 0, polls_all, write_last},
        {"a reader stopped as its byte comes wakes when continued", 0, waits_to_read, write_to_stopped},
    };
    for (u64 i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
        for (int p = 0; p < WAKE_PIPES; p++) {
            sys1(SYS_pipe, wake_pipes[p]);
        }
        wake_event = sys2(SYS_eventfd2, 0, 0);
        if (rows[i].full) {
            fill_wake_pipe();
        }
        i64 waiter = sys0(SYS_fork);
        if (waiter == 0) {
            sys1(SYS_exit, rows[i].wait() ? 0 : 1);
        }
        sleep_ms(20);
        rows[i].act(waiter);
        int status = ends_in_time(waiter);
        check(rows[i].name, status == 0, status);
        for (int p = 0; p < WAKE_PIPES; p++) {
            sys1(SYS_close, wake_pipes[p][0]);
            sys1(SYS_close, wake_pipes[p][1]);
        }
        sys1(SYS_close, wake_event);
    }
}

#define IDLE_TASKS 300
#define COST_ROUNDS 60
#define COST_RATIO 3    /* with IDLE_TASKS, of the cost with none */

static u64 mono_ns(void) {
    struct timespec64 t;
    sys2(SYS_clock_gettime, 1, &t);
    return (u64)t.sec * 1000000000UL + (u64)t.nsec;
}

/* The soonest of COST_ROUNDS, which a busy host leaves near the true cost:
 * a byte to a child and back, and a child that ends at once and is reaped. */
struct wake_cost {
    u64 trip;
    u64 fork;
};

static struct wake_cost wake_cost(void) {
    struct wake_cost best = {~0UL, ~0UL};
    int to[2], from[2];
    char byte = 'x';
    sys1(SYS_pipe, to);
    sys1(SYS_pipe, from);
    i64 echo = sys0(SYS_fork);
    if (echo == 0) {
        sys1(SYS_close, to[1]);
        while (sys3(SYS_read, to[0], &byte, 1) == 1) {
            sys3(SYS_write, from[1], &byte, 1);
        }
        sys1(SYS_exit, 0);
    }
    for (int i = 0; i < COST_ROUNDS; i++) {
        u64 start = mono_ns();
        sys3(SYS_write, to[1], &byte, 1);
        sys3(SYS_read, from[0], &byte, 1);
        u64 took = mono_ns() - start;
        best.trip = took < best.trip ? took : best.trip;
        start = mono_ns();
        i64 child = sys0(SYS_fork);
        if (child == 0) {
            sys1(SYS_exit, 0);
        }
        sys4(SYS_wait4, child, 0, 0, 0);
        took = mono_ns() - start;
        best.fork = took < best.fork ? took : best.fork;
    }
    for (int i = 0; i < 2; i++) {
        sys1(SYS_close, to[i]);
        sys1(SYS_close, from[i]);
    }
    sys4(SYS_wait4, echo, 0, 0, 0);
    return best;
}

/* A wake and a fork cost what they do alone beside tasks that wait for
 * something else. */
static void test_cost_beside_idle_tasks(void) {
    struct wake_cost alone = wake_cost();
    int hold[2];
    char byte;
    sys1(SYS_pipe, hold);
    int started = 0;
    for (int i = 0; i < IDLE_TASKS; i++) {
        i64 idle = sys0(SYS_fork);
        if (idle == 0) {
            sys1(SYS_close, hold[1]);
            sys3(SYS_read, hold[0], &byte, 1);
            sys1(SYS_exit, 0);
        }
        started += idle > 0;
    }
    check("the idle tasks start", started == IDLE_TASKS, started);
    struct wake_cost beside = wake_cost();
    check("a wake costs the same beside idle tasks", beside.trip < COST_RATIO * alone.trip,
          (i64)(beside.trip / alone.trip));
    check("a fork costs the same beside idle tasks", beside.fork < COST_RATIO * alone.fork,
          (i64)(beside.fork / alone.fork));
    sys1(SYS_close, hold[0]);
    sys1(SYS_close, hold[1]);
    for (int i = 0; i < started; i++) {
        sys4(SYS_wait4, -1, 0, 0, 0);
    }
}

#define SYS_getpgrp 111
#define SYS_sched_yield 24
#define CLONE_PARENT 0x8000
#define CLONE_CHILD_SETTID_F 0x1000000
#define PR_SET_CHILD_SUBREAPER 36
#define PR_GET_CHILD_SUBREAPER 37
#define SIGCHLD_EXIT 17

static int tid_word;

/* A clone of a process with `flags`: 0 in the child, as fork. */
static i64 clone_process(u64 flags) {
    return sys5(SYS_clone, flags | SIGCHLD_EXIT, 0, 0, &tid_word, 0);
}

/* A child that starts a new session and waits to be killed. */
static i64 session_child(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys0(SYS_setsid);
        for (;;) {
            sys0(SYS_pause);
        }
    }
    while (sys1(SYS_getpgid, child) != child) {
        sys0(SYS_sched_yield);
    }
    return child;
}

/* Process relations as LTP's setpgid02/03, clone08, waitpid04 and
   prctl03 check them. */
static void test_process_relations(void) {
    i64 other = session_child();
    i64 r = sys2(SYS_setpgid, other, sys0(SYS_getpgrp));
    check("setpgid of a child in another session", r == -EPERM, r);
    r = sys2(SYS_setpgid, 0, other);
    check("setpgid into another session's group", r == -EPERM, r);
    sys2(SYS_kill, other, 9);
    status_of(other);
    r = sys2(SYS_setpgid, 0, 4194304);
    check("setpgid into a group that does not exist", r == -EPERM, r);
    r = sys2(SYS_setpgid, 1, 0);
    check("setpgid of neither itself nor a child", sys0(SYS_getpid) == 1 || r == -ESRCH, r);

    i64 middle = sys0(SYS_fork);
    if (middle == 0) {
        i64 sibling = clone_process(CLONE_PARENT);
        if (sibling == 0) {
            sys1(SYS_exit, 0);
        }
        sys1(SYS_exit, sibling > 0 ? 0 : 1);
    }
    int middle_status = status_of(middle);
    int sibling_status = 1;
    i64 sibling = sys4(SYS_wait4, -1, &sibling_status, 0, 0);
    check("CLONE_PARENT gives the caller's parent a child",
          middle_status == 0 && sibling > 0 && sibling_status == 0, sibling);

    tid_word = 0;
    i64 child = clone_process(CLONE_CHILD_SETTID_F);
    if (child == 0) {
        sys1(SYS_exit, tid_word == sys0(SYS_getpid) ? 0 : 1);
    }
    int settid = status_of(child);
    check("CLONE_CHILD_SETTID alone", child > 0 && settid == 0, child);

    r = sys4(SYS_wait4, -1, 0, -1, 0);
    check("wait4 with unknown options", r == -EINVAL, r);
    r = sys4(SYS_wait4, -2147483648L, 0, 0, 0);
    check("wait4 of INT_MIN", r == -ESRCH, r);

    sys2(SYS_prctl, PR_SET_CHILD_SUBREAPER, 1);
    child = sys0(SYS_fork);
    if (child == 0) {
        int flag = 1;
        sys2(SYS_prctl, PR_GET_CHILD_SUBREAPER, &flag);
        sys1(SYS_exit, flag);
    }
    int inherited = status_of(child);
    sys2(SYS_prctl, PR_SET_CHILD_SUBREAPER, 0);
    check("a fork's child is no subreaper", inherited == 0, inherited);
}

#define FUTEX_WAKE_OP_K 1
#define FUTEX_CMP_REQUEUE_K 4
#define FUTEX_PRIVATE_K 128

/* Futex argument checks as LTP's futex_cmp_requeue02/03 and futex_wake05
   make them: a shared futex's word must be readable, any word aligned,
   and a requeue's counts not negative. */
/* --- PROT_EXEC: a fetch from a page without it is SIGSEGV at that page. */

#define PROT_EXEC_K 4
#define PROT_RX (PROT_READ | PROT_EXEC_K)
#define PROT_RWX (PROT_RW | PROT_EXEC_K)
#define SEGV_ACCERR_K 2
#define BUS_ADRERR_K 2
#define RAN 42
/* Open to read and write, made or emptied. */
#define OPEN_FRESH 0x242
/* Byte offsets in ucontext_t of the saved rax and rip. */
#define UC_RAX 144
#define UC_RIP 168

/* mov $42, %eax; ret */
static const unsigned char run_code[6] = {0xb8, RAN, 0, 0, 0, 0xc3};

static volatile int fault_sig, fault_code;
static volatile u64 fault_at, fault_rip;
u64 fetch_sp;

/* Return into `at`, and give the eax it returns, or -1 when it faults. */
i64 return_into(const void *at);
void fetch_out(void);
__asm__(".text\n.globl return_into\nreturn_into:\n"
        " push %rbx\n push %rbp\n push %r12\n push %r13\n push %r14\n push %r15\n"
        " mov %rsp, fetch_sp(%rip)\n"
        " call 1f\n jmp fetch_out\n"
        "1: push %rdi\n ret\n"
        ".globl fetch_out\nfetch_out:\n mov fetch_sp(%rip), %rsp\n"
        " pop %r15\n pop %r14\n pop %r13\n pop %r12\n pop %rbp\n pop %rbx\n"
        " cltq\n ret\n");

static void on_fetch_fault(int sig, void *info, void *uc) {
    char *saved = (char *)uc;
    fault_sig = sig;
    fault_code = ((int *)info)[2];
    fault_at = ((u64 *)info)[2];
    fault_rip = *(u64 *)(saved + UC_RIP);
    *(u64 *)(saved + UC_RAX) = (u64)-1;
    *(u64 *)(saved + UC_RIP) = (u64)fetch_out;
}

static int runs(const void *at) {
    fault_sig = 0;
    return return_into(at) == RAN && fault_sig == 0;
}

/* Whether returning into `at` is `sig` with `code`, raised at `at` by the
   instruction there. */
static int fetch_faults(const void *at, int sig, int code) {
    fault_sig = 0;
    return return_into(at) == -1 && fault_sig == sig && fault_code == code && fault_at == (u64)at
        && fault_rip == (u64)at;
}

static int no_exec(const void *at) {
    return fetch_faults(at, 11, SEGV_ACCERR_K);
}

static void put_code(char *at) {
    for (u64 i = 0; i < sizeof run_code; i++) {
        at[i] = (char)run_code[i];
    }
}

/* The signal a forked child that stores to `p` dies of, 0 when it exits. */
static i64 store_dies_of(volatile char *p) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        set_default(11);
        *p = 1;
        sys1(SYS_exit, 0);
    }
    return status_of(child) & 0x7f;
}

static void test_no_exec_maps(void) {
    char *map = anon(1, PROT_RW, 0);
    put_code(map);
    check("a return into a read-write page is SIGSEGV there", no_exec(map), fault_sig);
    i64 r = sys3(SYS_mprotect, map, PAGE, PROT_RX);
    check("the page runs after mprotect allows it", r == 0 && runs(map), fault_sig);
    r = sys3(SYS_mprotect, map, PAGE, PROT_RW);
    check("and not after mprotect takes it back", r == 0 && no_exec(map), fault_sig);
    sys3(SYS_mprotect, map, PAGE, PROT_READ);
    check("a read-only page does not run", no_exec(map), fault_sig);
    sys3(SYS_mprotect, map, PAGE, PROT_NONE);
    check("nor one with no access", no_exec(map), fault_sig);
    sys2(SYS_munmap, map, PAGE);

    map = anon(1, PROT_NONE, 0);
    check("nor one with no access and no memory yet", no_exec(map), fault_code);
    sys2(SYS_munmap, map, PAGE);
    check("a fetch where nothing is mapped", fetch_faults(map, 11, 1), fault_code);

    map = anon(2, PROT_RWX, 0);
    put_code(map);
    check("a page mapped executable runs", runs(map), fault_sig);
    char *moved = remap(map, 1, 3, MREMAP_MAYMOVE, 0);
    check("and runs where mremap moves it", mapped(moved) && runs(moved), fault_sig);
    put_code(moved + 2 * PAGE);
    check("as does the space it grew by", runs(moved + 2 * PAGE), fault_sig);
    sys2(SYS_munmap, moved, 3 * PAGE);
    sys2(SYS_munmap, map, 2 * PAGE);

    map = anon(1, PROT_RW, 0);
    check("a page's first touch by a fetch", no_exec(map), fault_sig);
    sys2(SYS_munmap, map, PAGE);
}

/* Linux keeps tens of thousands of protections, lxk a few hundred: past its
   last, a mapping that is to run is refused, never made unable to. */
static void test_no_exec_table(void) {
    enum { PAIRS = 300 };
    char *map = anon(2 * PAIRS, PROT_RW, 0);
    for (int i = 0; i < PAIRS; i++) {
        sys3(SYS_mprotect, map + 2 * i * PAGE, PAGE, PROT_READ);
    }
    char *code = anon(1, PROT_RWX, 0);
    if (mapped(code)) {
        put_code(code);
    }
    check("past many protections code runs, or mmap is ENOMEM",
          code == (char *)-ENOMEM || (mapped(code) && runs(code)), (i64)code);
    sys2(SYS_munmap, map, 2 * PAIRS * PAGE);
    if (mapped(code)) {
        sys2(SYS_munmap, code, PAGE);
    }
}

/* The child's exit status: which of the pages went wrong. */
static int forked_fetches(char *data, char *code) {
    int wrong = 0;
    wrong |= no_exec(data) ? 0 : 1;
    wrong |= runs(code) ? 0 : 2;
    put_code(data);
    put_code(code);
    wrong |= no_exec(data) ? 0 : 4;
    wrong |= runs(code) ? 0 : 8;
    return wrong;
}

static void test_no_exec_fork(void) {
    char *data = anon(1, PROT_RW, 0);
    char *code = anon(1, PROT_RWX, 0);
    put_code(data);
    put_code(code);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, forked_fetches(data, code));
    }
    int status = status_of(child);
    check("a fork's child keeps each page's access, and its copies do", status == 0, status);
    int wrong = forked_fetches(data, code);
    check("so does the parent", wrong == 0, wrong);
    sys2(SYS_munmap, data, PAGE);
    sys2(SYS_munmap, code, PAGE);
}

static char kept_data[64] = {1};
static char kept_bss[64];

static void test_no_exec_image(void) {
    char on_stack[16];
    put_code(on_stack);
    check("the stack does not run", no_exec(on_stack), fault_sig);
    put_code(kept_data);
    check("nor the program's data", no_exec(kept_data), fault_sig);
    put_code(kept_bss);
    check("nor its bss", no_exec(kept_bss), fault_sig);
    check("nor its constants", no_exec(run_code), fault_sig);
    i64 end = sys1(SYS_brk, 0);
    i64 grown = sys1(SYS_brk, end + 2 * PAGE);
    char *heap = (char *)((end + PAGE - 1) & -PAGE);
    put_code(heap);
    check("nor the heap", grown == end + 2 * PAGE && no_exec(heap), fault_sig);
    sys1(SYS_brk, end);
    i64 sig = store_dies_of((volatile char *)(u64)return_into);
    check("a store to the program's code is SIGSEGV", sig == 11, sig);
}

static void test_no_exec_file(void) {
    const char *path = "/tmp/c6noexec";
    i64 fd = sys3(SYS_open, path, OPEN_FRESH, 0644);
    sys3(SYS_write, fd, run_code, sizeof run_code);
    for (int shared = 0; shared < 2; shared++) {
        i64 flags = shared ? MAP_SHARED : MAP_PRIVATE;
        char *map = (char *)sys6(SYS_mmap, 0, 2 * PAGE, PROT_READ, flags, fd, 0);
        check(shared ? "a shared file page mapped to read" : "a private file page mapped to read",
              mapped(map) && no_exec(map), fault_sig);
        check("a fetch past the file's end is SIGBUS",
              fetch_faults(map + PAGE, SIGBUS, BUS_ADRERR_K), fault_sig);
        sys2(SYS_munmap, map, 2 * PAGE);
        map = (char *)sys6(SYS_mmap, 0, PAGE, PROT_RX, flags, fd, 0);
        check(shared ? "a shared file page mapped to run" : "a private file page mapped to run",
              mapped(map) && runs(map), fault_sig);
        sys2(SYS_munmap, map, PAGE);
    }
    sys1(SYS_close, fd);
    sys1(SYS_unlink, path);
}

/* Run a program that exits 7 from code it pushes 256 KiB down its stack, its
   PT_GNU_STACK with `flags`, or none when 0. Its wait status. */
static int stack_program(int flags) {
    static const unsigned char text[] = {
        0x48, 0x81, 0xec, 0, 0, 4, 0,                       /* sub $0x40000, %rsp */
        0x48, 0xb8, 0x6a, 7, 0x5f, 0x6a, 0x3c, 0x58, 0x0f, 5, /* mov $CODE, %rax */
        0x50, 0xff, 0xe4,                                   /* push %rax; jmp *%rsp */
    };
    const char *path = "/tmp/c6stack";
    static unsigned char elf[4096];
    put(elf, 0x464c457f, 4);
    put(elf + 4, 0x010102, 3);
    put(elf + 16, 2, 2);            /* ET_EXEC */
    put(elf + 18, 62, 2);
    put(elf + 20, 1, 4);
    put(elf + 24, 0x500100, 8);
    put(elf + 32, 64, 8);
    put(elf + 52, 64, 2);
    put(elf + 54, 56, 2);
    put(elf + 56, flags != 0 ? 2 : 1, 2);
    put(elf + 64, 1, 4);            /* PT_LOAD, to read and run */
    put(elf + 68, 5, 4);
    put(elf + 72, 0, 8);
    put(elf + 80, 0x500000, 8);
    put(elf + 88, 0x500000, 8);
    put(elf + 96, sizeof elf, 8);
    put(elf + 104, sizeof elf, 8);
    put(elf + 112, 4096, 8);
    put(elf + 120, 0x6474e551, 4);  /* PT_GNU_STACK */
    put(elf + 124, (u64)flags, 4);
    for (u64 i = 0; i < sizeof text; i++) {
        elf[256 + i] = text[i];
    }
    i64 fd = sys3(SYS_open, path, OPEN_FRESH, 0755);
    sys3(SYS_write, fd, elf, sizeof elf);
    sys1(SYS_close, fd);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        const char *argv[] = {path, 0};
        const char *envp[] = {0};
        sys3(SYS_execve, path, argv, envp);
        sys1(SYS_exit, 99);
    }
    int status = status_of(child);
    sys1(SYS_unlink, path);
    return status;
}

static void test_no_exec_stack(void) {
    int status = stack_program(PROT_RWX);
    check("a program that asks for it runs code on its stack", status == 7 << 8, status);
    status = stack_program(6);
    check("one that asks not to does not", (status & 0x7f) == 11, status);
    status = stack_program(0);
    check("nor one that does not say", (status & 0x7f) == 11, status);
}

static void test_no_exec(void) {
    for (int sig = SIGBUS; sig <= 11; sig += 11 - SIGBUS) {
        set_handler(sig, (u64)on_fetch_fault, SA_SIGINFO);
    }
    test_no_exec_maps();
    test_no_exec_table();
    test_no_exec_fork();
    test_no_exec_image();
    test_no_exec_file();
    set_default(SIGBUS);
    set_default(11);
    test_no_exec_stack();
}

static void test_futex_arguments(void) {
    static int words[2];
    char *gone = (char *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_PRIVATE | MAP_ANON, -1, 0);
    sys2(SYS_munmap, gone, 4096);
    char *none = (char *)sys6(SYS_mmap, 0, 4096, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    i64 r = sys6(SYS_futex, (i64)gone, FUTEX_WAKE_OP_K, 1, 0, 0, 0);
    check("FUTEX_WAKE of an unmapped shared word", r == -EFAULT, r);
    r = sys6(SYS_futex, (i64)none, FUTEX_WAKE_OP_K, 1, 0, 0, 0);
    check("FUTEX_WAKE of a PROT_NONE shared word", r == -EFAULT, r);
    r = sys6(SYS_futex, (i64)gone, FUTEX_WAKE_OP_K | FUTEX_PRIVATE_K, 1, 0, 0, 0);
    check("a private FUTEX_WAKE reads no word", r == 0, r);
    r = sys6(SYS_futex, (i64)words + 1, FUTEX_WAKE_OP_K | FUTEX_PRIVATE_K, 1, 0, 0, 0);
    check("FUTEX_WAKE of an unaligned word", r == -EINVAL, r);
    r = sys6(SYS_futex, (i64)&words[0], FUTEX_CMP_REQUEUE_K, 1, -1, (i64)&words[1], 0);
    check("FUTEX_CMP_REQUEUE of a negative count", r == -EINVAL, r);
    r = sys6(SYS_futex, (i64)&words[0], FUTEX_CMP_REQUEUE_K, 1, 1, (i64)gone, 0);
    check("FUTEX_CMP_REQUEUE onto an unmapped word", r == -EFAULT, r);
    r = sys6(SYS_futex, (i64)&words[0], FUTEX_CMP_REQUEUE_K, 1, 1, (i64)&words[1], 1);
    check("FUTEX_CMP_REQUEUE of a changed word", r == -EAGAIN, r);
    sys2(SYS_munmap, none, 4096);
}

#define PR_SET_NAME_K 15
#define PR_GET_NAME_K 16

/* Whether the file at `path` reads as `want`, all of it. */
static int reads_as(const char *path, const char *want) {
    i64 n = slurp(path);
    if (n < 0 || (u64)n != len(want)) {
        return 0;
    }
    for (i64 i = 0; i < n; i++) {
        if (buf[i] != want[i]) {
            return 0;
        }
    }
    return 1;
}

/* The /proc files LTP's prctl05, wait403, waitid10 and sysinfo01 read, and
   a process that stops itself (waitid07, waitid08). */
static void test_proc_files(void) {
    check("/proc/sys/kernel/tainted", reads_as("/proc/sys/kernel/tainted", "0\n"), 0);
    check("/proc/sys/kernel/core_pattern", reads_as("/proc/sys/kernel/core_pattern", "core\n"), 0);
    i64 n = slurp("/proc/sys/kernel/hostname");
    check("/proc/sys/kernel/hostname", n > 1 && buf[n - 1] == '\n', n);
    n = slurp("/proc/loadavg");
    check("/proc/loadavg", n > 0 && has(buf, n, "/") && buf[n - 1] == '\n', n);
    char saved[16] = {0};
    sys2(SYS_prctl, PR_GET_NAME_K, saved);
    sys2(SYS_prctl, PR_SET_NAME_K, "c6comm");
    check("/proc/self/comm", reads_as("/proc/self/comm", "c6comm\n"), 0);
    char path[64] = "/proc/self/task/";
    char digits[24];
    int d = 0;
    u64 tid = (u64)sys0(SYS_gettid);
    do {
        digits[d++] = (char)('0' + tid % 10);
        tid /= 10;
    } while (tid != 0);
    int at = (int)len(path);
    while (d > 0) {
        path[at++] = digits[--d];
    }
    const char *tail = "/comm";
    for (int i = 0; tail[i] != 0; i++) {
        path[at++] = tail[i];
    }
    path[at] = 0;
    check("/proc/self/task/<tid>/comm", reads_as(path, "c6comm\n"), 0);
    sys2(SYS_prctl, PR_SET_NAME_K, saved);

    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 r = sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
        sys1(SYS_exit, r == 0 ? 0 : 1);
    }
    int status = 0;
    sys4(SYS_wait4, child, &status, WUNTRACED, 0);
    sys2(SYS_kill, child, SIGCONT);
    int ended = status_of(child);
    check("kill of itself with SIGSTOP returns 0", (status & 0xff) == 0x7f && ended == 0, ended);
}

#define SYS_times_K 100
#define SPIN_LIMIT 2000000000L

/* User and system time as LTP's times03 and clock_gettime01 read them:
   calls count as system time, a busy loop as user time, and
   /proc/self/stat's utime moves with them. */
static void test_cpu_time(void) {
    i64 tms[4] = {0, 0, 0, 0};
    for (i64 i = 0; i < SPIN_LIMIT && tms[1] == 0; i++) {
        sys0(SYS_getpid);
        if (i % 1000 == 0) {
            sys1(SYS_times_K, tms);
        }
    }
    check("calls count as system time", tms[1] > 0, tms[1]);
    volatile u64 sink = 0;
    for (i64 i = 0; i < SPIN_LIMIT && tms[0] == 0; i++) {
        sink += (u64)i;
        if (i % 1000000 == 0) {
            sys1(SYS_times_K, tms);
        }
    }
    check("a busy loop counts as user time", tms[0] > 0, tms[0]);
    i64 n = slurp("/proc/self/stat");
    int field = 1;
    i64 utime = 0;
    for (i64 i = 0; i < n; i++) {
        if (buf[i] == ')') {
            field = 2;
        } else if (buf[i] == ' ' && field >= 2) {
            field++;
        } else if (field == 14 && buf[i] >= '0' && buf[i] <= '9') {
            utime = utime * 10 + (buf[i] - '0');
        }
    }
    check("/proc/self/stat utime", utime > 0, utime);
}

#define SYS_membarrier_K 324
#define SYS_clock_getres_K 229
#define SYS_sched_setaffinity_K 203
#define SYS_setresuid_K 117
#define MEMBARRIER_CMD_GLOBAL_K 1
#define PR_SET_TIMERSLACK_K 29
#define PR_GET_TIMERSLACK_K 30
#define ARCH_GET_CPUID_K 0x1011
#define ARCH_SET_CPUID_K 0x1012
#define CLOCK_REALTIME_ALARM_K 8
#define CLOCK_BOOTTIME_ALARM_K 9
#define NGROUPS_MAX_K 65536

/* A child that drops only its effective uid to nobody and asks to move
   its root parent's CPUs: its exit status is the call's errno. */
static int foreign_affinity(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys3(SYS_setresuid_K, -1, 65534, -1);
        u64 mask = 1;
        i64 r = sys3(SYS_sched_setaffinity_K, sys0(SYS_getppid), 8, &mask);
        sys1(SYS_exit, r < 0 ? -r : 0);
    }
    return status_of(child) >> 8;
}

/* The calls LTP's membarrier01, prctl08, arch_prctl01, clock_getres01,
   setgroups03 and sched_setaffinity01 check. */
static void test_misc_calls(void) {
    i64 r = sys2(SYS_membarrier_K, 0, 0);
    check("membarrier QUERY has GLOBAL", r > 0 && (r & MEMBARRIER_CMD_GLOBAL_K) != 0, r);
    r = sys2(SYS_membarrier_K, MEMBARRIER_CMD_GLOBAL_K, 0);
    check("membarrier GLOBAL", r == 0, r);

    i64 before = sys1(SYS_prctl, PR_GET_TIMERSLACK_K);
    sys2(SYS_prctl, PR_SET_TIMERSLACK_K, 70000);
    r = sys1(SYS_prctl, PR_GET_TIMERSLACK_K);
    i64 n = slurp("/proc/self/timerslack_ns");
    check("PR_SET_TIMERSLACK and timerslack_ns",
          before == 50000 && r == 70000 && n == 6 && has(buf, n, "70000\n"), r);
    sys2(SYS_prctl, PR_SET_TIMERSLACK_K, 0);
    r = sys1(SYS_prctl, PR_GET_TIMERSLACK_K);
    check("PR_SET_TIMERSLACK 0 restores the default", r == 50000, r);

    r = sys2(SYS_arch_prctl, ARCH_GET_CPUID_K, 0);
    check("ARCH_GET_CPUID", r == 1, r);
    r = sys2(SYS_arch_prctl, ARCH_SET_CPUID_K, 0);
    check("ARCH_SET_CPUID without CPUID faulting", r == -ENODEV, r);

    struct timespec64 res = {0, 0};
    r = sys2(SYS_clock_getres_K, CLOCK_REALTIME_ALARM_K, &res);
    i64 r2 = sys2(SYS_clock_getres_K, CLOCK_BOOTTIME_ALARM_K, &res);
    check("clock_getres of the alarm clocks", r == 0 && r2 == 0 && res.nsec > 0, r);

    u32 few[2] = {0, 0};
    i64 uid = sys0(SYS_getuid);
    r = sys2(SYS_setgroups, NGROUPS_MAX_K, few);
    check("setgroups of NGROUPS_MAX from a short list", uid == 0 ? r == -EFAULT : r == -EPERM, r);
    int refused = uid == 0 ? foreign_affinity() : EPERM;
    check("sched_setaffinity of another's task", refused == EPERM, refused);
}

#define SYS_capget_K 125
#define SYS_capset_K 126
#define CAP_V3 0x20080522u
#define CAP_SYS_ADMIN_K 21
#define PR_CAPBSET_READ_K 23
#define PR_SET_SECCOMP_K 22
#define PR_CAP_AMBIENT_K 47
#define PR_CAP_AMBIENT_CLEAR_ALL_K 4
#define SECCOMP_MODE_FILTER_K 2

struct cap_header { u32 version; int pid; };
struct cap_data { u32 effective, permitted, inheritable; };

/* A root child that drops CAP_SYS_ADMIN from its effective set, as LTP's
   prctl02 does, then asks for a seccomp filter: EACCES, its exit status
   (0 when right). */
static int seccomp_without_admin(void) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct cap_header hdr = {CAP_V3, 0};
        struct cap_data data[2];
        sys2(SYS_capget_K, &hdr, data);
        data[0].effective &= ~(1u << CAP_SYS_ADMIN_K);
        if (sys2(SYS_capset_K, &hdr, data) != 0) {
            sys1(SYS_exit, 1);
        }
        u64 prog[2] = {1, (u64)prog};
        i64 r = sys3(SYS_prctl, PR_SET_SECCOMP_K, SECCOMP_MODE_FILTER_K, prog);
        sys1(SYS_exit, r == -EACCES ? 0 : 2);
    }
    return status_of(child) >> 8;
}

/* capget, capset and the capability prctls (LTP's prctl02, prctl07). */
static void test_capabilities(void) {
    i64 uid = sys0(SYS_getuid);
    struct cap_header hdr = {0, 0};
    i64 r = sys2(SYS_capget_K, &hdr, 0);
    check("capget names its version", r == 0 && hdr.version == CAP_V3, (i64)hdr.version);
    struct cap_data data[2] = {{0, 0, 0}, {0, 0, 0}};
    r = sys2(SYS_capget_K, &hdr, data);
    int admin = (data[0].effective >> CAP_SYS_ADMIN_K) & 1;
    check("capget", r == 0 && admin == (uid == 0), r);
    r = sys2(SYS_prctl, PR_CAPBSET_READ_K, CAP_SYS_ADMIN_K);
    check("PR_CAPBSET_READ", r == 1, r);
    r = sys2(SYS_prctl, PR_CAP_AMBIENT_K, PR_CAP_AMBIENT_CLEAR_ALL_K);
    check("PR_CAP_AMBIENT_CLEAR_ALL", r == 0, r);
    i64 n = slurp("/proc/self/status");
    check("/proc/self/status has CapAmb", n > 0 && has(buf, n, "\nCapAmb:\t0000000000000000\n"), n);
    r = sys3(SYS_prctl, PR_SET_SECCOMP_K, SECCOMP_MODE_FILTER_K, 8);
    check("PR_SET_SECCOMP of a bad fprog", r == -EFAULT, r);
    int refused = uid == 0 ? seccomp_without_admin() : 0;
    check("PR_SET_SECCOMP without CAP_SYS_ADMIN", refused == 0, refused);
}

#define PR_GET_TSC_K 25
#define PR_SET_TSC_K 26
#define SIGSEGV_K 11

/* A child in PR_SET_TSC mode `mode` that reads the TSC twice: its wait
   status. */
static int tsc_child(int mode) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        if (sys2(SYS_prctl, PR_SET_TSC_K, mode) != 0) {
            sys1(SYS_exit, 3);
        }
        int got = 0;
        sys2(SYS_prctl, PR_GET_TSC_K, &got);
        if (got != mode) {
            sys1(SYS_exit, 4);
        }
        u32 lo, hi;
        __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
        __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
        sys1(SYS_exit, 0);
    }
    return status_of(child);
}

/* LTP's prctl10: PR_TSC_SIGSEGV makes RDTSC kill the task. */
static void test_tsc_mode(void) {
    int allowed = tsc_child(1);
    check("PR_TSC_ENABLE reads the TSC", allowed == 0, allowed);
    int faulted = tsc_child(2);
    check("PR_TSC_SIGSEGV kills on RDTSC", (faulted & 0x7f) == SIGSEGV_K, faulted);
}

#define SYS_futex_waitv_K 449
#define FUTEX_32_K 2

struct futex_waitv_k { u64 val; u64 uaddr; u32 flags; u32 reserved; };

/* LTP's futex_waitv01/02: a value that changed is EAGAIN, and a child
   waiting on two shared words returns the index of the one woken. */
static void test_futex_waitv(void) {
    static int word;
    struct futex_waitv_k one = {1, (u64)&word, FUTEX_32_K | FUTEX_PRIVATE_K, 0};
    i64 r = sys5(SYS_futex_waitv_K, &one, 1, 0, 0, 0);
    check("futex_waitv of a changed word", r == -EAGAIN, r);
    one.flags = FUTEX_PRIVATE_K;
    r = sys5(SYS_futex_waitv_K, &one, 1, 0, 0, 0);
    check("futex_waitv without FUTEX_32", r == -EINVAL, r);
    r = sys5(SYS_futex_waitv_K, &one, 129, 0, 0, 0);
    check("futex_waitv of 129 words", r == -EINVAL, r);

    int *words = (int *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED | MAP_ANON, -1, 0);
    words[0] = 0;
    words[1] = 0;
    words[2] = 0;
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        struct futex_waitv_k two[2] = {
            {0, (u64)&words[0], FUTEX_32_K, 0},
            {0, (u64)&words[1], FUTEX_32_K, 0},
        };
        words[2] = 1;
        i64 woke = sys5(SYS_futex_waitv_K, two, 2, 0, 0, 0);
        sys1(SYS_exit, woke == 1 ? 0 : 10 + (int)(woke & 0x7f));
    }
    while (words[2] == 0) {
        sys0(SYS_sched_yield);
    }
    i64 woken = 0;
    for (int tries = 0; tries < 1000 && woken == 0; tries++) {
        woken = sys6(SYS_futex, (i64)&words[1], FUTEX_WAKE_OP_K, 1, 0, 0, 0);
        if (woken == 0) {
            sys0(SYS_sched_yield);
        }
    }
    int status = status_of(child);
    check("futex_waitv returns the word woken", woken == 1 && status == 0, status);
    sys2(SYS_munmap, words, 4096);
}

#define O_RDWR_CREAT_TRUNC 01102

/* LTP's futex_wake05: a shared mapping of a host file truncated under it
   faults past the new end, SIGBUS for a touch and EFAULT for a futex. */
static void test_truncated_mapping(void) {
    const char *path = "/tmp/c6-truncated";
    i64 fd = sys3(SYS_open, path, O_RDWR_CREAT_TRUNC, 0644);
    sys2(SYS_ftruncate, fd, 4096);
    char *map = (char *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED, fd, 0);
    map[0] = 1;
    sys2(SYS_ftruncate, fd, 0);
    i64 r = sys6(SYS_futex, (i64)map, FUTEX_WAKE_OP_K, 1, 0, 0, 0);
    check("FUTEX_WAKE of a truncated file's page", r == -EFAULT, r);
    i64 died = touch_dies_of(map);
    check("a truncated file's page is SIGBUS", died == SIGBUS, died);
    sys2(SYS_munmap, map, 4096);

    /* A PROT_NONE page truncated away faults once it is readable again. */
    sys2(SYS_ftruncate, fd, 4096);
    map = (char *)sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_SHARED, fd, 0);
    sys3(SYS_mprotect, map, 4096, PROT_NONE);
    sys2(SYS_ftruncate, fd, 0);
    sys3(SYS_mprotect, map, 4096, PROT_READ);
    died = touch_dies_of(map);
    check("a truncated PROT_NONE page is SIGBUS once readable", died == SIGBUS, died);
    sys2(SYS_munmap, map, 4096);

    /* What a truncate cut is gone: a write-back at munmap does not bring
       it back, nor does a new mapping of the regrown file. */
    sys2(SYS_ftruncate, fd, 4096);
    map = (char *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED, fd, 0);
    map[100] = 'x';
    sys2(SYS_ftruncate, fd, 0);
    sys2(SYS_munmap, map, 4096);
    sys2(SYS_ftruncate, fd, 4096);
    char back = 1;
    sys4(SYS_pread64, fd, &back, 1, 100);
    map = (char *)sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_SHARED, fd, 0);
    check("a truncate's cut bytes stay gone", back == 0 && map[100] == 0, back);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, path);
}

#define CLONE_VM_K 0x100
#define CLONE_PARENT_SETTID_K 0x100000

static char vm_stack[16384] __attribute__((aligned(16)));
static volatile int vm_word;

/* clone(`flags`) onto `stack_top`: the child calls `fn`, which does not
   return, on its own stack. */
static i64 clone_on_stack(u64 flags, void *stack_top, void *ptid, void (*fn)(void)) {
    i64 ret;
    register i64 r10 __asm__("r10") = 0;
    register i64 r8 __asm__("r8") = 0;
    __asm__ __volatile__(
        "syscall\n\t"
        "test %%rax, %%rax\n\t"
        "jnz 1f\n\t"
        "call *%%rbx\n\t"
        "mov $60, %%eax\n\t"
        "xor %%edi, %%edi\n\t"
        "syscall\n\t"
        "1:\n\t"
        : "=a"(ret)
        : "a"(SYS_clone), "D"(flags), "S"(stack_top), "d"(ptid), "r"(r10), "r"(r8), "b"(fn)
        : "rcx", "r11", "memory");
    return ret;
}

static void vm_child_store(void) {
    vm_word = 42;
    sys1(SYS_exit, 0);
}

static void vm_child_exec(void) {
    char *argv[] = {"c6test", "kept-byte", 0};
    char *envp[] = {0};
    sys3(SYS_execve, "/proc/self/exe", argv, envp);
    sys1(SYS_exit, 9);
}

/* LTP's clone08: CLONE_VM without CLONE_VFORK, a process that shares its
   parent's memory while both run; an exec gives it memory of its own and
   leaves the parent's be. */
static void test_clone_vm(void) {
    vm_word = 0;
    int ptid = 0;
    i64 child = clone_on_stack(CLONE_VM_K | CLONE_PARENT_SETTID_K | SIGCHLD_EXIT,
                               vm_stack + sizeof(vm_stack), &ptid, vm_child_store);
    int status = status_of(child);
    check("CLONE_VM shares the parent's memory",
          child > 0 && status == 0 && vm_word == 42 && ptid == child, status);
    child = clone_on_stack(CLONE_VM_K | SIGCHLD_EXIT, vm_stack + sizeof(vm_stack), 0,
                           vm_child_exec);
    status = status_of(child);
    /* kept-byte exits with kept_page's first byte as built: 1. */
    check("a CLONE_VM child's exec leaves the parent's memory", status == (1 << 8) && vm_word == 42,
          status);
}

#define SYS_sysinfo_K 99
#define VM_ROUNDS 16
/* What a leak of an address space's tables would show in 16 rounds. */
#define VM_LEAK_BYTES 262144

static volatile int *vm_report;
static volatile int vm_canary;

static u64 free_ram(void) {
    u64 info[14];
    sys1(SYS_sysinfo_K, info);
    return info[5];
}

static void vm_child_checks_after(void) {
    while (vm_report[0] == 0) {
        sys0(SYS_sched_yield);
    }
    vm_report[1] = vm_canary == 7 ? 1 : 2;
    sys1(SYS_exit, 0);
}

static void vm_child_execs_after(void) {
    while (vm_report[0] == 0) {
        sys0(SYS_sched_yield);
    }
    vm_child_exec();
}

static void vm_child_quits(void) {
    sys1(SYS_exit, 0);
}

/* A process that starts a CLONE_VM child running `fn`, posts its pid in
   vm_report[2], then exits. */
static i64 vm_parent_of(void (*fn)(void)) {
    i64 parent = sys0(SYS_fork);
    if (parent == 0) {
        vm_report[2] = (int)clone_on_stack(CLONE_VM_K | SIGCHLD_EXIT, vm_stack + sizeof(vm_stack),
                                           0, fn);
        sys1(SYS_exit, 0);
    }
    return parent;
}

/* Reap orphan `pid` when it came to this process, as it does to a
   subreaper or to init, which c6test is in its island. */
static void reap_orphan(i64 pid) {
    int status = 0;
    sys4(SYS_wait4, pid, &status, 0, 0);
}

/* The free memory a CLONE_VM child that outlives its parent costs over
   VM_ROUNDS, after one round to warm the caches: the child execs once its
   parent is reaped, or with `zombie` exits at once and is reaped after
   other forks may have taken its parent's slot. */
static i64 vm_orphan_cost(int zombie) {
    u64 before = 0;
    for (int round = 0; round <= VM_ROUNDS; round++) {
        if (round == 1) {
            before = free_ram();
        }
        vm_report[0] = 0;
        i64 parent = vm_parent_of(zombie ? vm_child_quits : vm_child_execs_after);
        status_of(parent);
        if (zombie) {
            for (int f = 0; f < 3; f++) {
                i64 other = sys0(SYS_fork);
                if (other == 0) {
                    sys1(SYS_exit, 0);
                }
                status_of(other);
            }
        }
        vm_report[0] = 1;
        reap_orphan(vm_report[2]);
    }
    return (i64)before - (i64)free_ram();
}

/* Car 12's three ways to lose or leak a shared address space. */
static void test_clone_vm_lifetimes(void) {
    vm_report = (int *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED | MAP_ANON, -1, 0);
    vm_report[0] = 0;
    vm_report[1] = 0;
    vm_report[2] = 0;
    vm_canary = 7;
    i64 parent = sys0(SYS_fork);
    if (parent == 0) {
        vm_report[2] = (int)clone_on_stack(CLONE_VM_K | SIGCHLD_EXIT,
                                           vm_stack + sizeof(vm_stack), 0, vm_child_checks_after);
        vm_child_exec();
    }
    int status = status_of(parent);
    vm_report[0] = 1;
    for (int tries = 0; tries < 100000 && vm_report[1] == 0; tries++) {
        sys0(SYS_sched_yield);
    }
    reap_orphan(vm_report[2]);
    check("a parent's exec leaves its CLONE_VM child's memory",
          status == (1 << 8) && vm_report[1] == 1, vm_report[1]);

    sys2(SYS_prctl, PR_SET_CHILD_SUBREAPER, 1);
    i64 cost = vm_orphan_cost(0);
    check("a CLONE_VM child's exec after its parent frees the old memory",
          cost < VM_LEAK_BYTES, cost);
    cost = vm_orphan_cost(1);
    check("a reaped CLONE_VM zombie frees the old memory", cost < VM_LEAK_BYTES, cost);
    sys2(SYS_prctl, PR_SET_CHILD_SUBREAPER, 0);
    sys2(SYS_munmap, (void *)vm_report, 4096);
}

/* execve in a process of several threads (de_thread): the other threads
   end, and the caller goes on as the process, with its leader's pid. The
   exec'd image, `c6test alone [PID]`, exits with 0 when it is its process's
   one thread and its tid is its pid, and with PID, a CLONE_VM process
   sharing the old memory, still alive (it kills it); else 1, 2 or 3. It
   ends with exit_group, so a sibling that outlived the exec ends too. */
static int exec_alone(u64 *sp) {
    char **argv = (char **)(sp + 1);
    i64 n = slurp("/proc/self/status");
    if (n <= 0 || !has(buf, n, "Threads:\t1\n")) {
        return 1;
    }
    if (sys0(SYS_getpid) != sys0(SYS_gettid)) {
        return 2;
    }
    if (sp[0] > 2) {
        i64 sharer = 0;
        for (const char *d = argv[2]; *d != 0; d++) {
            sharer = sharer * 10 + (*d - '0');
        }
        if (sys2(SYS_kill, sharer, 0) != 0) {
            return 3;
        }
        sys2(SYS_kill, sharer, SIGKILL);
        status_of(sharer);
    }
    return 0;
}

static u64 exec_stack[2048] __attribute__((aligned(16)));
static volatile int exec_started;
static char exec_sharer[24];

static void exec_alone_now(void) {
    char *argv[] = {"c6test", "alone", exec_sharer[0] != 0 ? exec_sharer : 0, 0};
    char *envp[] = {0};
    sys3(SYS_execve, "/proc/self/exe", argv, envp);
    sys1(SYS_exit_group, 9);
}

static void exec_sibling_waits(void) {
    exec_started = 1;
    for (;;) {
        sys0(SYS_pause);
    }
}

static void exec_sibling_spins(void) {
    exec_started = 1;
    for (;;) {
        __asm__ __volatile__("" ::: "memory");
    }
}

static void exec_sibling_execs(void) {
    exec_alone_now();
}

static void exec_sharer_waits(void) {
    for (;;) {
        sys0(SYS_pause);
    }
}

/* A process that starts a thread running `sibling` and then: with
   `leader_execs`, execs `c6test alone` once the thread runs; else waits
   while the thread does, after starting a CLONE_VM process first when
   `sharer`. Its exit status. */
static int exec_in_threads(void (*sibling)(void), int leader_execs, int sharer) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        exec_started = 0;
        exec_sharer[0] = 0;
        if (sharer) {
            i64 pid = clone_on_stack(CLONE_VM_K | SIGCHLD_EXIT, vm_stack + sizeof(vm_stack), 0,
                                     exec_sharer_waits);
            int at = 0;
            char digits[24];
            do {
                digits[at++] = (char)('0' + pid % 10);
                pid /= 10;
            } while (pid > 0);
            for (int i = 0; i < at; i++) {
                exec_sharer[i] = digits[at - 1 - i];
            }
            exec_sharer[at] = 0;
        }
        start_thread(&exec_stack[2048], sibling);
        if (leader_execs) {
            while (exec_started == 0) {
                sys0(SYS_sched_yield);
            }
            exec_alone_now();
        }
        for (;;) {
            sys0(SYS_pause);
        }
    }
    return status_of(child);
}

/* The same on four vCPUs (`c6test exec-smp`, run by c6init with --cpus 4),
   where a sibling is in ring 3 on another vCPU or out in a host call when
   the exec comes: the exec waits until no vCPU keeps the old tables. */
#define EXEC_SIBLINGS 4
static u64 exec_stacks[EXEC_SIBLINGS + 1][2048] __attribute__((aligned(16)));
static volatile u64 exec_ticks[EXEC_SIBLINGS];
static volatile int exec_ready;
static volatile int exec_wanted;
static const char *exec_path;
static int exec_spins_left;

static int exec_take_index(void) {
    return __atomic_fetch_add(&exec_ready, 1, __ATOMIC_SEQ_CST);
}

static void exec_sibling_computes(void) {
    int me = exec_take_index();
    for (;;) {
        exec_ticks[me]++;
    }
}

static void exec_sibling_reads(void) {
    static char chunk[65536];
    int me = exec_take_index();
    i64 exe = sys2(SYS_open, "/proc/self/exe", 0);
    for (;;) {
        sys4(SYS_pread64, exe, chunk, sizeof(chunk), 0);
        exec_ticks[me]++;
    }
}

static void exec_sharer_computes(void) {
    for (;;) {
        __asm__ __volatile__("" ::: "memory");
    }
}

/* Every sibling that computes has moved on since `before`. */
static int exec_all_ticking(u64 *before, int n) {
    for (int i = 0; i < n; i++) {
        if (exec_ticks[i] == before[i]) {
            return 0;
        }
    }
    return 1;
}

/* Exec exec_path once every sibling runs. One that fails (it is meant to)
   ends the process with 0 when the exec gave `exec_wanted` and every
   sibling still runs, else 5 or 6. */
static void exec_when_ready(int siblings) {
    while (exec_ready < siblings) {
        sys0(SYS_sched_yield);
    }
    char *argv[] = {"c6test", "alone", exec_sharer[0] != 0 ? exec_sharer : 0, 0};
    char *envp[] = {0};
    i64 r = sys3(SYS_execve, exec_path, argv, envp);
    if (r != -exec_wanted) {
        sys1(SYS_exit_group, 5);
    }
    u64 before[EXEC_SIBLINGS];
    for (int i = 0; i < siblings; i++) {
        before[i] = exec_ticks[i];
    }
    sleep_ms(50);
    sys1(SYS_exit_group, exec_all_ticking(before, siblings) ? 0 : 6);
}

static void exec_thread_when_ready(void) {
    exec_when_ready(exec_spins_left);
}

/* A process of `computing` threads that compute and `reading` ones that
   read in a loop (host calls), and a CLONE_VM process that computes too
   when `sharer`. Its leader execs `path` when `leader_execs`; else one more
   thread does while the leader computes. Its exit status. */
static int exec_case(int computing, int reading, int leader_execs, int sharer, const char *path,
                     int wanted) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        exec_ready = 0;
        exec_wanted = wanted;
        exec_path = path;
        exec_sharer[0] = 0;
        for (int i = 0; i < EXEC_SIBLINGS; i++) {
            exec_ticks[i] = 0;
        }
        if (sharer) {
            i64 pid = clone_on_stack(CLONE_VM_K | SIGCHLD_EXIT, vm_stack + sizeof(vm_stack), 0,
                                     exec_sharer_computes);
            int at = 0;
            char digits[24];
            do {
                digits[at++] = (char)('0' + pid % 10);
                pid /= 10;
            } while (pid > 0);
            for (int i = 0; i < at; i++) {
                exec_sharer[i] = digits[at - 1 - i];
            }
            exec_sharer[at] = 0;
        }
        int n = 0;
        for (int i = 0; i < computing; i++, n++) {
            start_thread(&exec_stacks[n][2048], exec_sibling_computes);
        }
        for (int i = 0; i < reading; i++, n++) {
            start_thread(&exec_stacks[n][2048], exec_sibling_reads);
        }
        exec_spins_left = n;
        if (leader_execs) {
            exec_when_ready(n);
        }
        start_thread(&exec_stacks[n][2048], exec_thread_when_ready);
        for (;;) {
            __asm__ __volatile__("" ::: "memory");
        }
    }
    return status_of(child);
}

/* A thread execs while its leader waits in a call: the leader's wait ends
   with the old image, as Linux's de_thread kills the leader too. The exec'd
   image, `c6test after-wait`, finds none of it: its own read of a file
   gets that file's bytes (1 if not), its own fault on a mapping of it the
   same (2), and a FIFO the leader was opening has no reader left (3). */
#define AFTER_FILE "/tmp/c6-after-exec"
#define AFTER_TEXT "after the exec\n"
#define LEADER_FIFO "/tmp/c6-leader-fifo"
#define LEADER_READS 0
#define LEADER_FAULTS 1
#define LEADER_OPENS 2
#define LEADER_OPENS_IN_HANDLER 3

static int after_wait(void) {
    i64 n = slurp(AFTER_FILE);
    if (n != len(AFTER_TEXT) || !has(buf, n, AFTER_TEXT)) {
        return 1;
    }
    i64 fd = sys2(SYS_open, AFTER_FILE, 0);
    char *map = (char *)sys6(SYS_mmap, 0, 4096, PROT_READ, MAP_PRIVATE, fd, 0);
    sys1(SYS_close, fd);
    if ((i64)map < 0 || !has(map, len(AFTER_TEXT), AFTER_TEXT)) {
        return 2;
    }
    sys2(SYS_munmap, map, 4096);
    i64 w = sys3(SYS_open, LEADER_FIFO, O_WR | O_NB, 0);
    return w == -ENXIO ? 0 : 3;
}

static void exec_after_leader_waits(void) {
    while (exec_ready == 0) {
        sys0(SYS_sched_yield);
    }
    sleep_ms(20);
    char *argv[] = {"c6test", "after-wait", 0};
    char *envp[] = {0};
    sys3(SYS_execve, "/proc/self/exe", argv, envp);
    sys1(SYS_exit_group, 9);
}

/* The leader reads its program file over and over, at changing places, so
   the exec finds it out in a host read or waiting its turn at the file. */
static void leader_reads(void) {
    static char chunk[65536];
    i64 exe = sys2(SYS_open, "/proc/self/exe", 0);
    u64 st[18];
    sys2(SYS_fstat, exe, st);
    i64 span = (i64)st[6] > (i64)sizeof(chunk) ? (i64)st[6] - (i64)sizeof(chunk) : 1;
    exec_ready = 1;
    for (i64 at = 0;; at = (at + 12288) % span) {
        sys4(SYS_pread64, exe, chunk, sizeof(chunk), at);
    }
}

/* The leader maps its program file afresh and touches every page, so the
   exec finds it waiting for a page fault's read. */
static void leader_faults(void) {
    i64 exe = sys2(SYS_open, "/proc/self/exe", 0);
    u64 st[18];
    sys2(SYS_fstat, exe, st);
    i64 bytes = (i64)st[6] & ~4095L;
    exec_ready = 1;
    for (;;) {
        volatile char *map = (volatile char *)sys6(SYS_mmap, 0, bytes, PROT_READ, MAP_PRIVATE, exe, 0);
        for (i64 at = 0; at < bytes; at += 4096) {
            (void)map[at];
        }
        sys2(SYS_munmap, (void *)map, bytes);
    }
}

static void leader_opens_fifo(int sig) {
    (void)sig;
    exec_ready = 1;
    sys3(SYS_open, LEADER_FIFO, 0, 0);
}

/* A process whose leader waits as `how` says while a thread execs
   `c6test after-wait`. Its exit status. */
static int exec_while_leader_waits(int how) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        exec_ready = 0;
        start_thread(&exec_stacks[0][2048], exec_after_leader_waits);
        if (how == LEADER_READS) {
            leader_reads();
        }
        if (how == LEADER_FAULTS) {
            leader_faults();
        }
        if (how == LEADER_OPENS_IN_HANDLER) {
            set_handler(SIGUSR1, (u64)leader_opens_fifo, 0);
            sys3(SYS_tgkill, sys0(SYS_getpid), sys0(SYS_gettid), SIGUSR1);
        }
        exec_ready = 1;
        sys3(SYS_open, LEADER_FIFO, 0, 0);
        sys1(SYS_exit_group, 8);
    }
    return status_of(child);
}

/* The first status of `tries` runs of exec_while_leader_waits that is not
   0, else 0: the leader is in its wait at some exec, not at every one. */
static int exec_while_leader_waits_often(int how, int tries) {
    for (int i = 0; i < tries; i++) {
        int status = exec_while_leader_waits(how);
        if (status != 0) {
            return status;
        }
    }
    return 0;
}

static void test_exec_while_the_leader_waits(void) {
    i64 fd = sys3(SYS_open, AFTER_FILE, O_RDWR_CREAT_TRUNC, 0644);
    sys3(SYS_write, fd, AFTER_TEXT, len(AFTER_TEXT));
    sys1(SYS_close, fd);
    sys1(SYS_unlink, LEADER_FIFO);
    sys3(SYS_mknod, LEADER_FIFO, S_FIFO | 0600, 0);
    int status = exec_while_leader_waits_often(LEADER_READS, 6);
    check("exec by a thread while its leader reads a file leaves the new image no stale read",
          status == 0, status);
    status = exec_while_leader_waits_often(LEADER_FAULTS, 6);
    check("exec by a thread while its leader waits for a page fault's read leaves it no stale fault",
          status == 0, status);
    status = exec_while_leader_waits(LEADER_OPENS);
    check("exec by a thread while its leader opens a FIFO gives the FIFO's end up", status == 0,
          status);
    status = exec_while_leader_waits(LEADER_OPENS_IN_HANDLER);
    check("exec by a thread while its leader opens a FIFO in a handler gives the end up",
          status == 0, status);
    sys1(SYS_unlink, LEADER_FIFO);
    sys1(SYS_unlink, AFTER_FILE);
}

static void test_mq_signalled(void);

/* `c6test word W`: exits with W's digit when it was given WORD=W too, else
   99. */
static int exec_word(u64 *sp) {
    char **argv = (char **)(sp + 1);
    char **envp = argv + sp[0] + 1;
    char want[] = "WORD=0";
    want[5] = argv[2][0];
    int whole = envp[0] != 0 && len(envp[0]) == len(want) && has(envp[0], len(envp[0]), want);
    return whole && envp[1] == 0 ? argv[2][0] - '0' : 99;
}

#define EXEC_WORDS 4
#define EXEC_WORD_ROUNDS 100

/* EXEC_WORDS processes that each exec c6test over and over, with a word of
   their own. How many of the execs did not run with theirs. */
static int execs_at_once(void) {
    i64 callers[EXEC_WORDS];
    for (int w = 0; w < EXEC_WORDS; w++) {
        callers[w] = sys0(SYS_fork);
        if (callers[w] != 0) {
            continue;
        }
        char word[] = "1", env[] = "WORD=1";
        word[0] = env[5] = (char)('1' + w);
        int bad = 0;
        for (int i = 0; i < EXEC_WORD_ROUNDS; i++) {
            i64 child = sys0(SYS_fork);
            if (child == 0) {
                char *argv[] = {"c6test", "word", word, 0};
                char *envp[] = {env, 0};
                sys3(SYS_execve, "/proc/self/exe", argv, envp);
                sys1(SYS_exit_group, 98);
            }
            bad += status_of(child) != (w + 1) << 8;
        }
        sys1(SYS_exit_group, bad);
    }
    int bad = 0;
    for (int w = 0; w < EXEC_WORDS; w++) {
        bad += status_of(callers[w]) >> 8;
    }
    return bad;
}

/* The vDSO, which AT_SYSINFO_EHDR names: found and called as a libc does. */
#define AT_SYSINFO_EHDR 33
#define SYS_getcpu_K 309
#define SYS_gettimeofday_K 96
#define SYS_time_K 201
#define SYS_sched_setaffinity_V 203
#define NS_PER_S 1000000000UL

static u64 aux_value(u64 *sp, u64 key);

typedef i64 (*clock_fn)(i64, u64 *);
typedef i64 (*day_fn)(u64 *, u32 *);
typedef i64 (*time_fn)(i64 *);
typedef i64 (*cpu_fn)(u32 *, u32 *);

static struct {
    clock_fn clock_gettime;
    day_fn gettimeofday;
    time_fn time;
    cpu_fn getcpu;
} vdso;

static int same(const char *a, const char *b) {
    return len(a) == len(b) && has(a, len(a), b);
}

/* The function `name`, at version LINUX_2.6, of the object at `base`; 0
   when it has none. */
static u64 vdso_symbol(u64 base, const char *name) {
    const char *image = (const char *)base;
    const u64 *dynamic = 0;
    const char *heads = image + *(const u64 *)(image + 32);
    for (int i = 0; i < *(const unsigned short *)(image + 56); i++) {
        if (*(const u32 *)(heads + 56 * i) == 2) {
            dynamic = (const u64 *)(image + *(const u64 *)(heads + 56 * i + 16));
        }
    }
    const char *names = 0, *symbols = 0, *versions = 0, *verdef = 0;
    const u32 *hash = 0;
    for (; dynamic != 0 && dynamic[0] != 0; dynamic += 2) {
        const char *at = image + dynamic[1];
        names = dynamic[0] == 5 ? at : names;
        symbols = dynamic[0] == 6 ? at : symbols;
        hash = dynamic[0] == 4 ? (const u32 *)at : hash;
        versions = dynamic[0] == 0x6ffffff0 ? at : versions;
        verdef = dynamic[0] == 0x6ffffffc ? at : verdef;
    }
    if (names == 0 || symbols == 0 || hash == 0 || versions == 0 || verdef == 0) {
        return 0;
    }
    for (u32 i = 1; i < hash[1]; i++) {
        const char *symbol = symbols + 24 * i;
        const char *def = verdef;
        while (*(const unsigned short *)(def + 4) != ((const unsigned short *)versions)[i]) {
            u32 next = *(const u32 *)(def + 16);
            if (next == 0) {
                return 0;
            }
            def += next;
        }
        const char *version = names + *(const u32 *)(def + *(const u32 *)(def + 12));
        if (same(names + *(const u32 *)symbol, name) && same(version, "LINUX_2.6")) {
            return base + *(const u64 *)(symbol + 8);
        }
    }
    return 0;
}

/* Find the vDSO and its functions from the initial stack `sp`: whether all
   are there. */
static int find_vdso(u64 *sp) {
    u64 base = aux_value(sp, AT_SYSINFO_EHDR);
    if (base == 0 || !has((const char *)base, 4, "\177ELF")) {
        return 0;
    }
    vdso.clock_gettime = (clock_fn)vdso_symbol(base, "__vdso_clock_gettime");
    vdso.gettimeofday = (day_fn)vdso_symbol(base, "__vdso_gettimeofday");
    vdso.time = (time_fn)vdso_symbol(base, "__vdso_time");
    vdso.getcpu = (cpu_fn)vdso_symbol(base, "__vdso_getcpu");
    return vdso.clock_gettime != 0 && vdso.gettimeofday != 0 && vdso.time != 0 && vdso.getcpu != 0;
}

static u64 ns_by_call(i64 clock) {
    u64 t[2];
    sys2(SYS_clock_gettime, clock, t);
    return t[0] * NS_PER_S + t[1];
}

static u64 ns_by_vdso(i64 clock) {
    u64 t[2] = {0, 0};
    return vdso.clock_gettime(clock, t) == 0 ? t[0] * NS_PER_S + t[1] : 0;
}

/* How many of `rounds` answers of the vDSO for `clock` are not between the
   answers of a system call before it and one after. */
static int outside_calls(i64 clock, int rounds) {
    int bad = 0;
    for (int i = 0; i < rounds; i++) {
        u64 before = ns_by_call(clock), got = ns_by_vdso(clock), after = ns_by_call(clock);
        bad += got < before || got > after;
    }
    return bad;
}

#define CLOCK_READS 5000
#define CLOCK_BATCHES 20

/* The ns a read of the monotonic clock takes, `read` the way to do it: the
   best batch, which a busy host took the CPU from least. */
static i64 ns_per_read(u64 (*read)(i64)) {
    u64 best = ~0ul;
    for (int batch = 0; batch < CLOCK_BATCHES; batch++) {
        u64 start = ns_by_call(1);
        for (int i = 0; i < CLOCK_READS; i++) {
            read(1);
        }
        u64 took = ns_by_call(1) - start;
        best = took < best ? took : best;
    }
    return (i64)best / CLOCK_READS;
}

/* `c6test vdso`, exec'd: 0 when the vDSO is there and tells the time. */
static int vdso_after_exec(u64 *sp) {
    return find_vdso(sp) && outside_calls(1, 100) == 0 ? 0 : 1;
}

static void test_vdso(u64 *sp) {
    int found = find_vdso(sp);
    check("AT_SYSINFO_EHDR names an object with the four functions", found, 0);
    if (!found) {
        return;
    }
    int bad = outside_calls(0, 10000);
    check("the vDSO's realtime clock is between two calls' answers", bad == 0, bad);
    bad = outside_calls(1, 10000);
    check("the vDSO's monotonic clock is between two calls' answers", bad == 0, bad);
    bad = outside_calls(3, 100);
    check("a thread's CPU clock through the vDSO is too", bad == 0, bad);
    u64 t[2];
    i64 r = vdso.clock_gettime(99, t);
    check("the vDSO refuses a clock there is not", r == -EINVAL, r);

    u64 before[2], day[2] = {0, 0}, after[2];
    u32 zone[2] = {1, 1};
    sys2(SYS_gettimeofday_K, before, 0);
    r = vdso.gettimeofday(day, zone);
    sys2(SYS_gettimeofday_K, after, 0);
    u64 us = day[0] * 1000000 + day[1];
    check("the vDSO's gettimeofday is between two calls' answers",
          r == 0 && before[0] * 1000000 + before[1] <= us && us <= after[0] * 1000000 + after[1]
              && zone[0] == 0 && zone[1] == 0, r);
    i64 low = sys1(SYS_time_K, 0), stored = 0, now = vdso.time(&stored), high = sys1(SYS_time_K, 0);
    check("the vDSO's time is between two calls' answers",
          low <= now && now <= high && stored == now, now - low);
    u32 cpu = 99, node = 99, called = 98;
    r = vdso.getcpu(&cpu, &node);
    sys3(SYS_getcpu_K, &called, 0, 0);
    check("the vDSO's getcpu gives the only CPU", r == 0 && cpu == called && node == 0, cpu);

    i64 page = (i64)aux_value(sp, AT_SYSINFO_EHDR) - 4096;
    const u64 *words = (const u64 *)page;
    u64 rest = 0;
    /* Each is 17 words: a sequence number, two copies of 7, the latest answer, a flag. */
    for (int i = 2 * 17; i < 512; i++) {
        rest |= words[i];
    }
    check("the clock page holds the two clocks and nothing else", rest == 0, 0);
    r = store_dies_of((volatile char *)page);
    check("a store to the clock page is SIGSEGV", r == SIGSEGV_K, r);
    r = store_dies_of((volatile char *)page + 4096);
    check("a store to the vDSO is SIGSEGV", r == SIGSEGV_K, r);
    r = sys2(SYS_clock_gettime, 1, page);
    check("a call's store to the clock page is EFAULT", r == -EFAULT, r);
    i64 n = slurp("/proc/self/maps");
    check("/proc/self/maps names both", n > 0 && has(buf, n, "r--p 00000000 00:00 0 [vvar]\n")
              && has(buf, n, "r-xp 00000000 00:00 0 [vdso]\n"), n);

    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, outside_calls(1, 100) == 0 ? 0 : 1);
    }
    int status = status_of(child);
    check("a forked child reads the clock through it", status == 0, status);
    child = sys0(SYS_fork);
    if (child == 0) {
        char *argv[] = {"c6test", "vdso", 0};
        char *envp[] = {0};
        sys3(SYS_execve, "/proc/self/exe", argv, envp);
        sys1(SYS_exit, 9);
    }
    status = status_of(child);
    check("an exec'd program finds it and reads the clock", status == 0, status);

    i64 by_vdso = ns_per_read(ns_by_vdso), by_call = ns_per_read(ns_by_call);
    out("c6: a clock read takes ");
    out_num(by_vdso);
    out(" ns through the vDSO, ");
    out_num(by_call);
    out(" ns by call\n");
    check("a clock read through the vDSO makes no call", by_vdso * 2 < by_call, by_vdso);
}

/* Two threads on two vCPUs that read one clock, by the vDSO and one time in
   16 by a call, each READS_EACH times: no answer is before one either had
   when the read began. */
#define READS_EACH 1000000
static volatile u64 clock_latest;
static volatile i64 clock_steps_back;
static volatile int clock_readers;
static volatile int clock_done;
static volatile u32 clock_cpus;

static void read_the_clock(void) {
    u64 mask = 1UL << __atomic_fetch_add(&clock_readers, 1, __ATOMIC_SEQ_CST);
    sys3(SYS_sched_setaffinity_V, 0, 8, &mask);
    while (clock_readers < 2) {
        sys0(SYS_sched_yield);
    }
    u32 cpu = 0;
    vdso.getcpu(&cpu, 0);
    __atomic_fetch_or(&clock_cpus, 1U << cpu, __ATOMIC_SEQ_CST);
    for (int i = 0; i < READS_EACH; i++) {
        u64 before = __atomic_load_n(&clock_latest, __ATOMIC_SEQ_CST);
        u64 got = i % 16 == 0 ? ns_by_call(1) : ns_by_vdso(1);
        if (got < before) {
            __atomic_fetch_add(&clock_steps_back, 1, __ATOMIC_SEQ_CST);
        }
        while (got > before
               && !__atomic_compare_exchange_n(&clock_latest, &before, got, 0, __ATOMIC_SEQ_CST,
                                               __ATOMIC_SEQ_CST)) {
        }
    }
    __atomic_fetch_add(&clock_done, 1, __ATOMIC_SEQ_CST);
}

static void clock_thread(void) {
    read_the_clock();
    for (;;) {
        sys0(SYS_pause);
    }
}

static void test_vdso_on_two_cpus(u64 *sp) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        if (!find_vdso(sp)) {
            sys1(SYS_exit_group, 1);
        }
        start_thread(&exec_stacks[0][2048], clock_thread);
        read_the_clock();
        while (clock_done < 2) {
            sys0(SYS_sched_yield);
        }
        sys1(SYS_exit_group, clock_steps_back != 0 ? 2 : clock_cpus != 3 ? 3 : 0);
    }
    int status = status_of(child);
    check("the clock never steps back for two vCPUs reading it by the vDSO and by calls",
          status == 0, status);
}

static int exec_smp_checks(u64 *sp) {
    test_vdso_on_two_cpus(sp);
    const char *self = "/proc/self/exe";
    int status = exec_case(3, 0, 1, 0, self, 0);
    check("exec by the leader ends three threads computing on other vCPUs", status == 0, status);
    status = exec_case(2, 0, 0, 0, self, 0);
    check("exec by a thread ends its siblings and its leader computing elsewhere",
          status == 0, status);
    status = exec_case(1, 1, 1, 0, self, 0);
    check("exec by the leader ends a thread out in a host call", status == 0, status);
    status = exec_case(1, 1, 0, 0, self, 0);
    check("exec by a thread ends a sibling out in a host call", status == 0, status);
    status = exec_case(1, 0, 0, 1, self, 0);
    check("exec by a thread leaves a CLONE_VM process computing elsewhere its memory",
          status == 0, status);
    status = exec_case(2, 1, 0, 0, "/c6-no-such-program", ENOENT);
    check("a failed execve (ENOENT) leaves every thread running", status == 0, status);
    const char *empty = "/tmp/c6-not-a-program";
    i64 fd = sys3(SYS_open, empty, O_RDWR_CREAT_TRUNC, 0755);
    sys1(SYS_close, fd);
    status = exec_case(2, 1, 1, 0, empty, ENOEXEC);
    check("a failed execve (ENOEXEC) by the leader leaves every thread running", status == 0,
          status);
    sys1(SYS_unlink, empty);
    test_epoll_race();
    test_exec_while_the_leader_waits();
    test_mq_signalled();
    int bad = execs_at_once();
    check("execs on four vCPUs at once each run with their own words", bad == 0, bad);
    return tally("exec-smp ");
}

static void test_exec_ends_the_other_threads(void) {
    int status = exec_in_threads(exec_sibling_waits, 1, 0);
    check("exec by the leader ends a waiting thread", status == 0, status);
    status = exec_in_threads(exec_sibling_spins, 1, 0);
    check("exec by the leader ends a running thread", status == 0, status);
    status = exec_in_threads(exec_sibling_execs, 0, 0);
    check("exec by a thread: it goes on with the leader's pid, alone", status == 0, status);
    status = exec_in_threads(exec_sibling_execs, 0, 1);
    check("exec by a thread leaves a CLONE_VM process its memory", status == 0, status);
}

#define SYS_fallocate_K 285
#define SYS_pwrite64_K 18

/* A file of one page at `path`, shared-mapped `pages` pages long, its first
   byte 'a', then truncated to nothing: the mapping. */
static char *mapped_then_cut(i64 fd, int pages, u64 prot) {
    sys2(SYS_ftruncate, fd, 4096);
    char *map = (char *)sys6(SYS_mmap, 0, 4096 * pages, PROT_RW, MAP_SHARED, fd, 0);
    map[0] = 'a';
    sys3(SYS_mprotect, map, 4096 * pages, prot);
    sys2(SYS_ftruncate, fd, 0);
    return map;
}

/* A page cut by a truncate comes back as zeros when the file grows past
   it again, however it grows, as on Linux. */
static void test_regrown_mapping(void) {
    const char *path = "/tmp/c6-regrown";
    i64 fd = sys3(SYS_open, path, O_RDWR_CREAT_TRUNC, 0644);

    char *map = mapped_then_cut(fd, 1, PROT_RW);
    sys2(SYS_ftruncate, fd, 4096);
    int zero = map[0] == 0;
    map[1] = 'z';
    sys2(SYS_munmap, map, 4096);
    char back = 0;
    sys4(SYS_pread64, fd, &back, 1, 1);
    check("ftruncate up gives a cut page back, as zeros, and a store reaches the file",
          zero && back == 'z', back);

    map = mapped_then_cut(fd, 1, PROT_RW);
    char q = 'q';
    sys4(SYS_pwrite64_K, fd, &q, 1, 4095);
    i64 died = touch_dies_of(map);
    check("a write past the end gives a cut page back", died == 0 && map[4095] == 'q', died);
    sys2(SYS_munmap, map, 4096);

    /* The file is renamed while cut: the page comes back by its new name. */
    map = mapped_then_cut(fd, 1, PROT_RW);
    const char *moved = "/tmp/c6-regrown-moved";
    sys2(SYS_rename, path, moved);
    i64 by_new = sys3(SYS_open, moved, 2, 0);
    sys4(SYS_pwrite64_K, by_new, &q, 1, 4094);
    sys1(SYS_close, by_new);
    died = touch_dies_of(map);
    check("a renamed file's cut page comes back by its new name",
          died == 0 && map[4094] == 'q', died);
    sys2(SYS_munmap, map, 4096);
    sys2(SYS_rename, moved, path);

    map = mapped_then_cut(fd, 1, PROT_RW);
    i64 r = sys4(SYS_fallocate_K, fd, 0, 0, 4096);
    died = touch_dies_of(map);
    check("fallocate gives a cut page back", r == 0 && died == 0 && map[0] == 0, r);
    sys2(SYS_munmap, map, 4096);

    sys2(SYS_ftruncate, fd, 4096);
    map = (char *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED, fd, 0);
    volatile int *go = (int *)sys6(SYS_mmap, 0, 4096, PROT_RW, MAP_SHARED | MAP_ANON, -1, 0);
    *go = 0;
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        while (*go == 0) {
            sys0(SYS_sched_yield);
        }
        sys1(SYS_exit, touch_dies_of(map) == 0 && map[0] == 0 ? 0 : 1);
    }
    map[0] = 'a';
    sys2(SYS_ftruncate, fd, 0);
    sys2(SYS_ftruncate, fd, 4096);
    *go = 1;
    int status = status_of(child);
    check("a forked child's mapping comes back too", status == 0, status);
    sys2(SYS_munmap, map, 4096);
    sys2(SYS_munmap, (void *)go, 4096);

    map = mapped_then_cut(fd, 1, PROT_NONE);
    sys2(SYS_ftruncate, fd, 4096);
    sys3(SYS_mprotect, map, 4096, PROT_READ);
    died = touch_dies_of(map);
    check("a PROT_NONE page across a truncate and regrow reads zeros", died == 0 && map[0] == 0, died);
    sys2(SYS_munmap, map, 4096);

    map = mapped_then_cut(fd, 2, PROT_RW);
    sys2(SYS_ftruncate, fd, 4096);
    i64 first = touch_dies_of(map);
    i64 second = touch_dies_of(map + 4096);
    check("a partial regrow leaves the pages past it SIGBUS", first == 0 && second == SIGBUS, second);
    sys2(SYS_munmap, map, 8192);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, path);
}

/* A caught signal ends an mq_timedsend or mq_timedreceive that waits, with
   EINTR, wherever in its wait it lands; after an SA_RESTART handler the call
   waits on, to its deadline, as Linux restarts it. */
#define SYS_mq_open 240
#define SYS_mq_unlink 241
#define SYS_mq_timedsend 242
#define SYS_mq_timedreceive 243
#define MQ_NAME "c6-mq-signalled"
#define MQ_SIGNAL_TRIES 20
static volatile int mq_handled;

static void on_mq_signal(int sig) {
    (void)sig;
    mq_handled++;
}

/* The result of an mq call by this process that waits (a send to a full
   queue when `send`, else a receive from an empty one) for up to
   `deadline_ms`, while a child sends it SIGUSR1 after `delay_ms`. Its
   milliseconds in `took`. */
static i64 mq_call_signalled(int send, i64 delay_ms, i64 deadline_ms, i64 *took) {
    struct {
        i64 flags, maxmsg, msgsize, curmsgs;
    } attr = {0, 1, 16, 0};
    char msg[16] = "m";
    sys1(SYS_mq_unlink, MQ_NAME);
    i64 q = sys4(SYS_mq_open, MQ_NAME, 0102, 0600, &attr);
    if (send) {
        sys5(SYS_mq_timedsend, q, msg, 1, 0, 0);
    }
    i64 parent = sys0(SYS_getpid);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(delay_ms);
        sys2(SYS_kill, parent, SIGUSR1);
        sys1(SYS_exit, 0);
    }
    struct timespec64 ts;
    sys2(SYS_clock_gettime, 0, &ts);
    ts.sec += deadline_ms / 1000;
    ts.nsec += (deadline_ms % 1000) * 1000000;
    if (ts.nsec >= 1000000000) {
        ts.sec++;
        ts.nsec -= 1000000000;
    }
    i64 start = now_ms();
    i64 r = send ? sys5(SYS_mq_timedsend, q, msg, 1, 0, &ts)
                 : sys5(SYS_mq_timedreceive, q, msg, sizeof(msg), 0, &ts);
    *took = now_ms() - start;
    status_of(child);
    sys1(SYS_close, q);
    sys1(SYS_unlink, MQ_NAME);
    sys1(SYS_mq_unlink, MQ_NAME);
    return r;
}

/* Of MQ_SIGNAL_TRIES calls signalled MQ_SIGNAL_AFTER ms in and a further
   0 to MQ_SIGNAL_TRIES - 1, so at every point of the call's wait, the
   number that did not end with EINTR. Each is named in the log. */
#define MQ_SIGNAL_AFTER 25
static int mq_signals_missed(int send) {
    int missed = 0;
    for (int i = 0; i < MQ_SIGNAL_TRIES; i++) {
        i64 took;
        int before = mq_handled;
        i64 r = mq_call_signalled(send, MQ_SIGNAL_AFTER + i, 1000, &took);
        if (r != -EINTR) {
            missed++;
            out("c6: mq signal missed: after ");
            out_num(MQ_SIGNAL_AFTER + i);
            out(" ms, result ");
            out_num(r);
            out(" in ");
            out_num(took);
            out(" ms, handlers ");
            out_num(mq_handled - before);
            out("\n");
        }
    }
    return missed;
}

/* The wait status of a child that waits in mq_timedreceive on an empty
   queue for 400 ms while this process stops and continues it, again and
   again: 0 when the call ran on to its deadline (ETIMEDOUT), as a stop
   does not end it on Linux, else 1. */
#define MQ_STOPS 30
static int mq_receive_stopped(void) {
    struct {
        i64 flags, maxmsg, msgsize, curmsgs;
    } attr = {0, 1, 16, 0};
    sys1(SYS_mq_unlink, MQ_NAME);
    i64 q = sys4(SYS_mq_open, MQ_NAME, 0102, 0600, &attr);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        char msg[16];
        struct timespec64 ts;
        sys2(SYS_clock_gettime, 0, &ts);
        ts.nsec += 400000000;
        if (ts.nsec >= 1000000000) {
            ts.sec++;
            ts.nsec -= 1000000000;
        }
        i64 r = sys5(SYS_mq_timedreceive, q, msg, sizeof(msg), 0, &ts);
        sys1(SYS_exit, r == -ETIMEDOUT ? 0 : 1);
    }
    sleep_ms(20);
    for (int i = 0; i < MQ_STOPS; i++) {
        sys2(SYS_kill, child, SIGSTOP);
        sleep_ms(2);
        sys2(SYS_kill, child, SIGCONT);
        sleep_ms(1 + i % 7);
    }
    int status = status_of(child);
    sys1(SYS_close, q);
    sys1(SYS_mq_unlink, MQ_NAME);
    return status;
}

static void test_mq_signalled(void) {
    set_handler(SIGUSR1, (u64)on_mq_signal, 0);
    int missed = mq_signals_missed(0);
    check("a caught signal ends a waiting mq_timedreceive with EINTR", missed == 0, missed);
    missed = mq_signals_missed(1);
    check("a caught signal ends a waiting mq_timedsend with EINTR", missed == 0, missed);
    set_handler(SIGUSR1, (u64)on_mq_signal, SA_RESTART);
    mq_handled = 0;
    i64 took;
    i64 r = mq_call_signalled(0, 20, 300, &took);
    check("after an SA_RESTART handler mq_timedreceive waits on to its deadline",
          r == -ETIMEDOUT && mq_handled == 1 && took >= 250, r * 100000 + took);
    set_default(SIGUSR1);
    /* Eight times: a stop must land as the call is entered on another vCPU. */
    int ended = 0;
    for (int i = 0; i < 8; i++) {
        ended += mq_receive_stopped() != 0;
    }
    check("a stop and continue leave a waiting mq_timedreceive to its deadline", ended == 0,
          ended);
}

#define EXDEV 18
#define O_DIRECTORY_K 0x10000

/* Whether `path` is one file by every number that names it: stat's, fstat's
 * of a new descriptor and its directory entry `name` in `dir` agree, and it
 * is the caller's. Its number, or 0. */
static u64 named_file(const char *path, const char *dir, const char *name) {
    u64 st[18] = {0}, open_st[18] = {0};
    i64 r = sys2(SYS_stat, path, st);
    i64 fd = sys3(SYS_open, path, 0, 0);
    sys2(SYS_fstat, fd, open_st);
    sys1(SYS_close, fd);
    u64 listed = 0;
    i64 at_dir = sys3(SYS_open, dir, O_DIRECTORY_K, 0);
    i64 n;
    while (listed == 0 && (n = sys3(SYS_getdents64, at_dir, buf, sizeof(buf))) > 0) {
        for (i64 at = 0; at < n; at += *(unsigned short *)(buf + at + 16)) {
            const char *entry = buf + at + 19;
            if (len(entry) == len(name) && has(entry, len(entry), name)) {
                listed = *(u64 *)(buf + at);
            }
        }
    }
    sys1(SYS_close, at_dir);
    int mine = (st[3] >> 32) == (u64)sys0(SYS_getuid);
    return r == 0 && mine && st[1] == open_st[1] && st[1] == listed ? st[1] : 0;
}

static i64 links_of(const char *path) {
    u64 st[18] = {0};
    i64 r = sys2(SYS_stat, path, st);
    return r < 0 ? r : (i64)st[2];
}

/* Two names of one file, then one: the file keeps its number, its owner and
 * its pages, and a new file of the name that went is another file. */
static void test_names_of_a_linked_file(void) {
    i64 fd = page_file("c6n-a", 'a');
    volatile char *map = map_shared(fd, PROT_RW);
    u64 first = named_file("c6n-a", ".", "c6n-a");
    i64 r = sys2(SYS_link, "c6n-a", "c6n-b");
    u64 second = named_file("c6n-b", ".", "c6n-b");
    check("names: a linked file has one number by both", r == 0 && first != 0 && second == first, r);
    r = links_of("c6n-a");
    check("names: and two links", r == 2, r);
    r = sys1(SYS_unlink, "c6n-a");
    check("names: with one name unlinked it has one", r == 0 && links_of("c6n-b") == 1, links_of("c6n-b"));
    check("names: and the same number", named_file("c6n-b", ".", "c6n-b") == first, 0);
    i64 fresh = page_file("c6n-a", 'n');
    volatile char *newer = map_shared(fresh, PROT_RW);
    u64 third = named_file("c6n-a", ".", "c6n-a");
    check("names: a new file of the unlinked name is another", third != 0 && third != first && newer[0] == 'n', newer[0]);
    i64 other = sys3(SYS_open, "c6n-b", 2, 0);
    volatile char *again = map_shared(other, PROT_RW);
    map[1] = 'm';
    check("names: the name left maps the file's pages", again[0] == 'a' && again[1] == 'm', again[1]);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, newer, 4096);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, other);
    sys1(SYS_close, fresh);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "c6n-a");
    sys1(SYS_unlink, "c6n-b");
}

/* A file renamed, then the directory it is in, with a shared mapping of it:
 * its new name is the same file. */
static void test_names_of_a_renamed_file(void) {
    sys2(SYS_mkdir, "c6n-dir", 0755);
    i64 fd = page_file("c6n-dir/f", 'd');
    volatile char *map = map_shared(fd, PROT_RW);
    i64 r = sys2(SYS_rename, "c6n-dir/f", "c6n-dir/g");
    i64 named = sys3(SYS_open, "c6n-dir/g", 2, 0);
    volatile char *again = map_shared(named, PROT_RW);
    map[0] = 'm';
    check("names: a renamed file maps the same pages", r == 0 && again[0] == 'm', again[0]);
    check("names: and is one file by its new name", named_file("c6n-dir/g", "c6n-dir", "g") != 0, 0);
    sys2(SYS_munmap, again, 4096);
    sys1(SYS_close, named);

    sys2(SYS_link, "c6n-dir/g", "c6n-out");
    u64 before = named_file("c6n-out", ".", "c6n-out");
    r = sys2(SYS_rename, "c6n-dir", "c6n-moved");
    named = sys3(SYS_open, "c6n-moved/g", 2, 0);
    again = map_shared(named, PROT_RW);
    map[1] = 'q';
    check("names: a file under a renamed directory maps the same pages", r == 0 && again[1] == 'q', again[1]);
    u64 inside = named_file("c6n-moved/g", "c6n-moved", "g");
    u64 outside = named_file("c6n-out", ".", "c6n-out");
    check("names: and is still its link outside", before != 0 && inside == before && outside == before, r);
    sys1(SYS_unlink, "c6n-out");
    r = links_of("c6n-moved/g");
    check("names: until that is unlinked", r == 1, r);
    sys2(SYS_munmap, again, 4096);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, named);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "c6n-moved/g");
    sys1(SYS_rmdir, "c6n-moved");
}

/* truncate(2) under a shared mapping cuts the pages of the file it names,
 * and gives them back as zeros when it grows. */
static void test_names_truncated(void) {
    i64 fd = page_file("c6n-cut", 'c');
    volatile char *map = map_shared(fd, PROT_RW);
    map[0] = 'm';
    i64 r = sys2(SYS_truncate, "c6n-cut", 0);
    i64 died = touch_dies_of(map);
    check("names: a file truncated by name faults under its mapping", r == 0 && died == SIGBUS, died);
    r = sys2(SYS_truncate, "c6n-cut", 4096);
    died = touch_dies_of(map);
    check("names: and comes back as zeros grown by name", r == 0 && died == 0 && map[0] == 0, died);
    check("names: the same file", named_file("c6n-cut", ".", "c6n-cut") != 0, 0);
    sys2(SYS_munmap, map, 4096);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "c6n-cut");
}

/* The program `hold` runs: a byte to say it runs, then until stdin ends. */
static int hold(void) {
    char c = 'h';
    sys3(SYS_write, 1, &c, 1);
    sys3(SYS_read, 0, &c, 1);
    return 0;
}

/* A running program is not written by any name of its file. */
static void test_names_of_a_running_program(void) {
    i64 me = sys3(SYS_open, "/proc/self/exe", 0, 0);
    int copied = copy_file_to(me, "c6n-prog");
    sys1(SYS_close, me);
    i64 linked = sys2(SYS_link, "c6n-prog", "c6n-prog-link");
    int to_child[2] = {-1, -1};
    int from_child[2] = {-1, -1};
    sys1(SYS_pipe, to_child);
    sys1(SYS_pipe, from_child);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys2(SYS_dup2, to_child[0], 0);
        sys2(SYS_dup2, from_child[1], 1);
        sys1(SYS_close, to_child[1]);
        const char *argv[] = {"c6test", "hold", 0};
        sys3(SYS_execve, "c6n-prog", argv, 0);
        sys1(SYS_exit, 99);
    }
    sys1(SYS_close, to_child[0]);
    sys1(SYS_close, from_child[1]);
    char ready = 0;
    sys3(SYS_read, from_child[0], &ready, 1);
    i64 w = sys3(SYS_open, "c6n-prog", 01, 0);
    check("names: a running program does not open for writing", copied == 0 && ready == 'h' && w == -ETXTBSY, w);
    w = sys3(SYS_open, "c6n-prog-link", 01, 0);
    check("names: nor by its other name", linked == 0 && w == -ETXTBSY, w);
    i64 cut = sys2(SYS_truncate, "c6n-prog-link", 0);
    check("names: nor truncate by it", cut == -ETXTBSY, cut);
    sys1(SYS_close, to_child[1]);
    int status = status_of(child);
    check("names: the program ran", status == 0, status);
    sys1(SYS_close, from_child[0]);
    sys1(SYS_unlink, "c6n-prog");
    sys1(SYS_unlink, "c6n-prog-link");
}

/* The checks of files by name, made in directory `dir`, which is not the
 * working directory afterwards. */
static void test_names_in(const char *dir) {
    out("c6: names in ");
    out(dir);
    out("\n");
    i64 back = sys3(SYS_open, ".", O_DIRECTORY_K, 0);
    i64 r = sys1(SYS_chdir, dir);
    check("names: the directory to make files in", r == 0, r);
    test_names_of_a_linked_file();
    test_names_of_a_renamed_file();
    test_names_truncated();
    test_names_of_a_running_program();
    sys1(SYS_fchdir, back);
    sys1(SYS_close, back);
}

/* A file does not move or link to another mount: rename and link are EXDEV,
 * for a directory too, and leave it where it was. */
static void test_names_across_mounts(void) {
    sys2(SYS_mkdir, "c6n-far", 0755);
    sys1(SYS_close, page_file("c6n-far/f", 'f'));
    i64 r = sys2(SYS_rename, "c6n-far/f", "/tmp/c6n-far");
    check("names: a file does not move to another mount", r == -EXDEV, r);
    r = sys2(SYS_rename, "c6n-far", "/tmp/c6n-far");
    check("names: nor its directory", r == -EXDEV, r);
    r = sys2(SYS_link, "c6n-far/f", "/tmp/c6n-far");
    check("names: nor does it link there", r == -EXDEV, r);
    check("names: and it is where it was", named_file("c6n-far/f", "c6n-far", "f") != 0, 0);
    sys1(SYS_unlink, "c6n-far/f");
    sys1(SYS_rmdir, "c6n-far");
}

static int home_checks(const char *dir) {
    test_names_in("/tmp");
    test_names_in(dir);
    sys1(SYS_chdir, dir);
    test_names_across_mounts();
    return tally("home ");
}

#define SYS_utime 132
#define SYS_readahead 187
#define SYS_utimes 235
#define SYS_futimesat 261
#define SYS_sync_file_range 277
#define SYS_renameat2 316
#define SYS_execveat 322
#define SYS_accept_ 43
#define SYS_linkat_ 265
#define SYS_newfstatat_ 262
#define EOPNOTSUPP_ 95
#define ENOTSOCK_ 88
#define AT_NOFOLLOW_ 0x100
#define AT_FOLLOW_ 0x400
#define AT_EMPTY_ 0x1000
#define CAP_DAC_READ_SEARCH_ 2
#define SYS_dup3_ 292
#define NOREPLACE_ 1
#define EXCHANGE_ 2
#define WHITEOUT_ 4

/* A file at `path` whose bytes are `text`. */
static void file_of_text(const char *path, const char *text) {
    sys1(SYS_unlink, path);
    i64 fd = sys3(SYS_open, path, O_RDWR_CREAT_TRUNC, 0644);
    sys3(SYS_write, fd, text, len(text));
    sys1(SYS_close, fd);
}

/* linkat's errno for the file descriptor 73 has open, 0 for a link made. */
static int link_by_fd(void) {
    return (int)-sys5(SYS_linkat_, 73, "", AT_FDCWD, "c6f-b", AT_EMPTY_);
}

/* The flag words of linkat, newfstatat, preadv2 and pwritev2: an unknown
   bit is refused, and the known ones do what they say. */
static void test_flag_words(void) {
    struct stat64 st;
    file_of_text("c6f-a", "a");
    sys1(SYS_unlink, "c6f-b");
    sys1(SYS_unlink, "c6f-link");
    sys1(SYS_unlink, "c6f-hard");
    sys2(SYS_symlink, "c6f-a", "c6f-link");
    i64 fd = sys3(SYS_open, "c6f-a", 2, 0);
    i64 want[] = {-EINVAL, -EINVAL, -EINVAL, 0, 0, -EOPNOTSUPP_, -EOPNOTSUPP_, 1, 1, 1, 1};
    i64 got[11];
    struct iovec64 one = {buf, 1};
    got[0] = sys5(SYS_linkat_, AT_FDCWD, "c6f-a", AT_FDCWD, "c6f-b", 1);
    got[1] = sys5(SYS_linkat_, AT_FDCWD, "c6f-a", AT_FDCWD, "c6f-b", AT_NOFOLLOW_);
    got[2] = sys4(SYS_newfstatat_, AT_FDCWD, "c6f-a", &st, 9999);
    got[3] = sys4(SYS_newfstatat_, AT_FDCWD, "c6f-a", &st, 0x800);
    got[4] = sys4(SYS_newfstatat_, AT_FDCWD, "c6f-a", &st, 0x2000);
    got[5] = sys6(SYS_preadv2, fd, (i64)&one, 1, 0, 0, -1);
    got[6] = sys6(SYS_pwritev2, fd, (i64)&one, 1, 0, 0, 0x40000000);
    got[7] = sys6(SYS_preadv2, fd, (i64)&one, 1, 0, 0, 1);
    got[8] = sys6(SYS_pwritev2, fd, (i64)&one, 1, 0, 0, 1);
    got[9] = sys6(SYS_pwritev2, fd, (i64)&one, 1, 0, 0, 2);
    got[10] = sys6(SYS_pwritev2, fd, (i64)&one, 1, 0, 0, 4);
    int wrong = first_wrong("flag word", got, want, 11);
    check("linkat, newfstatat, preadv2 and pwritev2 refuse an unknown flag alone", wrong == 0, wrong);
    sys2(SYS_dup2, fd, 73);
    sys1(SYS_close, fd);
    int hidden = without_cap(CAP_DAC_READ_SEARCH_, link_by_fd);
    check("linkat by descriptor is ENOENT without the capability", hidden == ENOENT, hidden);
    sys1(SYS_close, 73);

    i64 r = sys5(SYS_linkat_, AT_FDCWD, "c6f-link", AT_FDCWD, "c6f-b", 0);
    i64 s = sys2(SYS_lstat, "c6f-b", &st);
    check("linkat of a symlink links the symlink", r == 0 && s == 0 && (st.mode & 0170000) == 0120000, r);
    r = sys5(SYS_linkat_, AT_FDCWD, "c6f-link", AT_FDCWD, "c6f-hard", AT_FOLLOW_);
    s = sys2(SYS_lstat, "c6f-hard", &st);
    check("linkat under AT_SYMLINK_FOLLOW links the file it names",
          r == 0 && s == 0 && (st.mode & 0170000) == 0100000, r);
    sys1(SYS_unlink, "c6f-a");
    sys1(SYS_unlink, "c6f-b");
    r = sys5(SYS_linkat_, AT_FDCWD, "c6f-link", AT_FDCWD, "c6f-b", AT_FOLLOW_);
    check("and is ENOENT for a dangling one", r == -ENOENT, r);
    sys1(SYS_unlink, "c6f-link");
    sys1(SYS_unlink, "c6f-hard");
}

/* renameat2: RENAME_NOREPLACE takes no name that is there, RENAME_EXCHANGE
   swaps two that are, files and directories, and the descriptors open on
   them keep their files. */
static void test_renameat2(void) {
    sys1(SYS_unlink, "c6r-d/in");
    sys1(SYS_rmdir, "c6r-d");
    sys1(SYS_unlink, "c6r-none");
    file_of_text("c6r-a", "a");
    file_of_text("c6r-b", "b");
    i64 want[] = {-EEXIST, 0, -EINVAL, -EINVAL, -EINVAL, -ENOENT, -ENOENT, 0, -ENOENT, -ENOENT};
    i64 got[10];
    got[0] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-b", NOREPLACE_);
    got[1] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-none", NOREPLACE_);
    sys2(SYS_rename, "c6r-none", "c6r-a");
    got[2] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-b", NOREPLACE_ | EXCHANGE_);
    got[3] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-b", WHITEOUT_ | EXCHANGE_);
    got[4] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-b", 8);
    got[5] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-none", EXCHANGE_);
    got[6] = sys5(SYS_renameat2, AT_FDCWD, "c6r-none", AT_FDCWD, "c6r-a", EXCHANGE_);
    got[7] = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-a", EXCHANGE_);
    got[8] = sys5(SYS_renameat2, AT_FDCWD, "c6r-none", AT_FDCWD, "c6r-a", NOREPLACE_);
    got[9] = sys5(SYS_linkat_, AT_FDCWD, "c6r-none", AT_FDCWD, "c6r-a", 0);
    int wrong = first_wrong("renameat2", got, want, 10);
    check("renameat2 refuses a taken name, a missing one and a bad flag", wrong == 0, wrong);
    check("and a refused one moves nothing", first_byte("c6r-a") == 'a' && first_byte("c6r-b") == 'b', 0);

    i64 fd = sys3(SYS_open, "c6r-a", 2, 0);
    i64 r = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-b", EXCHANGE_);
    check("RENAME_EXCHANGE swaps two files", r == 0 && first_byte("c6r-a") == 'b' && first_byte("c6r-b") == 'a', r);
    sys3(SYS_write, fd, "z", 1);
    sys1(SYS_close, fd);
    i64 other = first_byte("c6r-a");
    i64 kept = first_byte("c6r-b");
    check("a descriptor keeps its file through the swap", other == 'b' && kept == 'z', kept);

    sys2(SYS_mkdir, "c6r-d", 0755);
    file_of_text("c6r-d/in", "i");
    r = sys5(SYS_renameat2, AT_FDCWD, "c6r-d", AT_FDCWD, "c6r-a", EXCHANGE_);
    check("RENAME_EXCHANGE swaps a directory and a file",
          r == 0 && first_byte("c6r-a/in") == 'i' && first_byte("c6r-d") == 'b', r);
    r = sys5(SYS_renameat2, AT_FDCWD, "c6r-a", AT_FDCWD, "c6r-a/in", EXCHANGE_);
    check("but not a directory and a file in it: EINVAL", r == -EINVAL && first_byte("c6r-a/in") == 'i', r);
    r = sys5(SYS_renameat2, AT_FDCWD, "c6r-a/in", AT_FDCWD, "c6r-a", EXCHANGE_);
    check("nor the other way round", r == -EINVAL && first_byte("c6r-a/in") == 'i', r);
    sys1(SYS_unlink, "c6r-a/in");
    r = sys1(SYS_rmdir, "c6r-a");
    check("the swapped directory is left empty", r == 0, r);
    sys1(SYS_unlink, "c6r-b");
    sys1(SYS_unlink, "c6r-d");
}

/* The modification time of `path` in seconds, then its nanoseconds. */
static int modified_at(const char *path, i64 sec, i64 nsec) {
    struct stat64 st;
    return sys2(SYS_stat, path, &st) == 0 && (i64)st.times[2] == sec && (i64)st.times[3] == nsec;
}

/* utime, utimes and futimesat set the times utimensat does, in seconds or
   microseconds. */
static void test_old_time_calls(void) {
    i64 seconds[2] = {1000, 2000};
    i64 micros[4] = {1000, 1, 3000, 250000};
    i64 bad[4] = {1000, 0, 3000, 1000000};
    i64 negative[4] = {1000, -1, 3000, 0};
    file_of_text("c6u-a", "a");
    i64 r = sys2(SYS_utime, "c6u-a", seconds);
    check("utime sets seconds", r == 0 && modified_at("c6u-a", 2000, 0), r);
    r = sys2(SYS_utimes, "c6u-a", micros);
    check("utimes sets microseconds", r == 0 && modified_at("c6u-a", 3000, 250000000), r);
    i64 fd = sys3(SYS_open, "c6u-a", 2, 0);
    micros[2] = 4000;
    r = sys3(SYS_futimesat, AT_FDCWD, "c6u-a", micros);
    check("futimesat sets them of a path", r == 0 && modified_at("c6u-a", 4000, 250000000), r);
    micros[2] = 5000;
    r = sys3(SYS_futimesat, fd, 0, micros);
    check("and of a descriptor", r == 0 && modified_at("c6u-a", 5000, 250000000), r);
    i64 want[] = {-EINVAL, -EINVAL, -ENOENT, -EBADF, -ENOTDIR, -EFAULT, -EFAULT, 0};
    i64 got[8];
    got[0] = sys2(SYS_utimes, "c6u-none", bad);
    got[1] = sys2(SYS_utimes, "c6u-a", negative);
    got[2] = sys2(SYS_utime, "c6u-none", seconds);
    got[3] = sys3(SYS_futimesat, 100, "c6u-a", micros);
    got[4] = sys3(SYS_futimesat, fd, "c6u-a", micros);
    got[5] = sys2(SYS_utimes, "c6u-a", KERNEL_HALF);
    got[6] = sys2(SYS_utimes, 0, micros);
    got[7] = sys2(SYS_utimes, "c6u-a", 0);
    int wrong = first_wrong("time call", got, want, 8);
    check("what they refuse", wrong == 0, wrong);
    check("no times at all is now", !modified_at("c6u-a", 5000, 250000000), 0);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, "c6u-a");
}

/* readahead and sync_file_range: nothing to see but what they refuse. An
   O_PATH descriptor is no socket either, but closed for use first. */
static void test_range_advice(void) {
    int ends[2] = {-1, -1};
    sys1(SYS_pipe, ends);
    file_of_text("c6s-a", "a");
    i64 fd = sys3(SYS_open, "c6s-a", 2, 0);
    i64 wo = sys3(SYS_open, "c6s-a", 1, 0);
    i64 path = sys3(SYS_open, "c6s-a", O_PATH_, 0);
    i64 dir = sys3(SYS_open, ".", 0, 0);
    i64 null = sys3(SYS_open, "/dev/null", 2, 0);
    i64 want[] = {0, -EBADF, -EBADF, -EBADF, -EINVAL, -EINVAL,
                  0, 0, 0, 0, -EBADF, -EBADF, -ESPIPE, -ESPIPE, -EINVAL, -EINVAL, -EINVAL, -EINVAL,
                  -EBADF, -ENOTSOCK_};
    i64 got[20];
    got[0] = sys3(SYS_readahead, fd, 0, 4096);
    got[1] = sys3(SYS_readahead, -1, 0, 4096);
    got[2] = sys3(SYS_readahead, wo, 0, 4096);
    got[3] = sys3(SYS_readahead, path, 0, 4096);
    got[4] = sys3(SYS_readahead, ends[0], 0, 4096);
    got[5] = sys3(SYS_readahead, dir, 0, 4096);
    got[6] = sys4(SYS_sync_file_range, fd, 0, 0, 7);
    got[7] = sys4(SYS_sync_file_range, fd, 0, 1, 2);
    got[8] = sys4(SYS_sync_file_range, fd, 0, 1, 0);
    got[9] = sys4(SYS_sync_file_range, dir, 0, 1, 2);
    got[10] = sys4(SYS_sync_file_range, -1, -1, 1, 8);
    got[11] = sys4(SYS_sync_file_range, path, 0, 1, 2);
    got[12] = sys4(SYS_sync_file_range, ends[1], 0, 1, 2);
    got[13] = sys4(SYS_sync_file_range, null, 0, 1, 2);
    got[14] = sys4(SYS_sync_file_range, null, 0, 1, 8);
    got[15] = sys4(SYS_sync_file_range, fd, -1, 1, 2);
    got[16] = sys4(SYS_sync_file_range, fd, 0, -1, 2);
    got[17] = sys4(SYS_sync_file_range, fd, 0x7fffffffffffffffL, 2, 2);
    got[18] = sys3(SYS_accept_, path, 0, 0);
    got[19] = sys3(SYS_accept_, fd, 0, 0);
    int wrong = first_wrong("range advice", got, want, 20);
    check("readahead, sync_file_range and accept answer for each kind of descriptor", wrong == 0, wrong);
    sys1(SYS_close, ends[0]);
    sys1(SYS_close, ends[1]);
    sys1(SYS_close, fd);
    sys1(SYS_close, wo);
    sys1(SYS_close, path);
    sys1(SYS_close, dir);
    sys1(SYS_close, null);
    sys1(SYS_unlink, "c6s-a");
}

/* The exit status of a child that runs this program by execveat, which
   exits 0 when its AT_EXECFN is `name`; 100 and the errno when the call
   fails, -1 for a signal. */
static int execveat_status(i64 dirfd, const char *path, i64 flags, const char *name) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        const char *argv[] = {"c6test", "execfn-is", name, 0};
        i64 r = sys5(SYS_execveat, dirfd, path, argv, 0, flags);
        sys1(SYS_exit, 100 - r);
    }
    int status = status_of(child);
    return (status & 0x7f) != 0 ? -1 : status >> 8;
}

/* execveat runs a program by a directory's descriptor, by its own, and by
   path, and names it as Linux does; and exec of a file open for writing is
   ETXTBSY. */
static void test_execveat(void) {
    i64 me = sys3(SYS_open, "/proc/self/exe", 0, 0);
    sys2(SYS_mkdir, "c6e-d", 0755);
    sys1(SYS_unlink, "c6e-d/prog");
    int copied = copy_file_to(me, "c6e-d/prog");
    sys1(SYS_close, me);
    sys1(SYS_unlink, "c6e-d/link");
    sys2(SYS_symlink, "prog", "c6e-d/link");
    i64 dir = sys2(SYS_dup2, sys3(SYS_open, "c6e-d", O_DIRECTORY_, 0), 70);
    i64 prog = sys2(SYS_dup2, sys3(SYS_open, "c6e-d/prog", O_PATH_, 0), 71);
    i64 want[] = {0, 0, 0, 0, 0, 100 + ENOENT, 100 + EBADF, 100 + EINVAL, 100 + ELOOP, 100 + ENOTDIR, 100 + EACCES};
    i64 got[11];
    got[0] = execveat_status(dir, "prog", 0, "/dev/fd/70/prog");
    got[1] = execveat_status(AT_FDCWD, "c6e-d/prog", 0, "c6e-d/prog");
    got[2] = execveat_status(dir, "link", 0, "/dev/fd/70/link");
    got[3] = execveat_status(prog, "", AT_EMPTY_, "/dev/fd/71");
    got[4] = execveat_status(dir, "prog", AT_NOFOLLOW_, "/dev/fd/70/prog");
    got[5] = execveat_status(prog, "", 0, "");
    got[6] = execveat_status(-1, "", AT_EMPTY_, "");
    got[7] = execveat_status(dir, "prog", -1, "");
    got[8] = execveat_status(dir, "link", AT_NOFOLLOW_, "");
    got[9] = execveat_status(prog, "prog", 0, "");
    got[10] = execveat_status(dir, "", AT_EMPTY_, "");
    int wrong = first_wrong("execveat", got, want, 11);
    check("execveat runs a program by descriptor and by path", copied == 0 && wrong == 0, wrong);

    file_of_text("c6e-d/script", "#!c6e-d/prog execfn-is\n");
    sys2(SYS_chmod, "c6e-d/script", 0755);
    int script = execveat_status(dir, "script", 0, "");
    sys3(SYS_dup3_, dir, 72, O_CLOEXEC);
    int shut = execveat_status(72, "script", 0, "");
    check("execveat runs a script by a descriptor its interpreter can open", script == 0, script);
    check("and is ENOENT for one that closes at the exec", shut == 100 + ENOENT, shut);
    sys1(SYS_close, 72);
    sys1(SYS_unlink, "c6e-d/script");

    i64 writer = sys3(SYS_open, "c6e-d/prog", 1, 0);
    i64 busy = execveat_status(AT_FDCWD, "c6e-d/prog", 0, "c6e-d/prog");
    i64 second = sys1(SYS_dup, writer);
    sys1(SYS_close, writer);
    i64 still = execveat_status(AT_FDCWD, "c6e-d/prog", 0, "c6e-d/prog");
    sys1(SYS_close, second);
    i64 free = execveat_status(AT_FDCWD, "c6e-d/prog", 0, "c6e-d/prog");
    check("exec of a file open for writing is ETXTBSY", busy == 100 + ETXTBSY, busy);
    check("until the last such descriptor closes", still == 100 + ETXTBSY && free == 0, free);
    sys1(SYS_close, dir);
    sys1(SYS_close, prog);
    sys1(SYS_unlink, "c6e-d/prog");
    sys1(SYS_unlink, "c6e-d/link");
    sys1(SYS_rmdir, "c6e-d");
}

/* System V semaphores and message queues. Every set and queue here is
   private, so the rows hold on a host that has others. */
#define SYS_semget 64
#define SYS_semop 65
#define SYS_semctl 66
#define SYS_msgget 68
#define SYS_msgsnd 69
#define SYS_msgrcv 70
#define SYS_msgctl 71
#define SYS_semtimedop 220
#define IPC_SET 1
#define IPC_INFO 3
#define IPC_NOWAIT 04000
#define SEM_UNDO 0x1000
#define GETPID 11
#define GETVAL 12
#define GETALL 13
#define GETNCNT 14
#define GETZCNT 15
#define SETVAL 16
#define SETALL 17
#define SEM_STAT_ANY 20
#define MSG_STAT_ANY 13
#define SHM_LOCK 11
#define SHM_INFO 14
#define SHM_STAT_ANY 15
#define MSG_NOERROR 010000
#define MSG_EXCEPT 020000
#define MSG_COPY 040000
#define ENOMSG 42
#define EIDRM 43

struct sem_op {
    unsigned short num;
    short op;
    short flags;
};

struct note {
    i64 kind;
    char text[8192];
};

static i64 sem_add(i64 id, int num, int op, int flags) {
    struct sem_op one = {(unsigned short)num, (short)op, (short)flags};
    return sys3(SYS_semop, id, &one, 1);
}

static i64 sem_value(i64 id, int num) {
    return sys3(SYS_semctl, id, num, GETVAL);
}

static i64 sem_drop(i64 id) {
    return sys3(SYS_semctl, id, 0, IPC_RMID);
}

/* Whether `want` tasks come to wait on a semaphore within a second, by
   GETNCNT or GETZCNT. */
static int sem_waiters(i64 id, int num, int which, i64 want) {
    for (int i = 0; i < 200; i++) {
        if (sys3(SYS_semctl, id, num, which) == want) {
            return 1;
        }
        sleep_ms(5);
    }
    return 0;
}

/* A child that does one semop and exits with 0, or with its errno. */
static i64 sem_child(i64 id, int num, int op, int flags) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, -sem_add(id, num, op, flags));
    }
    return child;
}

static void test_sem_values(void) {
    i64 id = sys3(SYS_semget, IPC_PRIVATE, 3, 0600);
    check("semget makes a set", id >= 0, id);
    struct sem_op three[3] = {{0, 5, 0}, {1, 2, 0}, {0, -1, 0}};
    i64 r = sys3(SYS_semop, id, three, 3);
    check("semop does its operations in order", r == 0 && sem_value(id, 0) == 4 && sem_value(id, 1) == 2, r);
    struct sem_op torn[2] = {{0, 1, 0}, {2, -1, IPC_NOWAIT}};
    r = sys3(SYS_semop, id, torn, 2);
    check("or none of them", r == -EAGAIN && sem_value(id, 0) == 4, r);
    check("GETPID names the last to change one", sys3(SYS_semctl, id, 0, GETPID) == sys0(SYS_getpid),
          sys3(SYS_semctl, id, 0, GETPID));
    unsigned short all[3] = {7, 8, 9};
    sys4(SYS_semctl, id, 0, SETALL, all);
    unsigned short now[3] = {0, 0, 0};
    sys4(SYS_semctl, id, 0, GETALL, now);
    check("SETALL and GETALL", now[0] == 7 && now[1] == 8 && now[2] == 9, now[0]);
    u64 ds[13];
    r = sys4(SYS_semctl, id, 0, IPC_STAT, ds);
    check("IPC_STAT of a set", r == 0 && ds[10] == 3 && (ds[2] >> 32) == 0600 && ds[6] != 0 && ds[8] != 0, r);

    struct timespec64 brief = {0, 20000000};
    struct timespec64 bad = {0, 1000000000};
    struct sem_op take = {0, -100, 0};
    static struct sem_op many[501];
    i64 got[12] = {
        sem_add(id, 3, 1, 0), sem_add(id, 0, 32767, 0), sem_add(id, 0, 0, IPC_NOWAIT),
        sys3(SYS_semop, id, &take, 0), sys3(SYS_semop, id, many, 501), sys3(SYS_semop, id, 8, 1),
        sys4(SYS_semtimedop, id, &take, 1, &brief), sys4(SYS_semtimedop, id, &take, 1, &bad),
        sys4(SYS_semtimedop, id, &take, 1, 8), sys4(SYS_semctl, id, 0, SETVAL, 32768),
        sys4(SYS_semctl, id, 3, SETVAL, 1), sys3(SYS_semget, IPC_PRIVATE, 0, 0600),
    };
    const i64 want[12] = {
        -EFBIG, -ERANGE, -EAGAIN, -EINVAL, -E2BIG, -EFAULT, -EAGAIN, -EINVAL, -EFAULT, -ERANGE,
        -EINVAL, -EINVAL,
    };
    int wrong = first_wrong("semop", got, want, 12);
    check("semaphore calls refuse what Linux refuses", wrong == 0, wrong);
    r = sem_drop(id);
    check("IPC_RMID of a set", r == 0 && sem_add(id, 0, 1, 0) == -EINVAL, r);
}

static void test_sem_waits(void) {
    i64 id = sys3(SYS_semget, IPC_PRIVATE, 2, 0600);
    i64 child = sem_child(id, 0, -2, 0);
    int seen = sem_waiters(id, 0, GETNCNT, 1);
    i64 r = sem_add(id, 0, 1, 0);
    i64 half = sem_value(id, 0);
    check("a semop waits for the whole amount", seen && r == 0 && half == 1, half);
    r = sem_add(id, 0, 1, 0);
    i64 left = sem_value(id, 0);
    check("and has it as the last of it comes", r == 0 && left == 0, left);
    check("GETPID then names the waiter", sys3(SYS_semctl, id, 0, GETPID) == child, child);
    int code = exit_of(child);
    check("its semop returns 0", code == 0, code);

    sem_add(id, 1, 1, 0);
    child = sem_child(id, 1, 0, 0);
    seen = sem_waiters(id, 1, GETZCNT, 1);
    struct sem_op dip[2] = {{1, -1, 0}, {1, 1, 0}};
    sys3(SYS_semop, id, dip, 2);
    i64 after = sys3(SYS_semctl, id, 1, GETZCNT);
    check("a wait for zero does not see one inside a semop", seen && after == 1, after);
    sem_add(id, 1, -1, 0);
    code = exit_of(child);
    check("and ends at a zero", code == 0, code);

    i64 first = sem_child(id, 0, -1, 0);
    sem_waiters(id, 0, GETNCNT, 1);
    i64 second = sem_child(id, 0, -1, 0);
    sem_waiters(id, 0, GETNCNT, 2);
    sem_add(id, 0, 1, 0);
    code = exit_of(first);
    check("the first to wait is the first served", code == 0 && sys3(SYS_semctl, id, 0, GETNCNT) == 1, code);
    sys2(SYS_kill, second, 9);
    status_of(second);
    check("a killed waiter waits no more", sys3(SYS_semctl, id, 0, GETNCNT) == 0, sys3(SYS_semctl, id, 0, GETNCNT));

    child = sem_child(id, 0, -1, 0);
    sem_waiters(id, 0, GETNCNT, 1);
    sys4(SYS_semctl, id, 0, SETVAL, 1);
    code = exit_of(child);
    check("SETVAL serves a waiter", code == 0 && sem_value(id, 0) == 0, code);

    child = sem_child(id, 0, -1, 0);
    sem_waiters(id, 0, GETNCNT, 1);
    sem_drop(id);
    code = exit_of(child);
    check("a set removed under a waiter is EIDRM", code == EIDRM, code);
}

/* A signal under a semop: EINTR, SA_RESTART or not, and no count taken. */
static void test_sem_signals(void) {
    i64 id = sys3(SYS_semget, IPC_PRIVATE, 1, 0600);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        set_handler(10, (u64)on_usr1, SA_RESTART);
        sys1(SYS_exit, -sem_add(id, 0, -1, 0));
    }
    int seen = sem_waiters(id, 0, GETNCNT, 1);
    sys2(SYS_kill, child, 10);
    int code = exit_of(child);
    sem_add(id, 0, 1, 0);
    check("a handler ends a semop with EINTR, SA_RESTART or not", seen && code == EINTR && sem_value(id, 0) == 1, code);

    sys4(SYS_semctl, id, 0, SETVAL, 0);
    child = sem_child(id, 0, -1, 0);
    sem_waiters(id, 0, GETNCNT, 1);
    sys2(SYS_kill, child, 19);
    int status = 0;
    sys4(SYS_wait4, child, &status, 2, 0);
    sem_add(id, 0, 1, 0);
    i64 left = sem_value(id, 0);
    sys2(SYS_kill, child, 18);
    code = exit_of(child);
    check("a stop ends a semop with EINTR too", left == 1 && code == EINTR, left * 100 + code);
    sem_drop(id);
}

static void test_sem_undo(void) {
    i64 id = sys3(SYS_semget, IPC_PRIVATE, 2, 0600);
    sys4(SYS_semctl, id, 0, SETVAL, 3);
    i64 child = sem_child(id, 0, -2, SEM_UNDO);
    int code = exit_of(child);
    i64 back = sem_value(id, 0);
    check("SEM_UNDO gives back at exit", code == 0 && back == 3, back);
    child = sys0(SYS_fork);
    if (child == 0) {
        sem_add(id, 0, -3, SEM_UNDO);
        sem_add(id, 1, 1, 0);
        for (;;) {
            sys0(SYS_pause);
        }
    }
    sem_add(id, 1, -1, 0);
    i64 held = sem_value(id, 0);
    i64 waiter = sem_child(id, 0, -3, 0);
    sem_waiters(id, 0, GETNCNT, 1);
    sys2(SYS_kill, child, 9);
    status_of(child);
    code = exit_of(waiter);
    check("and when killed, which serves a waiter", held == 0 && code == 0 && sem_value(id, 0) == 0, code);
    child = sys0(SYS_fork);
    if (child == 0) {
        sem_add(id, 0, 5, SEM_UNDO);
        sys4(SYS_semctl, id, 0, SETVAL, 2);
        sys1(SYS_exit, 0);
    }
    status_of(child);
    check("SETVAL forgets what was to undo", sem_value(id, 0) == 2, sem_value(id, 0));
    sem_drop(id);
}

static i64 put_note(i64 id, i64 kind, const char *text, i64 size, int flags) {
    static struct note out_note;
    out_note.kind = kind;
    for (i64 i = 0; i < size && i < 8192; i++) {
        out_note.text[i] = text != 0 ? text[i] : (char)(i * 7 + kind);
    }
    return sys4(SYS_msgsnd, id, &out_note, size, flags);
}

static struct note in_note;

static i64 get_note(i64 id, i64 size, i64 kind, int flags) {
    in_note.kind = 0;
    in_note.text[0] = 0;
    return sys5(SYS_msgrcv, id, &in_note, size, kind, flags);
}

/* struct msqid_ds as words: the count of messages is word 10. */
static i64 notes_in(i64 id) {
    u64 ds[15];
    i64 r = sys3(SYS_msgctl, id, IPC_STAT, ds);
    return r < 0 ? r : (i64)ds[10];
}

static void test_msg_choice(void) {
    i64 id = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    check("msgget makes a queue", id >= 0, id);
    put_note(id, 5, "five", 4, 0);
    put_note(id, 3, "three", 5, 0);
    put_note(id, 3, "again", 5, 0);
    put_note(id, 9, "nine", 4, 0);
    i64 r = get_note(id, 8192, 1, MSG_COPY | IPC_NOWAIT);
    check("MSG_COPY copies by place", r == 5 && in_note.kind == 3 && notes_in(id) == 4, r);
    r = get_note(id, 8192, -4, 0);
    check("a negative type takes the lowest", r == 5 && in_note.kind == 3 && in_note.text[0] == 't', r);
    r = get_note(id, 8192, 5, MSG_EXCEPT);
    check("MSG_EXCEPT takes another type", r == 5 && in_note.text[0] == 'a', r);
    r = get_note(id, 8192, 9, 0);
    check("a type takes its first", r == 4 && in_note.text[0] == 'n', r);
    r = get_note(id, 2, 0, 0);
    check("a message too long is E2BIG, and stays", r == -E2BIG && notes_in(id) == 1, r);
    r = get_note(id, 2, 0, MSG_NOERROR);
    check("MSG_NOERROR cuts it", r == 2 && in_note.kind == 5 && in_note.text[1] == 'i' && notes_in(id) == 0, r);
    put_note(id, 5, "lost", 4, 0);
    r = sys5(SYS_msgrcv, id, 8, 4, 0, 0);
    check("a receive into a bad buffer is EFAULT, and loses the message", r == -EFAULT && notes_in(id) == 0, r);
    r = put_note(id, 4, 0, 8192, 0);
    i64 n = get_note(id, 8192, 0, 0);
    int same = 1;
    for (int i = 0; i < 8192; i++) {
        same &= in_note.text[i] == (char)(i * 7 + 4);
    }
    check("the longest message comes back whole", r == 0 && n == 8192 && same, n);
    i64 got[9] = {
        put_note(id, 0, "x", 1, 0), put_note(id, 1, "x", 8193, 0), sys4(SYS_msgsnd, id, 8, 1, 0),
        get_note(id, 1, 0, IPC_NOWAIT), get_note(id, -1, 0, 0), get_note(id, 1, 0, MSG_COPY),
        sys3(SYS_msgctl, id, -1, 0), sys3(SYS_msgctl, id, IPC_STAT, 8), sys2(SYS_msgget, 0x6c783132, 0),
    };
    const i64 want[9] = {
        -EINVAL, -EINVAL, -EFAULT, -ENOMSG, -EINVAL, -EINVAL, -EINVAL, -EFAULT, -ENOENT,
    };
    int wrong = first_wrong("msg", got, want, 9);
    check("message calls refuse what Linux refuses", wrong == 0, wrong);
    r = sys3(SYS_msgctl, id, IPC_RMID, 0);
    check("IPC_RMID of a queue", r == 0 && notes_in(id) == -EINVAL, r);
}

/* A child that receives once and exits with 0, or with its errno. */
static i64 msg_child(i64 id, i64 size, i64 kind, int flags) {
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        i64 r = get_note(id, size, kind, flags);
        sys1(SYS_exit, r < 0 ? -r : (in_note.text[0] == 'y' ? 0 : 99));
    }
    sleep_ms(60);
    return child;
}

static void test_msg_waits(void) {
    i64 id = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    i64 child = msg_child(id, 100, 7, 0);
    put_note(id, 1, "no", 2, 0);
    i64 r = put_note(id, 7, "yes", 3, 0);
    i64 left = notes_in(id);
    check("a waiting receiver has its message at once", r == 0 && left == 1, left);
    int code = exit_of(child);
    check("and only one of its type", code == 0, code);
    get_note(id, 100, 1, 0);

    child = msg_child(id, 1, 0, 0);
    put_note(id, 1, "long", 4, 0);
    code = exit_of(child);
    check("one too long for a waiter is its E2BIG, and stays", code == E2BIG && notes_in(id) == 1, code);
    get_note(id, 100, 0, 0);

    put_note(id, 1, 0, 8192, 0);
    put_note(id, 1, 0, 8192, 0);
    r = put_note(id, 2, "y", 1, IPC_NOWAIT);
    check("a full queue is EAGAIN", r == -EAGAIN, r);
    child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, -put_note(id, 2, "y", 1, 0));
    }
    sleep_ms(60);
    i64 before = notes_in(id);
    get_note(id, 8192, 0, 0);
    code = exit_of(child);
    check("a sender waits for room", before == 2 && code == 0 && notes_in(id) == 2, code);

    child = msg_child(id, 1, 5, 0);
    sys3(SYS_msgctl, id, IPC_RMID, 0);
    code = exit_of(child);
    check("a queue removed under a receiver is EIDRM", code == EIDRM, code);

    id = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    child = sys0(SYS_fork);
    if (child == 0) {
        set_handler(10, (u64)on_usr1, SA_RESTART);
        sys1(SYS_exit, -get_note(id, 1, 0, 0));
    }
    sleep_ms(60);
    sys2(SYS_kill, child, 10);
    code = exit_of(child);
    check("a handler ends a msgrcv with EINTR, SA_RESTART or not", code == EINTR, code);
    sys3(SYS_msgctl, id, IPC_RMID, 0);
}

/* A message handed to a waiter that a signal reaches too: the handler makes
   calls of its own, and the message is still the msgrcv's. */
static i64 side_queue;

static void on_usr1_msg(int sig) {
    (void)sig;
    static struct note aside;
    sys5(SYS_msgrcv, side_queue, &aside, 1, 0, IPC_NOWAIT);
    usr1_count++;
}

static void test_msg_and_signal(void) {
    i64 id = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    side_queue = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    int whole = 0;
    for (int round = 0; round < 20; round++) {
        i64 child = sys0(SYS_fork);
        if (child == 0) {
            set_handler(10, (u64)on_usr1_msg, 0);
            i64 r = get_note(id, 8, 0, 0);
            sys1(SYS_exit, r == -EINTR ? 1 : r == 3 && in_note.text[0] == 'y' ? 0 : 99);
        }
        sleep_ms(10);
        put_note(id, 1, "yes", 3, 0);
        sys2(SYS_kill, child, 10);
        int code = exit_of(child);
        i64 rest = notes_in(id);
        whole += (code == 0 && rest == 0) || (code == 1 && rest == 1);
        get_note(id, 8, 0, IPC_NOWAIT);
    }
    check("a message is never lost to a signal", whole == 20, whole);
    sys3(SYS_msgctl, id, IPC_RMID, 0);
    sys3(SYS_msgctl, side_queue, IPC_RMID, 0);
}

static void test_ipc_lists(void) {
    i64 set = sys3(SYS_semget, IPC_PRIVATE, 2, 0600);
    i64 queue = sys2(SYS_msgget, IPC_PRIVATE, 0600);
    i64 seg = sys3(SYS_shmget, IPC_PRIVATE, 4096, 0600);
    u64 ds[16];
    check("SEM_STAT_ANY by index gives the id", sys4(SYS_semctl, set & 0x7fff, 0, SEM_STAT_ANY, ds) == set, set);
    check("MSG_STAT_ANY too", sys3(SYS_msgctl, queue & 0x7fff, MSG_STAT_ANY, ds) == queue, queue);
    check("and SHM_STAT_ANY", sys3(SYS_shmctl, seg & 0x7fff, SHM_STAT_ANY, ds) == seg, seg);
    int info[20];
    i64 top = sys3(SYS_shmctl, 0, SHM_INFO, info);
    check("SHM_INFO gives the highest index", top >= (seg & 0x7fff) && info[0] >= 1, top);
    int limits[10];
    sys4(SYS_semctl, 0, 0, IPC_INFO, limits);
    check("IPC_INFO of semaphores", limits[5] == 500 && limits[8] == 32767, limits[5]);
    sys3(SYS_shmctl, seg, SHM_LOCK, 0);
    sys3(SYS_shmctl, seg, IPC_STAT, ds);
    check("SHM_LOCK shows in the mode", (ds[2] >> 32) == (02000 | 0600), (i64)(ds[2] >> 32));
    i64 n = slurp("/proc/sysvipc/sem");
    check("/proc/sysvipc/sem", n > 80 && has(buf, n, "       key      semid perms      nsems   uid   gid  cuid  cgid      otime      ctime\n"), n);
    n = slurp("/proc/sysvipc/msg");
    check("/proc/sysvipc/msg", n > 120 && has(buf, n, "       key      msqid perms      cbytes       qnum lspid lrpid   uid   gid  cuid  cgid      stime      rtime      ctime\n"), n);
    n = slurp("/proc/sysvipc/shm");
    check("/proc/sysvipc/shm", n > 180 && has(buf, n, "cgid      atime      dtime      ctime                   rss                  swap\n"), n);
    i64 many[56];
    for (int i = 0; i < 56; i++) {
        many[i] = sys3(SYS_semget, IPC_PRIVATE, 1, 0600);
    }
    static char list[32768];
    i64 fd = sys2(SYS_open, "/proc/sysvipc/sem", 0);
    i64 all = read_pieces(fd, list, 0, sizeof(list), 4096);
    sys3(SYS_lseek, fd, 0, 0);
    n = read_pieces(fd, list, 0, sizeof(list), 16);
    check("a long list read in small pieces is the whole list", all > 4096 && n == all, n);
    sys1(SYS_close, fd);
    for (int i = 0; i < 56; i++) {
        sem_drop(many[i]);
    }
    n = slurp("/proc/sys/kernel/msgmax");
    check("/proc/sys/kernel/msgmax", n == 5 && has(buf, n, "8192\n"), n);
    sem_drop(set);
    sys3(SYS_msgctl, queue, IPC_RMID, 0);
    sys3(SYS_shmctl, seg, IPC_RMID, 0);
}

static void test_sysv_ipc(void) {
    test_sem_values();
    test_sem_waits();
    test_sem_signals();
    test_sem_undo();
    test_msg_choice();
    test_msg_waits();
    test_msg_and_signal();
    test_ipc_lists();
}

/* `text` written to `path` in one call: the call's result, or the open's. */
static i64 write_text(const char *path, const char *text) {
    i64 fd = sys2(SYS_open, path, 1);
    if (fd < 0) {
        return fd;
    }
    i64 r = sys3(SYS_write, fd, text, len(text));
    sys1(SYS_close, fd);
    return r;
}

#define MOVED_DIR "/tmp/c6-moved"

static int same_text(const char *got, i64 n, const char *want) {
    return n == len(want) && has(got, n, want);
}

/* A task and a descriptor in a directory stay in it when it, or one above
   it, gets another name. */
static void test_moved_dir(void) {
    char home[256];
    char name[64] = {0};
    static char st[144];
    static char link[18] = "/proc/self/fd/";
    sys2(SYS_getcwd, home, sizeof(home));
    sys2(SYS_mkdir, MOVED_DIR, 0755);
    sys2(SYS_mkdir, MOVED_DIR "/a", 0755);
    sys2(SYS_mkdir, MOVED_DIR "/a/in", 0755);
    sys1(SYS_close, sys3(SYS_open, MOVED_DIR "/a/in/f", O_RDWR_CREAT_TRUNC, 0644));
    i64 dir = sys2(SYS_open, MOVED_DIR "/a/in", 0);
    sys1(SYS_chdir, MOVED_DIR "/a/in");

    i64 r = sys2(SYS_rename, MOVED_DIR "/a", MOVED_DIR "/longer");
    i64 n = sys2(SYS_getcwd, name, sizeof(name));
    check("getcwd once the directory above is renamed", r == 0 && same_text(name, n - 1, MOVED_DIR "/longer/in"), n);
    r = sys2(SYS_access, "f", 0);
    check("a relative path still leads from there", r == 0, r);
    r = sys2(SYS_access, "../in/f", 0);
    check("and through its parent", r == 0, r);
    i64 f = sys4(SYS_openat, dir, "f", 0, 0);
    check("openat from a renamed directory's descriptor", f >= 0, f);
    sys1(SYS_close, f);
    link[14] = (char)('0' + dir);
    n = sys3(SYS_readlink, link, name, sizeof(name));
    check("its link in /proc has the new name", same_text(name, n, MOVED_DIR "/longer/in"), n);

    sys2(SYS_mkdir, MOVED_DIR "/a", 0755);
    sys2(SYS_mkdir, MOVED_DIR "/a/in", 0755);
    f = sys4(SYS_openat, dir, "f", 0, 0);
    check("a new directory of the old name is another", f >= 0, f);
    sys1(SYS_close, f);
    sys1(SYS_chdir, "/");
    r = sys1(SYS_fchdir, dir);
    n = sys2(SYS_getcwd, name, sizeof(name));
    check("fchdir goes where the descriptor is", r == 0 && same_text(name, n - 1, MOVED_DIR "/longer/in"), r);
    r = sys2(SYS_fchmod, dir, 0700);
    i64 r2 = sys2(SYS_stat, MOVED_DIR "/longer/in", st);
    u32 mode = *(u32 *)(st + 24);
    check("fchmod changes the directory it has open", r == 0 && r2 == 0 && (mode & 0777) == 0700, mode);

    sys2(SYS_rename, "f", "g");
    r = sys2(SYS_rename, "../in", MOVED_DIR "/in");
    n = sys2(SYS_getcwd, name, sizeof(name));
    check("getcwd once the directory itself moves up", r == 0 && same_text(name, n - 1, MOVED_DIR "/in"), n);
    r = sys1(SYS_unlink, "g");
    check("unlink by a relative path there", r == 0, r);
    sys1(SYS_chdir, home);

    r = sys1(SYS_rmdir, MOVED_DIR "/in");
    sys2(SYS_mkdir, MOVED_DIR "/in", 0755);
    f = sys4(SYS_openat, dir, "x", O_RDWR_CREAT_TRUNC, 0644);
    check("nothing is made in a removed directory", r == 0 && f == -ENOENT, f);
    sys1(SYS_close, dir);
    sys1(SYS_rmdir, MOVED_DIR "/in");
    sys1(SYS_rmdir, MOVED_DIR "/a/in");
    sys1(SYS_rmdir, MOVED_DIR "/a");
    sys1(SYS_rmdir, MOVED_DIR "/longer");
    sys1(SYS_rmdir, MOVED_DIR);
}

/* inotify. Every event is written down as `watch:mask`, its mask in hex, and
   `:name` when it has one, so a row reads as the list Linux gives. */
#define SYS_inotify_init 253
#define SYS_inotify_add_watch 254
#define SYS_inotify_rm_watch 255
#define SYS_inotify_init1 294
#define IN_ALL 0xfff
#define IN_MODIFY 0x2
#define IN_ATTRIB 0x4
#define IN_OPEN 0x20
#define IN_CREATE 0x100
#define IN_DELETE 0x200
#define IN_ONLYDIR 0x1000000
#define IN_DONT_FOLLOW 0x2000000
#define IN_EXCL_UNLINK 0x4000000
#define IN_MASK_CREATE 0x10000000
#define IN_MASK_ADD 0x20000000
#define IN_ONESHOT 0x80000000u
#define IN_NONBLOCK 04000
#define NOTE_DIR "/tmp/c6-notify"
#define NOTE_FILE NOTE_DIR "/f"

struct in_event {
    int wd;
    u32 mask;
    u32 cookie;
    u32 len;
};

static char note_text[4096];
static u32 note_cookies[8];

static i64 note_put(i64 at, const char *s) {
    while (*s != 0 && at < (i64)sizeof(note_text) - 1) {
        note_text[at++] = *s++;
    }
    return at;
}

static i64 note_hex(i64 at, u32 v) {
    char digit[2] = {0, 0};
    int shift = 28;
    while (shift > 0 && (v >> shift) == 0) {
        shift -= 4;
    }
    for (; shift >= 0; shift -= 4) {
        digit[0] = "0123456789abcdef"[(v >> shift) & 15];
        at = note_put(at, digit);
    }
    return at;
}

/* What is queued on `fd`, in note_text, and the cookies that are not 0. */
static void note_read(i64 fd) {
    static char raw[8192];
    i64 at = 0;
    int cookies = 0;
    for (;;) {
        i64 n = sys3(SYS_read, fd, raw, sizeof(raw));
        if (n <= 0) {
            break;
        }
        for (i64 i = 0; i < n;) {
            struct in_event *e = (struct in_event *)(raw + i);
            at = note_put(at, at > 0 ? " " : "");
            at = note_hex(at, (u32)e->wd);
            at = note_put(at, ":");
            at = note_hex(at, e->mask);
            if (e->len > 0) {
                at = note_put(at, ":");
                at = note_put(at, raw + i + sizeof(*e));
            }
            if (e->cookie != 0 && cookies < 8) {
                note_cookies[cookies++] = e->cookie;
            }
            i += sizeof(*e) + e->len;
        }
    }
    note_text[at] = 0;
}

static void note_saw(const char *name, i64 fd, const char *want) {
    note_read(fd);
    int ok = len(note_text) == len(want) && has(note_text, len(note_text), want);
    if (!ok) {
        out("c6: inotify saw \"");
        out(note_text);
        out("\", want \"");
        out(want);
        out("\"\n");
    }
    check(name, ok, len(note_text));
}

static i64 note_watch(i64 fd, const char *path, u32 mask) {
    return sys3(SYS_inotify_add_watch, fd, path, mask);
}

static i64 note_open(void) {
    return sys1(SYS_inotify_init1, IN_NONBLOCK);
}

static void note_clean(void) {
    static const char *const names[] = {
        NOTE_FILE, NOTE_DIR "/g", NOTE_DIR "/h", NOTE_DIR "/link", NOTE_DIR "/fifo",
        NOTE_DIR "/sub/f", NOTE_DIR "/sub/g", NOTE_DIR "/moved/f", NOTE_DIR "/moved/g",
    };
    for (u64 i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        sys1(SYS_unlink, names[i]);
    }
    sys1(SYS_rmdir, NOTE_DIR "/sub");
    sys1(SYS_rmdir, NOTE_DIR "/moved");
    sys1(SYS_rmdir, NOTE_DIR);
}

/* A fresh NOTE_DIR holding NOTE_FILE with four bytes in it. */
static void note_setup(void) {
    note_clean();
    sys2(SYS_mkdir, NOTE_DIR, 0755);
    i64 f = sys3(SYS_open, NOTE_FILE, O_RDWR_CREAT_TRUNC, 0644);
    sys3(SYS_write, f, "four", 4);
    sys1(SYS_close, f);
}

static void test_notify_io(void) {
    char word[16];
    note_setup();
    i64 fd = note_open();
    i64 wd = note_watch(fd, NOTE_DIR, IN_ALL);
    i64 wd2 = note_watch(fd, NOTE_FILE, IN_ALL);
    check("inotify numbers its watches from 1", fd >= 0 && wd == 1 && wd2 == 2, wd);

    i64 f = sys2(SYS_open, NOTE_FILE, 2);
    sys3(SYS_read, f, word, 4);
    sys3(SYS_write, f, "more", 4);
    sys1(SYS_close, f);
    note_saw("a file's open, read, write and close, to its directory first", fd,
             "1:20:f 2:20 1:1:f 2:1 1:2:f 2:2 1:8:f 2:8");

    f = sys2(SYS_open, NOTE_FILE, 0);
    i64 d = sys1(SYS_dup, f);
    sys1(SYS_close, f);
    note_saw("closing one of two descriptors is no close", fd, "1:20:f 2:20");
    sys1(SYS_close, d);
    note_saw("the last one of a file opened to read", fd, "1:10:f 2:10");

    f = sys2(SYS_open, NOTE_FILE, 0);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys1(SYS_exit, 0);
    }
    sys4(SYS_wait4, child, 0, 0, 0);
    sys1(SYS_close, f);
    note_saw("a child's exit closes only its copy", fd, "1:20:f 2:20 1:10:f 2:10");

    f = sys2(SYS_open, NOTE_FILE, 2);
    note_read(fd);
    sys3(SYS_lseek, f, 0, 2);
    sys3(SYS_read, f, word, 4);
    sys3(SYS_write, f, word, 0);
    sys3(SYS_read, f, 8, 4);
    note_saw("a read or write that moves nothing", fd, "");
    sys4(SYS_pread64, f, word, 2, 0);
    sys4(SYS_pwrite64, f, "xy", 2, 0);
    u64 iov[4] = {(u64)word, 2, (u64)(word + 2), 2};
    sys3(SYS_lseek, f, 0, 0);
    sys3(SYS_readv, f, iov, 2);
    sys3(SYS_writev, f, iov, 2);
    note_saw("the calls that take an offset or a vector", fd,
             "1:1:f 2:1 1:2:f 2:2 1:1:f 2:1 1:2:f 2:2");

    i64 g = sys3(SYS_open, NOTE_DIR "/g", O_RDWR_CREAT_TRUNC, 0644);
    note_saw("a new file is made, then opened", fd, "1:100:g 1:20:g");
    u64 from = 0;
    sys4(SYS_sendfile, g, f, &from, 4);
    note_saw("sendfile reads one and writes the other", fd, "1:1:f 2:1 1:2:g");
    u64 to = 0;
    from = 0;
    sys6(SYS_copy_file_range, f, (i64)&from, g, (i64)&to, 4, 0);
    note_saw("so does copy_file_range", fd, "1:1:f 2:1 1:2:g");
    int pipe[2];
    sys1(SYS_pipe, pipe);
    from = 0;
    sys6(SYS_splice, f, (i64)&from, pipe[1], 0, 4, 0);
    sys6(SYS_splice, pipe[0], 0, g, 0, 4, 0);
    note_saw("so does a splice", fd, "1:1:f 2:1 1:2:g");
    sys1(SYS_close, pipe[0]);
    sys1(SYS_close, pipe[1]);
    sys1(SYS_close, g);
    sys1(SYS_close, f);
    note_read(fd);

    f = sys2(SYS_open, NOTE_FILE, O_RDWR_CREAT_TRUNC);
    note_saw("an open that empties the file", fd, "1:20:f 2:20 1:2:f 2:2");
    sys2(SYS_ftruncate, f, 2);
    sys2(SYS_truncate, NOTE_FILE, 1);
    sys4(SYS_fallocate, f, 0, 0, 64);
    note_read(fd);
    check("truncate, ftruncate and fallocate change it",
          has(note_text, len(note_text), "1:2:f 2:2 1:2:f 2:2"), len(note_text));
    sys1(SYS_close, f);
    f = sys2(SYS_open, NOTE_FILE, O_PATH_);
    sys1(SYS_close, f);
    note_saw("an O_PATH open is not told", fd, "1:8:f 2:8");

    f = sys2(SYS_open, NOTE_DIR, O_DIRECTORY_);
    static char dents[1024];
    sys3(SYS_getdents64, f, dents, sizeof(dents));
    sys1(SYS_close, f);
    note_saw("a directory listed", fd, "1:40000020 1:40000001 1:40000010");
    f = sys2(SYS_open, NOTE_DIR "/none", 0);
    sys1(SYS_unlink, NOTE_DIR "/none");
    sys2(SYS_mkdir, NOTE_FILE, 0755);
    note_saw("calls that fail", fd, "");
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_names(void) {
    note_setup();
    i64 fd = note_open();
    note_watch(fd, NOTE_DIR, IN_ALL);
    note_watch(fd, NOTE_FILE, IN_ALL);
    sys2(SYS_chmod, NOTE_FILE, 0600);
    sys3(SYS_chown, NOTE_FILE, sys0(SYS_getuid), -1);
    note_saw("chmod and chown", fd, "1:4:f 2:4 1:4:f 2:4");
    i64 by = sys2(SYS_open, NOTE_FILE, 0);
    note_read(fd);
    sys2(SYS_fchmod, by, 0640);
    note_saw("fchmod", fd, "1:4:f 2:4");
    sys1(SYS_close, by);
    note_read(fd);
    struct timespec64 both[2] = {{1000, 0}, {2000, 0}};
    sys4(SYS_utimensat, AT_FDCWD, NOTE_FILE, both, 0);
    both[0].nsec = 0x3ffffffe;
    sys4(SYS_utimensat, AT_FDCWD, NOTE_FILE, both, 0);
    both[0].nsec = 0;
    both[1].nsec = 0x3ffffffe;
    sys4(SYS_utimensat, AT_FDCWD, NOTE_FILE, both, 0);
    both[0].nsec = 0x3ffffffe;
    sys4(SYS_utimensat, AT_FDCWD, NOTE_FILE, both, 0);
    note_saw("both times, one, the other and neither", fd, "1:4:f 2:4 1:2:f 2:2 1:1:f 2:1");

    sys2(SYS_link, NOTE_FILE, NOTE_DIR "/g");
    note_saw("a second name", fd, "2:4 1:100:g");
    i64 f = sys2(SYS_open, NOTE_DIR "/g", 0);
    sys1(SYS_close, f);
    note_saw("a file opened by its second name", fd, "1:20:g 2:20 1:10:g 2:10");
    sys1(SYS_unlink, NOTE_DIR "/g");
    note_saw("one name of two gone", fd, "2:4 1:200:g");
    sys2(SYS_symlink, "f", NOTE_DIR "/link");
    sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
    sys3(SYS_mknod, NOTE_DIR "/fifo", 010644, 0);
    note_saw("a link, a directory and a FIFO made", fd, "1:100:link 1:40000100:sub 1:100:fifo");
    f = sys2(SYS_open, NOTE_DIR "/link", 0);
    sys1(SYS_close, f);
    sys2(SYS_chmod, NOTE_DIR "/sub", 0700);
    note_saw("a file through a link, and a directory's mode", fd,
             "1:20:f 2:20 1:10:f 2:10 1:40000004:sub");
    f = sys2(SYS_open, NOTE_DIR "/fifo", 2);
    char byte = 0;
    sys3(SYS_write, f, "x", 1);
    sys3(SYS_read, f, &byte, 1);
    sys1(SYS_close, f);
    note_saw("a FIFO in use: what goes through it is not told", fd, "1:20:fifo 1:8:fifo");
    sys1(SYS_unlink, NOTE_DIR "/link");
    sys1(SYS_rmdir, NOTE_DIR "/sub");
    sys1(SYS_unlink, NOTE_DIR "/fifo");
    note_saw("they go", fd, "1:200:link 1:40000200:sub 1:200:fifo");

    sys1(SYS_unlink, NOTE_FILE);
    note_saw("the last name of a watched file gone", fd, "2:4 2:400 2:8000 1:200:f");
    f = sys3(SYS_open, NOTE_FILE, O_RDWR_CREAT_TRUNC, 0644);
    sys1(SYS_close, f);
    note_saw("a new file of its name is not watched", fd, "1:100:f 1:20:f 1:8:f");
    i64 wd = note_watch(fd, NOTE_FILE, IN_ALL);
    check("and its watch has a new number", wd == 3, wd);

    f = sys2(SYS_open, NOTE_FILE, 1);
    note_read(fd);
    sys1(SYS_unlink, NOTE_FILE);
    note_saw("a watched file unlinked while it is open", fd, "3:4 1:200:f");
    sys3(SYS_write, f, "late", 4);
    note_saw("is still told of", fd, "1:2:f 3:2");
    sys1(SYS_close, f);
    note_saw("and ends with its last descriptor", fd, "1:8:f 3:8 3:400 3:8000");
    sys1(SYS_rmdir, NOTE_DIR);
    note_saw("a watched directory gone", fd, "1:400 1:8000");
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_moves(void) {
    note_setup();
    sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
    i64 fd = note_open();
    note_watch(fd, NOTE_DIR, IN_ALL);
    note_watch(fd, NOTE_DIR "/sub", IN_ALL);
    note_watch(fd, NOTE_FILE, IN_ALL);
    sys2(SYS_rename, NOTE_FILE, NOTE_DIR "/sub/f");
    note_saw("a file moved between watched directories", fd, "1:40:f 2:80:f 3:800");
    check("the two halves of a move share a cookie",
          note_cookies[0] != 0 && note_cookies[0] == note_cookies[1], note_cookies[0]);
    u32 first = note_cookies[0];
    sys2(SYS_chmod, NOTE_DIR "/sub/f", 0600);
    note_saw("its watch moves with it", fd, "2:4:f 3:4");

    sys2(SYS_rename, NOTE_DIR "/sub", NOTE_DIR "/moved");
    note_saw("a watched directory moved", fd, "1:40000040:sub 1:40000080:moved 2:800");
    check("another move has another cookie", note_cookies[0] != first, note_cookies[0]);
    sys2(SYS_chmod, NOTE_DIR "/moved/f", 0644);
    i64 f = sys3(SYS_open, NOTE_DIR "/moved/g", O_RDWR_CREAT_TRUNC, 0644);
    sys1(SYS_close, f);
    note_saw("it and what is in it are still watched", fd, "2:4:f 3:4 2:100:g 2:20:g 2:8:g");
    sys2(SYS_rename, NOTE_DIR "/moved/g", NOTE_DIR "/moved/f");
    note_saw("a watched file replaced", fd, "2:40:g 2:80:f 3:4 3:400 3:8000");

    f = sys3(SYS_open, NOTE_DIR "/g", O_RDWR_CREAT_TRUNC, 0644);
    sys1(SYS_close, f);
    note_read(fd);
    i64 r = sys5(SYS_renameat2, AT_FDCWD, NOTE_DIR "/g", AT_FDCWD, NOTE_DIR "/moved/f", 2);
    note_read(fd);
    check("an exchange is two moves", r == 0 && has(note_text, len(note_text),
          "1:40:g 2:80:f 2:40:f 1:80:g"), r);
    sys2(SYS_rename, NOTE_DIR "/g", NOTE_DIR "/g");
    sys2(SYS_rename, NOTE_DIR "/none", NOTE_DIR "/g");
    note_saw("a move to the same name, or of nothing", fd, "");
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_flags(void) {
    note_setup();
    sys2(SYS_symlink, "f", NOTE_DIR "/link");
    i64 fd = note_open();
    i64 f = sys2(SYS_open, NOTE_FILE, 0);
    i64 got[14] = {
        sys1(SYS_inotify_init1, 1), note_watch(fd, NOTE_FILE, 0),
        note_watch(fd, NOTE_FILE, IN_MASK_ADD | IN_MASK_CREATE | IN_OPEN), note_watch(f, NOTE_FILE, IN_ALL),
        note_watch(999, NOTE_FILE, IN_ALL), note_watch(fd, NOTE_DIR "/none", IN_ALL),
        note_watch(fd, (const char *)8, IN_ALL), note_watch(fd, NOTE_FILE, IN_ALL | IN_ONLYDIR),
        sys2(SYS_inotify_rm_watch, fd, 1), sys2(SYS_inotify_rm_watch, f, 1),
        sys2(SYS_inotify_rm_watch, 999, 1), sys3(SYS_write, fd, "x", 1),
        note_watch(fd, "", IN_ALL), note_watch(fd, NOTE_FILE, 0x1000),
    };
    const i64 want[14] = {
        -EINVAL, -EINVAL, -EINVAL, -EINVAL, -EBADF, -ENOENT, -EFAULT, -ENOTDIR, -EINVAL, -EINVAL,
        -EBADF, -EBADF, -ENOENT, -EINVAL,
    };
    int wrong = first_wrong("inotify", got, want, 14);
    check("inotify calls refuse what Linux refuses", wrong == 0, wrong);
    sys1(SYS_close, f);

    i64 wd = note_watch(fd, NOTE_FILE, IN_OPEN);
    i64 again = note_watch(fd, NOTE_DIR "/link", IN_ATTRIB);
    sys2(SYS_chmod, NOTE_FILE, 0600);
    f = sys2(SYS_open, NOTE_FILE, 0);
    sys1(SYS_close, f);
    check("one file has one watch, by any name", wd == 1 && again == 1, again);
    note_saw("a second add replaces the mask", fd, "1:4");
    again = note_watch(fd, NOTE_FILE, IN_OPEN | IN_MASK_ADD);
    sys2(SYS_chmod, NOTE_FILE, 0644);
    f = sys2(SYS_open, NOTE_FILE, 0);
    sys1(SYS_close, f);
    note_saw("IN_MASK_ADD adds to it", fd, "1:4 1:20");
    again = note_watch(fd, NOTE_FILE, IN_OPEN | IN_MASK_CREATE);
    check("IN_MASK_CREATE refuses a second watch", again == -EEXIST, again);
    wd = note_watch(fd, NOTE_DIR "/link", IN_ALL | IN_DONT_FOLLOW);
    sys1(SYS_unlink, NOTE_DIR "/link");
    check("IN_DONT_FOLLOW watches the link itself", wd == 2, wd);
    note_saw("until the link goes", fd, "2:4 2:400 2:8000");

    i64 r = sys2(SYS_inotify_rm_watch, fd, 1);
    sys2(SYS_chmod, NOTE_FILE, 0600);
    check("inotify_rm_watch", r == 0 && sys2(SYS_inotify_rm_watch, fd, 1) == -EINVAL, r);
    note_saw("a watch taken away says so", fd, "1:8000");

    note_watch(fd, NOTE_FILE, IN_ATTRIB | IN_ONESHOT);
    sys2(SYS_chmod, NOTE_FILE, 0644);
    sys2(SYS_chmod, NOTE_FILE, 0600);
    note_saw("IN_ONESHOT tells of one event", fd, "3:4 3:8000");

    note_watch(fd, NOTE_DIR, IN_MODIFY | IN_EXCL_UNLINK);
    f = sys2(SYS_open, NOTE_FILE, 1);
    sys3(SYS_write, f, "a", 1);
    sys1(SYS_unlink, NOTE_FILE);
    sys3(SYS_write, f, "b", 1);
    sys1(SYS_close, f);
    note_saw("IN_EXCL_UNLINK ends with the name", fd, "4:2:f");
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_queue(void) {
    char raw[64];
    note_setup();
    i64 fd = note_open();
    i64 other = note_open();
    note_watch(fd, NOTE_DIR, IN_ATTRIB);
    note_watch(other, NOTE_FILE, IN_ATTRIB);
    i64 r = sys3(SYS_read, fd, raw, sizeof(raw));
    check("nothing queued is EAGAIN", r == -EAGAIN, r);
    for (int i = 0; i < 3; i++) {
        sys2(SYS_chmod, NOTE_FILE, 0600 + i);
    }
    sys2(SYS_chmod, NOTE_DIR, 0700);
    int queued = 0;
    sys3(SYS_ioctl, fd, FIONREAD, &queued);
    check("the same event again is one, and FIONREAD counts bytes", queued == 48, queued);
    struct pollfd64 p = {(int)fd, 5, 0};
    r = sys3(SYS_poll, &p, 1, 0);
    check("an inotify with events polls readable", r == 1 && p.revents == 1, p.revents);
    i64 small = sys3(SYS_read, fd, raw, 16);
    i64 one = sys3(SYS_read, fd, raw, 47);
    i64 two = sys3(SYS_read, fd, raw, sizeof(raw));
    check("a read gives whole events", small == -EINVAL && one == 32 && two == 16, one);
    r = sys3(SYS_read, fd, 8, 64);
    check("a read of none to a bad buffer", r == -EAGAIN, r);
    r = sys3(SYS_poll, &p, 1, 0);
    check("one without is not", r == 0, r);
    note_saw("each instance has its own events", other, "1:4");

    i64 wait = sys0(SYS_inotify_init);
    note_watch(wait, NOTE_DIR, IN_CREATE);
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(50);
        sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
        sleep_ms(5000);
        sys1(SYS_exit, 0);
    }
    i64 began = now_ms();
    r = sys3(SYS_read, wait, raw, sizeof(raw));
    i64 took = now_ms() - began;
    check("a read waits for an event", r == 32 && ((struct in_event *)raw)->mask == 0x40000100, r);
    check("and for nothing else", took < 2500, took);
    sys2(SYS_kill, child, 9);
    sys4(SYS_wait4, child, 0, 0, 0);
    p.fd = (int)wait;
    child = sys0(SYS_fork);
    if (child == 0) {
        sleep_ms(50);
        sys1(SYS_rmdir, NOTE_DIR "/sub");
        sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
        sys1(SYS_exit, 0);
    }
    r = sys3(SYS_poll, &p, 1, 5000);
    check("so does a poll", r == 1 && p.revents == 1, r);
    sys4(SYS_wait4, child, 0, 0, 0);
    i64 ep = sys1(SYS_epoll_create1, 0);
    epoll_add(ep, 1, wait, EPOLLIN | EPOLLET, 7);
    u32 ready[3];
    i64 before = sys4(SYS_epoll_wait, ep, ready, 1, 0);
    i64 still = sys4(SYS_epoll_wait, ep, ready, 1, 0);
    sys1(SYS_rmdir, NOTE_DIR "/sub");
    sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
    sys1(SYS_rmdir, NOTE_DIR "/sub");
    i64 merged = sys4(SYS_epoll_wait, ep, ready, 1, 0);
    sys2(SYS_symlink, "f", NOTE_DIR "/link");
    i64 after = sys4(SYS_epoll_wait, ep, ready, 1, 0);
    check("an edge-triggered epoll hears each new event",
          before == 1 && still == 0 && merged == 0 && after == 1, merged * 10 + after);
    sys1(SYS_close, ep);
    sys1(SYS_close, wait);
    sys1(SYS_close, other);
    sys1(SYS_close, fd);

    i64 n = slurp("/proc/sys/fs/inotify/max_queued_events");
    int most = 0;
    for (i64 i = 0; i < n && buf[i] >= '0' && buf[i] <= '9'; i++) {
        most = most * 10 + buf[i] - '0';
    }
    check("the queue's size is in /proc", most > 0, most);
    check("so are the other two limits", slurp("/proc/sys/fs/inotify/max_user_instances") > 1 &&
          slurp("/proc/sys/fs/inotify/max_user_watches") > 1, n);
    fd = note_open();
    note_watch(fd, NOTE_FILE, IN_ALL);
    sys2(SYS_fcntl, fd, 1);
    i64 f = sys2(SYS_open, NOTE_FILE, 2);
    for (int i = 0; i < most / 2 + 2; i++) {
        sys4(SYS_pread64, f, raw, 1, 0);
        sys4(SYS_pwrite64, f, raw, 1, 0);
    }
    sys1(SYS_close, f);
    sys3(SYS_ioctl, fd, FIONREAD, &queued);
    static struct in_event all[256];
    struct in_event last = {0, 0, 0, 0};
    i64 events = 0;
    while ((r = sys3(SYS_read, fd, all, sizeof(all))) > 0) {
        events += r / 16;
        last = all[r / 16 - 1];
    }
    check("a full queue ends with IN_Q_OVERFLOW", events == most + 1 && last.wd == -1 &&
          last.mask == 0x4000 && queued == (most + 1) * 16, events);
    sys2(SYS_chmod, NOTE_FILE, 0600);
    note_saw("and takes events again once read", fd, "1:4");
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_descriptor(void) {
    static char path[32] = "/proc/self/fdinfo/";
    note_setup();
    i64 fd = note_open();
    note_watch(fd, NOTE_FILE, IN_MODIFY | IN_ONESHOT);
    note_watch(fd, NOTE_DIR, IN_ALL | IN_EXCL_UNLINK | IN_ONLYDIR);
    path[18] = (char)('0' + fd);
    i64 n = slurp(path);
    check("its fdinfo lists the watches", has(buf, n, "inotify wd:1 ino:") && has(buf, n, "inotify wd:2 ino:"), n);
    check("with their masks", has(buf, n, " mask:80000002 ignored_mask:0 ") && has(buf, n, " mask:4000fff ignored_mask:0 "), n);
    static char link[18] = "/proc/self/fd/";
    link[14] = (char)('0' + fd);
    char name[32] = {0};
    n = sys3(SYS_readlink, link, name, sizeof(name));
    check("its name in /proc", n == 18 && has(name, n, "anon_inode:inotify"), n);
    i64 copy = sys1(SYS_dup, fd);
    sys1(SYS_close, fd);
    sys2(SYS_mkdir, NOTE_DIR "/sub", 0755);
    note_saw("a dup keeps the instance", copy, "2:40000100:sub");
    sys1(SYS_close, copy);
    i64 first = -1;
    i64 made = 0;
    static i64 held[256];
    for (; made < 256; made++) {
        held[made] = note_open();
        if (held[made] < 0) {
            first = held[made];
            break;
        }
    }
    check("instances run out with EMFILE", made >= 64 && first == -EMFILE, made);
    for (i64 i = 0; i < made; i++) {
        sys1(SYS_close, held[i]);
    }
    fd = note_open();
    check("and closing them gives them back", fd >= 0, fd);
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify_exec(void) {
    note_setup();
    i64 self = sys2(SYS_open, "/proc/self/exe", 0);
    copy_file_to(self, NOTE_DIR "/g");
    sys1(SYS_close, self);
    i64 fd = note_open();
    note_watch(fd, NOTE_DIR, IN_ALL);
    int status = run_mode(NOTE_DIR "/g", "exec-check");
    note_saw("a program run", fd, "1:20:g 1:1:g 1:10:g");
    check("which ran", status != 99, status);
    sys1(SYS_close, fd);
    note_clean();
}

static void test_notify(void) {
    test_notify_exec();
    test_notify_io();
    test_notify_names();
    test_notify_moves();
    test_notify_flags();
    test_notify_queue();
    test_notify_descriptor();
}

/* Root lowers a System V IPC limit under /proc/sys/kernel, and the calls
   are held to it. Each is put back to what it read at the start. */
static void test_ipc_limits(void) {
    static const char *const paths[] = {
        "/proc/sys/kernel/msgmni", "/proc/sys/kernel/msgmax", "/proc/sys/kernel/msgmnb",
        "/proc/sys/kernel/sem", "/proc/sys/kernel/shmmax", "/proc/sys/kernel/shmmni",
    };
    static char was[6][128];
    for (int i = 0; i < 6; i++) {
        i64 n = slurp(paths[i]);
        for (i64 at = 0; at < n && at < 127; at++) {
            was[i][at] = buf[at];
        }
    }
    i64 r = write_text(paths[0], "1\n");
    i64 queue = sys2(SYS_msgget, 0, 0600);
    i64 second = sys2(SYS_msgget, 0, 0600);
    check("msgmni lowered: a queue more is ENOSPC", r == 2 && queue >= 0 && second == -28, second);
    struct { i64 type; char text[16]; } message = { 1, "0123456789" };
    r = write_text(paths[1], "10");
    i64 longer = sys4(SYS_msgsnd, queue, &message, 11, IPC_NOWAIT);
    i64 fits = sys4(SYS_msgsnd, queue, &message, 10, IPC_NOWAIT);
    check("msgmax lowered: a longer message is EINVAL", r == 2 && longer == -EINVAL && fits == 0, longer);
    sys3(SYS_msgctl, queue, IPC_RMID, 0);
    r = write_text(paths[2], "15");
    queue = sys2(SYS_msgget, 0, 0600);
    fits = sys4(SYS_msgsnd, queue, &message, 10, IPC_NOWAIT);
    i64 full = sys4(SYS_msgsnd, queue, &message, 10, IPC_NOWAIT);
    check("msgmnb lowered: a new queue holds less", r == 2 && fits == 0 && full == -EAGAIN, full);
    sys3(SYS_msgctl, queue, IPC_RMID, 0);

    r = write_text(paths[3], "4 8 2 1\n");
    check("sem takes four limits", r == 8 && reads_as(paths[3], "4\t8\t2\t1\n"), r);
    i64 wide = sys3(SYS_semget, 0, 5, 0600);
    i64 set = sys3(SYS_semget, 0, 4, 0600);
    i64 more = sys3(SYS_semget, 0, 1, 0600);
    struct { unsigned short num; short op; short flags; } ops[3] = { { 0, 1, 0 }, { 1, 1, 0 }, { 2, 1, 0 } };
    i64 three = sys3(SYS_semop, set, ops, 3);
    i64 two = sys3(SYS_semop, set, ops, 2);
    check("semmsl, semmni and semopm lowered", wide == -EINVAL && more == -28 && three == -7 && two == 0, three);
    sys3(SYS_semctl, set, 0, IPC_RMID);

    r = write_text(paths[4], "4096");
    i64 large = sys3(SYS_shmget, 0, 4097, 0600);
    i64 segment = sys3(SYS_shmget, 0, 4096, 0600);
    write_text(paths[5], "1");
    i64 another = sys3(SYS_shmget, 0, 4096, 0600);
    check("shmmax and shmmni lowered", r == 4 && large == -EINVAL && segment >= 0 && another == -28, large);
    sys3(SYS_shmctl, segment, IPC_RMID, 0);

    r = write_text(paths[0], "-1");
    check("a limit below zero is EINVAL", r == -EINVAL && reads_as(paths[0], "1\n"), r);
    for (int i = 0; i < 6; i++) {
        r = write_text(paths[i], was[i]);
        check("a limit goes back to what it was", r > 0 && reads_as(paths[i], was[i]), i);
    }
    i64 child = sys0(SYS_fork);
    if (child == 0) {
        sys3(SYS_setresuid_K, 65534, 65534, 65534);
        sys1(SYS_exit, -write_text(paths[0], "5"));
    }
    int code = exit_of(child);
    check("nobody else may write a limit", code == EACCES, code);
}

static void test_file_arguments(void) {
    test_flag_words();
    test_renameat2();
    test_old_time_calls();
    test_range_advice();
    test_execveat();
}

int main(void) {
    test_mq_signalled();
    test_eventfd();
    test_timerfd();
    test_epoll();
    test_epoll_oneshot_timer_quiet();
    test_epoll_wakes_before_its_timer();
    test_host_writes_break_cow();
    test_memfd_mmap();
    test_exec_missing_interpreter();
    test_shm();
    test_select_timerfd();
    test_signalfd();
    test_prctl();
    test_creds();
    test_signals();
    test_signal_queue();
    test_process_relations();
    test_futex_arguments();
    test_proc_files();
    test_cpu_time();
    test_misc_calls();
    test_capabilities();
    test_tsc_mode();
    test_futex_waitv();
    test_clone_vm();
    test_clone_vm_lifetimes();
    test_exec_ends_the_other_threads();
    test_truncated_mapping();
    test_regrown_mapping();
    test_futex();
    test_dev();
    test_proc();
    test_paths();
    test_link_inodes();
    test_xattr();
    root_only_rows();
    test_sticky_mkdir();
    test_fchmod_dir();
    test_fchmod_moved_dir(FCHMOD_DIR, FCHMOD_MOVED, "fchmod of a moved directory fd in the RAM tree");
    test_fchmod_moved_dir(FCHMOD_POOL_DIR, FCHMOD_POOL_MOVED, "fchmod of a moved directory fd in the pool");
    test_fchmod_dir_after_create();
    test_fchmod_file_after_another_write();
    test_file_size_limit();
    test_write_size_limit();
    test_path_fds();
    test_iovec_checks();
    test_lock_arguments();
    test_flock_open_files();
    test_flock_waits();
    test_lock_identity();
    test_lock_ranges();
    test_lock_deadlock();
    test_exec_no_format();
    test_leases();
    test_leases_held();
    test_fallocate_keep_size();
    test_chdir_through_link();
    test_dot_dot_after_link();
    test_relinked_path();
    test_slash_paths();
    test_guest_path_cap();
    test_name_max("/tmp", "a 256-byte name is ENAMETOOLONG in /tmp");
    test_name_max("/home", "a 256-byte name is ENAMETOOLONG in the pool");
    test_concurrent_long_walks();
    test_copy_range();
    test_data_and_holes("/tmp/c6-holes", "SEEK_DATA and SEEK_HOLE in the RAM tree");
    test_data_and_holes(FCHMOD_POOL_DIR "-holes", "SEEK_DATA and SEEK_HOLE in the pool");
    test_link_fd();
    test_control_buffer();
    test_batch_calls();
    test_socket_errnos();
    test_unix_datagrams();
    test_unix_seqpacket();
    test_dial_any_host();
    test_v6_loopback();
    test_multicast_groups();
    test_bind_local_only();
    test_peer_creds();
    test_msg_more();
    test_sockets_sent_to_themselves();
    test_wait_and_priority();
    test_read_ahead_coherence();
    test_read_position();
    test_ring_wait_ends();
    test_receive_limit();
    test_ring_entries_wait();
    test_kept_program_pages();
    test_wide_program();
    test_file_calls();
    test_shared_file_stores();
    test_shared_file_under_renamed_dir();
    test_linked_file_under_renamed_dir();
    test_unlinked_name_under_renamed_dir();
    test_names_in("/tmp");
    test_limits();
    test_pipe_sizes();
    test_splice_refusals();
    test_splice_moves();
    test_splice_waits();
    test_packet_pipe();
    test_whole_pipe_write();
    test_sendfile_arguments();
    test_epoll_rules();
    test_pipe_count();
    test_wakes();
    test_cost_beside_idle_tasks();
    test_startup();
    test_handlers();
    test_sigchld();
    test_a_threads_child();
    test_a_threads_fault();
    test_eof_after_a_child();
    test_watch_ends_with_its_file();
    test_epoll_edges();
    test_fifo_file();
    test_fifo_opens();
    test_nodes();
    test_pty_names();
    test_pty_lines();
    test_controlling_terminal();
    test_job_control();
    test_no_exec();
    test_file_arguments();
    test_sysv_ipc();
    test_moved_dir();
    test_notify();
    return tally("");
}

#define AT_EXECFN 31

/* The value of aux entry `key` after argv and envp at `sp`, 0 if none. */
static u64 aux_value(u64 *sp, u64 key) {
    u64 *p = sp + 1 + sp[0] + 1;
    while (*p != 0) {
        p++;
    }
    for (p++; p[0] != 0; p += 2) {
        if (p[0] == key) {
            return p[1];
        }
    }
    return 0;
}

/* 0 when AT_EXECFN is exactly `want`, 1 when there is none, 2 when it
 * names something else. */
static int execfn_is(u64 *sp, const char *want) {
    const char *name = (const char *)aux_value(sp, AT_EXECFN);
    if (name == 0) {
        return 1;
    }
    return len(name) == len(want) && has(name, len(name), want) ? 0 : 2;
}

/* truncate(2) by name cuts the pages a shared mapping of the file holds,
   as ftruncate does, when the name is a bind's (`c6test bound`, run by
   c6init in a root, /bin, with /tmp bound at /bound) and through a symlink: the cache knows
   the file by its guest name, not the host's. */
static void test_truncate_by_name(void) {
    const char *path = "/bound/c6-cut-by-name";
    const char *link = "/bound/c6-cut-by-link";
    i64 fd = sys3(SYS_open, path, O_RDWR_CREAT_TRUNC, 0644);
    sys2(SYS_ftruncate, fd, 8192);
    char *map = (char *)sys6(SYS_mmap, 0, 8192, PROT_RW, MAP_SHARED, fd, 0);
    map[0] = 'a';
    map[4096] = 'b';
    i64 r = sys2(SYS_truncate, path, 4096);
    i64 died = touch_dies_of(map + 4096);
    check("truncate by a bind's name cuts the mapped page", r == 0 && died == SIGBUS, died);
    sys1(SYS_unlink, link);
    sys2(SYS_symlink, "c6-cut-by-name", link);
    r = sys2(SYS_truncate, link, 0);
    died = touch_dies_of(map);
    check("truncate through a symlink cuts the mapped page", r == 0 && died == SIGBUS, died);
    sys2(SYS_munmap, map, 8192);
    sys1(SYS_close, fd);
    sys1(SYS_unlink, link);
    sys1(SYS_unlink, path);
}

static int bound_checks(void) {
    test_truncate_by_name();
    return tally("bound ");
}

/* argc, then argv, at the stack pointer the kernel starts with. */
void start_c(u64 *sp) {
    char **argv = (char **)(sp + 1);
    if (sp[0] > 2 && has(argv[1], len(argv[1]), "execfn-is")) {
        sys1(SYS_exit, execfn_is(sp, argv[2]));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "kept-store")) {
        sys1(SYS_exit, kept_store());
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "kept-byte")) {
        sys1(SYS_exit, kept_byte());
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "exec-check")) {
        sys1(SYS_exit, exec_check());
    }
    if (sp[0] > 2 && has(argv[1], len(argv[1]), "eof-child")) {
        sys1(SYS_exit, eof_child(argv[2]));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "bound")) {
        sys1(SYS_exit, bound_checks());
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "epoll")) {
        test_epoll_rules();
        test_epoll_edges();
        sys1(SYS_exit, tally("epoll "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "file-args")) {
        test_file_arguments();
        sys1(SYS_exit, tally("file-args "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "sysv-ipc")) {
        test_sysv_ipc();
        sys1(SYS_exit, tally("sysv-ipc "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "moved-dir")) {
        test_moved_dir();
        sys1(SYS_exit, tally("moved-dir "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "locks")) {
        test_lock_ranges();
        test_lock_deadlock();
        test_leases();
        test_leases_held();
        sys1(SYS_exit, tally("locks "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "inotify")) {
        test_notify();
        sys1(SYS_exit, tally("inotify "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "ipc-limits")) {
        test_ipc_limits();
        sys1(SYS_exit, tally("ipc-limits "));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "exec-smp")) {
        sys1(SYS_exit, exec_smp_checks(sp));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "after-wait")) {
        sys1(SYS_exit_group, after_wait());
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "alone")) {
        sys1(SYS_exit_group, exec_alone(sp));
    }
    if (sp[0] > 2 && has(argv[1], len(argv[1]), "word")) {
        sys1(SYS_exit, exec_word(sp));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "hold")) {
        sys1(SYS_exit, hold());
    }
    if (sp[0] > 2 && has(argv[1], len(argv[1]), "home")) {
        sys1(SYS_exit, home_checks(argv[2]));
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "root")) {
        sys1(SYS_exit, root_checks());
    }
    if (sp[0] > 1 && has(argv[1], len(argv[1]), "vdso")) {
        sys1(SYS_exit, vdso_after_exec(sp));
    }
    test_vdso(sp);
    sys1(SYS_exit, main());
}

__attribute__((naked)) void _start(void) {
    __asm__ __volatile__("mov %rsp, %rdi\n and $-16, %rsp\n call start_c\n hlt");
}
