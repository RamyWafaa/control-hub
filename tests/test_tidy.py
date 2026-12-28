"""Freeing memory, tried on a pretend engine and pretend programs."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent import procs, tidy
from agent.apps import ActionProblem

DAY_OLD = 1000


def proc(pid, name='tail.exe', cmd=r'C:\Git\usr\bin\tail.exe -f /dev/null', ppid=99, started=DAY_OLD, memory=1024 ** 2):
    return {'pid': pid, 'ppid': ppid, 'name': name, 'cmd': cmd, 'cwd': '', 'started': started, 'memory': memory, 'busy': 0}


@pytest.mark.parametrize('others, left', [
    ([], [1]),
    ([proc(99, 'bash.exe', 'bash', 5)], []),                            # its parent is alive
    ([proc(99, 'new.exe', 'new', 5, started=5000)], [1]),               # the number was given to somebody else
    ([proc(3, 'node.exe', 'node server.js')], []),                      # a living program from the same parent may need it
    ([proc(4, 'sleep.exe', 'sleep', ppid=1)], []),                      # it has a child of its own
    ([proc(2, cmd='tail.exe -f server.log', ppid=98)], [1])])
def test_only_truly_forgotten_programs_count(others, left):
    found = tidy.leftovers([proc(1), *others], now=DAY_OLD + 2 * tidy.A_DAY)
    assert [p['pid'] for p in found] == left


def test_young_ones_are_left_alone():
    assert tidy.leftovers([proc(1)], now=DAY_OLD + 3600) == []


def test_closing_the_forgotten_ones(monkeypatch):
    ended = []
    monkeypatch.setattr(procs, 'list_processes', lambda: [proc(1), proc(2)])
    monkeypatch.setattr(procs, 'end', lambda t: ended.extend(p['pid'] for p in t) or [])
    assert tidy.end_leftovers()['message'].startswith('Closed 2 forgotten') and ended == [1, 2]
    monkeypatch.setattr(procs, 'end', lambda t: ['tail.exe'])
    with pytest.raises(ActionProblem):
        tidy.end_leftovers()
    monkeypatch.setattr(procs, 'list_processes', lambda: [])
    assert tidy.end_leftovers()['freed'] == 0


@pytest.fixture
def engine(monkeypatch):
    state = {'running': [], 'pending': [], 'freed': None, 'memory': 20 * 1024 ** 3, 'accept': True}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply(json.dumps({'queue_running': state['running'], 'queue_pending': state['pending']}).encode())

        def do_POST(self):
            state['freed'] = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state['memory'] = 1024 ** 3
            self.reply(b'', 200 if state['accept'] else 500)

        def reply(self, body, code=200):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(tidy.time, 'sleep', lambda s: None)
    monkeypatch.setattr(tidy, 'PATIENCE', 0.3)
    monkeypatch.setattr(procs, 'list_processes', lambda: [proc(5, 'python.exe', 'comfy main.py', memory=state['memory'])])
    state['app'] = {'id': 'c', 'match': [{'cmd': 'comfy'}], 'free': {'port': server.server_port}}
    yield state
    server.shutdown()
    server.server_close()


def test_an_idle_engine_gives_its_memory_back(engine):
    assert tidy.look([engine['app']])['engines'] == {'c': 0}
    assert tidy.free_engine(engine['app'])['message'] == 'It gave back 19.0 GB and is still on.'
    assert engine['freed'] == {'unload_models': True, 'free_memory': True}
    assert 'almost nothing' in tidy.free_engine({**engine['app'], 'match': [{'cmd': 'none'}]})['message']


@pytest.mark.parametrize('change', [{'running': [1]}, {'pending': [1]}, {'running': None}])
def test_a_busy_or_unclear_engine_is_never_touched(engine, change):
    engine.update(change)
    with pytest.raises(ActionProblem, match='left alone'):
        tidy.free_engine(engine['app'])
    assert engine['freed'] is None


def test_work_that_begins_while_we_look_is_respected(engine, monkeypatch):
    monkeypatch.setattr(tidy.time, 'sleep', lambda s: engine.update(running=[1]))
    with pytest.raises(ActionProblem, match='working right now'):
        tidy.free_engine(engine['app'])
    assert engine['freed'] is None


def test_an_engine_that_is_away_is_left_alone(engine):
    with pytest.raises(ActionProblem):
        tidy.free_engine({**engine['app'], 'free': {'port': 1}})
    engine['accept'] = False
    with pytest.raises(ActionProblem, match='did not accept'):
        tidy.free_engine(engine['app'])
