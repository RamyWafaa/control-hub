"""Gives memory back without ending anything that works.

Two things are safe enough for a button:
- a picture engine (ComfyUI) with an empty queue can put its models away and stay on;
- forgotten helper programs that wait for nothing, for a parent that is long gone.
Everything else is only shown on the page.
"""
import json
import re
import time
import urllib.error
import urllib.request

from agent import procs
from agent.apps import ActionProblem

FORGOTTEN = re.compile(r'(?i)tail(\.exe)?"? -f /dev/null$')
A_DAY = 86400
PAUSE, PATIENCE = 2, 25


def _ask(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=5) as answer:
        return answer.read()


def waiting_jobs(port):
    """How many jobs the engine has, or None if it does not say. Not knowing counts as busy."""
    try:
        queue = json.loads(_ask(port, '/queue'))
        return len(queue['queue_running']) + len(queue['queue_pending'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def leftovers(processes, now=None):
    """`tail -f /dev/null` older than a day whose parent is gone and has no other child that is still alive.

    Such a program does nothing but hold a door open. If a living program came from the same parent,
    the door may be its door, so then it is left alone.
    """
    now, alive = now or time.time(), {p['pid']: p for p in processes}
    found = [p for p in processes if p['name'].lower() == 'tail.exe' and FORGOTTEN.search(p['cmd'])]
    families = {p['ppid'] for p in processes if p['name'].lower() != 'tail.exe'}
    parents = {p['ppid'] for p in processes}

    def forgotten(p):
        parent = alive.get(p['ppid'])
        gone = parent is None or parent['started'] > p['started']  # Windows reuses numbers
        return gone and p['ppid'] not in families and p['pid'] not in parents and now - p['started'] > A_DAY
    return [p for p in found if forgotten(p)]


def look(app_list):
    left, open_now = leftovers(procs.list_processes()), procs.listening_ports()

    def jobs(port):  # knocking on a closed door takes Windows two seconds
        return waiting_jobs(port) if port in open_now else None
    return {'engines': {a['id']: jobs(a['free']['port']) for a in app_list if a.get('free')},
            'leftovers': {'count': len(left), 'memory': sum(p['memory'] for p in left)}}


def _held(app):
    return sum(p['memory'] for p in procs.find(app['match'], procs.list_processes()))


def _gb(size):
    return f'{size / 1024 ** 3:.1f} GB' if size >= 1024 ** 3 / 10 else f'{size / 1024 ** 2:.0f} MB'


def free_engine(app):
    port = app['free']['port']
    for look_again in (True, False):
        jobs = waiting_jobs(port)
        if jobs is None:
            raise ActionProblem('It does not say if it is working, so it was left alone.')
        if jobs:
            raise ActionProblem('It is working right now, so it was left alone.')
        if look_again:
            time.sleep(PAUSE)
    before = _held(app)
    try:
        _ask(port, '/free', {'unload_models': True, 'free_memory': True})
    except (OSError, urllib.error.HTTPError) as err:
        raise ActionProblem('It did not accept the request. Nothing was changed.') from err
    best, until = before, time.time() + PATIENCE
    while time.time() < until:
        time.sleep(1)
        now = _held(app)
        if now < before * 0.9 and now >= best * 0.98:
            break  # it went down and has settled
        best = min(best, now)
    given = before - _held(app)
    if given < 1024 ** 3 / 10:
        return {'message': 'It had almost nothing to give back.', 'freed': max(0, given)}
    return {'message': f'It gave back {_gb(given)} and is still on.', 'freed': given}


def end_leftovers():
    found = leftovers(procs.list_processes())
    if not found:
        return {'message': 'There were no forgotten programs.', 'freed': 0}
    refused = procs.end(found)
    if refused:
        raise ActionProblem('Windows would not let the hub close all of them.')
    size = sum(p['memory'] for p in found)
    return {'message': f'Closed {len(found)} forgotten programs. They held {_gb(size)}.', 'freed': size}
