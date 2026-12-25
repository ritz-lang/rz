/* A console program importing by name, by ordinal and through forwarders,
   with code, read-only and writable sections, the last longer than its file bytes. */
#define IMPORT __declspec(dllimport)
IMPORT long NtWriteFile(void *file, void *event, void *apc, void *context, void *status,
                        const void *text, unsigned length, void *offset, void *key);
IMPORT void ExitProcess(unsigned code);
IMPORT void *HeapAlloc(void *heap, unsigned flags, unsigned long long size);
IMPORT void *HeapAllocTwice(void *heap, unsigned flags, unsigned long long size);
IMPORT long ByOrdinal(void);
IMPORT long ForwardedByOrdinal(void);

static const char text[] = "hello from a PE32+ image\n";
const char *volatile message = text;
volatile char scratch[0x2800];

void start(void)
{
    unsigned long long status[2];
    scratch[0] = (char)(ByOrdinal() + ForwardedByOrdinal());
    HeapAlloc(0, 0, 16);
    HeapAllocTwice(0, 0, 16);
    NtWriteFile((void *)-11, 0, 0, 0, status, message, sizeof text - 1, 0, 0);
    ExitProcess(0);
}
