/* gdbprog: what suite lx-alpine's gdb debugs (harland's tools/lx_fixtures.py
 * GDB_RUN): a call to break in, a global to set, an exit status to change.
 * Built in alpine:3.25 from /suite, where the suite's tree puts this file,
 * so gdb finds the source by the path the debug information names:
 *   cd /suite && gcc -g -O0 -static -no-pie -o gdbprog gdbprog.c
 * gdbprog-pie is the same source as a static PIE, which gdb relocates:
 *   cd /suite && gcc -g -O0 -static-pie -o gdbprog-pie gdbprog.c
 */
#include <stdio.h>

int counter = 1;

int add(int a, int b) { return a + b; }

int main(void) {
    int x = add(counter, 2);
    printf("x=%d\n", x);
    return x;
}
