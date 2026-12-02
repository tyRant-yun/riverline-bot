"""Windows working-set measurements using the existing OS, no installed dependency."""
import ctypes
from ctypes import wintypes
import os


def working_set(pid=None):
    if os.name != 'nt':
        return {'rssBytes': None, 'peakRssBytes': None, 'method': 'unsupported-OS'}

    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
    kernel, psapi = ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('psapi', use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    handle = kernel.GetCurrentProcess() if pid is None else kernel.OpenProcess(0x410, False, pid)
    if not handle:
        raise OSError('OpenProcess memory measurement failed')
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    try:
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            raise OSError('GetProcessMemoryInfo failed')
        return {'rssBytes': counters.WorkingSetSize, 'peakRssBytes': counters.PeakWorkingSetSize,
                'method': 'Windows GetProcessMemoryInfo working set'}
    finally:
        if pid is not None:
            kernel.CloseHandle(handle)
