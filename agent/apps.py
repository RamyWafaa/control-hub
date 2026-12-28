"""Work out how each app is doing, and start or stop it the way its owner set it up."""
import http.client
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from agent import desktop, procs, tasks

NO_WINDOW = 0x08000000
RUNNING, SILENT, OFF, WORKING, PROBLEM, PAUSED = 'running', 'not_answering', 'off', 'on_schedule', 'problem', 'switched_off'


class ActionProblem(Exception):
    pass


def answers(url, timeout=4):
    """Any reply counts, also "please sign in": it proves the app is awake."""
    try:
        urllib.request.urlopen(url, timeout=timeout).close()
        return True
    except urllib.error.HTTPError as err:
        return err.code < 500
    except (OSError, ValueError, http.client.HTTPException):
        return False


def needs_desktop(app, all_tasks):
    """Some apps can only start once somebody is signed in to the computer."""
    how = app.get('start') or {}
    return how.get('kind') == 'open' or bool((all_tasks.get(how.get('task')) or {}).get('needs_desktop'))


def _starts_itself(app, all_tasks):
    names = [app.get('periodic'), *(app.get('tasks') or []), (app.get('start') or {}).get('task')]
    entries = [all_tasks[n] for n in names if n in all_tasks]
    return bool(app.get('self_start')) or any(t['enabled'] and (t['at_start'] or t['timed']) for t in entries)


def status(app, processes, ports, all_tasks, check=answers):
    extra = {'needs_desktop': needs_desktop(app, all_tasks), 'starts_itself': _starts_itself(app, all_tasks)}
    if app.get('periodic'):
        return {**_periodic(app, all_tasks), **extra}
    mine = procs.find(app.get('match'), processes)
    wanted = app.get('ports') or []
    open_ports = [p for p in wanted if p in ports]
    if wanted:
        state = RUNNING if len(open_ports) == len(wanted) else SILENT if (open_ports or mine) else OFF
    else:
        state = RUNNING if mine else OFF
    if state == RUNNING and app.get('health') and not check(app['health']):
        state = SILENT
    held = [t for t in app.get('keepalive') or [] if t in all_tasks and not all_tasks[t]['enabled']]
    return {'state': state, 'since': min((p['started'] for p in mine), default=None),
            'held_off': bool(held), **extra}


def _periodic(app, all_tasks):
    task = all_tasks.get(app['periodic'])
    if not task:
        return {'state': PROBLEM, 'detail': 'Its Windows task is missing.'}
    state = PAUSED if not task['enabled'] else WORKING if task['ok'] or task['state'] == 'running' else PROBLEM
    detail = f"Last run ended with code {task['result']}." if state == PROBLEM else ''
    return {'state': state, 'last_run': task['last_run'], 'detail': detail}


def _now(app):
    return status(app, procs.list_processes(), procs.listening_ports(), tasks.list_all())


def _wait(app, good, seconds):
    deadline = time.time() + seconds
    while True:
        state = _now(app)['state']
        if good(state):
            return state
        if time.time() >= deadline:
            return None
        time.sleep(2)


def _script(path, seconds):
    if path.lower().endswith('.ps1'):
        command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', path]
    else:
        raise ActionProblem('This kind of script is not supported.')
    return _command(command, None, seconds)


def _command(command, cwd, seconds):
    # Output goes to a file: a program left behind by the script could keep a pipe open for ever.
    with tempfile.TemporaryFile() as output:
        try:
            running = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=output,
                                       stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except OSError as err:
            raise ActionProblem(f'Could not run it: {err.strerror}.') from err
        try:
            code = running.wait(seconds)
        except subprocess.TimeoutExpired as err:
            running.kill()
            raise ActionProblem(f'It did not finish within {max(1, seconds // 60)} minutes.') from err
        output.seek(0)
        lines = [x for x in output.read().decode('utf-8', 'replace').splitlines() if x.strip()]
    if code:
        raise ActionProblem(lines[-1].strip()[:300] if lines else f'It ended with code {code}.')


def start(app):
    if app.get('periodic'):
        tasks.set_enabled(app['periodic'], True)
        return 'It is switched on again.'
    how = app.get('start')
    if not how:
        raise ActionProblem('The hub only watches this one. Start it from the app itself.')
    for name in app.get('keepalive') or []:
        tasks.set_enabled(name, True)
    if _now(app)['state'] == RUNNING:
        return 'It was already running.'
    if how['kind'] == 'task':
        tasks.run(how['task'])
    elif how['kind'] == 'open':
        path = desktop.full_path(how['path'])
        if not os.path.exists(path):
            raise ActionProblem(f"Its start file is missing: {path}")
        _on_desktop('open', app, desktop.open_app)
    else:
        _script(how['path'], 120)
    if not _wait(app, lambda s: s == RUNNING, app.get('wait', 90)):
        raise ActionProblem(f"It was started but does not answer after {app.get('wait', 90)} seconds. It may still be loading.")
    return 'It is running.'


def _on_desktop(word, app, directly):
    if tasks.exists(desktop.TASK):
        tasks.run(desktop.TASK, f"{word}:{app['id']}")
    else:
        directly(app)


def stop(app, spare=()):
    if app.get('periodic'):
        tasks.set_enabled(app['periodic'], False)
        return 'It is switched off until you press Start.'
    how = app.get('stop')
    if not how:
        raise ActionProblem('The hub does not stop this one. Stop it from the app itself.')
    keepers = [n for n, t in tasks.list_all().items() if n in (app.get('keepalive') or []) and t['enabled']]
    for name in keepers:
        tasks.set_enabled(name, False)
    try:
        _stop_now(app, how, spare)
    except Exception:
        # It is still (partly) on, so give it back what keeps it going.
        for name in keepers:
            tasks.set_enabled(name, True)
        raise
    return 'It is stopped.'


def _stop_now(app, how, spare):
    if how['kind'] == 'script':
        _script(how['path'], how.get('seconds', 120))
    elif how['kind'] == 'command':
        _command(how['command'], how.get('cwd'), 90)
    elif how['kind'] == 'close':
        _close(app)
    elif how['kind'] == 'task':
        tasks.end(how['task'])
    else:
        _end(app, spare)
    if not _wait(app, lambda s: s == OFF, 20):
        raise ActionProblem('Part of it is still running.')


def _end(app, spare):
    for name in app.get('tasks') or []:
        tasks.end(name)
    rules, now = (app.get('match') or []) + (app.get('also_end') or []), procs.list_processes()
    others = {p['pid'] for p in procs.find(spare, now)}
    # What another app in the list also calls its own is left alone.
    left = procs.end([p for p in procs.find(rules, now) if p['pid'] not in others], spare=others)
    if left:
        raise ActionProblem('Windows would not let the hub close: ' + ', '.join(left) + '.')


def _close(app):
    _on_desktop('close', app, desktop.close_app)
    if not _wait(app, lambda s: s == OFF, 15):
        raise ActionProblem('It is still open. It may be asking you something, or it hides near the clock: close it there.')
