"""The web page, who may open it, and two hubs working together."""
import http.client
import json
import os
import threading

import pytest

from hub.__main__ import ROOT, build
from hub.catalog import CatalogProblem
from hub.link import LinkProblem
from hub.peer import Peer
from hub.server import FILES, make_server
from tests.fakes import APPS, PC, SETTINGS, FakeLink, make_house, make_monitor, settle, texts

OWNER = 'me@example.test'
AWAY = {'X_Forwarded_For': '100.1.1.1', 'Host': 'pc.example:8850'}


def serve(house, owner=OWNER):
    server = make_server(house, os.path.join(ROOT, 'web'), 0, owner)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def request(method, path, body=None, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        sent = body if isinstance(body, (str, type(None))) else json.dumps(body)
        connection.request(method, path, sent, {'X-Control-Hub': '1', **{k.replace('_', '-'): v for k, v in headers.items()}})
        answer = connection.getresponse()
        return answer.status, answer.read(), answer.headers
    return server, request


@pytest.fixture
def site(tmp_path):
    link = FakeLink()
    monitor = make_monitor(tmp_path, link)
    server, request = serve(make_house(tmp_path, monitor))
    yield request, link, monitor
    server.shutdown()
    server.server_close()


def test_pages_open(site):
    request, _, _ = site
    for path in (*FILES, '/api/overview', '/api/startup', '/api/programs', '/api/history', '/api/trend', '/api/memory', '/api/local', '/api/local/history'):
        status, content, headers = request('GET', path)
        assert status == 200 and content and "default-src 'self'" in headers['Content-Security-Policy']
    assert request('GET', '/../config/apps.json')[0] == 404 and request('POST', '/api/none', {})[0] == 404


@pytest.mark.parametrize('headers, allowed', [
    ({}, True), ({'Host': 'evil.example'}, False), ({'Origin': 'http://evil.example'}, False),
    ({**AWAY, 'Tailscale_User_Login': OWNER}, True),
    ({**AWAY, 'Tailscale_User_Login': OWNER, 'Origin': 'https://pc.example:8850'}, True),
    ({**AWAY, 'Tailscale_User_Login': OWNER, 'Origin': 'https://evil.example'}, False),
    ({**AWAY, 'Tailscale_User_Login': 'other@example.test'}, False), (AWAY, False),
    ({'X_Forwarded_For': '1.1.1.1'}, False), ({'Tailscale_User_Login': OWNER}, False), ({'Tailscale_User_Login': ''}, False),
    ({**AWAY, 'Tailscale_User_Login': OWNER, 'Host': 'evil.example'}, False)])
def test_who_may_come_in(site, headers, allowed):
    request, _, _ = site
    assert (request('GET', '/api/overview', **headers)[0] == 200) is allowed
    assert (request('GET', '/', **headers)[0] == 200) is allowed


def test_without_an_owner_nobody_comes_in_from_elsewhere(tmp_path):
    server, request = serve(make_house(tmp_path, make_monitor(tmp_path, FakeLink())), None)
    assert request('GET', '/', **AWAY, Tailscale_User_Login=OWNER)[0] == 403
    server.shutdown()
    server.server_close()


def test_buttons_need_the_hubs_own_page(site):
    request, link, _ = site
    assert request('POST', '/api/action', {'app': 'one', 'action': 'stop'}, X_Control_Hub='0')[0] == 403 and link.asked == []


@pytest.mark.parametrize('path, body', [
    ('/api/action', {'app': 'nope', 'action': 'stop'}), ('/api/action', {'app': 'one', 'action': 'delete'}),
    ('/api/action', {'app': 5}), ('/api/action', '['), ('/api/action', '[]'), ('/api/action', 'x' * 70000),
    ('/api/choice', {'app': 'one', 'field': 'stopped', 'value': True}), ('/api/choice', {'app': 'one', 'field': 'keep_on', 'value': 1}),
    ('/api/free', {'machine': 'pc', 'what': 'nope'}), ('/api/free', {'machine': 'z', 'what': 'leftovers'}),
    ('/api/startup', {'machine': 'pc', 'item': 'task|x', 'enabled': 'yes'}), ('/api/startup', {'machine': 'z', 'item': 'a|b', 'enabled': True})])
def test_bad_requests_are_refused(site, path, body):
    request, link, _ = site
    assert request('POST', path, body)[0] == 400 and link.asked == []


def test_buttons_reach_the_computer(site):
    request, link, monitor = site
    assert request('POST', '/api/action', {'app': 'one', 'action': 'stop'})[0] == 200
    assert request('POST', '/api/choice', {'app': 'one', 'field': 'keep_on', 'value': True})[0] == 200
    assert monitor.choices.of('one')['keep_on']
    assert request('POST', '/api/startup', {'machine': 'pc', 'item': 'task|x', 'enabled': False})[0] == 200
    assert 'x will not start with the PC' in texts(monitor)
    assert request('POST', '/api/start-missing', {})[0] == 200
    assert request('POST', '/api/free', {'machine': 'pc', 'what': 'leftovers'})[0] == 200
    assert request('POST', '/api/free', {'machine': 'pc', 'what': 'one'})[0] == 409
    assert request('POST', '/api/action', {'app': 'two', 'action': 'stop'})[0] == 409
    link.fail = LinkProblem('gone')
    assert request('POST', '/api/startup', {'machine': 'pc', 'item': 'task|x', 'enabled': False})[0] == 503
    link.fail = RuntimeError('secret detail')
    status, content, _ = request('POST', '/api/startup', {'machine': 'pc', 'item': 'task|x', 'enabled': False})
    assert status == 500 and b'secret detail' not in content


def test_two_hubs_cannot_share_the_port(site):
    server = make_server(site[2], '.', 0)
    with pytest.raises(OSError):
        make_server(site[2], '.', server.server_port)
    server.server_close()


@pytest.fixture
def pair(site, tmp_path):
    """A second computer whose hub talks to the first one."""
    request, link, monitor = site
    lines = []

    def fetch(url, body, watched, timeout):
        lines.append(url)
        if link.fail:
            raise OSError('no route')
        headers = {'X-Watched': '1'} if watched else {}
        return json.loads(request('GET' if body is None else 'POST', url.removeprefix(PC['address']), body, **headers)[1])
    peer = Peer(PC, APPS, SETTINGS, fetch)
    (tmp_path / 'b').mkdir()
    own = make_monitor(tmp_path / 'b', FakeLink())
    own.id, own.apps = 'attic', {}
    return make_house(tmp_path / 'b', own, [peer]), peer, link, monitor


def test_the_other_computer_is_shown_and_controlled(pair):
    house, peer, link, monitor = pair
    settle(monitor)
    house.overview()
    peer.refresh()
    seen = house.overview()
    assert [a['status']['state'] for a in seen['apps']] == ['running', 'off'] and seen['here'] == 'attic'
    assert monitor._watched_at > 0 and house.detail('programs')['pc'] == [{'name': 'x.exe'}]
    house.side_of('one').choose('one', 'keep_on', True)
    house.side_of('one').set_startup('task|x', False)
    house.side_of('one').act('one', 'stop')
    settle(monitor)
    assert link.states['one'] == 'off' and monitor.choices.of('one') == {'autostart': False, 'keep_on': True, 'tidy': False, 'tell': True, 'stopped': True}
    assert peer.start_missing() == [] and peer.free('leftovers')['freed'] == 5


def test_the_other_computer_may_be_off(pair):
    house, peer, link, _ = pair
    assert house.overview()['computers'][1]['reachable'] is None
    link.fail = True
    peer.refresh()
    seen = house.overview()
    assert seen['computers'][1]['reachable'] is False and 'does not answer' in seen['computers'][1]['error']
    assert len(seen['apps']) == 2 and house.detail('history')['pc'] is None and house.start_missing() == []
    with pytest.raises(LinkProblem):
        peer.act('one', 'stop')


def write(path, content):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(content), encoding='utf-8')


def test_each_computer_builds_its_own_hub(tmp_path):
    write(tmp_path / 'config' / 'settings.json', {'port': 0, 'machines': [
        {'id': 'pc', 'name': 'PC', 'computer': 'Big-PC', 'address': 'https://pc.example:8850'},
        {'id': 'attic', 'name': 'Attic', 'computer': 'Attic_Box', 'address': 'https://attic.example:8850'}]})
    write(tmp_path / 'config' / 'apps.json', {'apps': [*APPS, {**APPS[0], 'id': 'three', 'machine': 'attic'}]})
    write(tmp_path / 'data' / 'apps.json', {'apps': [{**APPS[0], 'id': 'pc-new', 'added': True}, {**APPS[0], 'id': 'old', 'machine': 'gone'}]})
    for computer, own, apps in (('BIG-PC', 'pc', {'one', 'two', 'pc-new'}), ('attic_box', 'attic', {'three'})):
        house, server = build(str(tmp_path), computer)
        server.server_close()
        assert house.own.id == own and set(house.sides) == {'pc', 'attic'} and set(house.own.apps) == apps and house.family is None
    with pytest.raises(CatalogProblem):
        build(str(tmp_path), 'stranger')


def test_a_fresh_computer_needs_no_settings(tmp_path):
    write(tmp_path / 'data' / 'home.json', {'me': {'id': 'new-pc', 'name': 'NEW-PC', 'address': 'https://new-pc.x.ts.net:8850'}, 'others': [
        {'id': 'old', 'name': 'Old', 'address': 'https://old.x.ts.net:8850'}, {'id': 'bad', 'name': 'Bad', 'address': 'http://evil.example'}]})
    write(tmp_path / 'config' / 'settings.json', {'port': 0})
    house, server = build(str(tmp_path), 'NEW-PC')
    server.server_close()
    assert set(house.sides) == {'new-pc', 'old'} and house.own.apps == {} and house.family


def test_long_answers_are_packed_when_the_browser_can_read_it(site):
    import gzip
    request, _, _ = site
    _, plain, _ = request('GET', '/app.js')
    _, packed, headers = request('GET', '/app.js', Accept_Encoding='gzip, br')
    assert headers['Content-Encoding'] == 'gzip' and gzip.decompress(packed) == plain and len(packed) < len(plain) / 2


def test_a_cut_off_answer_counts_as_no_answer():
    def fetch(*_):
        raise http.client.IncompleteRead(b'')
    peer = Peer(PC, APPS, SETTINGS, fetch)
    peer.refresh()
    assert peer.view()['computer']['reachable'] is False
