/* The shape of kernel32.dll: code of its own, imports from ntdll.dll, and
   exports that forward there by name, by ordinal and through itself
   (build.sh names the forwarders). Prefers the base ntdll.dll prefers. */
#define IMPORT __declspec(dllimport)
IMPORT long NtTerminateProcess(void *process, long status);

__declspec(dllexport) void ExitProcess(unsigned code)
{
    NtTerminateProcess((void *)-1, (long)code);
}

__declspec(dllexport) void (*const ExitTable[1])(unsigned) = { ExitProcess };
