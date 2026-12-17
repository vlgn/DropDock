#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE prev, LPWSTR args, int show) {
    wchar_t path[32768], cmd[32768];
    DWORD size = GetModuleFileNameW(NULL, path, 32768);
    if (!size || size >= 16000) return 1;
    *wcsrchr(path, L'\\') = 0;
    swprintf(cmd, 32768, L"\"%ls\\runtime\\pythonw.exe\" -E -s -B \"%ls\\app\\dropdock.py\"", path, path);
    STARTUPINFOW startup = { .cb = sizeof(STARTUPINFOW) };
    PROCESS_INFORMATION process;
    if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, path, &startup, &process)) {
        MessageBoxW(NULL, L"Extract the complete ZIP before starting DropDock.", L"DropDock", MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
