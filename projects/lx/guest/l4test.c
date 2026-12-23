#define _GNU_SOURCE
/* Static musl pthread: mutex, cond, join, a futex ping-pong, and a blocked read. */
#include <pthread.h>
#include <sched.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/time.h>
#include <sys/mman.h>
#include <unistd.h>
#include <time.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <ucontext.h>
#include <poll.h>

#define FUTEX_WAIT 0
#define FUTEX_WAKE 1
#define FUTEX_PRIVATE 128

static void wr(const char *s) {
    unsigned long n = 0;
    while (s[n] != 0) {
        n++;
    }
    if (n > 0) {
        write(1, s, n);
    }
}

static void wr_u(unsigned long long v) {
    char tmp[32];
    int n = 0;
    if (v == 0) {
        wr("0");
        return;
    }
    while (v != 0 && n < 32) {
        tmp[n] = (char)('0' + (v % 10));
        v /= 10;
        n++;
    }
    while (n > 0) {
        n--;
        write(1, &tmp[n], 1);
    }
}

static unsigned long long rdtsc(void) {
    unsigned int lo;
    unsigned int hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((unsigned long long)hi << 32) | lo;
}

static int futex(int *addr, int op, int val) {
    return (int)syscall(SYS_futex, addr, op, val, 0, 0, 0);
}

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
enum { WORKERS = 4, ROUNDS = 1000 };
static pthread_cond_t cv[WORKERS];
static int steps;
static unsigned placement[WORKERS];
static int go;
static int turn;
static unsigned long long cycles;

static void *sync_worker(void *arg) {
    int id = (int)(intptr_t)arg;
    unsigned cpu;
    if (syscall(SYS_getcpu, &cpu, 0, 0) || cpu >= WORKERS) _exit(21);
    placement[id] = 1u << cpu;
    for (int i = 0; i < ROUNDS; i++) {
        if (pthread_mutex_lock(&mu)) _exit(2);
        while (steps % WORKERS != id) {
            if (pthread_cond_wait(&cv[id], &mu)) _exit(3);
        }
        steps++;
        if (pthread_cond_signal(&cv[steps % WORKERS])) _exit(4);
        if (pthread_mutex_unlock(&mu)) _exit(5);
    }
    return 0;
}

static void *pong(void *arg) {
    int me = (int)(intptr_t)arg;
    unsigned long long t0 = 0;
    int i;
    while (__atomic_load_n(&go, __ATOMIC_ACQUIRE) == 0) {
        futex(&go, FUTEX_WAIT | FUTEX_PRIVATE, 0);
    }
    if (me == 0) {
        t0 = rdtsc();
    }
    for (i = 0; i < 1000; i++) {
        for (;;) {
            int seen = __atomic_load_n(&turn, __ATOMIC_ACQUIRE);
            if (seen == me) {
                break;
            }
            futex(&turn, FUTEX_WAIT | FUTEX_PRIVATE, seen);
        }
        __atomic_store_n(&turn, 1 - me, __ATOMIC_RELEASE);
        futex(&turn, FUTEX_WAKE | FUTEX_PRIVATE, 1);
    }
    if (me == 0) {
        /* The final reply completes the last measured round trip. */
        while (__atomic_load_n(&turn, __ATOMIC_ACQUIRE) != 0) {
            futex(&turn, FUTEX_WAIT | FUTEX_PRIVATE, 1);
        }
        cycles = rdtsc() - t0;
    }
    return 0;
}

static void *other(void *arg) {
    (void)arg;
    wr("l4: other\n");
    return 0;
}

static void start(pthread_t *th, void *(*fn)(void *), void *arg) {
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 65536);
    if (pthread_create(th, &attr, fn, arg)) _exit(6);
    pthread_attr_destroy(&attr);
}

static volatile sig_atomic_t received;
static volatile int spin_until_set;

/* Spins without a syscall: only the slice timer takes the vCPU back. */
static void *spinner(void *arg) {
    (void)arg;
    while (!spin_until_set) {}
    return 0;
}

/* A task that never makes a syscall is still preempted: a sleeping thread
 * wakes beside it, and a timer signal reaches a busy child. */
static int preemption(void) {
    pthread_t th;
    start(&th, spinner, 0);
    struct timespec nap = { .tv_nsec = 20000000 };
    if (nanosleep(&nap, 0)) return 55;
    spin_until_set = 1;
    if (pthread_join(th, 0)) return 56;
    pid_t child = fork();
    if (child < 0) return 57;
    if (child == 0) {
        struct itimerval t = { .it_value = { .tv_usec = 10000 } };
        if (setitimer(ITIMER_REAL, &t, NULL)) _exit(58);
        for (;;) {}
    }
    int status;
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGALRM) return 59;
    wr("l4: preempted ok\n");
    return 0;
}

static void handle_signal(int sig) {
    received = sig;
}

static int check_handlers(void) {
    struct sigaction act = { .sa_handler = handle_signal }, old;
    if (sigaction(SIGUSR1, &act, NULL) || sigaction(SIGUSR1, NULL, &old)) return 24;
    if (old.sa_handler != handle_signal) return 25;
    if (raise(SIGUSR1) || received != SIGUSR1) return 26;
    if (sigaction(SIGALRM, &act, NULL)) return 27;
    struct itimerval t = { .it_value = { .tv_usec = 10000 } };
    if (setitimer(ITIMER_REAL, &t, NULL)) return 28;
    for (int i = 0; i < 100000 && received != SIGALRM; ++i) syscall(SYS_getpid);
    if (received != SIGALRM) return 29;
    wr("l4: signal return ok\n");
    return 0;
}

static volatile sig_atomic_t moved;

/* Returns 1 once `moved` is set, or 42 when resumed at moved_here. */
int wait_moved(void);
extern const char moved_here[];
__asm__(
    ".text\n"
    "wait_moved:\n"
    "1: mov moved(%rip), %ecx\n"
    "   test %ecx, %ecx\n"
    "   jz 1b\n"
    "   mov $1, %eax\n"
    "   ret\n"
    ".globl moved_here\n"
    "moved_here:\n"
    "   mov $42, %eax\n"
    "   ret\n");

static void move_context(int sig, siginfo_t *info, void *context) {
    (void)info;
    ucontext_t *uc = context;
    uc->uc_mcontext.gregs[REG_RIP] = (greg_t)(uintptr_t)moved_here;
    sigaddset(&uc->uc_sigmask, SIGUSR2);
    moved = sig;
}

/* A handler's changes to its ucontext are what it returns to: the
 * instruction pointer and the signal mask. */
static int handler_context(void) {
    struct sigaction act = { .sa_sigaction = move_context, .sa_flags = SA_SIGINFO };
    if (sigaction(SIGALRM, &act, NULL)) return 58;
    struct itimerval t = { .it_value = { .tv_usec = 10000 } };
    if (setitimer(ITIMER_REAL, &t, NULL)) return 59;
    if (wait_moved() != 42) return 60;
    sigset_t mask;
    if (sigprocmask(SIG_SETMASK, NULL, &mask) || !sigismember(&mask, SIGUSR2)) return 61;
    sigdelset(&mask, SIGUSR2);
    if (sigprocmask(SIG_SETMASK, &mask, NULL)) return 62;
    wr("l4: handler context ok\n");
    return 0;
}

static int never[2];

static void *blocked_reader(void *arg) {
    (void)arg;
    char c;
    read(never[0], &c, 1);
    return 0;
}

/* pthread_cancel ends a thread blocked in a cancellation point. */
static int cancel_blocked(void) {
    pthread_t th;
    void *end;
    if (pipe(never)) return 63;
    start(&th, blocked_reader, 0);
    struct timespec nap = { .tv_nsec = 20000000 };
    if (nanosleep(&nap, 0)) return 64;
    if (pthread_cancel(th) || pthread_join(th, &end)) return 65;
    if (end != PTHREAD_CANCELED) return 66;
    close(never[0]);
    close(never[1]);
    wr("l4: cancelled ok\n");
    return 0;
}

static int answered;

/* Spins until `answered`, or for 40 seconds, and returns which. */
static void *await_answer(void *arg) {
    struct timespec now, start;
    clock_gettime(CLOCK_MONOTONIC, &start);
    do {
        for (int i = 0; i < 1000000; i++) {
            if (__atomic_load_n(&answered, __ATOMIC_ACQUIRE)) return arg;
        }
        clock_gettime(CLOCK_MONOTONIC, &now);
    } while (now.tv_sec - start.tv_sec < 40);
    return 0;
}

/* The host answers a socket call while another thread keeps the caller's
 * CPU busy. Any answer will do: a guest without a network gets an error. */
static int busy_sibling(void) {
    pthread_t th;
    void *in_time;
    cpu_set_t all, one;
    CPU_ZERO(&one);
    CPU_SET(0, &one);
    if (sched_getaffinity(0, sizeof all, &all) || sched_setaffinity(0, sizeof one, &one)) return 67;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return 68;
    start(&th, await_answer, &answered);
    struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(9) };
    to.sin_addr.s_addr = htonl(0x0a000202);
    (void)sendto(fd, "x", 1, 0, (struct sockaddr *)&to, sizeof to);
    __atomic_store_n(&answered, 1, __ATOMIC_RELEASE);
    if (pthread_join(th, &in_time) || !in_time) return 69;
    close(fd);
    if (sched_setaffinity(0, sizeof all, &all)) return 70;
    wr("l4: busy sibling ok\n");
    return 0;
}

/* --- stall: `l4test stall`, with stdout a pipe nobody drains yet, stdin a
 * pipe with nothing in it, and stderr the terminal. A handler first cuts one
 * write to the full pipe short. Then one thread is stuck in a write, one in
 * a poll, and main still sleeps and makes host calls. The
 * driver feeds stdin only after `l4: ran on` and drains stdout only after
 * `l4: fed ok`, so nothing but its own input can end the poll. */
enum { STALL_BYTES = 256 * 1024, HOST_CALLS = 200 };
static char flood[STALL_BYTES];
static ssize_t flooded;

static void on_alarm(int sig) { (void)sig; }

/* A handler that runs while a write waits with some of its bytes written
 * ends the write there, SA_RESTART or not: how many those were. */
static ssize_t interrupted_write(void) {
    struct sigaction act = { .sa_handler = on_alarm, .sa_flags = SA_RESTART };
    struct itimerval soon = { .it_value = { .tv_usec = 200000 } };
    if (sigaction(SIGALRM, &act, 0) || setitimer(ITIMER_REAL, &soon, 0)) return -1;
    return write(1, flood, sizeof flood);
}

/* Writes what the interrupted write left, each time as two segments: one
 * that waits must not make the call repeat the one before it. */
static void *stuck_writer(void *arg) {
    size_t sent = (size_t)arg;
    while (sent < sizeof flood) {
        size_t left = sizeof flood - sent, head = left < 1000 ? left : 1000;
        struct iovec parts[2] = {
            { .iov_base = flood + sent, .iov_len = head },
            { .iov_base = flood + sent + head, .iov_len = left - head },
        };
        ssize_t n = writev(1, parts, 2);
        if (n <= 0) return 0;
        sent += n;
        __atomic_store_n(&flooded, sent, __ATOMIC_RELEASE);
    }
    return 0;
}

static void *stuck_poller(void *arg) {
    char got[4] = {0};
    /* The write end never has input, and must not cost the other its wait. */
    struct pollfd in[2] = { { .fd = 1, .events = POLLIN }, { .fd = 0, .events = POLLIN } };
    if (poll(in, 2, -1) != 1 || in[0].revents || !(in[1].revents & POLLIN)) return 0;
    if (read(0, got, sizeof got) != sizeof got || memcmp(got, "abcd", 4)) return 0;
    return arg;
}

static long elapsed_us(const struct timespec *from) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (now.tv_sec - from->tv_sec) * 1000000L + (now.tv_nsec - from->tv_nsec) / 1000;
}

static int stall(void) {
    pthread_t writer, poller;
    void *polled;
    struct timespec nap = { .tv_nsec = 200000000 }, from;
    struct stat root;
    char noise[8];
    memset(flood, 'x', sizeof flood);
    if (read(1, noise, sizeof noise) != -1 || errno != EBADF) return 77;
    ssize_t sent = interrupted_write();
    if (sent <= 0 || sent >= STALL_BYTES) return 76;
    start(&writer, stuck_writer, (void *)sent);
    start(&poller, stuck_poller, flood);
    if (nanosleep(&nap, 0)) return 71;
    clock_gettime(CLOCK_MONOTONIC, &from);
    for (int i = 0; i < HOST_CALLS; i++) {
        if (stat("/", &root)) return 72;
    }
    long spent = elapsed_us(&from);
    if (__atomic_load_n(&flooded, __ATOMIC_ACQUIRE)) return 73;
    dprintf(2, "l4: host call us %ld\n", spent / HOST_CALLS);
    dprintf(2, "l4: ran on\n");
    if (pthread_join(poller, &polled) || !polled) return 74;
    dprintf(2, "l4: fed ok\n");
    if (pthread_join(writer, 0) || flooded != STALL_BYTES) return 75;
    dprintf(2, "l4: unstuck ok\n");
    return 0;
}

static int queued_signals(void) {
    int sig = SIGRTMIN;
    sigset_t mask, saved, pending;
    sigemptyset(&mask);
    sigaddset(&mask, sig);
    if (sigprocmask(SIG_BLOCK, &mask, &saved)) return 33;
    for (int i = 1; i <= 2; ++i) {
        siginfo_t notice = {0};
        notice.si_signo = sig;
        notice.si_code = SI_QUEUE;
        notice.si_value.sival_int = i;
        if (syscall(SYS_rt_sigqueueinfo, getpid(), sig, &notice)) return 34;
    }
    for (int i = 1; i <= 2; ++i) {
        if (sigpending(&pending) || !sigismember(&pending, sig)) return 35;
        siginfo_t info;
        struct timespec zero = {0};
        if (sigtimedwait(&mask, &info, &zero) != sig ||
            info.si_value.sival_int != i || info.si_code != SI_QUEUE ||
            info.si_pid != getpid()) return 36;
    }
    if (sigpending(&pending) || sigismember(&pending, sig)) return 37;
    if (syscall(SYS_tgkill, getpid(), syscall(SYS_gettid), sig)) return 53;
    siginfo_t sent = {0};
    struct timespec zero = {0};
    if (syscall(SYS_rt_sigtimedwait, &mask, &sent, &zero, 8) != sig ||
        sent.si_code != SI_TKILL || sent.si_pid != getpid()) return 54;
    return sigprocmask(SIG_SETMASK, &saved, NULL) ? 38 : 0;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "busy")) return busy_sibling();
    if (argc > 1 && !strcmp(argv[1], "stall")) return stall();
    int ends[2];
    char payload[4096] = { [4095] = 42 };
    if (pipe(ends) || write(ends[1], payload, sizeof payload) != sizeof payload) return 51;
    payload[4095] = 0;
    if (read(ends[0], payload, sizeof payload) != sizeof payload || payload[4095] != 42) return 52;
    close(ends[0]);
    close(ends[1]);
    int queued = queued_signals();
    if (queued) return queued;
    /* musl's sched_getparam wrapper can report ENOSYS without a syscall. */
    struct sched_param param = { .sched_priority = -1 };
    if (syscall(SYS_sched_getscheduler, 0) != SCHED_OTHER ||
        syscall(SYS_sched_getparam, 0, &param) || param.sched_priority) return 30;
    if (syscall(SYS_sched_getparam, 0, NULL) != -1 || errno != EINVAL) return 31;
    if (syscall(SYS_sched_getscheduler, -1) != -1 || errno != EINVAL) return 32;
    pid_t child = fork();
    if (child < 0) return 12;
    if (child == 0) __builtin_trap();
    int status;
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGILL) return 13;
    wr("l4: child SIGILL ok\n");
    child = fork();
    if (child < 0) return 14;
    if (child == 0) {
        struct itimerval t = { .it_value = { .tv_usec = 10000 } };
        if (alarm(60) || alarm(0) == 0 || setitimer(ITIMER_REAL, &t, NULL)) _exit(15);
        for (;;) syscall(SYS_getpid);
    }
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGALRM) return 16;
    wr("l4: child SIGALRM ok\n");
    for (int fault = 0; fault < 2; ++fault) {
        child = fork();
        if (child < 0) return 17;
        if (child == 0) {
            if (fault) __asm__ volatile ("hlt");
            else __asm__ volatile ("xor %%eax, %%eax; mov (%%rax), %%eax" ::: "rax", "memory");
            _exit(18);
        }
        if (waitpid(child, &status, 0) != child ||
            !WIFSIGNALED(status) || WTERMSIG(status) != SIGSEGV) return 19;
    }
    wr("l4: child SIGSEGV ok\n");
    volatile unsigned char *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) return 20;
    *page = 42;
    child = fork();
    if (child < 0) return 21;
    if (child == 0) {
        if (munmap((void *)page, 1)) _exit(22);
        _exit(*page);
    }
    if (waitpid(child, &status, 0) != child || !WIFSIGNALED(status) ||
        WTERMSIG(status) != SIGSEGV || *page != 42 || munmap((void *)page, 4096)) return 23;
    wr("l4: munmap isolated\n");
    int preempted = preemption();
    if (preempted) return preempted;
    int handler_status = check_handlers();
    if (handler_status) return handler_status;
    int context_status = handler_context();
    if (context_status) return context_status;
    int cancel_status = cancel_blocked();
    if (cancel_status) return cancel_status;
    pthread_t worker;
    pthread_t a;
    pthread_t b;
    char buf[4];
    int n;

    pthread_t threads[WORKERS];
    for (int i = 0; i < WORKERS; i++) {
        if (pthread_cond_init(&cv[i], 0)) return 7;
    }
    for (int i = 0; i < WORKERS; i++) {
        start(&threads[i], sync_worker, (void *)(intptr_t)i);
    }
    for (int i = 0; i < WORKERS; i++) {
        if (pthread_join(threads[i], 0)) return 8;
    }
    if (steps != WORKERS * ROUNDS) return 9;
    unsigned seen = 0;
    for (int i = 0; i < WORKERS; i++) seen |= placement[i];
    if (seen != (1u << WORKERS) - 1) return 22;
    wr("l4: four vcpus ok\n");
    wr("l4: stress ");
    wr_u(steps);
    wr(" ok\n");
    wr("l4: sync ok\n");

    start(&a, pong, (void *)(intptr_t)0);
    start(&b, pong, (void *)(intptr_t)1);
    __atomic_store_n(&go, 1, __ATOMIC_RELEASE);
    futex(&go, FUTEX_WAKE | FUTEX_PRIVATE, 2);
    if (pthread_join(a, 0) || pthread_join(b, 0)) return 10;
    wr("l4: futex 1000 ");
    wr_u(cycles);
    wr("\n");

    /* Cross repeated VcpuRun budget boundaries without a guest halt. */
    struct timespec ts;
    for (int i = 0; i < 100001; i++) {
        if (syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &ts)) return 12;
    }
    wr("l4: resumed ok\n");

    start(&worker, other, 0);
    n = (int)read(0, buf, 4);
    wr("l4: got ");
    if (n > 0) {
        write(1, buf, (unsigned long)n);
    }
    wr("\n");
    if (pthread_join(worker, 0)) return 11;
    return 0;
}
