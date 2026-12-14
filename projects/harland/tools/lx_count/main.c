#include "count.h"

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    FILE *input = fopen(argv[1], "rb");
    if (!input) return 1;
    int status = count_stream(input);
    if (fclose(input)) return 1;
    return status;
}
