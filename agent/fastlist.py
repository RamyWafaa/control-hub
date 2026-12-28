"""One quick question to Windows for every running program.

Asking program by program took over a minute on a busy computer; this takes a moment.
"""
import ctypes
from ctypes import wintypes

PROCESS_INFORMATION = 5
TOO_SMALL = 0xC0000004
EPOCH_GAP = 11644473600


class _Text(ctypes.Structure):
    _fields_ = [('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p)]


class _Process(ctypes.Structure):
    _fields_ = [
        ('NextEntryOffset', wintypes.ULONG), ('NumberOfThreads', wintypes.ULONG),
        ('WorkingSetPrivateSize', ctypes.c_longlong), ('HardFaultCount', wintypes.ULONG),
        ('ThreadsHighWatermark', wintypes.ULONG), ('CycleTime', ctypes.c_ulonglong),
        ('CreateTime', ctypes.c_longlong), ('UserTime', ctypes.c_longlong), ('KernelTime', ctypes.c_longlong),
        ('ImageName', _Text), ('BasePriority', ctypes.c_long), ('ProcessId', ctypes.c_void_p),
        ('ParentId', ctypes.c_void_p), ('HandleCount', wintypes.ULONG), ('SessionId', wintypes.ULONG),
        ('UniqueProcessKey', ctypes.c_size_t), ('PeakVirtualSize', ctypes.c_size_t),
        ('VirtualSize', ctypes.c_size_t), ('PageFaultCount', wintypes.ULONG),
        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
    ]


def _query():
    ask = ctypes.WinDLL('ntdll').NtQuerySystemInformation
    ask.restype = ctypes.c_ulong
    size = 1 << 20
    for _ in range(12):
        buffer, needed = ctypes.create_string_buffer(size), wintypes.ULONG(0)
        status = ask(PROCESS_INFORMATION, buffer, size, ctypes.byref(needed))
        if status == 0:
            return buffer
        if status != TOO_SMALL:
            raise OSError(f'Windows would not list its programs ({status:#x})')
        size = max(size * 2, needed.value + 65536)
    raise OSError('Windows would not list its programs')


def running():
    """pid, parent, name, start time and memory of every program."""
    buffer, offset, found = _query(), 0, []
    while True:
        p = _Process.from_buffer(buffer, offset)
        text = p.ImageName
        name = ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ''
        found.append({'pid': p.ProcessId or 0, 'ppid': p.ParentId or 0, 'name': name,
                      'started': p.CreateTime / 1e7 - EPOCH_GAP if p.CreateTime else 0, 'memory': p.WorkingSetSize, 'busy': (p.UserTime + p.KernelTime) / 1e7})
        if not p.NextEntryOffset:
            return found
        offset += p.NextEntryOffset
