#include <pthread.h>
#include <stdio.h>
#include <dlfcn.h>
#include <errno.h>
#include <string.h>
#include <limits.h>
#include <sys/mman.h>
static void *child(void *a) { return a; }
static void probe(const char *when) {
    void *h = dlopen("libgcc_s.so.1", RTLD_NOW);
    printf("%s: dlopen %s\n", when, h ? "ok" : dlerror());
    if (h) dlclose(h);
    void *m = mmap(0, 1 << 20, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    printf("%s: mmap 1M %s\n", when, m == MAP_FAILED ? strerror(errno) : "ok");
    fflush(stdout);
}
int main(void) {
    pthread_attr_t ta; pthread_attr_init(&ta);
    pthread_attr_setstacksize(&ta, PTHREAD_STACK_MIN);
    pthread_t t[1000]; int n = 0, ret = 0;
    while (n < 1000 && (ret = pthread_create(&t[n], &ta, child, 0)) == 0) n++;
    printf("created %d threads (last ret %d %s)\n", n, ret, strerror(ret));
    probe("before join");
    for (int i = 0; i < n; i++) pthread_join(t[i], 0);
    probe("after join");
    FILE *f = fopen("/proc/self/maps", "r"); int lines = 0; char b[512];
    while (f && fgets(b, sizeof b, f)) lines++;
    printf("maps lines %d\n", lines);
    return 0;
}
