"""How much each app uses, and opening windows on the signed-in desktop."""
import json

import pytest

from agent import __main__ as helper
from agent import apps, desktop, machine, procs, tasks, usage


def proc(pid, busy=0, ppid=1, name='a.exe', cmd='', memory=10, started=5):
    return {'pid': pid, 'ppid': ppid, 'name': name, 'cmd': cmd, 'cwd': '', 'started': started, 'memory': memory, 'busy': busy}


class FakeGraphics:
    def read(self):
        return {1: (30, 1000)}


def test_the_processor_share_compares_two_looks():
    now = [0]
    meter = usage.Meter(FakeGraphics(), lambda: now[0])
    assert meter.measure([proc(1, 100)])[1]['cpu'] == 0
    now[0] = 10
    used = meter.measure([proc(1, 100 + 5 * usage.CORES), proc(2, 50)])
    assert used[1] == {'cpu': 50, 'memory': 10, 'gpu': 30, 'gpu_memory': 1000} and used[2]['cpu'] == 0
    now[0] = 20
    assert meter.measure([proc(1, 3, started=19)])[1]['cpu'] == 0  # the number was given to a new program
    assert usage.total([proc(1), proc(2), proc(9)], used) == {'cpu': 50, 'memory': 20, 'gpu': 30, 'gpu_memory': 1000}


def test_real_graphics_counters_do_not_fail():
    graphics = usage.Graphics()
    assert all(busy >= 0 and 0 <= held for busy, held in graphics.read().values())
    graphics._query = None
    assert graphics.read() == {} and usage._pid('odd') == -1


def test_an_app_inside_another_is_counted_and_stopped_apart():
    parent, child, other = proc(1), proc(2, ppid=1), proc(3, ppid=1)
    assert [p['pid'] for p in procs.with_children([parent], [parent, child, other], {3})] == [1, 2]


def test_programs_with_one_name_are_one_row():
    used = {i: {'cpu': 1, 'memory': i, 'gpu': 0, 'gpu_memory': 0} for i in (1, 2, 3)}
    rows = helper._biggest([proc(1, name='b'), proc(2, name='a'), proc(3, name='b')], used)
    assert [(r['name'], r['count'], r['memory']) for r in rows] == [('b', 2, 4), ('a', 1, 2)]


@pytest.mark.parametrize('app, expected', [
    ({'start': {'kind': 'open', 'path': 'x'}}, True), ({'start': {'kind': 'task', 'task': 'I'}}, True),
    ({'start': {'kind': 'task', 'task': 'S'}}, False), ({}, False)])
def test_which_apps_need_somebody_signed_in(app, expected):
    assert apps.needs_desktop(app, {'I': {'needs_desktop': True}, 'S': {'needs_desktop': False}}) is expected


def test_windows_are_opened_by_the_task_on_the_desktop(monkeypatch):
    ran = []
    monkeypatch.setattr(tasks, 'exists', lambda n: n == desktop.TASK)
    monkeypatch.setattr(tasks, 'run', lambda *a: ran.append(a))
    apps._on_desktop('open', {'id': 'a'}, None)
    assert ran == [(desktop.TASK, 'open:a')]


def test_the_desktop_side_only_does_what_the_list_says(monkeypatch, tmp_path):
    (tmp_path / 'config').mkdir()
    listed = [{'id': 'a', 'start': {'kind': 'open', 'path': 'x'}, 'stop': {'kind': 'end'}}, {'id': 'b', 'stop': {'kind': 'close'}}]
    (tmp_path / 'config' / 'apps.json').write_text(json.dumps({'apps': listed}))
    done = []
    monkeypatch.setattr(desktop, 'ROOT', str(tmp_path))
    monkeypatch.setattr(desktop, 'open_app', lambda a: done.append(('open', a['id'])))
    monkeypatch.setattr(desktop, 'close_app', lambda a: done.append(('close', a['id'])))
    desktop.main('open:a')
    desktop.main('close:b')
    monkeypatch.setattr(desktop, 'lock_screen', lambda: done.append(('lock',)))
    desktop.main('lock:')
    for request in ('close:a', 'open:b', 'open:zzz', '', 'delete:a'):
        with pytest.raises(SystemExit):
            desktop.main(request)
    assert done == [('open', 'a'), ('close', 'b'), ('lock',)]


def test_secret_command_lines_are_asked_once_but_new_programs_again(monkeypatch):
    asked, now = [], procs.time.time()
    monkeypatch.setattr(procs, '_commands', {})
    monkeypatch.setattr(procs, '_command_line', lambda pid: asked.append(pid) or '')
    monkeypatch.setattr(procs.fastlist, 'running', lambda: [proc(1, started=now - 100), proc(2, started=now)])
    procs.list_processes()
    procs.list_processes()
    assert asked == [1, 2, 2]


def test_the_graphics_driver_is_not_asked_every_time(monkeypatch):
    asked = []
    monkeypatch.setattr(machine, '_cards', (0, []))
    monkeypatch.setattr(machine, 'cards', lambda: asked.append(1) or ['card'])
    assert machine._cards_now_and_then() == machine._cards_now_and_then() == ['card'] and len(asked) == 1


def test_the_processor_is_compared_with_the_last_look_from_any_thread(monkeypatch):
    from collections import namedtuple
    times = namedtuple('times', 'user system idle interrupt dpc')
    looks = iter([times(0, 0, 0, 0, 0), times(20, 10, 70, 5, 5), times(20, 10, 170, 5, 5)])
    monkeypatch.setattr(machine, '_times', None)
    monkeypatch.setattr(machine.psutil, 'cpu_times', lambda: next(looks))
    monkeypatch.setattr(machine.time, 'sleep', lambda s: None)
    assert machine._processor() == 30 and machine._processor() == 0
