/* sampler RUNDIR OUT: about every 1 ms, on the host's TSC, each vCPU thread's run and run-queue wait in the
 * QEMU whose command line names RUNDIR, and when each "TSYNC <guest tsc>" line first shows in its serial file.
 * Writes: "Q pid", "S tsc cpu ran_ns waited_ns" (only when the wait grew), "G from to" when the sampler itself
 * was held up over 3 ms, "T host_tsc guest_tsc". Ends with RUNDIR/sampling. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#include <x86intrin.h>
static char run[512], serial[1024];
static int find(void) {
    DIR *d = opendir("/proc"); struct dirent *e; int got = 0; static char c[65536];
    while (!got && (e = readdir(d))) {
        int p = atoi(e->d_name); if (!p) continue;
        char n[64]; snprintf(n, 64, "/proc/%d/cmdline", p);
        int f = open(n, O_RDONLY); if (f < 0) continue;
        ssize_t r = read(f, c, sizeof c - 1); close(f); if (r <= 0) continue;
        c[r] = 0; if (!strstr(c, "qemu-system")) continue;
        for (ssize_t i = 0; i < r; i++) if (!c[i]) c[i] = ' ';
        if (!strstr(c, run)) continue;
        got = p; serial[0] = 0;
        char *s = strstr(c, "file:"); if (s) sscanf(s + 5, "%1023[^ ,]", serial);
    }
    closedir(d); return got;
}
int main(int n, char **v) {
    if (n != 3) return 2;
    snprintf(run, sizeof run, "%s", v[1]); FILE *o = fopen(v[2], "w"); char flag[600]; snprintf(flag, 600, "%s/sampling", run);
    struct timespec ms = {0, 800000}, slow = {0, 200000000};
    while (!access(flag, F_OK)) {
        int p = find(); if (!p) { nanosleep(&slow, 0); continue; }
        fprintf(o, "Q %d serial %s\n", p, serial);
        int fd[16], sfd[16], k = 0, id[16]; unsigned long long w0[16] = {0}, r0[16] = {0}; char b[256], n2[128];
        for (int tries = 0; tries < 50 && k < 4; tries++) {
            k = 0; snprintf(n2, 128, "/proc/%d/task", p); DIR *d = opendir(n2); if (!d) break; struct dirent *e;
            while ((e = readdir(d)) && k < 16) {
                int t = atoi(e->d_name); if (!t) continue;
                snprintf(n2, 128, "/proc/%d/task/%d/comm", p, t); int f = open(n2, O_RDONLY); if (f < 0) continue;
                ssize_t r = read(f, b, 255); close(f); if (r < 5) continue; b[r] = 0;
                if (strncmp(b, "CPU ", 4)) continue;
                id[k] = atoi(b + 4); snprintf(n2, 128, "/proc/%d/task/%d/schedstat", p, t); fd[k] = open(n2, O_RDONLY); snprintf(n2, 128, "/proc/%d/task/%d/stat", p, t); sfd[k++] = open(n2, O_RDONLY);
            }
            closedir(d); if (k < 4) nanosleep(&slow, 0);
        }
        int sf = -1; static char buf[1 << 16]; size_t held = 0; unsigned long long last = __rdtsc(); int live = k > 0; unsigned tick = 0;
        while (live) {
            for (int i = 0; i < k; i++) {
                ssize_t r = pread(fd[i], b, 255, 0); unsigned long long now = __rdtsc(), ran, w;
                if (r <= 0) { live = 0; break; }
                b[r] = 0; if (sscanf(b, "%llu %llu", &ran, &w) != 2) continue;
                char st = '?'; r = pread(sfd[i], b, 255, 0); if (r > 0) { b[r] = 0; char *e2 = strrchr(b, ')'); if (e2) st = e2[2]; }
                fprintf(o, "S %llu %d %llu %llu %c\n", now, id[i], ran, w, st); w0[i] = w; r0[i] = ran;
            }
            if (sf < 0 && serial[0]) sf = open(serial, O_RDONLY);
            if (sf >= 0) {
                ssize_t r; 
                while ((r = read(sf, buf + held, sizeof buf - 1 - held)) > 0) {
                    unsigned long long now = __rdtsc(); held += r; buf[held] = 0; char *at = buf, *nl;
                    while ((nl = strchr(at, '\n'))) { *nl = 0; char *t = strstr(at, "TSYNC "); if (t) fprintf(o, "T %llu %s\n", now, t + 6); at = nl + 1; }
                    held = strlen(at); memmove(buf, at, held + 1); if (held > sizeof buf / 2) held = 0;
                }
            }
            nanosleep(&ms, 0); unsigned long long now = __rdtsc();
            if (now - last > 9000000) fprintf(o, "G %llu %llu\n", last, now);
            last = now; if (!(++tick & 255)) { fflush(o); if (access(flag, F_OK)) live = 0; }
        }
        for (int i = 0; i < k; i++) { close(fd[i]); close(sfd[i]); } if (sf >= 0) close(sf); fflush(o);
    }
    fclose(o); return 0;
}
