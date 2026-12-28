"""Everything that starts with Windows, and its on/off switch (the same one Task Manager uses)."""
import os
import re
import struct
import time
import winreg

import psutil

from agent import tasks
from agent.redact import redact

RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN32 = r'Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run'
APPROVED = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved'
HIVES = {'user': winreg.HKEY_CURRENT_USER, 'all': winreg.HKEY_LOCAL_MACHINE}
RUN_KEYS = {'user-run': ('user', RUN, 'Run'), 'all-run': ('all', RUN, 'Run'), 'all-run32': ('all', RUN32, 'Run32')}
FOLDERS = {'user-folder': ('user', 'APPDATA'), 'all-folder': ('all', 'PROGRAMDATA')}
# Turning these off would leave a computer unprotected or cut the hub off from it.
LOCKED = re.compile(r'(?i)bitdefender|bdagent|securityhealth|defender|tailscale|sshd|-m hub\b')


def _values(hive, path):
    try:
        with winreg.OpenKey(HIVES[hive], path) as key:
            return {n: v for n, v, _ in (winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1]))}
    except FileNotFoundError:
        return {}


def is_on(flag):
    return not (isinstance(flag, bytes) and flag and flag[0] & 1)


def flag_for(enabled, old=None):
    first = old[0] if isinstance(old, bytes) and old else 2
    if enabled:
        return bytes([first & ~1]) + bytes(11)
    stamp = int((time.time() + 11644473600) * 10_000_000)
    return bytes([first | 1, 0, 0, 0]) + struct.pack('<Q', stamp)


def _item(source, name, command, enabled, hive, admin):
    locked = bool(LOCKED.search(f'{name} {command}'))
    why = 'Protects or connects this computer, so the hub will not switch it off.' if locked else ''
    if not why and hive == 'all' and not admin:
        why = 'Windows only lets an administrator change this one.'
    return {'id': f'{source}|{name}', 'name': name, 'source': source, 'enabled': enabled,
            'command': redact(command), 'can_change': not why, 'why': why}


def _folder_path(source):
    return os.path.join(os.environ[FOLDERS[source][1]], r'Microsoft\Windows\Start Menu\Programs\Startup')


def list_items(all_tasks, admin):
    items = []
    for source, (hive, path, approved) in RUN_KEYS.items():
        flags = _values(hive, f'{APPROVED}\\{approved}')
        items += [_item(source, n, str(v), is_on(flags.get(n)), hive, admin) for n, v in _values(hive, path).items() if n and v]
    for source, (hive, _) in FOLDERS.items():
        flags = _values(hive, f'{APPROVED}\\StartupFolder')
        folder = _folder_path(source)
        names = [n for n in os.listdir(folder) if n.lower() != 'desktop.ini'] if os.path.isdir(folder) else []
        items += [_item(source, n, os.path.join(folder, n), is_on(flags.get(n)), hive, admin) for n in names]
    items += [_item('task', n, t['command'], t['enabled'], 'user', admin) for n, t in all_tasks.items() if t['at_start']]
    return items


def list_services():
    """Services of other companies that start with Windows. Shown only, never changed."""
    windows = os.environ.get('SystemRoot', r'C:\Windows').lower()
    found = []
    for service in psutil.win_service_iter():
        try:
            info = service.as_dict()
        except (psutil.Error, OSError):
            continue
        path = (info.get('binpath') or '').lower()
        if info.get('start_type') == 'automatic' and windows not in path:
            found.append({'name': info['display_name'] or info['name'], 'running': info['status'] == 'running'})
    return sorted(found, key=lambda s: s['name'].lower())


def set_item(item_id, enabled, admin):
    current = {i['id']: i for i in list_items(tasks.list_all(), admin)}.get(item_id)
    if not current:
        raise tasks.TaskProblem('That startup item does not exist any more.')
    if not current['can_change']:
        raise tasks.TaskProblem(current['why'])
    source, name = item_id.split('|', 1)
    if source == 'task':
        tasks.set_enabled(name, enabled)
        return
    hive = (RUN_KEYS.get(source) or FOLDERS.get(source))[0]
    approved = RUN_KEYS[source][2] if source in RUN_KEYS else 'StartupFolder'
    old = _values(hive, f'{APPROVED}\\{approved}').get(name)
    with winreg.CreateKey(HIVES[hive], f'{APPROVED}\\{approved}') as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, flag_for(enabled, old))
