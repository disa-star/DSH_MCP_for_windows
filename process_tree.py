"""Process-tree containment for local-only stack launches."""

import ctypes
import subprocess
from ctypes import wintypes

KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)

CreateJobObjectW = KERNEL.CreateJobObjectW
CreateJobObjectW.restype = wintypes.HANDLE
CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
SetInformationJobObject = KERNEL.SetInformationJobObject
SetInformationJobObject.restype = wintypes.BOOL
SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
AssignProcessToJobObject = KERNEL.AssignProcessToJobObject
AssignProcessToJobObject.restype = wintypes.BOOL
AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
CloseHandle = KERNEL.CloseHandle
CloseHandle.restype = wintypes.BOOL
CloseHandle.argtypes = [wintypes.HANDLE]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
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


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class ProcessTree:
    def __enter__(self):
        self.handle = CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = 0x2000
        if not SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            CloseHandle(self.handle)
            raise error
        self.processes = []
        return self

    def start(self, *command, cwd=None):
        proc = subprocess.Popen(list(command), cwd=cwd, stdin=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self.processes.append(proc)
        if not AssignProcessToJobObject(self.handle, int(proc._handle)):
            error = ctypes.WinError(ctypes.get_last_error())
            proc.kill()
            raise error
        return proc

    def __exit__(self, *exc):
        for proc in reversed(self.processes):
            if proc.poll() is None:
                proc.terminate()
        for proc in reversed(self.processes):
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        CloseHandle(self.handle)
