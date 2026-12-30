/* gdbprog: what suite lx-alpine's gdb debugs (harland's tools/lx_fixtures.py
 * GDB_RUN). Built in alpine:3.25 from /suite, so gdb finds this source by its
 * debug path: `gcc -g -O0 -static -no-pie` (gdbprog), `-static-pie` (gdbprog-pie).
 * The binaries are checked in and suite_checks.py reads their lines: keep add
 * on line 11, or rebuild both and update the checks.
 */
#include <stdio.h>

int counter = 1;

int add(int a, int b) { return a + b; }

int main(void) {
    int x = add(counter, 2);
    printf("x=%d\n", x);
    return x;
}
