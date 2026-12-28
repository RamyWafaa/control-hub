"""How much of the computer each app uses: processor, memory and graphics."""
import os
import re
import time

import pywintypes
import win32pdh

CORES = os.cpu_count() or 1
TOO_BIG = 256 * 1024 ** 3  # Windows sometimes reports nonsense for shared graphics memory
_PID = re.compile(r'pid_(\d+)_')


class Graphics:
    """Windows' own per-program graphics counters. They work for every brand of card."""

    def __init__(self):
        self._query = None
        try:
            self._query = win32pdh.OpenQuery()
            self._busy = win32pdh.AddEnglishCounter(self._query, r'\GPU Engine(*)\Utilization Percentage')
            self._held = win32pdh.AddEnglishCounter(self._query, r'\GPU Process Memory(*)\Dedicated Usage')
            win32pdh.CollectQueryData(self._query)
        except pywintypes.error:
            self._query = None

    def _read(self, counter):
        try:
            return win32pdh.GetFormattedCounterArray(counter, win32pdh.PDH_FMT_DOUBLE)
        except pywintypes.error:
            return {}

    def read(self):
        """Program number -> (percent busy, memory held)."""
        if not self._query:
            return {}
        try:
            win32pdh.CollectQueryData(self._query)
        except pywintypes.error:
            return {}
        busy, held = {}, {}
        for name, value in self._read(self._busy).items():
            pid = _pid(name)
            busy[pid] = max(busy.get(pid, 0), value)
        for name, value in self._read(self._held).items():
            if 0 <= value < TOO_BIG:
                held[_pid(name)] = held.get(_pid(name), 0) + value
        return {p: (busy.get(p, 0), held.get(p, 0)) for p in busy.keys() | held.keys()}


def _pid(name):
    found = _PID.match(name)
    return int(found.group(1)) if found else -1


class Meter:
    """Compares two looks at the processor time, so it needs to be kept between looks."""

    def __init__(self, graphics=None, clock=time.monotonic):
        self._graphics, self._clock = graphics or Graphics(), clock
        self._before, self._at = {}, None

    def measure(self, processes):
        """Program number -> what it uses now."""
        now, gpu = self._clock(), self._graphics.read()
        passed = now - self._at if self._at is not None else 0
        before = self._before
        self._before, self._at = {(p['pid'], p['started']): p['busy'] for p in processes}, now
        return {p['pid']: {'cpu': _percent(p, before, passed), 'memory': p['memory'],
                           'gpu': gpu.get(p['pid'], (0, 0))[0], 'gpu_memory': gpu.get(p['pid'], (0, 0))[1]} for p in processes}


def _percent(p, before, passed):
    old = before.get((p['pid'], p['started']))
    return 0 if old is None or passed <= 0 else max(0, (p['busy'] - old) / passed / CORES * 100)


def total(programs, used):
    mine = [used[p['pid']] for p in programs if p['pid'] in used]
    add = {k: sum(u[k] for u in mine) for k in ('cpu', 'memory', 'gpu', 'gpu_memory')}
    return {'cpu': round(min(add['cpu'], 100), 1), 'memory': int(add['memory']),
            'gpu': round(min(add['gpu'], 100), 1), 'gpu_memory': int(add['gpu_memory'])}
