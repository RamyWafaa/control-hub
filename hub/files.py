"""Small saved files that survive a power cut and a curious virus scanner."""
import json
import os
import time


def patiently(work):
    """A virus scanner holds new files for a moment, so try again for a second."""
    for left in range(20, -1, -1):
        try:
            return work()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def _text(path):
    with open(path, encoding='utf-8') as file:
        return file.read()


def read(path, empty):
    """What was saved, or `empty`. A file that cannot be understood is put aside, not lost."""
    try:
        found = json.loads(patiently(lambda: _text(path)))
        if isinstance(found, type(empty)):
            return found
    except FileNotFoundError:
        return empty
    except ValueError:
        pass
    os.replace(path, path + '.broken')
    return empty


def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w', encoding='utf-8') as file:
        json.dump(content, file, indent=1, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())  # really on the drive before it replaces the old one
    patiently(lambda: os.replace(path + '.new', path))
