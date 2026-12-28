"""The app list, the history and the line to the helper."""
import json
import os
import sys

import pytest

from hub import catalog
from hub.__main__ import ROOT
from hub.history import History
from hub.link import Link, LinkProblem, Refused
from tests.fakes import APPS


def test_the_real_app_list_is_valid():
    machines = {m['id'] for m in catalog.load(os.path.join(ROOT, 'config', 'settings.json'))['machines']}
    apps = catalog.load_apps(os.path.join(ROOT, 'config', 'apps.json'), machines)
    assert {a['machine'] for a in apps} == machines
    assert not any('match' in catalog.for_page(a) for a in apps)


@pytest.mark.parametrize('change, words', [
    ({'id': 'Bad Id'}, 'small letters'), ({'name': ''}, '"name" is missing'), ({'machine': 'x'}, 'unknown'),
    ({'match': None}, 'recognise'), ({'start': {'kind': 'magic'}}, '"start"'), ({'stop': {'kind': 'script'}}, '"stop"'),
    ({'match': [{'cmd': '('}]}, 'pattern')])
def test_mistakes_in_the_list_are_explained(tmp_path, change, words):
    file = tmp_path / 'apps.json'
    file.write_text(json.dumps({'apps': [{**APPS[0], **change}]}))
    with pytest.raises(catalog.CatalogProblem, match=words):
        catalog.load_apps(str(file), {'pc'})


def test_double_ids_are_refused(tmp_path):
    file = tmp_path / 'apps.json'
    file.write_text(json.dumps({'apps': [APPS[0], APPS[0]]}))
    with pytest.raises(catalog.CatalogProblem, match='same id'):
        catalog.load_apps(str(file), {'pc'})


def test_history_survives_a_restart_and_a_cut_line(tmp_path, monkeypatch):
    path = str(tmp_path / 'h.jsonl')
    History(path).add('good', 'first')
    with open(path, 'a', encoding='utf-8') as file:
        file.write('{"time": 1, "ki')
    again = History(path)
    assert [e['text'] for e in again.latest()] == ['first']
    monkeypatch.setattr(os.path, 'getsize', lambda p: 2_000_000)
    again.add('good', 'second')
    monkeypatch.undo()
    assert [e['text'] for e in History(path).latest()] == ['second', 'first']


HELPER = r'''
import sys, json, time
for line in sys.stdin:
    r = json.loads(line)
    if r["op"] == "die": sys.exit()
    if r["op"] == "slow": continue
    print("noise"); print(json.dumps({"id": r["id"], "ok": r["op"] != "no", "data": r.get("x"), "error": "Not today."}), flush=True)
'''


@pytest.fixture
def link(tmp_path):
    (tmp_path / 'h.py').write_text(HELPER)
    made = Link('PC', [sys.executable, 'h.py'], str(tmp_path))
    yield made
    made.close()


def test_link_talks_and_reconnects(link):
    assert link.ask('echo', x=5) == 5
    with pytest.raises(Refused, match='Not today'):
        link.ask('no')
    with pytest.raises(LinkProblem, match='in time'):
        link.ask('slow', timeout=0.2)
    with pytest.raises(LinkProblem, match='lost'):
        link.ask('die', timeout=5)
    link._process.wait(5)
    assert link.ask('echo', x=6) == 6


def test_link_waits_before_trying_again(tmp_path):
    now = [0]
    link = Link('PC', [str(tmp_path / 'none.exe')], str(tmp_path), clock=lambda: now[0])
    with pytest.raises(LinkProblem, match='did not start'):
        link.ask('echo')
    with pytest.raises(LinkProblem, match='right now'):
        link.ask('echo')
    now[0] = 6
    with pytest.raises(LinkProblem, match='did not start'):
        link.ask('echo')
