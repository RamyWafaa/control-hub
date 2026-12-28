"""The helper that runs on each computer. It reads one request per line and answers one line.

It opens no network port. The hub starts it and it ends with the hub.
"""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pythoncom

from agent import apps, desktop, discover, logs, machine, procs, startup, tasks, tidy, usage
from agent.redact import redact

_write = threading.Lock()
_kept = None


def snapshot(app_list):
    """The part that is asked for often, so it stays light."""
    processes, ports, all_tasks = procs.list_processes(), procs.listening_ports(), tasks.list_all()
    with ThreadPoolExecutor(8) as pool:
        states = list(pool.map(lambda a: _status(a, processes, ports, all_tasks), app_list))
    used = _meter().measure(processes)
    owned = {a['id']: procs.find(a.get('match'), processes) for a in app_list}
    every = {p['pid'] for found in owned.values() for p in found}
    uses = {i: usage.total(procs.with_children(found, processes, every), used) for i, found in owned.items()}
    return {'machine': {**machine.read(), 'signed_in': any(p['name'].lower() == 'explorer.exe' for p in processes)},
            'apps': {a['id']: {**s, 'use': uses[a['id']]} for a, s in zip(app_list, states)},
            'process_count': len(processes), 'processes': _biggest(processes, used)}


def _meter():
    global _kept
    _kept = _kept or usage.Meter()
    return _kept


def _biggest(processes, used):
    """Programs with the same name count as one: twenty browser tabs are one browser."""
    names = {}
    for p in processes:
        names.setdefault(p['name'] or 'Windows', []).append(p)
    rows = [{'name': n, 'count': len(ps), **usage.total(ps, used)} for n, ps in names.items()]
    return sorted(rows, key=lambda r: -r['memory'])[:40]


def _status(app, processes, ports, all_tasks):
    """One app that cannot be read must not hide all the others."""
    try:
        return apps.status(app, processes, ports, all_tasks)
    except Exception as err:
        return {'state': apps.PROBLEM, 'detail': f'It could not be checked ({type(err).__name__}).'}


def startup_overview():
    return {'items': startup.list_items(tasks.list_all(), machine.is_admin()), 'services': startup.list_services()}


def handle(request):
    op = request['op']
    if op == 'snapshot':
        return snapshot(request['apps'])
    if op == 'start':
        return {'message': apps.start(request['app'])}
    if op == 'stop':
        return {'message': apps.stop(request['app'], request.get('spare') or ())}
    if op == 'startup_list':
        return startup_overview()
    if op == 'startup_set':
        startup.set_item(request['item'], request['enabled'], machine.is_admin())
        return {'message': 'Saved.'}
    if op == 'logs':
        return logs.read(request['app'])
    if op == 'discover':
        return discover.look(request['known'], request.get('ignore', ''))
    if op == 'tidy_look':
        return tidy.look(request['apps'])
    if op == 'free_engine':
        return tidy.free_engine(request['app'])
    if op == 'lock_screen':
        tasks.run(desktop.TASK, 'lock:')
        return {'message': 'Locked.'}
    if op == 'end_leftovers':
        return tidy.end_leftovers()
    raise apps.ActionProblem('Unknown request.')


def answer(request):
    pythoncom.CoInitialize()
    try:
        reply = {'id': request['id'], 'ok': True, 'data': handle(request)}
    except (apps.ActionProblem, tasks.TaskProblem) as err:
        reply = {'id': request['id'], 'ok': False, 'error': redact(str(err), 400)}
    except Exception as err:  # the helper must survive anything and say what happened
        reply = {'id': request['id'], 'ok': False, 'error': redact(f'Unexpected problem: {type(err).__name__}: {err}', 400)}
    finally:
        pythoncom.CoUninitialize()
    with _write:
        try:
            sys.stdout.write(json.dumps(reply) + '\n')
            sys.stdout.flush()
        except OSError:
            pass  # the hub hung up; what was asked is done all the same


def main():
    for line in sys.stdin:
        if line.strip():
            request = json.loads(line)
            # A start or stop is always finished, even when the hub goes away in the middle.
            threading.Thread(target=answer, args=(request,), daemon=request['op'] not in ('start', 'stop', 'free_engine', 'end_leftovers')).start()


if __name__ == '__main__':
    main()
