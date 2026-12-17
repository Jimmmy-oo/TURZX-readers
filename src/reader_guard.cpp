// Wait on a process handle. No polling, timers, hooks or background service.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR args, int) {
    wchar_t *tail = nullptr;
    unsigned long pid = wcstoul(args, &tail, 10);
    if (!pid || (*tail && wcscmp(tail,L" recovered"))) return 2;
    const bool recovered = *tail != 0;
    HANDLE process = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!process) return 3;
    wchar_t file[MAX_PATH], path[MAX_PATH];
    DWORD count = MAX_PATH;
    DWORD len = GetModuleFileNameW(nullptr,path,MAX_PATH);
    if (!len || len>=MAX_PATH || !QueryFullProcessImageNameW(process,0,file,&count)) return 4;
    auto sep = wcsrchr(path,L'\\');
    if (!sep) return 5;
    *sep=0;
    sep=wcsrchr(path,L'\\');
    if (!sep || _wcsicmp(sep,L"\\_internal")) return 5;
    *sep=0;
    wchar_t expected[MAX_PATH];
    if (swprintf_s(expected,L"%s\\TurzxReader.exe",path)<0 || _wcsicmp(expected,file)) return 5;
    ULONGLONG start = GetTickCount64();
    DWORD code=0;
    if (WaitForSingleObject(process,INFINITE)!=WAIT_OBJECT_0 ||
            !GetExitCodeProcess(process,&code)) return 6;
    CloseHandle(process);
    // Clean exits, shutdown and repeated startup failures must stay stopped.
    if (code==0 || code==0xc000013a || code==0xffffffff ||
            (recovered && GetTickCount64()-start < 120000)) return 0;
    Sleep(1000);
    wchar_t cmd[2*MAX_PATH];
    swprintf_s(cmd,L"\"%s\" --tray --recovered",file);
    STARTUPINFOW si={sizeof(si)};
    PROCESS_INFORMATION pi={};
    if (!CreateProcessW(file,cmd,nullptr,nullptr,FALSE,0,nullptr,path,&si,&pi)) return 7;
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return 0;
}
