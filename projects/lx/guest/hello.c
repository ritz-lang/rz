#include <unistd.h>
#include <sys/syscall.h>

int main(void)
{
    syscall(999);
    write(1, "hello\n", 6);
    return 0;
}
