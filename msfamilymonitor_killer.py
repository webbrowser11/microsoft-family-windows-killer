#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wpcmon_killer.py

Deletes C:\\Windows\\System32\\WpcMon.exe as NT SERVICE\\TrustedInstaller.

Sequence:
  1. Elevate (UAC) if not already admin.
  2. Stop + kill WpcMonSvc / WpcMon.exe so the image isn't locked.
  3. Start the TrustedInstaller service, steal its process token.
  4. CreateProcessWithTokenW(cmd.exe /c "cd /d System32 && del /f /q WpcMon.exe").
  5. Fallback: takeown + icacls as TI, retry delete.
  6. Set WpcMonSvc to Disabled, verify, log everything.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import getpass
import os
import subprocess
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------- constants

SERVICE_NAME = "WpcMonSvc"
SERVICE_EXE  = "WpcMon.exe"
TI_PROCESS   = "TrustedInstaller.exe"
TI_SERVICE   = "TrustedInstaller"

SYSTEM_ROOT = os.environ.get("SystemRoot", r"C:\Windows")
SYS32       = Path(SYSTEM_ROOT) / "System32"
TARGET      = SYS32 / SERVICE_EXE
CMD_EXE     = SYS32 / "cmd.exe"

SC_MANAGER_CONNECT        = 0x0001
SERVICE_QUERY_STATUS      = 0x0004
SERVICE_START             = 0x0010
SERVICE_STOP              = 0x0020
SERVICE_CHANGE_CONFIG     = 0x0002
SERVICE_CONTROL_STOP      = 0x00000001
SERVICE_STOPPED           = 0x00000001
SERVICE_RUNNING           = 0x00000004
SERVICE_DISABLED          = 0x00000004

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAXIMUM_ALLOWED           = 0x02000000
TOKEN_ASSIGN_PRIMARY      = 0x0001
TOKEN_DUPLICATE           = 0x0002
TOKEN_QUERY               = 0x0008
TOKEN_ADJUST_DEFAULT      = 0x0080
TOKEN_ADJUST_SESSIONID    = 0x0100
TOKEN_ADJUST_PRIVILEGES   = 0x0020
SE_PRIVILEGE_ENABLED      = 0x0002
SECURITY_IMPERSONATION    = 2
TOKEN_PRIMARY             = 1
TH32CS_SNAPPROCESS        = 0x00000002
INFINITE                  = 0xFFFFFFFF
CREATE_NO_WINDOW          = 0x08000000

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
shell32  = ctypes.WinDLL("shell32",  use_last_error=True)
user32   = ctypes.WinDLL("user32",   use_last_error=True)

# ---------------------------------------------------------------- prototypes

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.c_void_p]
kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.c_void_p]

advapi32.OpenSCManagerW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]
advapi32.OpenSCManagerW.restype = wt.HANDLE
advapi32.OpenServiceW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.DWORD]
advapi32.OpenServiceW.restype = wt.HANDLE
advapi32.CloseServiceHandle.argtypes = [wt.HANDLE]
advapi32.QueryServiceStatus.argtypes = [wt.HANDLE, ctypes.c_void_p]
advapi32.StartServiceW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p]
advapi32.ControlService.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p]
advapi32.ChangeServiceConfigW.argtypes = [
    wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR,
    ctypes.c_void_p, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR]
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.DuplicateTokenEx.argtypes = [
    wt.HANDLE, wt.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(wt.HANDLE)]
advapi32.CreateProcessWithTokenW.argtypes = [
    wt.HANDLE, wt.DWORD, wt.LPCWSTR, wt.LPWSTR, wt.DWORD, wt.LPVOID,
    wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
advapi32.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p]
advapi32.AdjustTokenPrivileges.argtypes = [
    wt.HANDLE, wt.BOOL, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p]

shell32.IsUserAnAdmin.restype = wt.BOOL
shell32.ShellExecuteW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int]
user32.MessageBoxW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]


# ---------------------------------------------------------------- structures

class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [("dwServiceType", wt.DWORD), ("dwCurrentState", wt.DWORD),
                ("dwControlsAccepted", wt.DWORD), ("dwWin32ExitCode", wt.DWORD),
                ("dwServiceSpecificExitCode", wt.DWORD), ("dwCheckPoint", wt.DWORD),
                ("dwWaitHint", wt.DWORD)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR),
                ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
                ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD),
                ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
                ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE),
                ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
                ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wt.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]


# ---------------------------------------------------------------- logging

class Log:
    """Append-only log; falls back to C:\\Windows\\Temp if the profile is unusable."""

    def __init__(self) -> None:
        self.path: Path | None = None
        candidates = []
        profile = os.environ.get("USERPROFILE")
        if profile:
            candidates.append(Path(profile) / "wpcmon_del.log")
        candidates.append(Path(SYSTEM_ROOT) / "Temp" / "wpcmon_del.log")
        for candidate in candidates:
            try:
                with candidate.open("a", encoding="utf-8"):
                    pass
                self.path = candidate
                break
            except OSError:
                continue

    def __call__(self, message: str, level: str = "INFO") -> None:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{level}] {message}"
        if self.path is not None:
            try:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass
        try:
            if sys.stdout is not None:
                print(line)
        except Exception:
            pass


log = Log()


def fail(message: str, notify: bool = True) -> int:
    log(message, "ERROR")
    if notify:
        try:
            user32.MessageBoxW(None, message, "WpcMon cleanup failed", 0x10)
        except Exception:
            pass
    return 1


# ---------------------------------------------------------------- helpers

def current_user() -> str:
    """Best-effort interactive username, never raises."""
    for getter in (
        lambda: getpass.getuser(),
        lambda: os.environ.get("USERNAME", ""),
        lambda: Path(os.environ.get("USERPROFILE", "x")).name,
    ):
        try:
            name = getter()
            if name:
                return name
        except Exception:
            continue
    return "unknown"


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate() -> None:
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, sys.argv[1:]
    else:
        exe, args = sys.executable, [os.path.abspath(__file__)] + sys.argv[1:]
    shell32.ShellExecuteW(None, "runas", exe, subprocess.list2cmdline(args),
                          str(SYS32), 1)


def enable_privilege(name: str) -> None:
    """Enable a privilege on our own token (best effort)."""
    token = wt.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                     ctypes.byref(token)):
        return
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
    finally:
        kernel32.CloseHandle(token)


def service_handle(access: int):
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return None
    handle = advapi32.OpenServiceW(scm, SERVICE_NAME, access)
    advapi32.CloseServiceHandle(scm)
    return handle or None


def service_state() -> int | None:
    handle = service_handle(SERVICE_QUERY_STATUS)
    if not handle:
        return None
    try:
        status = SERVICE_STATUS()
        if not advapi32.QueryServiceStatus(handle, ctypes.byref(status)):
            return None
        return status.dwCurrentState
    finally:
        advapi32.CloseServiceHandle(handle)


def start_service(name: str = TI_SERVICE) -> None:
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        raise OSError("OpenSCManager failed")
    try:
        handle = advapi32.OpenServiceW(scm, name, SERVICE_START | SERVICE_QUERY_STATUS)
        if not handle:
            raise OSError(f"OpenService({name}) failed: {ctypes.get_last_error()}")
        try:
            advapi32.StartServiceW(handle, 0, None)  # 1056 = already running, fine
        finally:
            advapi32.CloseServiceHandle(handle)
    finally:
        advapi32.CloseServiceHandle(scm)


def stop_wpcmon() -> None:
    """Stop the service and kill any surviving image so the file unlocks."""
    handle = service_handle(SERVICE_QUERY_STATUS | SERVICE_STOP)
    if handle:
        try:
            status = SERVICE_STATUS()
            if advapi32.QueryServiceStatus(handle, ctypes.byref(status)):
                if status.dwCurrentState != SERVICE_STOPPED:
                    log(f"Stopping {SERVICE_NAME} ...")
                    advapi32.ControlService(handle, SERVICE_CONTROL_STOP, ctypes.byref(status))
                    deadline = time.time() + 15
                    while time.time() < deadline:
                        advapi32.QueryServiceStatus(handle, ctypes.byref(status))
                        if status.dwCurrentState == SERVICE_STOPPED:
                            break
                        time.sleep(0.25)
        finally:
            advapi32.CloseServiceHandle(handle)
    else:
        log(f"Service {SERVICE_NAME} not present, skipping stop", "WARN")

    subprocess.run(["taskkill", "/f", "/im", SERVICE_EXE],
                   capture_output=True, creationflags=CREATE_NO_WINDOW)


def disable_service() -> None:
    handle = service_handle(SERVICE_CHANGE_CONFIG)
    if not handle:
        log(f"Could not open {SERVICE_NAME} to disable it", "WARN")
        return
    try:
        advapi32.ChangeServiceConfigW(handle, 0xFFFFFFFF, SERVICE_DISABLED, 0xFFFFFFFF,
                                      None, None, None, None, None, None, None)
        log(f"{SERVICE_NAME} start type set to Disabled")
    finally:
        advapi32.CloseServiceHandle(handle)


def find_pid(exe_name: str) -> int | None:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == wt.HANDLE(-1).value:
        return None
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return None
        while True:
            if entry.szExeFile.lower() == exe_name.lower():
                return entry.th32ProcessID
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                return None
    finally:
        kernel32.CloseHandle(snapshot)


def wait_for_pid(exe_name: str, timeout: float) -> int | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        pid = find_pid(exe_name)
        if pid:
            return pid
        time.sleep(0.3)
    return None


def run_as_trustedinstaller(command: str, timeout_ms: int = 60000) -> int:
    """Run `command` (cmd.exe syntax) under the TrustedInstaller token."""
    enable_privilege("SeDebugPrivilege")
    enable_privilege("SeImpersonatePrivilege")

    pid = wait_for_pid(TI_PROCESS, 25)
    if not pid:
        raise RuntimeError(f"{TI_PROCESS} never appeared")

    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        raise OSError(f"OpenProcess({pid}) failed: {ctypes.get_last_error()}")
    h_token = wt.HANDLE()
    h_dup = wt.HANDLE()
    try:
        if not advapi32.OpenProcessToken(h_proc, MAXIMUM_ALLOWED, ctypes.byref(h_token)):
            raise OSError(f"OpenProcessToken failed: {ctypes.get_last_error()}")
        if not advapi32.DuplicateTokenEx(
                h_token,
                TOKEN_ASSIGN_PRIMARY | TOKEN_DUPLICATE | TOKEN_QUERY
                | TOKEN_ADJUST_DEFAULT | TOKEN_ADJUST_SESSIONID,
                None, SECURITY_IMPERSONATION, TOKEN_PRIMARY, ctypes.byref(h_dup)):
            raise OSError(f"DuplicateTokenEx failed: {ctypes.get_last_error()}")

        startup = STARTUPINFOW()
        startup.cb = ctypes.sizeof(startup)
        info = PROCESS_INFORMATION()
        full_cmd = f'"{CMD_EXE}" /d /c "{command}"'

        log(f"CreateProcessWithTokenW: {full_cmd}")
        if not advapi32.CreateProcessWithTokenW(
                h_dup, 0, None, full_cmd, CREATE_NO_WINDOW, None,
                str(SYS32), ctypes.byref(startup), ctypes.byref(info)):
            raise OSError(f"CreateProcessWithTokenW failed: {ctypes.get_last_error()}")
        try:
            kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
            code = wt.DWORD()
            kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            return code.value
        finally:
            kernel32.CloseHandle(info.hThread)
            kernel32.CloseHandle(info.hProcess)
    finally:
        if h_dup:
            kernel32.CloseHandle(h_dup)
        if h_token:
            kernel32.CloseHandle(h_token)
        kernel32.CloseHandle(h_proc)


# ---------------------------------------------------------------- main

def main() -> int:
    user = current_user()
    log("=" * 60)
    log(f"wpcmon_killer start | user={user} | admin={is_admin()} | target={TARGET}")

    if not is_admin():
        log("Not elevated, relaunching through UAC")
        elevate()
        return 0

    if not TARGET.exists():
        log("Target already gone, nothing to do")
        disable_service()
        return 0

    stop_wpcmon()
    start_service(TI_SERVICE)

    # Primary attempt: cd into System32, then delete relative to it.
    exit_code = run_as_trustedinstaller(
        f"cd /d {SYS32} && del /f /q {SERVICE_EXE}")
    log(f"del exit code: {exit_code}")

    if TARGET.exists():
        log("Still present, taking ownership as TrustedInstaller and retrying", "WARN")
        run_as_trustedinstaller(
            f"cd /d {SYS32} && takeown /f {SERVICE_EXE}"
            f" && icacls {SERVICE_EXE} /grant *S-1-5-32-544:F"
            f" && del /f /q {SERVICE_EXE}")

    if TARGET.exists():
        return fail(f"{TARGET} is still present. See log: {log.path}")

    disable_service()
    log("Success: WpcMon.exe deleted, WpcMonSvc disabled")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        sys.exit(fail(f"Unhandled error: {exc!r}"))
