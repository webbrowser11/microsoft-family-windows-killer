#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
msfamilymonitor_killer.py

Deletes C:\\Windows\\System32\\WpcMon.exe.

Strategy, in order:
  1. Stop WpcMonSvc and kill any surviving WpcMon.exe image.
  2. takeown + icacls + del (works with plain admin rights).
  3. If that fails, delete again under the TrustedInstaller token.
  4. If that fails, re-launch as SYSTEM via a one-shot scheduled task and
     repeat 2 and 3 there, where no DACL gets in the way.
  5. Set WpcMonSvc to Disabled and verify.

Modes:
  (no args)        run the cleanup now
  --install        register a logon scheduled task, running as SYSTEM, silent
  --uninstall      remove that task
  --check          report current state
  --system-stage   internal: the SYSTEM-side half of the fallback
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

SERVICE_NAME = "WpcMonSvc"
SERVICE_EXE  = "WpcMon.exe"
TI_PROCESS   = "TrustedInstaller.exe"
TI_SERVICE   = "TrustedInstaller"
TASK_NAME    = "msfamilymonitor_killer"

SYSTEM_ROOT = os.environ.get("SystemRoot", r"C:\Windows")
SYS32       = Path(SYSTEM_ROOT) / "System32"
TARGET      = SYS32 / SERVICE_EXE
CMD_EXE     = SYS32 / "cmd.exe"

SC_MANAGER_CONNECT    = 0x0001
SERVICE_QUERY_STATUS  = 0x0004
SERVICE_START         = 0x0010
SERVICE_STOP          = 0x0020
SERVICE_CHANGE_CONFIG = 0x0002
SERVICE_CONTROL_STOP  = 0x00000001
SERVICE_STOPPED       = 0x00000001
SERVICE_DISABLED      = 0x00000004

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_ASSIGN_PRIMARY   = 0x0001
TOKEN_DUPLICATE        = 0x0002
TOKEN_QUERY            = 0x0008
TOKEN_ADJUST_DEFAULT   = 0x0080
TOKEN_ADJUST_SESSIONID = 0x0100
TOKEN_ADJUST_PRIVILEGES = 0x0020
SE_PRIVILEGE_ENABLED   = 0x0002
SECURITY_IMPERSONATION = 2
TOKEN_PRIMARY          = 1
TH32CS_SNAPPROCESS     = 0x00000002
CREATE_NO_WINDOW       = 0x08000000
ERROR_NOT_ALL_ASSIGNED = 1300

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
shell32  = ctypes.WinDLL("shell32",  use_last_error=True)
user32   = ctypes.WinDLL("user32",   use_last_error=True)

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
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
    def __init__(self) -> None:
        self.path: Path | None = None
        for candidate in self._candidates():
            try:
                with candidate.open("a", encoding="utf-8"):
                    pass
                self.path = candidate
                break
            except OSError:
                continue

    @staticmethod
    def _candidates():
        profile = os.environ.get("USERPROFILE")
        if profile:
            yield Path(profile) / "wpcmon_del.log"
        yield Path(SYSTEM_ROOT) / "Temp" / "wpcmon_del.log"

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


def notify(title: str, message: str, icon: int = 0x10) -> None:
    """Message box, only where a human might see it."""
    if "--system-stage" in sys.argv:
        return
    try:
        user32.MessageBoxW(None, message, title, icon)
    except Exception:
        pass


# ---------------------------------------------------------------- helpers

def current_user() -> str:
    for getter in (lambda: getpass.getuser(),
                   lambda: os.environ.get("USERNAME", ""),
                   lambda: Path(os.environ.get("USERPROFILE", "x")).name):
        try:
            name = getter()
            if name:
                return name
        except Exception:
            continue
    return "unknown"


def is_system() -> bool:
    return current_user().upper() == "SYSTEM"


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def self_command() -> tuple[str, list[str]]:
    """How to re-invoke ourselves, frozen or not."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [os.path.abspath(__file__)]


def run(args, timeout: int = 120) -> int:
    completed = subprocess.run(args, capture_output=True, timeout=timeout,
                               creationflags=CREATE_NO_WINDOW)
    if completed.returncode:
        err = (completed.stderr or completed.stdout or b"").decode(
            "utf-8", "replace").strip()
        log(f"  {' '.join(args[:2])} -> {completed.returncode} {err}", "WARN")
    return completed.returncode


def enable_privilege(name: str) -> bool:
    token = wt.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                     ctypes.byref(token)):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        if not advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None):
            return False
        return ctypes.get_last_error() != ERROR_NOT_ALL_ASSIGNED
    finally:
        kernel32.CloseHandle(token)


def service_handle(access: int):
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return None
    handle = advapi32.OpenServiceW(scm, SERVICE_NAME, access)
    advapi32.CloseServiceHandle(scm)
    return handle or None


def start_service(name: str) -> None:
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        raise OSError("OpenSCManager failed")
    try:
        handle = advapi32.OpenServiceW(scm, name, SERVICE_START | SERVICE_QUERY_STATUS)
        if not handle:
            raise OSError(f"OpenService({name}) failed: {ctypes.get_last_error()}")
        try:
            advapi32.StartServiceW(handle, 0, None)
        finally:
            advapi32.CloseServiceHandle(handle)
    finally:
        advapi32.CloseServiceHandle(scm)


def stop_wpcmon() -> None:
    handle = service_handle(SERVICE_QUERY_STATUS | SERVICE_STOP)
    if handle:
        try:
            status = SERVICE_STATUS()
            if advapi32.QueryServiceStatus(handle, ctypes.byref(status)) \
                    and status.dwCurrentState != SERVICE_STOPPED:
                log(f"Stopping {SERVICE_NAME}")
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
        log(f"Service {SERVICE_NAME} not present", "WARN")
    subprocess.run(["taskkill", "/f", "/im", SERVICE_EXE],
                   capture_output=True, creationflags=CREATE_NO_WINDOW)


def disable_service() -> None:
    handle = service_handle(SERVICE_CHANGE_CONFIG)
    if not handle:
        log(f"Could not open {SERVICE_NAME} to disable", "WARN")
        return
    try:
        advapi32.ChangeServiceConfigW(handle, 0xFFFFFFFF, SERVICE_DISABLED, 0xFFFFFFFF,
                                      None, None, None, None, None, None, None)
        log(f"{SERVICE_NAME} set to Disabled")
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


# ---------------------------------------------------------------- deletion

def delete_as_admin() -> bool:
    """takeown -> icacls -> del. Needs admin, not TrustedInstaller."""
    log("Attempt 1: take ownership and delete as admin")
    run(["takeown", "/f", str(TARGET)])
    run(["icacls", str(TARGET), "/grant", "*S-1-5-32-544:F"])
    run(["icacls", str(TARGET), "/grant", "*S-1-5-18:F"])
    run(["cmd", "/c", "del", "/f", "/q", str(TARGET)])
    return not TARGET.exists()


def delete_as_trustedinstaller() -> bool:
    """Fallback: run del under the TrustedInstaller token."""
    log("Attempt 2: delete under the TrustedInstaller token")
    if not enable_privilege("SeDebugPrivilege"):
        log("  SeDebugPrivilege unavailable", "WARN")
    enable_privilege("SeImpersonatePrivilege")

    try:
        start_service(TI_SERVICE)
    except OSError as exc:
        log(f"  could not start {TI_SERVICE}: {exc}", "WARN")

    pid = wait_for_pid(TI_PROCESS, 25)
    if not pid:
        log("  TrustedInstaller never appeared", "WARN")
        return False

    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        log(f"  OpenProcess failed: {ctypes.get_last_error()}", "WARN")
        return False

    h_token = wt.HANDLE()
    h_dup = wt.HANDLE()
    try:
        # Request TOKEN_DUPLICATE explicitly. MAXIMUM_ALLOWED can hand back a
        # handle that lacks it, which is what produced error 5 before.
        if not advapi32.OpenProcessToken(h_proc, TOKEN_DUPLICATE | TOKEN_QUERY,
                                         ctypes.byref(h_token)):
            log(f"  OpenProcessToken failed: {ctypes.get_last_error()}", "WARN")
            return False
        if not advapi32.DuplicateTokenEx(
                h_token,
                TOKEN_ASSIGN_PRIMARY | TOKEN_DUPLICATE | TOKEN_QUERY
                | TOKEN_ADJUST_DEFAULT | TOKEN_ADJUST_SESSIONID,
                None, SECURITY_IMPERSONATION, TOKEN_PRIMARY, ctypes.byref(h_dup)):
            log(f"  DuplicateTokenEx failed: {ctypes.get_last_error()}", "WARN")
            return False

        startup = STARTUPINFOW()
        startup.cb = ctypes.sizeof(startup)
        info = PROCESS_INFORMATION()
        command = (f'"{CMD_EXE}" /d /c "cd /d {SYS32}'
                   f' && takeown /f {SERVICE_EXE}'
                   f' && icacls {SERVICE_EXE} /grant *S-1-5-32-544:F'
                   f' && icacls {SERVICE_EXE} /grant *S-1-5-18:F'
                   f' && del /f /q {SERVICE_EXE}"')
        if not advapi32.CreateProcessWithTokenW(
                h_dup, 0, None, command, CREATE_NO_WINDOW, None,
                str(SYS32), ctypes.byref(startup), ctypes.byref(info)):
            log(f"  CreateProcessWithTokenW failed: {ctypes.get_last_error()}", "WARN")
            return False
        try:
            kernel32.WaitForSingleObject(info.hProcess, 60000)
            code = wt.DWORD()
            kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            log(f"  child exit code {code.value}")
        finally:
            kernel32.CloseHandle(info.hThread)
            kernel32.CloseHandle(info.hProcess)
    finally:
        if h_dup:
            kernel32.CloseHandle(h_dup)
        if h_token:
            kernel32.CloseHandle(h_token)
        kernel32.CloseHandle(h_proc)
    return not TARGET.exists()


def escalate_to_system() -> bool:
    """Re-run ourselves as SYSTEM through a one-shot scheduled task."""
    log("Attempt 3: re-running as SYSTEM via a one-shot task")
    exe, prefix = self_command()
    command = subprocess.list2cmdline([exe, *prefix, "--system-stage"])
    if run(["schtasks", "/create", "/tn", TASK_NAME + "_once", "/tr", command,
            "/sc", "once", "/st", "00:00", "/ru", "SYSTEM", "/rl", "HIGHEST",
            "/f"]) != 0:
        return False
    try:
        if run(["schtasks", "/run", "/tn", TASK_NAME + "_once"]) != 0:
            return False
        deadline = time.time() + 90
        while time.time() < deadline:
            if not TARGET.exists():
                return True
            time.sleep(1)
        return not TARGET.exists()
    finally:
        run(["schtasks", "/delete", "/tn", TASK_NAME + "_once", "/f"])


def cleanup() -> int:
    stop_wpcmon()

    if not TARGET.exists():
        log("Target already gone")
        disable_service()
        return 0

    if is_system() or is_admin():
        if delete_as_admin():
            disable_service()
            log("Success: deleted with admin rights")
            return 0

    if delete_as_trustedinstaller():
        disable_service()
        log("Success: deleted under the TrustedInstaller token")
        return 0

    if not is_system() and escalate_to_system():
        disable_service()
        log("Success: deleted as SYSTEM")
        return 0

    if not TARGET.exists():
        disable_service()
        return 0

    return 1


# ---------------------------------------------------------------- modes

def install() -> int:
    exe, prefix = self_command()
    command = subprocess.list2cmdline([exe, *prefix])
    if run(["schtasks", "/create", "/tn", TASK_NAME, "/tr", command,
            "/sc", "onlogon", "/delay", "0000:20", "/ru", "SYSTEM",
            "/rl", "HIGHEST", "/f"]) != 0:
        return 1
    log(f"Logon task '{TASK_NAME}' installed (runs as SYSTEM, no UAC prompt)")
    if "--system-stage" not in sys.argv:
        notify("msfamilymonitor_killer",
               "Logon task installed.\n\nRemove the exe from shell:startup if "
               "you put it there, or it will run twice.", 0x40)
    return 0


def uninstall() -> int:
    run(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
    log(f"Task '{TASK_NAME}' removed")
    return 0


def check() -> int:
    log(f"target present: {TARGET.exists()}")
    log(f"service state: {service_state_name()}")
    log(f"task present: {task_exists()}")
    return 0 if not TARGET.exists() else 1


def service_state_name() -> str:
    handle = service_handle(SERVICE_QUERY_STATUS)
    if not handle:
        return "missing"
    try:
        status = SERVICE_STATUS()
        if not advapi32.QueryServiceStatus(handle, ctypes.byref(status)):
            return "unreadable"
        return {1: "stopped", 2: "start-pending", 3: "stop-pending",
                4: "running"}.get(status.dwCurrentState, str(status.dwCurrentState))
    finally:
        advapi32.CloseServiceHandle(handle)


def task_exists() -> bool:
    return subprocess.run(["schtasks", "/query", "/tn", TASK_NAME],
                          capture_output=True,
                          creationflags=CREATE_NO_WINDOW).returncode == 0


# ---------------------------------------------------------------- entry

def main() -> int:
    log("=" * 60)
    log(f"start | user={current_user()} | admin={is_admin()} | args={sys.argv[1:]}")

    if "--install" in sys.argv:
        return install()
    if "--uninstall" in sys.argv:
        return uninstall()
    if "--check" in sys.argv:
        return check()

    if not is_admin() and not is_system():
        log("Not elevated, relaunching through UAC")
        exe, prefix = self_command()
        shell32.ShellExecuteW(None, "runas", exe,
                              subprocess.list2cmdline(prefix + sys.argv[1:]),
                              str(SYS32), 1)
        return 0

    code = cleanup()
    if code:
        notify("WpcMon cleanup failed",
               f"WpcMon.exe is still present.\n\nLog: {log.path}")
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        log(f"Unhandled error: {exc!r}", "ERROR")
        notify("WpcMon cleanup failed", f"Unhandled error: {exc!r}")
        sys.exit(1)
