"""Windows scheduled tasks, through the Task Scheduler's own interface (no PowerShell windows)."""
import pywintypes
import win32com.client

INTERACTIVE = 3  # only runs while its owner is signed in
STATES = {0: 'unknown', 1: 'disabled', 2: 'queued', 3: 'ready', 4: 'running'}
BOOT, LOGON = 8, 9
TIMED = {1, 2, 3, 4, 5}
HAS_NOT_RUN, STILL_RUNNING, ALREADY_RUNNING = 0x41303, 0x41301, 0x800710E0


class TaskProblem(Exception):
    pass


def _service():
    service = win32com.client.Dispatch('Schedule.Service')
    service.Connect()
    return service


def _explain(err, name):
    code = (err.excepinfo[5] if err.excepinfo else err.hresult) & 0xFFFFFFFF
    if code == 0x80070005:
        return f'Windows needs an administrator to change "{name}".'
    if code == 0x80070002:
        return f'The Windows task "{name}" does not exist any more.'
    return f'Windows refused to change "{name}" (code {code:#010x}).'


def _task(name):
    try:
        return _service().GetFolder('\\').GetTask(name)
    except pywintypes.com_error as err:
        raise TaskProblem(_explain(err, name)) from err


def run(name, word=''):
    task = _task(name)
    try:
        task.Run(word)
    except pywintypes.com_error as err:
        raise TaskProblem(_explain(err, name)) from err


def exists(name):
    try:
        return bool(_task(name))
    except TaskProblem:
        return False


def end(name):
    try:
        _task(name).Stop(0)
    except pywintypes.com_error as err:
        raise TaskProblem(_explain(err, name)) from err


def set_enabled(name, enabled):
    task = _task(name)
    try:
        task.Enabled = bool(enabled)
    except pywintypes.com_error as err:
        raise TaskProblem(_explain(err, name)) from err
    if bool(_task(name).Enabled) != bool(enabled):
        raise TaskProblem(f'"{name}" did not change.')


def _folders(folder):
    yield folder
    for sub in folder.GetFolders(0):
        if sub.Path.lower() != '\\microsoft':
            yield from _folders(sub)


def list_all():
    found = {}
    for folder in _folders(_service().GetFolder('\\')):
        for task in folder.GetTasks(1):
            try:
                found[task.Path.lstrip('\\')] = _describe(task)
            except pywintypes.com_error:
                continue  # removed while we were reading, or not readable for this account
    return found


def _describe(task):
    definition = task.Definition
    kinds = {t.Type for t in definition.Triggers}
    commands = [f'{a.Path} {a.Arguments}'.strip() for a in definition.Actions if a.Type == 0]
    result = task.LastTaskResult & 0xFFFFFFFF
    last = task.LastRunTime
    return {
        'state': STATES.get(task.State, 'unknown'), 'enabled': bool(task.Enabled),
        'at_start': bool(kinds & {BOOT, LOGON}), 'before_sign_in': BOOT in kinds,
        'needs_desktop': definition.Principal.LogonType == INTERACTIVE,
        'timed': bool(kinds & TIMED), 'result': result,
        'last_run': None if last.year < 2001 else last.strftime('%Y-%m-%dT%H:%M:%S'),
        'ok': result in (0, HAS_NOT_RUN, STILL_RUNNING, ALREADY_RUNNING),
        'command': ' ; '.join(commands),
    }
