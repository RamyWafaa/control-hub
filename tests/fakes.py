"""A pretend computer with two apps, for the tests of the hub."""
import json
import time

from hub.alerts import Alerts
from hub.choices import Choices
from hub.days import Days
from hub.history import History
from hub.house import House
from hub.monitor import Monitor
from hub.notify import Notifier, make_keys
from hub.plans import Plans
from hub.shared import Shared
from hub.trend import Trend

GB = 1024 ** 3
SETTINGS = {'refresh_seconds_watched': 1, 'refresh_seconds_idle': 1}
PC = {'id': 'pc', 'name': 'PC', 'address': 'https://pc.example:8850'}
APPS = [
    {'id': 'one', 'machine': 'pc', 'group': 'G', 'name': 'One', 'about': 'x', 'match': [{'cmd': 'one'}], 'auto': True,
     'start': {'kind': 'task', 'task': 'T'}, 'stop': {'kind': 'end'}, 'free': {'port': 1}, 'needs': {'memory': 10}},
    {'id': 'two', 'machine': 'pc', 'group': 'G', 'name': 'Two', 'about': 'x', 'ports': [1]}]


class FakeLink:
    def __init__(self):
        self.states, self.asked, self.fail, self.gate = {'one': 'running', 'two': 'off'}, [], None, None
        self.signed_in, self.needs_desktop, self.booted = True, False, time.time() - 5000
        self.memory_free, self.held, self.cpu = 50, 1, 0
        self.signs_in_itself = False

    def ask(self, op, timeout=0, **details):
        self.asked.append((op, details))
        if self.fail:
            raise self.fail
        if op == 'snapshot':
            use = {'cpu': self.cpu, 'memory': self.held, 'gpu': 0, 'gpu_memory': 0}
            return {'machine': {'booted': self.booted, 'time': time.time(), 'signed_in': self.signed_in, 'signs_in_itself': self.signs_in_itself,
                                'memory_total': 100 * GB, 'memory_used': (100 - self.memory_free) * GB}, 'process_count': 1,
                    'processes': [{'name': 'x.exe'}],
                    'apps': {k: {'state': v, 'needs_desktop': self.needs_desktop, 'use': use} for k, v in self.states.items()}}
        if op == 'startup_list':
            return {'items': [], 'services': []}
        if op == 'tidy_look':
            return {'engines': {'one': 0}, 'leftovers': {'count': 0, 'memory': 0}}
        if op == 'logs':
            return {'files': [{'name': 'a.log', 'changed': 1, 'lines': ['hello']}]}
        if op == 'discover':
            return {'found': [{'app': {'id': 'new', 'name': 'New', 'about': 'x', 'group': 'G', 'match': [{'name': 'new'}], 'stop': {'kind': 'end'}},
                               'why': ['x'], 'command': 'new.exe', 'running': True}]}
        if op in ('free_engine', 'end_leftovers'):
            return {'message': 'It gave back 5 GB.', 'freed': 5}
        if self.gate:
            self.gate.wait(5)
        if op in ('start', 'stop'):
            self.states[details['app']['id']] = 'running' if op == 'start' else 'off'
        return {'message': 'done'}

    def count(self, op):
        return sum(o == op for o, _ in self.asked)

    def drop(self):
        self.asked.append(('drop', {}))


def make_monitor(folder, link):
    (folder / 'data').mkdir(exist_ok=True)
    data = str(folder / 'data')
    return Monitor(PC, APPS, link, History(data + '/h.jsonl'), Choices(data, APPS), Trend(), SETTINGS,
                   Plans(data + '/plans.json'), Days(data + '/days.json'), Alerts(data + '/alerts.json', 'PC'))


KEYS = make_keys()


def make_house(folder, monitor, others=(), family=None, sent=None):
    """`sent` collects the messages instead of sending them."""
    box = [] if sent is None else sent
    shared = Shared(str(folder / 'data' / 'shared.json'))
    saved = lambda apps: (folder / 'data' / 'apps.json').write_text(json.dumps({'apps': apps}), encoding='utf-8')
    return House(monitor, others, shared, Notifier(shared, KEYS, send=lambda device, message: box.append(message)), family, saved)


def settle(monitor, looks=3):
    """Look a few times, and wait for any button the hub pressed by itself."""
    for _ in range(looks):
        monitor.refresh()
        deadline = time.time() + 5
        while monitor._busy and time.time() < deadline:
            time.sleep(0.01)


def texts(monitor):
    return [e['text'] for e in monitor.history.latest()]
