#include "count.h"

int count_stream(FILE *input) {
    unsigned long bytes = 0, lines = 0;
    int ch;
    while ((ch = getc(input)) != EOF) {
        bytes++;
        if (ch == '\n') lines++;
    }
    if (ferror(input)) return 1;
    return printf("{\"bytes\":%lu,\"lines\":%lu}\n", bytes, lines) < 0;
}
