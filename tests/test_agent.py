import io
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from agent import __main__ as helper
from agent import apps, machine, procs, startup, tasks
from agent.redact import redact

ME = os.getpid()


def proc(pid=10, name='python.exe', cmd='python app.py', started=100.0, ppid=1, memory=5):
    return {'pid': pid, 'ppid': ppid, 'name': name, 'cmd': cmd, 'started': started, 'memory': memory}


def task(**changes):
    return {'state': 'ready', 'enabled': True, 'at_start': True, 'timed': False, 'before_sign_in': False,
            'result': 0, 'last_run': None, 'ok': True, 'command': 'x.exe', **changes}


@pytest.mark.parametrize('text, secret', [
    ('app --api-key abc123', 'abc123'), ('app --token=abc123', 'abc123'), ('PASSWORD="a b c"', 'a b c'),
    ('git clone https://me:hunter2@host/x', 'hunter2'), ('powershell -EncodedCommand ' + 'QUJD' * 20, 'QUJDQUJD'),
    ('curl -H "Authorization: Bearer abc123"', 'abc123'), ('redis://:hunter2@host', 'hunter2'),
    ('https://abc123@host/x', 'abc123'), ('https://host/x?key=abc123&b=1', 'abc123')])
def test_secrets_are_hidden(text, secret):
    assert secret not in redact(text)


def test_long_text_is_cut_and_plain_text_kept():
    assert redact('python app.py') == 'python app.py'
    assert len(redact('x' * 999)) < 250
    assert redact(None) == ''


def test_rules_need_all_their_parts():
    rule = {'cmd': r'app\.py', 'cwd': r'E:\One'}
    assert procs.matches(rule, proc(), lambda pid: os.path.normcase(r'E:\One'))
    assert not procs.matches(rule, proc(), lambda pid: os.path.normcase(r'E:\Two'))
    assert not procs.matches({}, proc())
    assert not procs.matches({'name': '^node'}, proc())
    assert not procs.matches({'cmd': 'other'}, proc())


@pytest.mark.parametrize('name', ['bash.exe', 'claude.exe', 'powershell.exe', 'tail.exe'])
def test_a_window_that_only_mentions_an_app_is_left_alone(name):
    assert not procs.matches({'cmd': r'app\.py'}, proc(name=name))


def test_powershell_counts_when_the_app_is_a_script():
    assert procs.matches({'cmd': r'watch\.ps1'}, proc(name='powershell.exe', cmd='powershell -File watch.ps1'))


def test_children_are_found_but_reused_numbers_are_not():
    parent, child, older = proc(1, ppid=0), proc(2, ppid=1, started=200), proc(3, ppid=1, started=50)
    assert {p['pid'] for p in procs.with_children([parent], [parent, child, older])} == {1, 2}


def test_real_list_contains_this_program():
    me = next(p for p in procs.list_processes() if p['pid'] == ME)
    assert 'python' in me['name'].lower() and me['memory'] > 0 and me['cmd']
    assert abs(me['started'] - time.time()) < 3600


def test_end_stops_the_program_and_its_child_only():
    code = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)#hubchild"]);time.sleep(60)'
    victim = subprocess.Popen([sys.executable, '-c', code])
    find = lambda: [p for p in procs.list_processes() if 'hubchild' in p['cmd'] and p['pid'] != ME]
    deadline = time.time() + 15
    while len({p['pid'] for p in find()}) < 2 and time.time() < deadline:
        time.sleep(0.2)
    target = next(p for p in procs.list_processes() if p['pid'] == victim.pid)
    assert procs.end([{**target, 'started': target['started'] - 50}]) == [] and victim.poll() is None
    assert procs.end([target]) == []
    victim.wait(5)
    assert find() == []


def test_the_helper_never_ends_itself():
    me = next(p for p in procs.list_processes() if p['pid'] == ME)
    assert ME in procs.protected_pids()
    procs.end([{**me, 'pid': ME, 'ppid': 0}], wait=0)  # still here


APP = {'id': 'a', 'match': [{'cmd': 'app'}], 'ports': [5000], 'health': 'http://x/'}


@pytest.mark.parametrize('running, ports, healthy, expected', [
    (True, {5000: {10}}, True, 'running'), (True, {5000: {10}}, False, 'not_answering'),
    (True, {}, True, 'not_answering'), (False, {}, True, 'off'), (False, {5000: {9}}, True, 'running')])
def test_status(running, ports, healthy, expected):
    found = apps.status(APP, [proc()] if running else [], ports, {}, lambda url: healthy)
    assert found['state'] == expected


def test_status_without_port_and_with_paused_task():
    app = {'id': 'a', 'match': [{'cmd': 'app'}], 'keepalive': ['T']}
    assert apps.status(app, [proc()], {}, {'T': task()})['state'] == 'running'
    off = apps.status(app, [], {}, {'T': task(enabled=False)})
    assert (off['state'], off['held_off']) == ('off', True)


@pytest.mark.parametrize('entry, expected', [
    (task(), 'on_schedule'), (task(ok=False, result=1), 'problem'), (task(enabled=False), 'switched_off'),
    (task(ok=False, state='running'), 'on_schedule'), (None, 'problem')])
def test_scheduled_jobs(entry, expected):
    assert apps.status({'id': 'a', 'periodic': 'T'}, [], {}, {'T': entry} if entry else {})['state'] == expected


@pytest.fixture
def world(monkeypatch):
    """A pretend computer: nothing real is started or stopped."""
    state = {'now': 'off', 'calls': []}
    note = lambda name: lambda *a, **k: state['calls'].append((name, *a))
    monkeypatch.setattr(apps, '_now', lambda app: {'state': state['now']})
    monkeypatch.setattr(apps.time, 'sleep', lambda s: None)
    monkeypatch.setattr(tasks, 'set_enabled', note('enable'))
    monkeypatch.setattr(tasks, 'list_all', lambda: {'K': task(), 'P': task(enabled=False)})
    monkeypatch.setattr(tasks, 'end', lambda n: (state['calls'].append(('end', n)), state.update(now='off')))
    monkeypatch.setattr(tasks, 'run', lambda n: (state['calls'].append(('run', n)), state.update(now='running')))
    monkeypatch.setattr(tasks, 'exists', lambda n: False)
    monkeypatch.setattr(procs, 'list_processes', lambda: [])
    return state


FULL = {'id': 'a', 'match': [{'cmd': 'app'}], 'keepalive': ['K'], 'tasks': ['T'], 'start': {'kind': 'task', 'task': 'T'}, 'stop': {'kind': 'end'}}


def test_start_switches_the_keeper_on_first(world):
    apps.start(FULL)
    assert world['calls'] == [('enable', 'K', True), ('run', 'T')]


def test_start_leaves_a_running_app_alone(world):
    world['now'] = 'running'
    assert 'already' in apps.start(FULL)
    assert ('run', 'T') not in world['calls']


def test_stop_switches_the_keeper_off_first(world):
    world['now'] = 'running'
    apps.stop(FULL)
    assert world['calls'] == [('enable', 'K', False), ('end', 'T')]


def test_stop_reports_what_would_not_close(world, monkeypatch):
    monkeypatch.setattr(procs, 'end', lambda p, spare=(): ['stubborn.exe'])
    with pytest.raises(apps.ActionProblem, match='stubborn'):
        apps.stop({**FULL, 'keepalive': ['K', 'P']})
    # what kept it going is given back, and one that was off before stays off
    assert world['calls'] == [('enable', 'K', False), ('end', 'T'), ('enable', 'K', True)]


def test_failures_are_explained(world, monkeypatch, tmp_path):
    with pytest.raises(apps.ActionProblem, match='only watches'):
        apps.start({'id': 'a'})
    with pytest.raises(apps.ActionProblem, match='does not stop'):
        apps.stop({'id': 'a'})
    with pytest.raises(apps.ActionProblem, match='missing'):
        apps.start({'id': 'a', 'start': {'kind': 'open', 'path': str(tmp_path / 'no.cmd')}})
    monkeypatch.setattr(tasks, 'run', lambda n: None)
    with pytest.raises(apps.ActionProblem, match='does not answer'):
        apps.start({**FULL, 'wait': 0})
    world['now'] = 'running'
    monkeypatch.setattr(tasks, 'end', lambda n: None)
    clock = iter(range(0, 10000, 30))
    monkeypatch.setattr(apps.time, 'time', lambda: next(clock))
    with pytest.raises(apps.ActionProblem, match='still running'):
        apps.stop(FULL)


def test_scheduled_jobs_are_switched(world):
    apps.start({'id': 'a', 'periodic': 'P'})
    apps.stop({'id': 'a', 'periodic': 'P'})
    assert world['calls'] == [('enable', 'P', True), ('enable', 'P', False)]


def test_windows_are_asked_politely(world, monkeypatch):
    asked = []
    monkeypatch.setattr(procs, 'list_processes', lambda: [proc()])
    monkeypatch.setattr(apps.subprocess, 'run', lambda c, **k: asked.append(c))
    apps.stop({'id': 'a', 'match': [{'cmd': 'app'}], 'stop': {'kind': 'close'}})
    assert asked == [['taskkill', '/PID', '10']]


def test_open_goes_through_explorer(world, monkeypatch, tmp_path):
    file = tmp_path / 'Start it.cmd'
    file.write_text('')
    monkeypatch.setattr(apps.subprocess, 'Popen', lambda c: (world['calls'].append(c), world.update(now='running')))
    apps.start({'id': 'a', 'start': {'kind': 'open', 'path': str(file)}})
    assert world['calls'] == [['explorer.exe', str(file)]]


def test_commands_report_errors_and_time_limits(tmp_path):
    apps._command([sys.executable, '-c', 'pass'], None, 20)
    with pytest.raises(apps.ActionProblem, match='broken'):
        apps._command([sys.executable, '-c', 'import sys;sys.exit("broken")'], None, 20)
    with pytest.raises(apps.ActionProblem, match='code 3'):
        apps._command([sys.executable, '-c', 'import sys;sys.exit(3)'], None, 20)
    with pytest.raises(apps.ActionProblem, match='did not finish'):
        apps._command([sys.executable, '-c', 'import time;time.sleep(9)'], None, 1)
    with pytest.raises(apps.ActionProblem, match='Could not run'):
        apps._command([str(tmp_path / 'none.exe')], None, 1)
    with pytest.raises(apps.ActionProblem, match='not supported'):
        apps._script('x.vbs', 1)


def test_answers_accepts_sign_in_pages_but_not_silence():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(int(self.path[1:]))
            self.end_headers()

        def log_message(self, *a):
            pass
    server = HTTPServer(('127.0.0.1', 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}/'
    assert [apps.answers(base + c) for c in ('200', '401', '503')] == [True, True, False]
    server.shutdown()
    server.server_close()
    assert not apps.answers(base, timeout=1)


def test_startup_flags_match_task_manager():
    assert startup.is_on(None) and startup.is_on(b'\x02' + bytes(11)) and not startup.is_on(b'\x03' + bytes(11))
    off = startup.flag_for(False)
    assert len(off) == 12 and not startup.is_on(off)
    assert startup.is_on(startup.flag_for(True, off)) and startup.flag_for(False, b'\x06' + bytes(11))[0] == 7


@pytest.mark.parametrize('name, hive, admin, allowed', [
    ('Steam', 'user', False, True), ('Bdagent', 'user', True, False), ('Tailscale.lnk', 'all', True, False),
    ('Dropbox', 'all', False, False), ('Dropbox', 'all', True, True)])
def test_what_may_be_switched(name, hive, admin, allowed):
    assert startup._item('user-run', name, 'x', True, hive, admin)['can_change'] is allowed


def test_startup_switch_refuses_and_passes_on(monkeypatch):
    calls = []
    monkeypatch.setattr(tasks, 'list_all', lambda: {'Mine': task(), 'Bitdefender thing': task()})
    monkeypatch.setattr(tasks, 'set_enabled', lambda *a: calls.append(a))
    startup.set_item('task|Mine', False, False)
    assert calls == [('Mine', False)]
    for item in ('task|Bitdefender thing', 'task|Gone'):
        with pytest.raises(tasks.TaskProblem):
            startup.set_item(item, False, False)


def test_startup_switch_in_the_registry(monkeypatch):
    import winreg
    root = r'Software\ControlHubTest'
    monkeypatch.setattr(startup, 'APPROVED', root)
    monkeypatch.setattr(tasks, 'list_all', dict)
    monkeypatch.setattr(startup, 'RUN_KEYS', {'user-run': ('user', root + r'\Items', 'Run')})
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + r'\Items') as key:
        winreg.SetValueEx(key, 'Demo', 0, winreg.REG_SZ, 'demo.exe')
    state = lambda: next(i['enabled'] for i in startup.list_items({}, False) if i['name'] == 'Demo')
    try:
        assert state()
        startup.set_item('user-run|Demo', False, False)
        assert not state()
        startup.set_item('user-run|Demo', True, False)
        assert state()
    finally:
        for sub in (r'\Items', r'\Run', ''):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, root + sub)


def test_reading_this_computer():
    info = machine.read()
    assert info['memory_total'] > info['memory_used'] > 0 and info['disks']
    assert startup.list_services()
    assert tasks.list_all()
    with pytest.raises(tasks.TaskProblem, match='does not exist'):
        tasks.run('No such task 123')


def test_graphics_card_reading(monkeypatch):
    monkeypatch.setattr(machine.shutil, 'which', lambda n: 'x')
    result = lambda *a, **k: subprocess.CompletedProcess(a, 0, 'RTX, 5, 100, 200, 60\nOdd, [N/A], 1, 2, 3\n')
    monkeypatch.setattr(machine.subprocess, 'run', result)
    assert [c['busy'] for c in machine.cards()] == [5, None]
    monkeypatch.setattr(machine.shutil, 'which', lambda n: None)
    assert machine.cards() == []


def test_one_unreadable_app_does_not_hide_the_others(monkeypatch):
    monkeypatch.setattr(apps, 'status', lambda a, *rest: {'state': 'off'} if a['id'] == 'fine' else 1 / 0)
    states = helper.snapshot([{'id': 'odd'}, {'id': 'fine'}])['apps']
    assert (states['odd']['state'], states['fine']['state']) == ('problem', 'off')


def test_an_action_is_finished_after_the_hub_hangs_up(monkeypatch):
    done = []
    monkeypatch.setattr(apps, 'stop', lambda app, spare: (time.sleep(0.3), done.append(app['id'])))
    monkeypatch.setattr(sys, 'stdin', io.StringIO('{"id": 1, "op": "stop", "app": {"id": "a"}}\n'))
    helper.main()
    worker = next(t for t in threading.enumerate() if t.name != 'MainThread' and not t.daemon)
    worker.join(5)
    assert done == ['a']


def test_a_command_that_leaves_a_program_behind_still_returns():
    code = 'import subprocess,sys;subprocess.Popen([sys.executable,"-c","import time;time.sleep(6)"])'
    began = time.time()
    apps._command([sys.executable, '-c', code], None, 20)
    assert time.time() - began < 5


def test_the_helper_answers_one_line_per_request(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(sys, 'stdout', out)
    app = {'id': 'none', 'match': [{'cmd': 'no-such-program-xyz-' + 'q'}]}
    helper.answer({'id': 1, 'op': 'snapshot', 'apps': [app]})
    helper.answer({'id': 2, 'op': 'start', 'app': app})
    helper.answer({'id': 3, 'op': 'nonsense'})
    helper.answer({'id': 4, 'op': 'startup_list'})
    helper.answer({'id': 5, 'op': 'startup_set', 'item': 'task|none', 'enabled': False})
    helper.answer({'id': 6})
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r['ok'] for r in replies] == [True, False, False, True, False, False]
    assert replies[0]['data']['apps']['none']['state'] == 'off'
