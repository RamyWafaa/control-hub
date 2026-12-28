import { ask, bar, call, choice, el, flip, lasting, percent, size, toast } from './kit.js';
import { setting } from './detail.js';
import { drawFind, drawPause } from './more.js';
import { drawPhone } from './phone.js';

const view = { measure: 'memory' };
const MEASURES = {
  memory: ['Memory', (u) => u.memory, size], cpu: ['Processor', (u) => u.cpu, percent], gpu: ['Graphics memory', (u) => u.gpu_memory, size],
};
const heading = (computer, text) => el('header', { class: 'computer' }, el('h2', {}, computer.name), text ? el('p', {}, text) : null);
const nothing = (computer) => el('section', {}, heading(computer), el('p', { class: 'empty' }, computer.reachable === null ? 'Still checking.' : computer.error));

function gauge(label, text, share) {
  return el('div', { class: 'gauge' }, el('p', {}, label, el('strong', {}, text)), bar(share, share > 95 ? 'full' : share > 88 ? 'high' : ''));
}

function gauges(m) {
  return el('div', { class: 'panel gauges' }, gauge('Processor', percent(m.cpu), m.cpu),
    gauge('Memory', `${size(m.memory_used)} of ${size(m.memory_total)}`, m.memory_used / m.memory_total * 100),
    m.cards.filter((c) => c.total).map((c) => gauge(c.name.replace('NVIDIA GeForce ', 'Graphics '), `${size(c.used * 1048576)} of ${size(c.total * 1048576)}`, c.used / c.total * 100)),
    m.cards.filter((c) => c.heat).map((c) => gauge('Graphics heat', `${c.heat} °C`, c.heat)),
    m.disks.map((d) => gauge(`Drive ${d.name}`, `${size(d.free)} free`, (1 - d.free / d.total) * 100)));
}

const PROGRAMS = {
  svchost: 'Windows services', explorer: 'Windows desktop and folders', dwm: 'Windows screen', msmpeng: 'Windows antivirus', runtimebroker: 'Windows app helper',
  conhost: 'Command windows', vmmemwsl: 'Linux inside Windows', vmmem: 'Virtual machines', 'memory compression': 'Windows, packed memory', 'secure system': 'Windows security',
  msedgewebview2: 'Web parts of apps (Edge)', msedge: 'Edge', node: 'Node.js programs', python: 'Python programs', pythonw: 'Python programs, hidden', steamwebhelper: 'Steam pages', nvcontainer: 'NVIDIA helper',
};
/** chrome.exe is Chrome. The well-known Windows ones get words. */
function program(name) {
  const short = name.replace(/\.exe$/i, '');
  return PROGRAMS[short.toLowerCase()] ?? short[0].toUpperCase() + short.slice(1);
}

function ranking(items, value, name) {
  const top = Math.max(...items.map((i) => value(i.use)), 1e-9);
  return el('ul', { class: 'panel ranking' }, items.map((i) => el('li', {}, el('span', {}, i.name), el('strong', {}, name(value(i.use))), bar(value(i.use) / top * 100, view.measure))));
}

export function drawUsage(house, programs, redraw) {
  const [title, value, name] = MEASURES[view.measure];
  return [
    el('div', { class: 'tools' }, choice('Show', Object.entries(MEASURES).map(([k, m]) => [k, m[0]]), view.measure, (v) => { view.measure = v; redraw(); })),
    el('div', { class: 'two' }, house.computers.map((computer) => {
      if (!computer.reachable || !computer.machine) return nothing(computer);
      const most = (list) => list.filter((i) => value(i.use) > 0).sort((a, b) => value(b.use) - value(a.use)).slice(0, 12);
      const apps = most(house.apps.filter((a) => a.machine === computer.id && a.status?.use).map((a) => ({ name: a.name, use: a.status.use })));
      const all = most((programs[computer.id] ?? []).map((p) => ({ name: p.count > 1 ? `${program(p.name)} (${p.count})` : program(p.name), use: p })));
      const empty = el('p', { class: 'empty' }, 'Nothing is using it now.');
      return el('section', {}, heading(computer, `On for ${lasting(computer.time - computer.machine.booted)}, ${computer.process_count} programs running`),
        gauges(computer.machine), el('h3', {}, `${title}, by app`), apps.length ? ranking(apps, value, name) : empty,
        el('h3', {}, `${title}, by every program on the computer`), all.length ? ranking(all, value, name) : empty);
    })),
  ];
}

export function drawActivity(house, history) {
  const events = Object.values(history).flatMap((list) => list ?? []).sort((a, b) => b.time - a.time).slice(0, 200);
  if (!events.length) return [el('p', { class: 'empty' }, 'Nothing has happened yet. Every start, stop and problem will be listed here.')];
  const days = [...new Set(events.map((e) => new Date(e.time * 1000).toDateString()))];
  const kinds = { good: 'good', problem: 'bad', change: 'warn', button: 'rest' };
  return days.map((day) => el('section', { class: 'group' },
    el('h2', {}, day === new Date().toDateString() ? 'Today' : new Date(day).toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' })),
    el('ul', { class: 'panel log' }, events.filter((e) => new Date(e.time * 1000).toDateString() === day)
      .map((e) => el('li', { class: kinds[e.kind] }, el('time', {}, new Date(e.time * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })), e.text)))));
}

function choices(house, computer, after) {
  const apps = house.apps.filter((a) => a.machine === computer.id && a.can_start);
  const cell = (app, field, title) => flip(app[field], `${title}: ${app.name} on the ${computer.name}`, setting(app, field, after), !computer.reachable);
  const count = (field) => apps.filter((a) => a[field]).length;
  return el('details', { class: 'panel', 'data-keep': `choices ${computer.id}` }, el('summary', {}, computer.name, el('small', {}, computer.reachable === false ? computer.error : `${apps.length} apps, ${count('autostart')} start with the hub, ${count('keep_on')} kept on`)),
    el('div', { class: 'choices' }, el('div', { class: 'titles', 'aria-hidden': 'true' }, el('span', {}, 'App'), el('span', {}, 'Start with the hub'), el('span', {}, 'Keep it on')),
      apps.map((a) => el('div', {}, el('span', {}, a.name, a.status?.starts_itself ? el('small', {}, 'Windows already starts it') : a.status?.needs_desktop ? el('small', {}, 'Starts once you are signed in') : null),
        cell(a, 'autostart', 'Start with the hub'), cell(a, 'keep_on', 'Keep it on')))));
}

function windowsItems(computer, startup, after) {
  if (!startup) return null;
  const change = (item) => async () => {
    if (item.enabled && !await ask(`Stop "${item.name}" from starting with the ${computer.name}?`, 'It keeps running for now. It will not start by itself next time. You can switch it back on here.', 'Switch off')) return;
    try { await call('/api/startup', { machine: computer.id, item: item.id, enabled: !item.enabled }); toast('Saved'); } catch (error) { toast(error.message); }
    after();
  };
  const items = [...startup.items].sort((a, b) => b.enabled - a.enabled || a.name.localeCompare(b.name));
  return el('details', { class: 'panel', 'data-keep': computer.id }, el('summary', {}, `${items.filter((i) => i.enabled).length} things start with the ${computer.name}`),
    items.map((i) => el('div', { class: 'option' }, el('div', {}, el('b', {}, i.name), el('p', { class: 'about' }, i.why || i.command)), flip(i.enabled, `${i.name} starts with the ${computer.name}`, change(i), !i.can_change))),
    el('h3', {}, 'Services, only shown'), startup.services.map((s) => el('div', { class: 'option' }, el('span', {}, s.name), el('span', { class: 'about' }, s.running ? 'On' : 'Off'))));
}

function phone(house) {
  const copy = (address) => async () => { try { await navigator.clipboard.writeText(address); toast('Address copied'); } catch { toast(address); } };
  return el('section', { class: 'group' }, el('h2', {}, 'On your phone'), el('div', { class: 'panel text' },
    el('ol', {}, el('li', {}, 'Turn on Tailscale on the phone. This is your private network: it works from anywhere, and nobody else can open the hub.'),
      el('li', {}, 'Open one of these addresses in Safari, or in Chrome on Android. Each shows all your computers, so another one still works if one is off.'),
      el('li', {}, 'Tap Share, then Add to Home Screen.'), el('li', {}, 'Open the hub from the Home Screen, go to Settings and turn on messages.')),
    house.computers.filter((c) => c.address).map((c) => el('div', { class: 'option' }, el('div', {}, el('b', {}, `Hub on the ${c.name}`), el('p', { class: 'about' }, c.address)), el('button', { onclick: copy(c.address) }, 'Copy')))));
}

export function drawSettings(house, startup, messages, after) {
  return [
    drawPhone(messages, after),
    el('h2', { class: 'part' }, 'Your apps'),
    el('p', { class: 'lead' }, '"Start with the hub" turns an app on after the computer starts. "Keep it on" turns it on again if it stops by itself.'),
    el('div', { class: 'two' }, house.computers.map((c) => choices(house, c, after))),
    drawFind(house, messages.can_search, after),
    drawPause(house, after),
    house.computers.some((c) => c.address) ? phone(house) : null,
    el('section', { class: 'group' }, el('h2', {}, 'Everything else that starts with Windows'), el('div', { class: 'two' }, house.computers.map((c) => windowsItems(c, startup[c.id], after)))),
  ];
}

