"""Read running programs and listening ports, and end the ones that belong to an app."""
import os
import re
import time

import psutil

from agent import fastlist

# Somebody's open command window or AI chat can mention an app without being that app.
BYSTANDERS = re.compile(r'(?i)^(bash|sh|claude|codex|chatgpt|grep|rg|tail)\.exe$')
POWERSHELL = re.compile(r'(?i)^(powershell|pwsh)\.exe$')
NEW = 10  # seconds
LOCAL_ADDRESSES = {'127.0.0.1', '0.0.0.0', '::', '::1'}


_commands = {}


def list_processes():
    """Every running program. A command line never changes, so each one is read once.

    Windows keeps some of them secret. Those are remembered as empty too, or asking again would take seconds.
    Only a brand-new program is asked again, because it may not have been ready the first time.
    """
    global _commands
    known, now = _commands, time.time()
    found = [{**p, 'cmd': known[key] if (key := (p['pid'], p['started'])) in known else _command_line(p['pid'])}
             for p in fastlist.running()]
    _commands = {(p['pid'], p['started']): p['cmd'] for p in found if p['cmd'] or now - p['started'] > NEW}
    return found


def _command_line(pid):
    try:
        return ' '.join(psutil.Process(pid).cmdline())
    except (psutil.Error, OSError):
        return ''


def listening_ports():
    """Port -> process ids. Tailscale's own forwarding addresses do not count as the app running."""
    ports = {}
    for c in psutil.net_connections('tcp'):
        if c.status == psutil.CONN_LISTEN and c.laddr.ip in LOCAL_ADDRESSES:
            ports.setdefault(c.laddr.port, set()).add(c.pid)
    return ports


def _cwd(pid):
    try:
        return os.path.normcase(os.path.normpath(psutil.Process(pid).cwd()))
    except (psutil.Error, OSError):
        return ''


def matches(rule, proc, cwd_of=_cwd):
    """A rule can name a program, a pattern in its command line and the folder it runs in."""
    if not rule or not (rule.get('cmd') or rule.get('name')):
        return False
    if BYSTANDERS.match(proc['name']) or (POWERSHELL.match(proc['name']) and 'ps1' not in rule.get('cmd', '')):
        return False
    if rule.get('name') and not re.search(rule['name'], proc['name'], re.I):
        return False
    if rule.get('cmd') and not re.search(rule['cmd'], proc['cmd'], re.I):
        return False
    if rule.get('cwd'):
        return cwd_of(proc['pid']) == os.path.normcase(os.path.normpath(rule['cwd']))
    return True


def find(rules, processes, cwd_of=_cwd):
    return [p for p in processes if any(matches(r, p, cwd_of) for r in rules or [])]


def protected_pids():
    """This helper and everything above it: never ended by the hub."""
    me = psutil.Process()
    return {me.pid, 0, 4} | {p.pid for p in me.parents()}


def with_children(targets, processes, spare=()):
    """The targets plus everything they started, except programs that belong to another app."""
    children = {}
    for p in processes:
        children.setdefault(p['ppid'], []).append(p)
    found, queue = {}, list(targets)
    while queue:
        p = queue.pop()
        if p['pid'] not in found:
            found[p['pid']] = p
            queue += [c for c in children.get(p['pid'], []) if c['started'] >= p['started'] and c['pid'] not in spare]
    return list(found.values())


def end(targets, wait=10, spare=()):
    """End exactly these programs and what they started. Returns the names that would not close."""
    safe = protected_pids()
    victims, denied = [], set()
    now = list_processes()
    # Windows reuses numbers, so a target only counts if it is still the same program.
    wanted = {(t['pid'], t['started']) for t in targets}
    for t in with_children([p for p in now if (p['pid'], p['started']) in wanted], now, spare):
        try:
            p = psutil.Process(t['pid'])
            if t['pid'] not in safe and abs(p.create_time() - t['started']) < 1:
                p.terminate()
                victims.append(p)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            denied.add(t['name'])
    _, alive = psutil.wait_procs(victims, timeout=wait)
    return sorted(denied | {_name(p) for p in alive})


def _name(p):
    try:
        return p.name()
    except psutil.Error:
        return 'a program'
