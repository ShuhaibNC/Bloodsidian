#include <stdint.h>

/* Only tools/build_release.py supplies this header, in an isolated build tree.
   A developer build must never replace itself with a published binary. */
#if defined(_WIN32) && __has_include("bv_portable.h")
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include "bv_portable.h"

int32_t bv_portable_update(void) {
    wchar_t exe[32768], installed[32768], system[MAX_PATH], shell[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, exe, 32768);
    if (!n || n >= 32768 || GetEnvironmentVariableW(L"BLOODSIDIAN_NO_UPDATE", NULL, 0)) return 0;
    DWORD base = GetEnvironmentVariableW(L"LOCALAPPDATA", installed, 32768);
    if (!base || base >= 32768 - 64) return 0;
    wcscat(installed, L"\\Programs\\Bloodsidian\\bloodsidian.exe");
    if (!_wcsicmp(exe, installed)) return 0;

    DWORD len = GetSystemDirectoryW(system, MAX_PATH);
    if (!len || len >= MAX_PATH - 48) return 0;
    wcscpy(shell, system);
    wcscat(shell, L"\\WindowsPowerShell\\v1.0\\powershell.exe");
    /* At GUI shutdown the child inherits the path as data, never as shell syntax. */
    if (!SetEnvironmentVariableW(L"BLOODSIDIAN_PORTABLE_EXE", exe)) return 0;
    STARTUPINFOW si = { .cb = sizeof(si) };
    PROCESS_INFORMATION pi = {0};
    BOOL started = CreateProcessW(shell, bv_update_command, NULL, NULL, FALSE,
                                  CREATE_NO_WINDOW, NULL, system, &si, &pi);
    SetEnvironmentVariableW(L"BLOODSIDIAN_PORTABLE_EXE", NULL);
    if (!started) return 0;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 1;
}
#else
int32_t bv_portable_update(void) { return 0; }
#endif
