"""Start the hub: python -m hub"""
import logging
import logging.handlers
import os
import platform
import sys

from hub import catalog, files
from hub.alerts import Alerts
from hub.choices import Choices
from hub.days import Days
from hub.family import Family, slug
from hub.history import History
from hub.house import House
from hub.link import Link
from hub.monitor import Monitor
from hub.notify import Notifier, load_keys
from hub.peer import Peer
from hub.plans import Plans
from hub.server import make_server
from hub.shared import Shared
from hub.trend import Trend

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USUAL = {'port': 8850, 'refresh_seconds_watched': 4, 'refresh_seconds_idle': 60,
         'helper': ['.venv/Scripts/python.exe', '-X', 'utf8', 'run_agent.py']}


def _owner(data):
    """The Tailscale name allowed to use the hub from other devices. Written by the installer."""
    try:
        with open(os.path.join(data, 'owner.txt'), encoding='utf-8') as file:
            return file.read().strip() or None
    except FileNotFoundError:
        return None


def _machines(settings, home, computer):
    """The computers: from config/settings.json if the owner wrote them there, else what the setup found."""
    listed = settings.get('machines')
    if listed:
        here = next((m for m in listed if m['computer'].lower() == computer.lower()), None)
        if not here:
            raise catalog.CatalogProblem(f'This computer ({computer}) is not in config/settings.json')
        return here, [m for m in listed if m is not here], None
    here = {'id': slug(computer), 'name': computer, 'address': '', **files.read(home, {}).get('me', {})}
    return here, [], here


def _apps(root, here, machines):
    """The owner's own list, if there is one, and what was added on the page."""
    path = os.path.join(root, 'config', 'apps.json')
    listed = catalog.load_apps(path, machines) if os.path.exists(path) else []
    known = {a['id'] for a in listed}
    added = [a for a in files.read(os.path.join(root, 'data', 'apps.json'), {}).get('apps', []) if a.get('machine') == here['id'] and a.get('id') not in known]
    return listed + catalog.check_apps(added, machines)


def build(root=ROOT, computer=None):
    data, path = os.path.join(root, 'data'), os.path.join(root, 'config', 'settings.json')
    settings = {**USUAL, **(catalog.load(path) if os.path.exists(path) else {})}
    saved = lambda name: os.path.join(data, name)
    here, others, me = _machines(settings, saved('home.json'), computer or platform.node())
    apps = _apps(root, here, {here['id'], *(m['id'] for m in others)})
    mine = [a for a in apps if a['machine'] == here['id']]
    own = Monitor(here, mine, Link(here['name'], settings['helper'], root), History(saved('history.jsonl')), Choices(data, mine), Trend(path=saved('trend.json')), settings,
                  Plans(saved('plans.json')), Days(saved('days.json')), Alerts(saved('alerts.json'), here['name']))
    make = lambda machine: Peer(machine, [a for a in apps if a['machine'] == machine['id']], settings)
    family = Family(saved('home.json'), me, settings['port'], make) if me else None
    shared = Shared(saved('shared.json'))
    house = House(own, [make(m) for m in (others or (family.others() if family else []))], shared, Notifier(shared, load_keys(saved('keys.json'))),
                  family, lambda added: files.write(saved('apps.json'), {'apps': added}))
    return house, make_server(house, os.path.join(root, 'web'), settings['port'], _owner(data))


def main():
    os.makedirs(os.path.join(ROOT, 'data'), exist_ok=True)
    keep = logging.handlers.RotatingFileHandler(os.path.join(ROOT, 'data', 'hub.log'), maxBytes=500_000, backupCount=2, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[keep], format='%(asctime)s %(levelname)s %(message)s')
    try:
        house, server = build()
    except (OSError, ValueError, KeyError, catalog.CatalogProblem) as err:
        logging.error('The hub did not start: %s', err)
        sys.exit(1)
    house.run()
    logging.info('The hub is open on port %s', server.server_port)
    server.serve_forever()


if __name__ == '__main__':
    main()
