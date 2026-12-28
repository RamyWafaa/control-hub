# Control Hub

One page for everything that runs on your Windows computers. See each app, switch it on and off, find out what eats your memory, and get a message on your phone when something stops.

It finds your apps by itself when you install it. No cloud, no account, no data leaves your computers.

![The Apps page with two computers](docs/apps.png)

## What it does

- **Apps**: every program, server and background job you choose, with an on/off switch and what it uses right now. A detail sheet shows the last three hours and the last 30 days.
- **Finds your apps**: it looks at what starts with Windows, at timed tasks and at programs others can talk to. It knows ComfyUI, Ollama, Docker, PostgreSQL, Jellyfin, Home Assistant and more by name.
- **Keeps things on**: choose what starts with the computer, and what is turned on again when it stops by itself.
- **Messages on your phone**: when an app stops, a computer goes away, or memory, a drive or the graphics card needs care. With quiet hours and a daily summary.
- **Memory**: which computer has room, what can be freed without stopping anything, and what only you can decide. An idle ComfyUI can put its models away and stay on.
- **Sets**: turn several apps on or off with one tap.
- **Plans**: turn an app on, off or restart it at set times.
- **Forecast**: tells you when a drive will be full, days before it happens.
- **Logs**: read what an app wrote down, with keys and passwords hidden.
- **Pause**: the hub leaves a computer alone while you repair something.
- **Several computers**: each runs its own hub, and each page shows them all. If one is off, open the other.

<img src="docs/phone.png" width="300" alt="The Memory page on a phone">

## Install

You need Windows 10 or 11 and [Python 3.10 or newer](https://www.python.org/downloads/).

1. Download the [latest release](../../releases/latest) (`ControlHub.zip`) and unpack it where it can stay, for example `C:\ControlHub`.
2. Double-click `Install.cmd`.
3. The page opens. Press the **Look on** button and choose your apps.

The hub starts when you sign in. To start it with the computer, before anybody signs in, double-click `launchers\Start before sign-in.cmd` once.

Apps that need a desktop still wait for a sign-in. If you let Windows sign in by itself after a restart, the hub locks the screen within seconds and then starts them. Know what you choose: Windows then keeps your password on that computer.

Only want to look? Run `Install.cmd try` in a command window. Nothing is installed in Windows, and closing the window ends it.

`Remove.cmd` takes the hub out of the Windows startup again. Your apps stay as they are.

### On your phone

The hub is never open to the internet. It uses [Tailscale](https://tailscale.com), a free private network between your own devices.

1. Install Tailscale on the computer and on the phone, with the same account. In its settings on the web, turn on MagicDNS and HTTPS certificates.
2. Run `Install.cmd` again. The address for your phone is now in the hub under Settings.
3. Open it on the phone, then Share, Add to Home Screen.
4. Open the hub from the Home Screen, go to Settings and turn on messages.

### A second computer

Install the hub there too, with the same Tailscale account. Then press **Look** next to "Another computer" in Settings.

## Is it safe?

- The page only listens on the computer itself. From elsewhere only Tailscale lets you in, and only the account that owns the computer.
- The hub starts nothing by itself unless you chose it. "Off" ends only programs that match the app, never the hub, Windows or another app in the list.
- It never uses an app's memory button while the app works, or while it cannot tell.
- Messages go through the message service of your phone's maker, encrypted, so they cannot read them.
- The page has no password of its own, so other people who sign in to the same computer can open it there too.
- Passwords, keys and tokens are hidden in command lines and logs before they leave the helper program. That is done with patterns, so an unusual secret can still slip through on your own page.
- Everything it saves stays in `data`, on your computer.

## For the curious

`python -m hub` serves the page and looks after the apps. It talks to a small helper (`agent`) that reads and changes things in Windows. The page is plain JavaScript without a build step.

You can describe apps by hand, with more options than the page has. See [config/README.md](config/README.md).

```
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest
.venv\Scripts\python tests\live_check.py    tries every button on a throwaway task
```

## License

[MIT](LICENSE)
