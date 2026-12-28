"""Watching one computer, its buttons, and looking after the chosen apps."""
import json
import threading
import time

import pytest

from hub.choices import Choices
from hub.link import LinkProblem, Refused
from hub.monitor import QUIET, QUIET_ITSELF, TRIES, Busy
from hub.trend import POINTS, Trend
from tests.fakes import APPS, GB, FakeLink, make_monitor, settle, texts


@pytest.fixture
def hub(tmp_path):
    link = FakeLink()
    return make_monitor(tmp_path, link), link


def test_changes_are_written_down_after_two_looks(hub):
    monitor, link = hub
    monitor.refresh()
    link.states['one'] = 'off'
    monitor.refresh()
    assert texts(monitor) == []
    monitor.refresh()
    assert texts(monitor) == ['One on the PC is off']
    assert [a['missing'] for a in monitor.view()['apps']] == [True, False]


def test_a_silent_helper_is_shown_and_dropped(hub):
    monitor, link = hub
    link.fail = LinkProblem('PC did not answer in time.')
    monitor.refresh()
    assert ('drop', {}) in link.asked and monitor.view()['computer']['reachable'] is False
    link.fail = None
    monitor.refresh()
    assert monitor.view()['computer']['reachable'] is True


def test_a_broken_startup_list_does_not_hide_the_computer(hub, monkeypatch):
    monitor, link = hub
    ask = link.ask
    monkeypatch.setattr(link, 'ask', lambda op, **k: ask(op, **k) if op == 'snapshot' else (_ for _ in ()).throw(Refused('odd')))
    monitor.refresh()
    assert monitor.view()['computer']['reachable'] is True


def test_restart_is_stop_then_start_and_spares_the_others(hub):
    monitor, link = hub
    monitor.act('one', 'restart').join(5)
    assert [op for op, _ in link.asked] == ['stop', 'start']
    assert link.asked[0][1]['spare'] == [] and texts(monitor) == ['Restarted One on the PC']


def test_one_button_at_a_time_and_only_what_is_possible(hub):
    monitor, link = hub
    link.gate = threading.Event()
    worker = monitor.act('one', 'stop')
    with pytest.raises(Busy):
        monitor.act('one', 'start')
    assert monitor.view()['apps'][0]['busy']['action'] == 'stop'
    link.gate.set()
    worker.join(5)
    with pytest.raises(Refused):
        monitor.act('two', 'stop')


@pytest.mark.parametrize('failure, words', [
    (Refused('Needs an administrator.'), 'administrator'), (RuntimeError('boom'), 'unexpected'), (LinkProblem('Lost.'), 'press the button again')])
def test_a_failed_button_is_reported_and_released(hub, failure, words):
    monitor, link = hub
    link.fail = failure
    monitor.act('one', 'start').join(5)
    app = monitor.view()['apps'][0]
    assert app['busy'] is None and not app['last']['ok'] and words in app['last']['message'] and 'boom' not in app['last']['message']


def test_start_missing_runs_them_in_turn(hub):
    monitor, link = hub
    link.states['one'] = 'off'
    monitor.refresh()
    link.gate = threading.Event()
    assert monitor.start_missing() == ['one']
    with pytest.raises(Busy):
        monitor.start_missing()
    link.gate.set()
    deadline = time.time() + 5
    while monitor.view()['computer']['starting_all'] and time.time() < deadline:
        time.sleep(0.02)
    assert 'Started One on the PC' in texts(monitor)


def test_the_loop_keeps_looking(hub):
    monitor, _ = hub
    monitor.run()
    monitor.watched()
    deadline = time.time() + 5
    while not monitor.view()['computer']['reachable'] and time.time() < deadline:
        time.sleep(0.05)
    assert monitor.detail('programs') == [{'name': 'x.exe'}] and monitor.detail('trend')['one'][0][1:] == (0, 1, 0, 0)


# looking after chosen apps

def test_nothing_starts_by_itself_unless_chosen(hub):
    monitor, link = hub
    link.states['one'] = 'off'
    settle(monitor, 4)
    assert link.count('start') == 0


def test_a_kept_app_comes_back_but_not_after_the_owner_stopped_it(hub):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    settle(monitor)
    link.states['one'] = 'off'
    settle(monitor)
    assert link.count('start') == 1 and link.states['one'] == 'running'
    monitor.act('one', 'stop').join(5)
    settle(monitor, 4)
    assert link.count('start') == 1 and not monitor.view()['apps'][0]['missing']


def test_an_app_that_keeps_stopping_is_left_alone(hub):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    for _ in range(TRIES + 3):
        link.states['one'] = 'off'
        settle(monitor)
    assert link.count('start') == TRIES and any('leave it for an hour' in t for t in texts(monitor))


def fresh_start(tmp_path, link):
    """The computer was turned on again since the hub last looked."""
    make_monitor(tmp_path, link).refresh()
    link.booted, link.states['one'] = link.booted + 2000, 'off'
    return make_monitor(tmp_path, link)


def test_chosen_apps_start_once_after_the_computer_starts(hub, tmp_path):
    monitor, link = hub
    monitor.choose('one', 'autostart', True)
    settle(monitor)
    again = fresh_start(tmp_path, link)
    settle(again)
    assert link.count('start') == 1
    link.states['one'] = 'off'
    settle(again)
    settle(make_monitor(tmp_path, link))  # only the hub restarted, not the computer
    assert link.count('start') == 1


def test_apps_with_windows_wait_for_sign_in(hub, tmp_path):
    monitor, link = hub
    monitor.choose('one', 'autostart', True)
    link.signed_in, link.needs_desktop = False, True
    again = fresh_start(tmp_path, link)
    settle(again)
    assert link.count('start') == 0
    link.signed_in = True
    settle(again)
    assert link.count('start') == 1


def test_the_screen_is_locked_once_after_an_automatic_sign_in(hub, tmp_path):
    monitor, link = hub
    monitor.refresh()
    link.signs_in_itself, link.signed_in, link.booted = True, False, time.time() - 20
    again = make_monitor(tmp_path, link)
    again.refresh()
    assert link.count('lock_screen') == 0
    link.signed_in = True
    again.refresh()
    again.refresh()
    assert link.count('lock_screen') == 1
    make_monitor(tmp_path, link).refresh()  # only the hub restarted
    assert link.count('lock_screen') == 1


@pytest.mark.parametrize('itself, ago', [(False, 20), (True, 5000)])
def test_the_screen_is_not_locked_when_a_person_signs_in(hub, tmp_path, itself, ago):
    monitor, link = hub
    link.booted = time.time() - 90000
    monitor.refresh()
    link.signs_in_itself, link.booted = itself, time.time() - ago
    make_monitor(tmp_path, link).refresh()
    assert link.count('lock_screen') == 0


def test_the_first_minute_belongs_to_windows(hub):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    link.booted, link.states['one'] = time.time() - 20, 'off'
    settle(monitor)
    assert link.count('start') == 0


def test_only_apps_that_can_start_may_be_chosen(hub):
    with pytest.raises(Refused):
        hub[0].choose('two', 'keep_on', True)


def test_choices_survive_and_a_broken_file_is_set_aside(tmp_path):
    folder = str(tmp_path)
    Choices(folder, APPS).set('one', keep_on=True)
    assert Choices(folder, APPS).of('one') == {'autostart': False, 'keep_on': True, 'tidy': False, 'tell': True, 'stopped': False}
    (tmp_path / 'choices.json').write_text('{"apps": [')
    assert not Choices(folder, APPS).of('one')['keep_on'] and (tmp_path / 'choices.json.broken').exists()
    (tmp_path / 'choices.json').write_text(json.dumps({'boot': 1, 'apps': {'gone-app': {'keep_on': True}}}))
    assert not Choices(folder, APPS).of('one')['keep_on']


def test_trend_has_one_point_a_minute_and_survives_a_restart(tmp_path):
    now = [0]
    trend = Trend(lambda: now[0], str(tmp_path / 'trend.json'))
    use = {'cpu': 1, 'memory': 2, 'gpu': 3, 'gpu_memory': 4}
    for now[0] in range(0, 60 * (POINTS + 5), 30):
        trend.add({'one': use})
    points = trend.all()['one']
    assert len(points) == POINTS and points[1][0] - points[0][0] == 60
    assert len(Trend(lambda: now[0], str(tmp_path / 'trend.json')).all()['one']) > POINTS - 15
    assert Trend(lambda: now[0] * 9, str(tmp_path / 'trend.json')).all()['one'] == []


def test_an_app_turned_off_stays_off_after_a_restart_unless_it_starts_with_the_computer(hub, tmp_path):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    monitor.act('one', 'stop').join(5)
    settle(fresh_start(tmp_path, link), 4)
    assert link.count('start') == 0
    make_monitor(tmp_path, link).choose('one', 'autostart', True)
    link.booted += 2000
    settle(make_monitor(tmp_path, link), 4)
    assert link.count('start') == 1


def test_waiting_starts_listen_to_a_later_change(hub, tmp_path):
    monitor, link = hub
    monitor.choose('one', 'autostart', True)
    link.signed_in, link.needs_desktop = False, True
    again = fresh_start(tmp_path, link)
    settle(again)
    again.choose('one', 'autostart', False)
    link.signed_in = True
    settle(again)
    assert link.count('start') == 0


def test_a_refused_stop_keeps_looking_after_the_app(hub):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    link.fail = Refused('Part of it is still running.')
    monitor.act('one', 'stop').join(5)
    assert not monitor.choices.of('one')['stopped']


# giving memory back

def rested(monitor, seconds):
    monitor._worked = {k: time.time() - seconds for k in monitor.apps}


def test_only_a_quiet_engine_is_freed(hub):
    monitor, link = hub
    monitor.refresh()
    with pytest.raises(Refused, match='10 minutes'):
        monitor.free('one')
    rested(monitor, QUIET + 5)
    assert monitor.free('one')['freed'] == 5 and 'One on the PC: It gave back 5 GB.' in texts(monitor)
    link.cpu = 40
    monitor.refresh()
    with pytest.raises(Refused):
        monitor.free('one')
    with pytest.raises(Refused, match='without stopping'):
        monitor.free('two')
    assert monitor.memory()['engines'] == {'one': 0} and link.count('free_engine') == 1


def test_the_hub_frees_by_itself_only_when_chosen_low_and_quiet(hub):
    monitor, link = hub
    link.held, link.memory_free = 20 * GB, 5
    monitor.refresh()
    rested(monitor, QUIET_ITSELF + 5)
    monitor.refresh()
    assert link.count('free_engine') == 0
    monitor.choose('one', 'tidy', True)
    link.memory_free = 40
    monitor.refresh()
    assert link.count('free_engine') == 0
    link.memory_free = 5
    monitor.refresh()
    monitor.refresh()
    assert link.count('free_engine') == 1  # and not again until it has worked


def test_a_heavy_app_waits_for_room(hub):
    monitor, link = hub
    monitor.choose('one', 'keep_on', True)
    link.memory_free, link.states['one'] = 5, 'off'
    settle(monitor, 4)
    assert link.count('start') == 0
    link.memory_free = 50
    settle(monitor)
    assert link.count('start') == 1
