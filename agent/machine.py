"""How the computer itself is doing: memory, disks, graphics cards, uptime."""
import csv
import ctypes
import platform
import shutil
import subprocess
import time
import winreg

import psutil
import win32api
import win32file

NO_WINDOW = 0x08000000
CARDS_EVERY = 20
_cards = (0, [])
_times = None


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def signs_in_itself():
    """Has the owner told Windows to sign in without asking after a restart?"""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon') as key:
            return str(winreg.QueryValueEx(key, 'AutoAdminLogon')[0]) == '1'
    except OSError:
        return False


def cards():
    if not shutil.which('nvidia-smi'):
        return []
    fields = 'name,utilization.gpu,memory.used,memory.total,temperature.gpu'
    try:
        out = subprocess.run(['nvidia-smi', f'--query-gpu={fields}', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = [[c.strip() for c in r] for r in csv.reader(out.splitlines()) if len(r) == 5]
    return [{'name': n, 'busy': _int(b), 'used': _int(u), 'total': _int(t), 'heat': _int(h)} for n, b, u, t, h in rows]


def _cards_now_and_then():
    """Asking the graphics driver starts a program each time, so the answer is kept for a moment."""
    global _cards
    if time.monotonic() - _cards[0] > CARDS_EVERY or not _cards[0]:
        _cards = (time.monotonic(), cards())
    return _cards[1]


def _processor():
    """How busy it was since the last look. Only the first look has to wait for something to compare with."""
    global _times
    if _times is None:
        _times = psutil.cpu_times()
        time.sleep(0.3)
    before, _times = _times, psutil.cpu_times()
    passed = sum(_times[:3]) - sum(before[:3])  # working for programs, for Windows, and idle
    return round(max(0, 1 - (_times.idle - before.idle) / passed) * 100, 1) if passed > 0 else 0


def _int(text):
    """The driver may answer 30, 30.32 or [N/A]."""
    try:
        return round(float(text))
    except (ValueError, OverflowError):
        return None


def disks():
    found = []
    # Asking only for the drives inside the computer: a lost network drive can take many seconds to answer.
    for letter in filter(None, win32api.GetLogicalDriveStrings().split('\0')):
        if win32file.GetDriveType(letter) != win32file.DRIVE_FIXED:
            continue
        try:
            use = psutil.disk_usage(letter)
        except OSError:
            continue
        if use.total > 5 * 1024 ** 3:
            found.append({'name': letter[:2], 'free': use.free, 'total': use.total})
    return found


def read():
    memory = psutil.virtual_memory()
    return {'name': platform.node(), 'admin': is_admin(), 'signs_in_itself': signs_in_itself(), 'booted': psutil.boot_time(), 'time': time.time(),
            'cpu': _processor(), 'memory_used': memory.total - memory.available,
            'memory_total': memory.total, 'disks': disks(), 'cards': _cards_now_and_then()}
