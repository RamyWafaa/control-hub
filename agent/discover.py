"""Finds the apps of this computer that are worth having in the hub, and works out how to recognise and start each.

It looks at what starts with Windows, at timed tasks and at programs that others can talk to (an open port).
Nothing is started, stopped or changed.
"""
import os
import re

import psutil

from agent import procs, startup, tasks
from agent.redact import redact

# Programs that run other programs, also with a version in the name, such as python3.12.exe.
HOSTS = re.compile(r'(python|pythonw|py|pyw|node|java|javaw|cmd|powershell|pwsh|wscript|cscript|dotnet|bun|deno|ruby|perl|php|uv|uvx|wsl|bash|sh|conhost|'
                   r'explorer|rundll32)[\d.-]*\.exe')
SCRIPT = re.compile(r'(?i)\.(py|js|mjs|cjs|ts|jar|ps1|cmd|bat|vbs|dll)$')
WORD = re.compile(r'"([^"]*)"|([^\s"]+)')
LONGEST = 2000  # some tasks carry a whole program in their command line
MODULE = re.compile(r'(?i)\s-m\s+([\w.]+)')
# Parts of Windows, drivers, updaters and the hub itself are not apps to look after.
BORING = re.compile(r'(?i)updat|crash|telemetry|helper|setup|uninstall|\bhub\b.*-m hub|-m hub\b|run_desktop|ControlHub|nvidia|realtek|onedrive|msedge|'
                    r'securityhealth|defender|bitdefender|tailscale|\bsshd?\b|language_server|vite|webpack|jest|pytest|asus|armoury|adobe|ccx|applemobile|'
                    r'figma_agent|synchroni|licens|gcinvoker|scanner|logitech|logilda|intelgraphics|wstoast|bonjour|\\windows\\system32')
# Names that many programs share. They only count together with their folder.
COMMON = {'server', 'main', 'index', 'app', 'run', 'start', 'dist', 'src', 'bin', 'lib', 'build', 'scripts', 'next', 'cli', 'service', 'serve',
          'launcher', 'preview', 'http', 'uvicorn', 'gunicorn', 'flask', 'agent', 'client', 'studio', 'worker', 'api', 'gui', 'js', 'test', 'source',
          'production', 'release', 'debug', 'publish', 'backend', 'frontend', 'dev', 'web', 'prototype'}
VERSION = re.compile(r'(net|v)?[\d.]+')
KNOWN = (  # name of the program or a part of its command line, what to call it, what it is, extra settings
    (r'comfyui', 'ComfyUI', 'Makes pictures and videos with AI.', 'AI', {'free': True}),
    (r'\bollama', 'Ollama', 'Runs AI language models on this computer.', 'AI', {}),
    (r'llama-server', 'llama.cpp', 'Runs an AI language model on this computer.', 'AI', {}),
    (r'lm studio|lms\.exe', 'LM Studio', 'Runs AI language models on this computer.', 'AI', {}),
    (r'open-webui', 'Open WebUI', 'A chat page for your own AI models.', 'AI', {}),
    (r'docker desktop', 'Docker Desktop', 'Runs apps in containers.', 'Tools', {}),
    (r'\bpostgres\.exe|pg_ctl', 'PostgreSQL', 'A database other apps keep their data in.', 'Databases', {}),
    (r'\bmysqld|mariadbd', 'MySQL', 'A database other apps keep their data in.', 'Databases', {}),
    (r'redis-server|memurai', 'Redis', 'A fast memory other apps use.', 'Databases', {}),
    (r'\bmongod\b', 'MongoDB', 'A database other apps keep their data in.', 'Databases', {}),
    (r'plex media server', 'Plex', 'Shows your films and series on other devices.', 'Media', {}),
    (r'jellyfin', 'Jellyfin', 'Shows your films and series on other devices.', 'Media', {}),
    (r'syncthing', 'Syncthing', 'Keeps folders the same on several computers.', 'Tools', {}),
    (r'home-?assistant|\bhass\b', 'Home Assistant', 'Controls your home.', 'Tools', {}),
    (r'\bn8n\b', 'n8n', 'Runs automatic workflows.', 'Tools', {}),
    (r'steam\.exe', 'Steam', 'Games.', 'Games', {}),
    (r'sunshine', 'Sunshine', 'Streams this computer to other devices.', 'Tools', {}),
    (r'\bobs64', 'OBS Studio', 'Records and streams video.', 'Tools', {}),
)


def _exe(command):
    """The program at the start of a command line, also when its path has spaces and no quotes."""
    command = os.path.expandvars((command or '').strip())
    if command.startswith('"'):
        return command[1:].split('"', 1)[0]
    found = re.match(r'(?i)(.+?\.(?:exe|cmd|bat|lnk|ps1|vbs))(?=\s|$)', command)
    return found.group(1) if found else command.split(' ', 1)[0]


def _script(words):
    """The first script in a command line, with its path."""
    for quoted, plain in WORD.findall(words):
        whole = re.match(r'[A-Za-z]:[^&|<>:]*$', quoted)  # one path, possibly with spaces
        for word in [quoted] if whole else (quoted or plain).replace("'", ' ').split():
            if SCRIPT.search(word) and len(os.path.basename(word)) > 4:
                return word
    return ''


def _nice(text):
    name = re.sub(r'(?i)\.(exe|py|m?js|cjs|ts|jar|ps1|cmd|bat|vbs|lnk|dll)$', '', os.path.basename(text.replace('\\', '/').rstrip('/')))
    name = re.sub(r'[_-]+', ' ', name).strip()
    return (name[:1].upper() + name[1:])[:50] or 'App'


def _rule(command, folder=''):
    """The part of a command line that stays the same each time this app runs, as a pattern.

    It must never recognise somebody else's program, because "off" closes everything it recognises.
    So a common name such as server.py only counts together with its folder.
    """
    command = command[:LONGEST]
    path = _exe(command)
    exe = os.path.basename(path).lower()
    if not HOSTS.fullmatch(exe) and exe.endswith('.exe'):
        if exe[:-4] in COMMON:
            return _with_path(path, '')
        return {'name': f'^{re.escape(exe)}$'}, exe
    rest = command[command.lower().find(exe) + len(exe):] if exe in command.lower() else command
    module, script = MODULE.search(rest), _script(rest)
    if module:
        name = module.group(1)
        if not folder:
            return None, ''
        return {'cmd': rf'-m {re.escape(name)}\b', 'cwd': folder}, _title([*folder.split('\\'), *name.split('.')])
    if script:
        return _with_path(script, folder)
    return None, ''


def _with_path(path, folder):
    path = path.replace('/', '\\')
    parts = [p for p in path.split('\\') if p and p not in ('.', '..')]
    pattern = r'[\\/]'.join(re.escape(p) for p in parts)
    if re.match(r'[A-Za-z]:\\|\\\\', path):
        return {'cmd': pattern}, _title(parts)
    if folder:  # the same words in another folder are another program
        return {'cmd': rf'(^|[\s"\\/]){pattern}', 'cwd': folder}, _title([*folder.split('\\'), *parts])
    return None, ''


def _title(parts):
    """server.js says nothing, the folder it is in usually does."""
    return next((p for p in reversed(parts) if _nice(p).lower() not in COMMON and not VERSION.fullmatch(p.lower())), parts[-1])


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:40] or 'app'


def _make(name, command, reason, ports=(), start=None, folder=''):
    command = command[:LONGEST]
    rule, title = _rule(command, folder)
    if not rule or BORING.search(f'{name} {command}'):
        return None
    known = next((k for k in KNOWN if re.search(k[0], command, re.I)), None)
    label = known[1] if known else _nice(name or title)
    app = {'id': _slug(label), 'name': label, 'about': known[2] if known else 'Found on this computer.', 'group': known[3] if known else 'Other apps',
           'match': [rule], 'ports': sorted(ports)[:4], 'start': start, 'stop': _stop(rule, start, known)}
    if known and known[4].get('free') and ports:
        app['free'] = {'port': min(ports)}
    if ports:
        app['url'] = f'http://127.0.0.1:{min(ports)}'
    return {'app': {k: v for k, v in app.items() if v}, 'why': [reason], 'command': redact(command, 160)}


def _stop(rule, start, known):
    """How to turn it off without hurting anything else, or None if only the owner can know that."""
    if known and known[3] == 'Databases':
        return None  # ending a database by force can damage what is in it
    if 'name' not in rule:
        return {'kind': 'end'}  # its own script in its own folder
    if start and start['kind'] == 'open':
        return {'kind': 'close'}  # asks its window, so nothing unsaved is lost
    if start and start['kind'] == 'task':
        return {'kind': 'task', 'task': start['task']}  # only what the task started
    return {'kind': 'end'} if known else None


def _from_ports(processes, ports):
    windows = os.environ.get('SystemRoot', r'C:\Windows').lower()
    alive, open_by = {p['pid']: p for p in processes}, {}
    for port, pids in ports.items():
        for pid in pids:
            if port < 49152:
                open_by.setdefault(pid, set()).add(port)
    for pid, numbers in open_by.items():
        p = alive.get(pid)
        if p and p['cmd'] and not _exe(p['cmd']).lower().startswith(windows):
            yield _make('', p['cmd'], 'Other programs talk to it', numbers, folder=_folder(pid))


def _folder(pid):
    try:
        return psutil.Process(pid).cwd().rstrip('\\')
    except (psutil.Error, OSError):
        return ''


def _from_startup(items):
    for item in items:
        if item['source'] != 'task' and item['enabled']:
            exe = _exe(item['command'])
            if os.path.isfile(exe):
                rule, _ = _rule(item['command'] if '\\' in item['command'] else exe)
                if rule:
                    yield _make(item['name'], item['command'], 'It starts with Windows', start={'kind': 'open', 'path': exe})


def _from_tasks(all_tasks):
    for name, task in all_tasks.items():
        if task['enabled'] and (task['at_start'] or task['timed']) and task['command'] and '\\' not in name:
            yield _make(name, task['command'].split(' ; ')[0], 'A Windows task starts it', start={'kind': 'task', 'task': name})


def _from_services():
    windows = os.environ.get('SystemRoot', r'C:\Windows').lower()
    for service in psutil.win_service_iter():
        try:
            info = {'binpath': service.binpath() or '', 'start_type': service.start_type(), 'display_name': service.display_name()}
        except (psutil.Error, OSError):
            continue
        path = info['binpath']
        if info['start_type'] == 'automatic' and any(re.search(k[0], path, re.I) for k in KNOWN) and windows not in path.lower():
            found = _make(info['display_name'], path, 'It is a Windows service')
            if found:  # Windows looks after its services, so the hub only watches them
                yield {**found, 'watch_only': True}


def _same(rule):
    return f"{rule.get('name') or rule.get('cmd')} {rule.get('cwd', '')}".lower()


def join(candidates, taken=()):
    """One entry for each app, even if it was found in several ways. The first way that can start it wins."""
    found, used = {}, set(taken)
    for c in filter(None, candidates):
        key = _same(c['app']['match'][0])
        old = found.get(key)
        if not old:
            found[key] = c
            continue
        app = {**c['app'], **old['app']}
        app['ports'] = sorted({*old['app'].get('ports', ()), *c['app'].get('ports', ())})[:4]
        found[key] = {**old, 'app': {k: v for k, v in app.items() if v}, 'why': sorted({*old['why'], *c['why']}),
                      'watch_only': bool(old.get('watch_only') or c.get('watch_only'))}
    result = []
    for c in found.values():
        base, name, n = c['app']['id'], c['app']['id'], 2
        while name in used:
            name, n = f'{base}-{n}', n + 1
        used.add(name)
        hidden = ('start', 'stop') if c.get('watch_only') else ()
        result.append({**{k: v for k, v in c.items() if k != 'watch_only'}, 'app': {**{k: v for k, v in c['app'].items() if k not in hidden}, 'id': name}})
    return result


def _is_known(candidate, known, processes):
    """Already in the hub: the same rule, or it recognises the same running program."""
    rule = candidate['app']['match'][0]
    if any(_same(rule) == _same(r) for a in known for r in a.get('match') or [] if r.get('name') or r.get('cmd')):
        return True
    mine = {p['pid'] for p in procs.find([rule], processes)}
    theirs = {p['pid'] for a in known for p in procs.with_children(procs.find(a.get('match'), processes), processes)}
    ports = {p for a in known for p in a.get('ports') or []}
    return bool(mine and mine <= theirs) or bool(ports & set(candidate['app'].get('ports', ())))


def look(known, ignore=''):
    """`ignore` is a pattern for things the owner never wants to see listed."""
    processes, all_tasks = procs.list_processes(), tasks.list_all()
    candidates = [*_from_startup(startup.list_items(all_tasks, False)), *_from_tasks(all_tasks), *_from_services(),
                  *_from_ports(processes, procs.listening_ports())]
    used = {t for a in known for t in [a.get('periodic'), (a.get('start') or {}).get('task'), *(a.get('tasks') or []), *(a.get('keepalive') or [])] if t}
    unwanted = re.compile(ignore, re.I) if ignore else None
    if unwanted:
        candidates = [c for c in candidates if c and not unwanted.search(f"{c['command']} {c['app']}")]
    fresh = [c for c in join(candidates, {a['id'] for a in known})
             if (c['app'].get('start') or {}).get('task') not in used and not _is_known(c, known, processes)]
    running = {c['app']['id']: bool(procs.find(c['app']['match'], processes)) for c in fresh}
    return {'found': sorted(({**c, 'running': running[c['app']['id']]} for c in fresh), key=lambda c: (not c['running'], c['app']['name'].lower()))}
