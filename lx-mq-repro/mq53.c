#include <stdio.h>
#include <mqueue.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>
#include <string.h>
#include <signal.h>
#include <errno.h>
#include <time.h>
static void h(int s) { (void)s; }
static int once(int n) {
    char name[64]; char buf[64]; struct mq_attr a = { .mq_maxmsg = 1, .mq_msgsize = 40 };
    sprintf(name, "/mq53_%d_%d", getpid(), n);
    mqd_t q = mq_open(name, O_CREAT | O_RDWR, 0600, &a);
    if (q == (mqd_t)-1) { printf("open %s\n", strerror(errno)); return 2; }
    pid_t pid = fork();
    if (pid == 0) { sleep(1); kill(getppid(), SIGABRT); _exit(0); }
    struct sigaction act = { .sa_handler = h }; sigemptyset(&act.sa_mask);
    sigaction(SIGABRT, &act, 0);
    struct timespec t0, t1; clock_gettime(CLOCK_MONOTONIC, &t0);
    struct timespec ts = { .tv_sec = time(NULL) + 5 };
    int r = mq_timedreceive(q, buf, sizeof buf, NULL, &ts); int e = errno;
    clock_gettime(CLOCK_MONOTONIC, &t1);
    long ms = (t1.tv_sec - t0.tv_sec) * 1000 + (t1.tv_nsec - t0.tv_nsec) / 1000000;
    waitpid(pid, 0, 0); mq_close(q); mq_unlink(name);
    if (r != -1 || e != EINTR) { printf("iter %d: r=%d errno=%s after %ld ms\n", n, r, strerror(e), ms); fflush(stdout); return 1; }
    return 0;
}
int main(void) {
    int fails = 0;
    for (int i = 0; i < 40; i++) fails += once(i) != 0;
    printf("loop53 fails=%d of 40\n", fails); fflush(stdout);
    return 0;
}
