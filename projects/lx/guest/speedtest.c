/* speedtest: what a system call, a page fault, a pipe, a fork, an exec and
 * a program's start-up cost, on lx or on Linux. harland's lx_speed.sh runs
 * the same binary on both.
 *
 * speedtest PROGRAM [ARG...]   PROGRAM is the dynamic program whose start is timed
 *
 * Each line is `speed NAME NS`: the median over ROUNDS rounds of the time
 * one operation takes. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define ROUNDS 21
#define PAGE 4096
#define PAGES 1024

static int null_fd, file_fd, ask[2], answer[2];
static char block[PAGE];
static char **program;
static char *self;

static void die(const char *what)
{
    perror(what);
    exit(1);
}

static uint64_t now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        die("clock_gettime");
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

static void reap(pid_t pid)
{
    int status;
    if (pid < 0)
        die("fork");
    if (waitpid(pid, &status, 0) != pid || status != 0) {
        fprintf(stderr, "child ended with %#x\n", status);
        exit(1);
    }
}

static void null_call(int n)
{
    while (n--)
        syscall(SYS_getppid);
}

static void null_write(int n)
{
    while (n--)
        if (write(null_fd, block, 1) != 1)
            die("write");
}

static void file_read(int n)
{
    while (n--)
        if (pread(file_fd, block, PAGE, 0) != PAGE)
            die("pread");
}

static void pipe_trip(int n)
{
    while (n--)
        if (write(ask[1], block, 1) != 1 || read(answer[0], block, 1) != 1)
            die("pipe");
}

static void page_fault(int n)
{
    for (; n > 0; n -= PAGES) {
        char *at = mmap(NULL, PAGES * PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (at == MAP_FAILED)
            die("mmap");
        madvise(at, PAGES * PAGE, MADV_NOHUGEPAGE);
        for (int i = 0; i < PAGES; i++)
            ((volatile char *)at)[i * PAGE] = 1;
        munmap(at, PAGES * PAGE);
    }
}

static void fork_wait(int n)
{
    while (n--) {
        pid_t pid = fork();
        if (pid == 0)
            _exit(0);
        reap(pid);
    }
}

static void start(char **argv)
{
    pid_t pid = fork();
    if (pid == 0) {
        dup2(null_fd, 1);
        execv(argv[0], argv);
        _exit(127);
    }
    reap(pid);
}

static void exec_static(int n)
{
    while (n--)
        start((char *[]){self, "--exit", NULL});
}

static void exec_dynamic(int n)
{
    while (n--)
        start(program);
}

static int by_value(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static void measure(const char *name, void (*run)(int), int n)
{
    double took[ROUNDS];
    run(n);
    for (int i = 0; i < ROUNDS; i++) {
        uint64_t from = now();
        run(n);
        took[i] = (double)(now() - from) / n;
    }
    qsort(took, ROUNDS, sizeof took[0], by_value);
    printf("speed %s %.0f\n", name, took[ROUNDS / 2]);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--exit"))
        return 0;
    if (argc < 2) {
        fprintf(stderr, "usage: speedtest PROGRAM [ARG...]\n");
        return 2;
    }
    self = argv[0];
    program = argv + 1;
    char path[] = "/tmp/speedtest-XXXXXX";
    null_fd = open("/dev/null", O_RDWR);
    file_fd = mkstemp(path);
    if (null_fd < 0 || file_fd < 0 || unlink(path) || write(file_fd, block, PAGE) != PAGE)
        die("files");
    if (pipe(ask) || pipe(answer))
        die("pipe");
    pid_t echo = fork();
    if (echo == 0) {
        char byte;
        close(ask[1]);
        while (read(ask[0], &byte, 1) == 1)
            if (write(answer[1], &byte, 1) != 1)
                _exit(1);
        _exit(0);
    }
    measure("getppid", null_call, 20000);
    measure("write-null", null_write, 20000);
    measure("read-4k", file_read, 20000);
    measure("pipe-round-trip", pipe_trip, 2000);
    close(ask[1]);
    reap(echo);
    measure("page-fault", page_fault, 4 * PAGES);
    measure("fork-exit-wait", fork_wait, 100);
    measure("fork-exec-static", exec_static, 50);
    measure("fork-exec-dynamic", exec_dynamic, 50);
    return 0;
}
