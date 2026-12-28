"""Run a process tree inside a Windows Job Object.

The job is created without an inherited handle. When the launcher exits,
Windows closes the handle and terminates every process assigned to it,
including descendants such as the DSH child of the backend server.
"""

import ctypes
import subprocess
from ctypes import wintypes


KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)


def windows_api(library, name, result_type, *arg_types):
    function = getattr(library, name)
    function.restype = result_type
    function.argtypes = arg_types
    return function


close_handle = windows_api(KERNEL, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
create_job = windows_api(KERNEL, "CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR)
set_job_info = windows_api(
    KERNEL,
    "SetInformationJobObject",
    wintypes.BOOL,
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
)
assign_job = windows_api(
    KERNEL,
    "AssignProcessToJobObject",
    wintypes.BOOL,
    wintypes.HANDLE,
    wintypes.HANDLE,
)


class BasicJobLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class ExtendedJobLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicJobLimits),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class ProcessJob:
    """Windows closes this non-inheritable job handle when the launcher exits."""

    def __enter__(self):
        self.handle = create_job(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedJobLimits()
        # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        limits.BasicLimitInformation.LimitFlags = 0x2000
        if not set_job_info(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            close_handle(self.handle)
            raise error
        self.children = []
        return self

    def start(self, *args, cwd=None, config=None):
        stdin = subprocess.DEVNULL if config is None else subprocess.PIPE
        process = subprocess.Popen(
            args,
            cwd=cwd,
            stdin=stdin,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        self.children.append(process)
        if not assign_job(self.handle, int(process._handle)):
            error = ctypes.WinError(ctypes.get_last_error())
            process.kill()
            raise error
        if config is not None:
            with process.stdin as stream:
                stream.write(config.encode("utf-8"))
        return process

    def __exit__(self, *exc):
        close_handle(self.handle)
        for process in reversed(self.children):
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
