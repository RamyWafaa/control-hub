"""Notices when a computer slowly gets into trouble. Says it once, and again only after it was solved in between."""
import time

from hub import files

GB = 1024 ** 3
PATIENCE = 300           # seconds something must last before it is worth a message
HOT, COOL = 88, 80       # degrees of a graphics card
GROWS_BY, PARTS = 2 * GB, 6


def grows(points):
    """True when an app took more and more memory for hours. A model that is loaded once is a step, not growth."""
    if len(points) < 150:
        return False
    size = len(points) // PARTS
    parts = [sum(p[2] for p in points[i * size:(i + 1) * size]) / size for i in range(PARTS)]
    return parts[-1] - parts[0] > GROWS_BY and all(b > a * 1.02 for a, b in zip(parts, parts[1:]))


class Alerts:
    def __init__(self, path, name, clock=time.time):
        self._path, self._name, self._clock = path, name, clock
        self._told, self._since = files.read(path, {}), {}

    def _problems(self, machine, full_in, growing):
        """key -> (is it a problem, is it surely over, title, text)"""
        free, total, name = machine['memory_total'] - machine['memory_used'], machine['memory_total'], self._name
        yield 'memory', free < total * 0.05, free > total * 0.1, f'The {name} is almost out of memory', f'{free / GB:.1f} GB is left. The Memory page shows what can be freed.'
        for number, card in enumerate(machine.get('cards') or []):
            heat = card.get('heat')
            if heat is not None:
                yield f"heat {number} {card['name']}", heat >= HOT, heat <= COOL, f'The graphics card of the {name} is very hot', f'{heat} degrees. Check its fans, or stop a heavy job.'
        for disk in machine.get('disks') or []:
            part, days = disk['free'] / disk['total'], full_in.get(disk['name'])
            yield f"disk {disk['name']}", part < 0.05, part > 0.07, f"Drive {disk['name']} on the {name} is almost full", f"{disk['free'] / GB:.0f} GB is left."
            yield (f"soon {disk['name']}", part >= 0.05 and days is not None and days <= 7, days is None or days > 14,
                   f"Drive {disk['name']} on the {name} fills up quickly", f'If it goes on like this, it is full in about {days} days.')
        for app_id, label in growing.items():
            yield f'grows {app_id}', True, False, f'{label} keeps taking more memory', 'It grew for hours without stopping. Restarting it gives the memory back.'

    def look(self, machine, full_in, growing):
        """New problems as (title, text). Growing apps count as over once they are no longer in `growing`."""
        now, new, told, since = self._clock(), [], dict(self._told), {}
        seen = set()
        for key, bad, over, title, text in self._problems(machine, full_in, growing):
            seen.add(key)
            if bad:
                since[key] = self._since.get(key, now)
                if key not in told and now - since[key] >= PATIENCE:
                    told[key] = now
                    new.append((title, text))
            elif over:
                told.pop(key, None)
        told = {k: v for k, v in told.items() if k in seen or not k.startswith('grows ')}
        self._since = since
        if told != self._told:
            self._told = told
            files.write(self._path, told)
        return new
