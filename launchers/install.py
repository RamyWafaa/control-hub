"""Set the hub up on this computer. Install.cmd runs it. Run it once on each computer.

.venv\\Scripts\\python.exe launchers\\install.py          everything, as far as Windows allows
.venv\\Scripts\\python.exe launchers\\install.py boot     only "start before sign-in" (needs an administrator)
.venv\\Scripts\\python.exe launchers\\install.py remove   undo
"""
import ctypes
import os
import platform
import shutil
import subprocess
import sys
import time

import pywintypes
import win32api
import win32com.client
import win32security

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent.desktop import TASK as DESKTOP  # noqa: E402
from hub import files  # noqa: E402
from hub.__main__ import USUAL  # noqa: E402
from hub.family import address_of, slug, tailscale  # noqa: E402

NAME = 'ControlHub'
TAILSCALE = shutil.which('tailscale') or r'C:\Program Files\Tailscale\tailscale.exe'
HOME = os.path.join(ROOT, 'data', 'home.json')
SAVE, SIGNED_IN, ANY_TIME = 6, 3, 2
AT_START, AT_SIGN_IN = 8, 9
USER = win32api.GetUserNameEx(win32api.NameSamCompatible)


def settings():
    """The port, and what is known about this computer."""
    found = {**USUAL, **files.read(os.path.join(ROOT, 'config', 'settings.json'), {})}
    if found.get('machines'):
        return found['port'], next(m for m in found['machines'] if m['computer'].lower() == platform.node().lower())
    return found['port'], files.read(HOME, {}).get('me', {})


def write_home(network, port, name=None):
    """Who this computer is. The page can find the owner's other computers later."""
    name = name or platform.node()
    me = {'id': slug(name), 'name': name, 'address': address_of(network['Self'], port) if network else ''}
    files.write(HOME, {**files.read(HOME, {}), 'me': me})


def _task(service, words, about):
    task = service.NewTask(0)
    task.RegistrationInfo.Description = about
    action = task.Actions.Create(0)
    action.Path = os.path.join(ROOT, '.venv', 'Scripts', 'pythonw.exe')
    action.Arguments, action.WorkingDirectory = words, ROOT
    options = task.Settings
    options.DisallowStartIfOnBatteries = options.StopIfGoingOnBatteries = False
    options.AllowDemandStart = True
    return task


def _hub_task(service, trigger):
    task = _task(service, '-X utf8 -m hub', 'Control Hub: shows and controls your apps.')
    made = task.Triggers.Create(trigger)
    if trigger == AT_SIGN_IN:
        made.UserId = USER
    task.Settings.ExecutionTimeLimit = 'PT0S'
    task.Settings.MultipleInstances = 2  # a second copy is ignored
    task.Settings.RestartInterval, task.Settings.RestartCount = 'PT1M', 10
    return task


def install_boot(service, folder):
    """Start with the computer, before anybody signs in. No password is stored."""
    task = _hub_task(service, AT_START)
    task.Principal.RunLevel = 1 if settings()[1].get('full_rights') else 0
    sid = win32security.ConvertSidToStringSid(win32security.LookupAccountName(None, USER)[0])
    # Administrators and Windows may change the task; the owner may see it and start it.
    folder.RegisterTaskDefinition(NAME, task, SAVE, USER, None, ANY_TIME, f'D:(A;;FA;;;BA)(A;;FA;;;SY)(A;;FRFX;;;{sid})')


def install_desktop(service, folder):
    task = _task(service, '-X utf8 run_desktop.py $(Arg0)', 'Opens and closes windows for Control Hub on the signed-in desktop.')
    task.Settings.MultipleInstances = 0
    folder.RegisterTaskDefinition(DESKTOP, task, SAVE, None, None, SIGNED_IN)


def protect():
    """The hub has administrator rights here, so only administrators may change its files."""
    subprocess.run(['icacls', ROOT, '/inheritance:r', '/grant:r', '*S-1-5-32-544:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F',
                    '*S-1-5-32-545:(OI)(CI)RX'], check=True, capture_output=True, timeout=60)
    # What the hub saves is only for the owner: it holds the keys for messages to the phone.
    data = os.path.join(ROOT, 'data')
    os.makedirs(data, exist_ok=True)
    subprocess.run(['icacls', data, '/inheritance:r', '/grant:r', '*S-1-5-32-544:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F', f'{USER}:(OI)(CI)RX'],
                   check=True, capture_output=True, timeout=60)


def write_owner(found):
    """Only the person who owns this computer on Tailscale may use the hub from other devices."""
    owner = found['User'][str(found['Self']['UserID'])]['LoginName']
    os.makedirs(os.path.join(ROOT, 'data'), exist_ok=True)
    with open(os.path.join(ROOT, 'data', 'owner.txt'), 'w', encoding='utf-8') as file:
        file.write(owner)


def shortcut():
    shell = win32com.client.Dispatch('WScript.Shell')
    link = shell.CreateShortcut(os.path.join(shell.SpecialFolders('Desktop'), 'Control Hub.lnk'))
    link.TargetPath = os.path.join(ROOT, 'launchers', 'Open Control Hub.cmd')
    link.WindowStyle = 7
    link.Description = 'See and control your apps'
    link.IconLocation = r'%SystemRoot%\System32\imageres.dll,104'
    link.Save()


def share(port):
    """Private to the owner's own Tailscale devices. Adds this one address and leaves the others as they are."""
    try:
        subprocess.run([TAILSCALE, 'serve', '--bg', f'--https={port}', f'http://127.0.0.1:{port}'], check=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        print('Tailscale did not share the hub, so it only opens on this computer. In the Tailscale settings on the web,')
        print('turn on MagicDNS and HTTPS certificates, then run Install.cmd again.')


def remove(folder, port):
    for name in (NAME, DESKTOP):
        try:
            folder.DeleteTask(name, 0)
        except pywintypes.com_error as err:
            print(f'{name} was not removed: {err.excepinfo and err.excepinfo[2]}')
    if os.path.exists(TAILSCALE):
        subprocess.run([TAILSCALE, 'serve', f'--https={port}', 'off'], timeout=60)
    print('Removed. The folder and its settings are still there.')


def _starts_at_boot(folder):
    try:
        return any(t.Type == AT_START for t in folder.GetTask(NAME).Definition.Triggers)
    except pywintypes.com_error:
        return False


def _restart(folder):
    try:
        folder.GetTask(NAME).Stop(0)
    except pywintypes.com_error as err:
        print(f'The old copy could not be stopped: {err.excepinfo and err.excepinfo[2]}')
    time.sleep(3)
    folder.GetTask(NAME).Run('')


def main(word=''):
    service = win32com.client.Dispatch('Schedule.Service')
    service.Connect()
    folder, (port, here) = service.GetFolder('\\'), settings()
    if word == 'remove':
        return remove(folder, port)
    if word != 'boot':
        network = tailscale()
        install_desktop(service, folder)
        if not here.get('computer'):  # not written down in config/settings.json
            write_home(network, port)
        shortcut()
        if network:
            write_owner(network)
            share(port)
        else:
            print('Tailscale is not running, so the hub only opens on this computer. To use it on your phone, install')
            print('Tailscale here and on the phone, sign in with the same account, and run Install.cmd again.')
    if ctypes.windll.shell32.IsUserAnAdmin():
        if settings()[1].get('full_rights'):
            protect()
        install_boot(service, folder)
        print('The hub now starts with the computer, before you sign in.')
    elif word == 'boot':
        sys.exit('Windows needs an administrator for this. Use "Start before sign-in.cmd".')
    elif _starts_at_boot(folder):
        print('The hub already starts with the computer.')
    else:
        folder.RegisterTaskDefinition(NAME, _hub_task(service, AT_SIGN_IN), SAVE, None, None, SIGNED_IN)
        print('The hub starts when you sign in. Double-click "Start before sign-in.cmd" to start it earlier.')
    _restart(folder)


if __name__ == '__main__':
    main(*sys.argv[1:2])
