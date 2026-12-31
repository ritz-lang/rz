#include <stdio.h>
#include <mqueue.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>
#include <string.h>
#include <signal.h>
#include <errno.h>
#include <stdint.h>
#include <time.h>
static void h(int s) { (void)s; }
#define P(...) do { printf(__VA_ARGS__); fflush(stdout); } while (0)
int main(void) {
    char name[64]; struct mq_attr a = { .mq_maxmsg = 5, .mq_msgsize = 40 };
    sprintf(name, "/mqr_%d", getpid());
    mqd_t q = mq_open(name, O_CREAT | O_RDWR, 0600, &a);
    if (q == (mqd_t)-1) { P("mq_open: %s\n", strerror(errno)); return 2; }
    struct sigaction act = { .sa_handler = h }; sigemptyset(&act.sa_mask);
    sigaction(SIGABRT, &act, 0);
    pid_t pid = fork();
    if (pid == 0) {
        struct timespec ts = { .tv_sec = INT64_MAX, .tv_nsec = 0 };
        sleep(1);
        for (int i = 0; i < 6; i++) {
            P("child send %d\n", i);
            if (mq_timedsend(q, "0123456789", 10, 1, &ts) == -1) { P("child send %d: %s\n", i, strerror(errno)); return errno == EINTR ? 1 : 0; }
            kill(getppid(), SIGABRT);
        }
        P("child never blocked\n"); return 0;
    }
    for (int j = 0; j < 6; j++) {
        unsigned left = sleep(3);
        P("parent sleep %d left %u\n", j, left);
        if (left == 0) { P("parent kills child\n"); kill(pid, SIGABRT); break; }
    }
    int st; pid_t w = waitpid(pid, &st, 0);
    P("parent waited %d status %x\n", (int)w, st);
    mq_close(q); mq_unlink(name);
    return 0;
}
