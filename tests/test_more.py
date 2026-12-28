"""Messages, plans, sets, pause, forecasts, warnings, logs, and finding apps and computers."""
import json
import re
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException

from agent import apps, discover, logs, procs, tidy
from agent import machine as computer
from agent.apps import ActionProblem
from hub import alerts
from hub.days import Days
from hub.family import Family
from hub.link import LinkProblem, Refused
from hub.notify import BadDevice, Notifier, is_quiet
from hub.plans import Plans
from hub.shared import Shared
from tests.fakes import GB, KEYS, PC, FakeLink, make_house, make_monitor, settle, texts
from tests.test_house import serve

DEVICE = {'subscription': {'endpoint': 'https://web.push.apple.com/abc', 'keys': {'p256dh': 'x', 'auth': 'y'}}, 'name': 'iPhone',
          'zone': 'Europe/Berlin', 'kinds': ['app', 'computer', 'room'], 'quiet': None, 'summary': None}


class Clock:
    def __init__(self, now=1_800_000_000):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def house(tmp_path):
    link, sent = FakeLink(), []
    monitor = make_monitor(tmp_path, link)
    made = make_house(tmp_path, monitor, sent=sent)
    made.link, made.sent = link, sent
    return made


def flush(house):
    while not house.notifier._line.empty():
        house.notifier.deliver(*house.notifier._line.get())
    return [m['title'] for m in house.sent]


# shared between computers

def test_the_latest_change_wins_and_removed_stays_removed(tmp_path):
    clock = Clock()
    one, two = Shared(str(tmp_path / 'a' / 's.json'), clock), Shared(str(tmp_path / 'b' / 's.json'), lambda: 5)
    one.put('set', 'x', {'name': 'Work', 'apps': []})
    old = one.everything()
    assert two.merge(old) == 1 and two.merge(old) == 0
    two.put('set', 'x', None)  # its clock is far behind, and it still counts as later
    assert one.merge(two.everything()) == 1 and one.all('set') == {} and one.merge(old) == 0
    assert Shared(str(tmp_path / 'a' / 's.json')).everything() == one.everything()


@pytest.mark.parametrize('records', [[], 'x', {f'set/{i}': {} for i in range(201)}])
def test_nonsense_is_not_merged(tmp_path, records):
    with pytest.raises(ValueError):
        Shared(str(tmp_path / 's.json')).merge(records)


def test_broken_records_are_skipped(tmp_path):
    shared = Shared(str(tmp_path / 's.json'))
    assert shared.merge({'other/x': {'changed': 1, 'data': {}}, 'set/../x': {'changed': 1, 'data': {}}, 'set/a': {'changed': 'x', 'data': {}}, 'set/b': 3,
                         'set/c': {'changed': 1, 'data': {'name': 'x'}}, 'device/a': {'changed': 1, 'data': {'name': 'old'}},
                         'device/b': {'changed': 1, 'data': {**DEVICE, 'key': 'k', 'subscription': {'endpoint': 'https://evil.example', 'keys': {'p256dh': 'x', 'auth': 'y'}}}}}) == 0
    assert shared.merge({'device/c': {'changed': 1, 'data': {**DEVICE, 'key': 'k'}}}) == 1


def test_removed_things_are_forgotten_after_a_while(tmp_path):
    clock = Clock()
    shared = Shared(str(tmp_path / 's.json'), clock)
    shared.put('set', 'x', None)
    old = shared.everything()
    clock.now += 61 * 86400
    shared.put('set', 'y', {'name': 'Y', 'apps': []})
    assert list(shared.everything()) == ['set/y'] and shared.merge(old) == 0


# messages

def test_a_device_gets_only_what_it_asked_for(house):
    name = house.notifier.save({**DEVICE, 'kinds': ['app']})['id']
    house.notifier.tell('app', 'A', '')
    house.notifier.tell('room', 'B', '')
    assert flush(house) == ['A']
    shown = house.notifier.devices()[name]
    assert 'subscription' not in shown and 'key' not in shown
    house.notifier.save({**shown, 'id': name, 'kinds': ['room']})
    house.notifier.tell('room', 'C', '')
    assert flush(house) == ['A', 'C']
    house.notifier.forget(name)
    house.notifier.tell('room', 'D', '')
    assert flush(house) == ['A', 'C']
    with pytest.raises(BadDevice):
        house.notifier.forget(name)


@pytest.mark.parametrize('change', [
    {'subscription': {'endpoint': 'https://evil.example/x', 'keys': {'p256dh': 'x', 'auth': 'y'}}},
    {'subscription': {'endpoint': 'http://web.push.apple.com/x', 'keys': {'p256dh': 'x', 'auth': 'y'}}},
    {'subscription': {'endpoint': 'https://web.push.apple.com.evil.example/x', 'keys': {'p256dh': 'x', 'auth': 'y'}}},
    {'subscription': {'endpoint': 'https://evilnotify.windows.com/x', 'keys': {'p256dh': 'x', 'auth': 'y'}}},
    {'subscription': None}, {'zone': 'Nowhere/Land'}, {'zone': '../x'}, {'quiet': [1]}, {'quiet': [1, 30]}, {'summary': '8'}, {'kinds': ['x']}, {'name': ''}])
def test_strange_devices_are_refused(house, change):
    with pytest.raises(BadDevice):
        house.notifier.save({**DEVICE, **change})


def test_quiet_hours_hold_messages_and_send_one_afterwards(tmp_path):
    clock, sent = Clock(datetime(2027, 1, 5, 22, 30).timestamp()), []
    shared = Shared(str(tmp_path / 's.json'))
    notifier = Notifier(shared, KEYS, lambda d, m: sent.append(m), clock)
    here = datetime.fromtimestamp(clock.now, __import__('zoneinfo').ZoneInfo('Europe/Berlin')).hour
    notifier.save({**DEVICE, 'quiet': [here, (here + 2) % 24], 'summary': (here + 3) % 24})
    notifier.tell('app', 'A', '')
    notifier.tell('app', 'B', '')
    notifier.tick(lambda: ('S', 't', 'apps'))
    assert notifier._line.empty()
    clock.now += 2 * 3600
    notifier.tick(lambda: ('S', 't', 'apps'))
    assert notifier._line.get()[1] == {'title': '2 things during your quiet hours', 'text': 'A. B', 'page': 'activity'}
    clock.now += 1800 + 60  # now it is time for the summary, once
    notifier.tick(lambda: ('S', 't', 'apps'))
    notifier.tick(lambda: ('S', 't', 'apps'))
    assert notifier._line.get()[1]['title'] == 'S' and notifier._line.empty()


def test_quiet_hours_may_pass_midnight():
    device = {'quiet': [23, 8], 'zone': 'UTC'}
    at = lambda h: datetime.fromisoformat(f'2027-01-05T{h:02}:30:00+00:00').timestamp()
    assert [is_quiet(device, at(h)) for h in (22, 23, 3, 8)] == [False, True, True, False]


@pytest.mark.parametrize('error, stays', [(WebPushException('x', SimpleNamespace(status_code=410)), False), (WebPushException('x', SimpleNamespace(status_code=500)), True), (OSError(), True)])
def test_a_phone_that_is_gone_is_forgotten(tmp_path, error, stays):
    def send(*_):
        raise error
    shared = Shared(str(tmp_path / 's.json'))
    notifier = Notifier(shared, KEYS, send)
    name = notifier.save(DEVICE)['id']
    assert notifier.deliver(name, {'title': 'x', 'text': '', 'page': 'apps'}) is False and (name in notifier.devices()) is stays


def test_the_owner_hears_when_an_app_stops_and_works_again(house):
    house.notifier.save(DEVICE)
    settle(house.own)
    house.link.states['one'] = 'off'
    settle(house.own)
    house.link.states['one'] = 'running'
    settle(house.own)
    assert flush(house) == ['One on the PC is off', 'One on the PC works again']
    house.own.act('one', 'stop').join()
    settle(house.own)
    assert len(flush(house)) == 2  # the owner turned it off, so that is no news


def test_after_a_restart_the_owner_hears_what_waits(house):
    house.notifier.save(DEVICE)
    house.own.refresh()
    house.link.booted, house.link.signed_in, house.link.needs_desktop, house.link.states['one'] = time.time() - 200, False, True, 'off'
    house.own._to_start = None
    settle(house.own)
    flush(house)
    assert {'title': 'The PC was turned on', 'text': 'These wait until somebody signs in: One', 'page': 'apps'} in house.sent


def test_another_computer_that_goes_away(tmp_path, house, monkeypatch):
    from hub import house as module
    monkeypatch.setattr(module, 'AWAY_AFTER', -1)
    side = SimpleNamespace(id='attic', name='Attic', apps={}, reachable=False, shared=[], share=lambda r: side.shared.append(r))
    side.view = lambda: {'computer': {'id': 'attic', 'name': 'Attic', 'reachable': side.reachable, 'machine': None}, 'apps': []}
    side.detail = lambda what: []
    house.sides = {**house.sides, 'attic': side}
    house.notifier.save(DEVICE)
    house.tick()
    house.tick()
    side.reachable = True
    house.tick()
    house.tick()
    assert flush(house) == ['The Attic does not answer', 'The Attic answers again'] and len(side.shared) == 1


def test_the_daily_summary(house):
    settle(house.own)
    title, text, page = house.summary()
    assert title == 'All good' and '1 of 2 apps are on' in text and 'PC: 50 GB memory free' in text and page == 'apps'
    house.link.states['one'] = 'problem'
    settle(house.own)
    assert house.summary()[0] == '1 app needs you'


# plans and pause

def test_a_plan_runs_once_at_its_time(tmp_path):
    clock = Clock(datetime(2027, 1, 4, 7, 0).timestamp())  # a Monday
    plans = Plans(str(tmp_path / 'p.json'), clock)
    plans.add('one', 'start', '08:00', [0, 1])
    assert plans.due() == []
    clock.now += 3600 + 60
    assert [p['action'] for p in plans.due()] == ['start'] and plans.due() == []
    assert Plans(str(tmp_path / 'p.json'), clock).due() == []
    clock.now += 86400 + 3600  # Tuesday, but an hour late
    assert plans.due() == []
    clock.now += 86400 - 3600  # Wednesday is not chosen
    assert plans.due() == []
    plans.remove('one', plans.of('one')[0]['id'])
    assert plans.of('one') == []


def test_a_plan_made_after_its_time_waits_for_the_next_day(tmp_path):
    clock = Clock(datetime(2027, 1, 4, 8, 5).timestamp())
    plans = Plans(str(tmp_path / 'p.json'), clock)
    plans.add('one', 'start', '08:00', list(range(7)))
    assert plans.due() == []


@pytest.mark.parametrize('action, at, days', [('start', '25:00', [1]), ('start', '08:00', []), ('start', '08:00', [7]), ('start', '08:00', None), ('erase', '08:00', [1]), ('start', '08:00\n', [1])])
def test_incomplete_plans_are_refused(tmp_path, action, at, days):
    with pytest.raises(ValueError):
        Plans(str(tmp_path / 'p.json')).add('one', action, at, days)


def plan_now(house, action):
    house.own.plans._save(plans=[{'id': 'p', 'app': 'one', 'action': action, 'time': datetime.now().strftime('%H:%M'), 'days': list(range(7)), 'made': 0, 'done': 0}])


def test_a_plan_presses_the_button(house):
    settle(house.own)
    plan_now(house, 'stop')
    settle(house.own)
    assert house.link.states['one'] == 'off' and house.link.count('stop') == 1
    house.link.memory_free = 5
    plan_now(house, 'start')
    settle(house.own)
    assert house.link.count('start') == 0 and 'not enough free memory' in texts(house.own)[0]
    with pytest.raises(Refused):
        house.own.plan('two', 'start', '08:00', [1])


def test_while_paused_the_hub_does_nothing_by_itself(house):
    house.notifier.save(DEVICE)
    house.own.choose('one', 'keep_on', True)
    settle(house.own)
    house.own.pause(1)
    house.link.states['one'] = 'off'
    plan_now(house, 'start')
    settle(house.own, 4)
    assert house.link.count('start') == 0 and flush(house) == [] and house.own.view()['computer']['paused'] > time.time()
    house.own.pause(0)
    settle(house.own)
    assert house.link.count('start') == 1


# sets

def test_a_set_turns_on_what_is_off(house):
    settle(house.own)
    house.save_set('Work', ['one', 'two', 'nope', 'one'])
    made = house.sets()[0]
    assert made['apps'] == ['one', 'two']
    house._running.acquire()
    house._run_set(made['apps'], 'stop')
    settle(house.own)
    assert house.link.states['one'] == 'off' and house.link.count('stop') == 1
    house.link.memory_free = 5
    settle(house.own)
    house._running.acquire()
    house._run_set(['one'], 'start')
    assert house.link.count('start') == 0
    house.link.memory_free = 50
    settle(house.own)
    house.run_set(made['id'], 'start')
    house._running.acquire(timeout=5)
    assert house.link.count('start') == 1
    house.save_set('Play', ['one'], made['id'])
    assert house.sets()[0]['name'] == 'Play'
    house.remove_set(made['id'])
    assert house.sets() == []
    for wrong in (lambda: house.save_set('x', ['nope']), lambda: house.remove_set('nope'), lambda: house.run_set('nope', 'start'), lambda: house.save_set('x', ['one'], 'nope')):
        with pytest.raises(Refused):
            wrong()


# two months of history

def test_the_share_of_each_day_and_the_forecast(tmp_path):
    clock = Clock(datetime(2027, 1, 1, 12).timestamp())
    days = Days(str(tmp_path / 'd.json'), clock)
    for n in range(6):
        for part in range(4):
            days.add({'one': {'state': 'running' if part else 'off'}}, [{'name': 'C:', 'free': (60 - n * 10) * GB}, {'name': 'D:', 'free': 50 * GB}], ('running',))
            clock.now += 100
        clock.now += 86400 - 400
    clock.now -= 86400
    shares = days.of_apps()['one']
    assert len(shares) == 30 and shares[0][1] is None and 0.5 < shares[-1][1] <= 1
    assert days.full_in() == {'C:': 1}
    days._saved = 0
    days.add({}, [], ())
    assert Days(str(tmp_path / 'd.json'), clock).of_apps().keys() == {'one'}


def test_no_forecast_without_enough_days(tmp_path):
    days = Days(str(tmp_path / 'd.json'))
    assert days.full_in() == {}
    days.add({}, [{'name': 'C:', 'free': 5}], ())
    assert days.full_in() == {}


# warnings

def machine(free=50, disk=0.5, heat=40):
    return {'memory_total': 100 * GB, 'memory_used': (100 - free) * GB, 'cards': [{'name': 'X', 'heat': heat}], 'disks': [{'name': 'C:', 'free': disk * 100, 'total': 100}]}


def test_a_problem_is_told_once_until_it_was_solved(tmp_path):
    clock = Clock()
    watch = alerts.Alerts(str(tmp_path / 'a.json'), 'PC', clock)
    say = lambda m, soon=None, grow=None: [t for t, _ in watch.look(m, soon or {}, grow or {})]
    assert say(machine(free=3)) == []
    clock.now += 301
    assert say(machine(free=3)) == ['The PC is almost out of memory'] and say(machine(free=3)) == []
    watch = alerts.Alerts(str(tmp_path / 'a.json'), 'PC', clock)
    clock.now += 301
    assert say(machine(free=7)) == [] and say(machine(free=3)) == []
    say(machine(free=50))
    say(machine(free=3, heat=95, disk=0.01), None, {'one': 'One'})
    clock.now += 301
    assert len(say(machine(free=3, heat=95, disk=0.01), None, {'one': 'One'})) == 4
    say(machine())
    say(machine(), {'C:': 3})
    clock.now += 301
    assert say(machine(), {'C:': 3}) == ['Drive C: on the PC fills up quickly']


def test_growing_is_not_the_same_as_loading_a_model():
    points = lambda size: [(i, 0, size(i) * GB, 0, 0) for i in range(180)]
    assert alerts.grows(points(lambda i: 1 + i / 30)) and not alerts.grows(points(lambda i: 1 if i < 90 else 20))
    assert not alerts.grows(points(lambda i: 5)) and not alerts.grows(points(lambda i: 1 + i / 30)[:60])


# logs

def test_a_log_is_shown_without_secrets(tmp_path):
    secret = 'a1B2' * 10
    (tmp_path / 'a.log').write_text(f'\x1b[31mred\x1b[0m\nopen https://x.example/{secret}?key=1\npassword=hunter2\nid {secret}\n\nfine line', encoding='utf-8')
    (tmp_path / 'b.log').write_text('wide', encoding='utf-16-le')
    (tmp_path / 'c.log').write_text('line\n' * 90000, encoding='utf-8')
    found = {f['name']: f['lines'] for f in logs.read({'logs': [str(tmp_path / n) for n in ('a.log', 'b.log', 'c.log', 'none.log')]})['files']}
    text = '\n'.join(found['a.log'])
    assert secret not in text and 'hunter2' not in text and 'fine line' in text and 'https://x.example/...' in text and '\x1b' not in text
    assert len(found['c.log']) == logs.LINES
    for app in ({}, {'logs': [str(tmp_path / 'none.log')]}):
        with pytest.raises(ActionProblem):
            logs.read(app)


# finding apps

@pytest.mark.parametrize('command, folder, rule', [
    (r'"C:\Program Files\Ollama\ollama.exe" serve', '', {'name': r'^ollama\.exe$'}),
    (r'C:\Program Files\My App\My App.exe --quiet', '', {'name': r'^my\ app\.exe$'}),
    (r'C:\py\python.exe server.py', '', None), (r'C:\py\python.exe -m uvicorn main:app', '', None), (r'C:\py\python.exe', '', None),
    (r'C:\py\python.exe server.py', r'D:\a', {'cmd': r'(^|[\s"\\/])server\.py', 'cwd': r'D:\a'}),
    (r'C:\py\python.exe -m http.server 80', r'D:\a', {'cmd': r'-m http\.server\b', 'cwd': r'D:\a'}),
    (r'"C:\Py\python3.12.exe" server.py', r'D:\a', {'cmd': r'(^|[\s"\\/])server\.py', 'cwd': r'D:\a'}), (r'C:\Py\python3.12.exe', '', None), (r'node dist/index.js', '', None),
    (r'node.exe dist/index.js', r'D:\a', {'cmd': r'(^|[\s"\\/])dist[\\/]index\.js', 'cwd': r'D:\a'}), (r'python.exe myjob.py', '', None),
    (r'node.exe D:\Shop\backend\server.js', '', {'cmd': r'D:[\\/]Shop[\\/]backend[\\/]server\.js'})])
def test_a_rule_never_fits_a_strangers_program(command, folder, rule):
    assert discover._rule(command, folder)[0] == rule


@pytest.mark.parametrize('name, rule, start, stop', [
    ('blender.exe', {'name': 'x'}, None, None), ('blender.exe', {'name': 'x'}, {'kind': 'task', 'task': 'T'}, {'kind': 'task', 'task': 'T'}),
    ('blender.exe', {'name': 'x'}, {'kind': 'open', 'path': 'x'}, {'kind': 'close'}), ('mysqld.exe', {'name': 'x'}, None, None),
    ('ollama.exe', {'name': 'x'}, None, {'kind': 'end'}), ('python.exe', {'cmd': 'x', 'cwd': 'y'}, None, {'kind': 'end'})])
def test_off_never_forces_a_program_that_may_hold_work(name, rule, start, stop):
    known = next((k for k in discover.KNOWN if re.search(k[0], name, re.I)), None)
    assert discover._stop(rule, start, known) == stop


def test_a_very_long_command_line_takes_no_time():
    begin = time.time()
    for command in ('powershell.exe -EncodedCommand ' + 'aB3' * 9000, 'python.exe ' + 'a.b-' * 9000, 'node.exe ' + '\\x' * 9000, '"' * 9000, 'cmd.exe' + ' ' * 9000):
        discover._make('X', command, 'x', folder=r'D:\a')
    assert time.time() - begin < 1


@pytest.mark.parametrize('words, script', [(r' "D:\My App\server.py" --x', r'D:\My App\server.py'), (r' /c "cd /d D:\x && run.cmd"', 'run.cmd'), (' -u a/main.js c.py', 'a/main.js'), (' -x', '')])
def test_the_script_in_a_command_line(words, script):
    assert discover._script(words) == script


def test_a_windows_service_is_only_watched():
    make = lambda **more: {**discover._make('', r'C:\x\jellyfin.exe', 'x', (8096,)), **more}
    found = discover.join([make(watch_only=True), make()])
    assert len(found) == 1 and 'stop' not in found[0]['app'] and 'watch_only' not in found[0]


def test_off_leaves_what_belongs_to_another_app(monkeypatch):
    here = [{'pid': 1, 'ppid': 0, 'name': 'a.exe', 'cmd': 'a.exe one', 'started': 1}, {'pid': 2, 'ppid': 0, 'name': 'a.exe', 'cmd': 'a.exe two', 'started': 1}]
    ended = []
    monkeypatch.setattr(apps.procs, 'list_processes', lambda: here)
    monkeypatch.setattr(apps.procs, 'end', lambda targets, spare=(): ended.extend(p['pid'] for p in targets) or [])
    apps._end({'match': [{'name': 'a.exe'}]}, [{'cmd': 'two'}])
    assert ended == [1]


def test_a_set_waits_for_the_other_computer(house):
    asked, busy = [], ['start', 'start', None]
    side = SimpleNamespace(refresh=lambda: asked.append(1), view=lambda: {'apps': [{'id': 'far', 'busy': busy[len(asked) - 1]}]})
    house._wait_for(side, 'far', 0)
    assert len(asked) == 3


def test_a_common_program_name_needs_its_folder():
    rule, _ = discover._rule(r'"C:\Tools\Mine\service.exe"')
    mine = {'pid': 1, 'name': 'service.exe', 'cmd': r'C:\Tools\Mine\service.exe'}
    assert procs.matches(rule, mine) and not procs.matches(rule, {**mine, 'cmd': r'C:\Other\service.exe'})


def test_found_apps_are_joined_and_named(monkeypatch):
    exe = r'C:\Tools\My Tool.exe'
    monkeypatch.setattr(discover.os.path, 'isfile', lambda p: p == exe)
    processes = [{'pid': 5, 'ppid': 1, 'name': 'My Tool.exe', 'cmd': f'"{exe}"', 'started': 1, 'memory': 1},
                 {'pid': 6, 'ppid': 1, 'name': 'python.exe', 'cmd': r'python.exe D:\ComfyUI\main.py', 'started': 1, 'memory': 1},
                 {'pid': 7, 'ppid': 1, 'name': 'secret.exe', 'cmd': r'C:\x\secret.exe', 'started': 1, 'memory': 1}]
    tasks = {'Nightly': {'enabled': True, 'at_start': False, 'timed': True, 'command': r'C:\jobs\nightly.exe'}, 'Off': {'enabled': False, 'at_start': True, 'timed': False, 'command': 'x.exe'}}
    monkeypatch.setattr(discover.procs, 'list_processes', lambda: processes)
    monkeypatch.setattr(discover.procs, 'listening_ports', lambda: {9000: {5}, 8188: {6}, 7000: {7}, 60000: {5}})
    monkeypatch.setattr(discover.tasks, 'list_all', lambda: tasks)
    monkeypatch.setattr(discover.startup, 'list_items', lambda *_: [{'source': 'user-run', 'enabled': True, 'name': 'My Tool', 'command': f'"{exe}"'}])
    monkeypatch.setattr(discover, '_from_services', lambda: [None])
    found = {c['app']['name']: c for c in discover.look([], 'secret')['found']}
    assert set(found) == {'My Tool', 'ComfyUI', 'Nightly'}
    tool, comfy = found['My Tool']['app'], found['ComfyUI']['app']
    assert tool['ports'] == [9000] and tool['start'] == {'kind': 'open', 'path': exe} and tool['stop'] == {'kind': 'close'} and found['My Tool']['running']
    assert comfy['free'] == {'port': 8188} and comfy['stop'] == {'kind': 'end'} and 'start' not in comfy and not found['Nightly']['running']
    known = [{**tool, 'match': [{'cmd': 'my tool'}]}, {'id': 'n', 'start': {'kind': 'task', 'task': 'Nightly'}}]
    assert [c['app']['name'] for c in discover.look(known, 'secret')['found']] == ['ComfyUI']


def test_two_apps_with_one_name_get_two_ids():
    make = lambda path: discover._make('Tool', path, 'x')
    assert [c['app']['id'] for c in discover.join([make(r'C:\a\one.exe'), None, make(r'C:\a\two.exe')], {'tool'})] == ['tool-2', 'tool-3']


def test_adding_and_removing_an_app(house, tmp_path):
    house.own.refresh()
    assert house.own.add(['new'], lambda a: None) == []  # nothing was looked for yet
    assert [f['name'] for f in house.own.find()] == ['New']
    assert house.add(['new', 'nope']) == ['pc-new']
    settle(house.own)
    shown = next(a for a in house.overview()['apps'] if a['id'] == 'pc-new')
    assert shown['added'] and not shown['can_start'] and json.loads((tmp_path / 'data' / 'apps.json').read_text())['apps'][0]['id'] == 'pc-new'
    house.remove('pc-new')
    settle(house.own)
    assert 'pc-new' not in house.own.apps
    with pytest.raises(Refused):
        house.remove('one')


# finding computers

def test_computers_of_the_same_owner_find_each_other(tmp_path, house):
    node = lambda name, user=1, **more: {'DNSName': f'{name}.x.ts.net.', 'UserID': user, 'Online': True, 'OS': 'windows', **more}
    status = {'Self': node('pc'), 'Peer': {'a': node('attic'), 'b': node('stranger', 2), 'c': node('silent'), 'd': node('phone', OS='iOS'), 'e': node('mirror')}}
    asked, met = [], []

    def make(machine):
        def hello():
            asked.append(machine['address'])
            if 'silent' in machine['address']:
                raise LinkProblem('x')
            return {'id': 'pc' if 'mirror' in machine['address'] else 'attic', 'name': 'ATTIC'}
        return SimpleNamespace(id=machine['id'], name=machine['name'], apps={}, hello=hello, meet=met.append, run=lambda: None)
    path = str(tmp_path / 'data' / 'home.json')
    family = Family(path, {'id': 'pc', 'address': 'https://pc.x.ts.net:8850'}, 8850, make, lambda: status)
    assert family.search(house) == ['ATTIC'] and met == ['https://pc.x.ts.net:8850'] and 'attic' in house.sides
    assert not any('stranger' in a or 'phone' in a for a in asked)
    assert family.search(house) == [] and [m['id'] for m in family.others()] == ['attic']
    for address in ('https://stranger.x.ts.net:8850', 'https://evil.example:1234', 'https://silent.x.ts.net:8850'):
        with pytest.raises(Refused):
            family.meet(house, address)
    with pytest.raises(Refused):
        Family(path, {}, 1, make, lambda: None).search(house)


# the doors of the page

def test_the_new_buttons_from_the_page(house):
    server, request = serve(house)
    try:
        post = lambda path, body: request('POST', path, body)[0]
        settle(house.own)
        name = json.loads(request('POST', '/api/device', DEVICE)[1])['data']['id']
        assert KEYS['private'] not in request('GET', '/api/messages')[1].decode() and 'web.push' not in request('GET', '/api/messages')[1].decode()
        good = [('/api/device/try', {'id': name}), ('/api/device/remove', {'id': name}), ('/api/plan', {'app': 'one', 'action': 'stop', 'time': '08:00', 'days': [1]}),
                ('/api/plan/remove', {'app': 'one', 'id': 'x'}), ('/api/pause', {'machine': 'pc', 'hours': 1}), ('/api/logs', {'app': 'one'}), ('/api/find', {'machine': 'pc'}),
                ('/api/add', {'machine': 'pc', 'apps': ['new']}), ('/api/remove', {'app': 'pc-new'}), ('/api/set', {'name': 'Work', 'apps': ['one']}), ('/api/local/share', {'records': {}})]
        assert [(p, post(p, b)) for p, b in good] == [(p, 200) for p, _ in good]
        made = house.sets()[0]['id']
        assert post('/api/set/run', {'id': made, 'action': 'stop'}) == 200 and post('/api/set/remove', {'id': made}) == 200
        bad = [('/api/device', {}), ('/api/device/try', {'id': 'x'}), ('/api/pause', {'machine': 'pc', 'hours': True}), ('/api/pause', {'machine': 'z', 'hours': 1}), ('/api/add', {'machine': 'pc', 'apps': [1]}),
               ('/api/set', {'name': 'x', 'apps': []}), ('/api/set/run', {'id': 'x', 'action': 'erase'}), ('/api/local/share', {'records': 3})]
        assert [(p, post(p, b)) for p, b in bad] == [(p, 400) for p, _ in bad]
        assert post('/api/plan', {'app': 'one', 'action': 'stop', 'time': 'x', 'days': [1]}) == 409 and post('/api/search', {}) == 409 and post('/api/local/meet', {'address': 'x'}) == 409
        assert json.loads(request('GET', '/api/local/hello')[1])['data'] == {'id': 'pc', 'name': 'PC'}
    finally:
        server.shutdown()
        server.server_close()


def test_the_other_hub_passes_everything_on(house, tmp_path):
    from hub.peer import Peer
    from tests.fakes import APPS, SETTINGS
    server, request = serve(house)
    fetch = lambda url, body, watched, timeout: json.loads(request('GET' if body is None else 'POST', url.removeprefix(PC['address']), body)[1])
    peer = Peer(PC, APPS, SETTINGS, fetch)
    try:
        settle(house.own)
        peer.plan('one', 'stop', '08:00', [1])
        plan = peer.view()['apps'][0]['plans'][0]
        peer.drop_plan('one', plan['id'])
        peer.pause(1)
        assert peer.view()['computer']['paused'] and house.own.plans.of('one') == [] and peer.hello()['id'] == 'pc'
        assert peer.logs('one')['files'] and peer.find()[0]['id'] == 'new' and peer.add(['new']) == ['pc-new']
        settle(house.own)
        peer.refresh()
        assert 'pc-new' in peer.apps
        peer.remove('pc-new')
        peer.share({'set/a': {'changed': 5, 'data': {'name': 'x', 'apps': []}}})
        assert 'a' in house.shared.all('set')
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize('said, heat', [('30', 30), ('30.32', 30), ('[N/A]', None), ('', None), ('inf', None)])
def test_the_heat_of_the_graphics_card(monkeypatch, said, heat):
    monkeypatch.setattr(computer.shutil, 'which', lambda name: name)
    monkeypatch.setattr(computer.subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout=f'Card, 5, 100, 200, {said}\n'))
    assert computer.cards() == [{'name': 'Card', 'busy': 5, 'used': 100, 'total': 200, 'heat': heat}]


def test_the_memory_page_does_not_knock_on_closed_doors(monkeypatch):
    monkeypatch.setattr(tidy.procs, 'listening_ports', lambda: {})
    monkeypatch.setattr(tidy, 'waiting_jobs', lambda port: pytest.fail('asked an engine that is off'))
    assert tidy.look([{'id': 'c', 'free': {'port': 8188}}])['engines'] == {'c': None}
