"""Finds the owner's other computers that also run the hub, on their private Tailscale network."""
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from hub import files
from hub.link import LinkProblem, Refused

NO_WINDOW = 0x08000000
ADDRESS = re.compile(r'https://[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net:\d{2,5}')
USUAL = r'C:\Program Files\Tailscale\tailscale.exe'


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:24] or 'computer'


def tailscale():
    """What Tailscale knows, or None if it is not there or not signed in."""
    program = shutil.which('tailscale') or (USUAL if os.path.exists(USUAL) else None)
    if not program:
        return None
    try:
        done = subprocess.run([program, 'status', '--json'], capture_output=True, text=True, encoding='utf-8', timeout=15, creationflags=NO_WINDOW)
        found = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return found if found.get('BackendState') == 'Running' and found.get('Self') else None


def address_of(node, port):
    return f"https://{node['DNSName'].rstrip('.')}:{port}"


class Family:
    """`make` turns a computer into the side the house talks to."""

    def __init__(self, path, me, port, make, look=tailscale):
        self._path, self._me, self._port, self._make, self._look = path, me, port, make, look

    def others(self):
        return [m for m in files.read(self._path, {}).get('others', []) if ADDRESS.fullmatch(m.get('address', ''))]

    def _hello(self, address):
        """Ask the hub at this address who it is. Only a hub of the same owner answers."""
        try:
            said = self._make({'id': '?', 'name': 'other computer', 'address': address}).hello()
            machine = {'id': slug(said['id']), 'name': str(said['name'])[:40], 'address': address}
        except (LinkProblem, Refused, KeyError, TypeError):
            return None
        return machine if machine['id'] != self._me['id'] else None

    def _keep(self, house, machine):
        saved = files.read(self._path, {})
        if machine['id'] in house.sides:
            return False
        files.write(self._path, {**saved, 'others': [*saved.get('others', []), machine]})
        house.join(machine, self._make(machine))
        return True

    def _addresses(self):
        """Only computers of the same owner, as Tailscale itself says. Nobody else may join."""
        found = self._look()
        if not found:
            raise Refused('Tailscale is not running on this computer. Install it and sign in, then look again.')
        return [address_of(n, self._port) for n in (found.get('Peer') or {}).values()
                if n.get('Online') and n.get('UserID') == found['Self'].get('UserID') and n.get('OS') == 'windows']

    def search(self, house):
        """Look at every computer of the owner that is online. Returns the names of the new ones."""
        with ThreadPoolExecutor(8) as pool:
            machines = [m for m in pool.map(self._hello, self._addresses()) if m]
        new = [m for m in machines if self._keep(house, m)]
        for machine in new:
            try:
                house.sides[machine['id']].meet(self._me['address'])
            except (LinkProblem, Refused):
                continue  # it finds this computer itself when somebody looks from there
        return [m['name'] for m in new]

    def meet(self, house, address):
        """Another hub introduced itself. It only counts if it really answers at that address."""
        machine = self._hello(address) if address in self._addresses() else None
        if not machine:
            raise Refused('No hub answers at that address.')
        self._keep(house, machine)
