import { drawSets, drawWelcome, forecast } from './more.js';
import { ask, bar, call, choice, el, flip, lasting, percent, size, toast, when } from './kit.js';

const LOOK = {
  running: ['good', 'On'], on_schedule: ['good', 'On a timer'], not_answering: ['warn', 'On, but not answering'],
  problem: ['bad', 'Has a problem'], off: ['rest', 'Off'], switched_off: ['rest', 'Switched off'],
};
const DOING = { start: 'Starting', stop: 'Stopping', restart: 'Restarting' };
const COLOURS = ['blue', 'teal', 'violet', 'slate'];
let groups = []; // in the order of the page, so that groups next to each other differ in colour
const view = { computer: 'all', order: 'group', search: '' };

export const isOn = (app) => ['running', 'not_answering', 'on_schedule', 'problem'].includes(app.status?.state);
export const computerOf = (house, app) => house.computers.find((c) => c.id === app.machine);
const place = (house, app) => `${app.name} on the ${computerOf(house, app).name}`;

export async function press(house, app, action, after) {
  const where = place(house, app);
  if (action !== 'start') {
    const next = action === 'restart' ? 'It will be off for a moment.' : app.autostart ? 'It stays off until you turn it on or the computer restarts.' : app.keep_on ? 'The hub will not bring it back until you turn it on.'
      : app.keeps_off ? 'It stays off, also after the computer restarts, until you turn it on.' : 'It may come back by itself when the computer restarts.';
    if (!await ask(`${action === 'stop' ? 'Turn off' : 'Restart'} ${where}?`, `${app.warn_stop ?? ''} ${next}`.trim(), action === 'stop' ? 'Turn off' : 'Restart')) return;
  } else if ((app.warn_start || tooBig(house, app)) && !await ask(`Turn on ${where}?`, tooBig(house, app) || app.warn_start, tooBig(house, app) ? 'Turn on anyway' : 'Turn on')) return;
  try {
    await call('/api/action', { app: app.id, action });
    toast(`${DOING[action]} ${where}`);
  } catch (error) { toast(error.message); }
  after();
}

export function condition(house, app) {
  const computer = computerOf(house, app);
  if (app.busy) return ['busy', DOING[app.busy.action], `for ${lasting(computer.time - app.busy.since)}`];
  if (!computer.reachable) return ['rest', 'Not known', computer.reachable === null ? 'still checking' : `the ${computer.name} does not answer`];
  if (!app.status) return ['rest', 'Checking', ''];
  const { state, since, last_run: ran, detail, held_off: held } = app.status;
  const [kind, word] = LOOK[state];
  if (app.missing) return ['bad', word, 'should be on'];
  if (state === 'running' && since) return [kind, word, `for ${lasting(computer.time - since)}${held ? ', will not come back by itself' : ''}`];
  if (ran) return [kind, word, detail || `ran ${when(new Date(ran).getTime() / 1000)}`];
  return [kind, word, detail || (state === 'off' && !app.auto ? 'not in use' : '')];
}

/** The link that works from where the page is open now. */
export function linkOf(house, app) {
  const atComputer = ['127.0.0.1', 'localhost'].includes(location.hostname) && house.here === app.machine;
  const local = app.url?.startsWith('http://127.0.0.1');
  return local && !atComputer ? app.away : app.url;
}

export const icon = (app) => el('span', { class: `icon ${COLOURS[Math.max(0, groups.indexOf(app.group)) % COLOURS.length]}`, 'aria-hidden': 'true' },
  app.name.replace(/[^\w ]/g, '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase());

function uses(house, app) {
  const use = app.status?.use;
  const machine = computerOf(house, app).machine;
  if (!use || !machine || !use.memory) return null;
  const card = Math.max(...machine.cards.map((c) => c.total * 1048576), 0);
  return el('div', { class: 'uses' },
    el('span', { class: use.cpu < 0.5 ? 'quiet' : undefined }, bar(use.cpu, 'cpu'), el('i', {}, 'Processor'), percent(use.cpu)),
    el('span', {}, bar(use.memory / machine.memory_total * 100, 'memory'), el('i', {}, 'Memory'), size(use.memory)),
    use.gpu_memory > 5e7 || use.gpu >= 1 ? el('span', {}, bar(Math.max(use.gpu, card ? use.gpu_memory / card * 100 : 0), 'gpu'), el('i', {}, 'Graphics'), use.gpu >= 1 ? percent(use.gpu) : size(use.gpu_memory)) : null);
}

export function power(house, app, after) {
  if (!computerOf(house, app).reachable || !app.status) return el('span', {});
  const on = isOn(app);
  const possible = on ? app.can_stop : app.can_start;
  if (!possible) return el('span', { class: 'fixed' }, on ? 'No off switch' : '');
  const wanted = app.busy ? app.busy.action !== 'stop' : on;
  return flip(wanted, `${place(house, app)} is on`, () => press(house, app, on ? 'stop' : 'start', after), Boolean(app.busy));
}

function row(house, app, open, after) {
  const [kind, word, more] = condition(house, app);
  const failed = app.last && !app.last.ok && computerOf(house, app).time - app.last.time < 900;
  return el('li', { class: `app ${kind}` },
    icon(app),
    el('div', { class: 'what' },
      el('button', { class: 'name', 'aria-label': `More about ${place(house, app)}`, onclick: () => open(app.id) }, app.name),
      el('p', { class: 'state' }, el('b', {}, word), more ? ` ${more}` : '', view.computer === 'all' && house.computers.length > 1 ? el('span', { class: 'at' }, computerOf(house, app).name) : null),
      uses(house, app),
      failed ? el('p', { class: 'failed' }, app.last.message) : null),
    power(house, app, after));
}

export const freeMemory = (computer) => computer.machine.memory_total - computer.machine.memory_used;
export const isShort = (computer) => Boolean(computer.reachable && computer.machine) && freeMemory(computer) < computer.machine.memory_total * 0.1;
const fullDrives = (computer) => (computer.machine?.disks ?? []).filter((d) => d.free / d.total < 0.05).map((d) => `${d.name} has ${size(d.free)} left`);
/** How much memory is missing to start this app now, in words. Empty when it fits. */
export function tooBig(house, app) {
  const computer = computerOf(house, app);
  if (!app.needs || !computer.machine || freeMemory(computer) >= app.needs.memory * 1024 ** 3) return '';
  return `It needs about ${app.needs.memory} GB of memory and the ${computer.name} has ${size(freeMemory(computer))} free. Everything there may become very slow.`;
}

/** How each computer is doing, in one line. */
function health(computer) {
  const m = computer.machine;
  const heading = el('h2', {}, computer.name);
  if (!computer.reachable || !m) return el('section', { class: 'panel machine' }, heading, el('p', { class: 'state' }, computer.error || 'Checking'));
  const memory = m.memory_used / m.memory_total * 100;
  const full = fullDrives(computer);
  const part = (label, share, text) => el('div', {}, el('p', {}, label, el('strong', {}, text)), bar(share, share > 95 ? 'full' : share > 88 ? 'high' : ''));
  return el('section', { class: 'panel machine' }, heading,
    part('Processor', m.cpu, percent(m.cpu)), part('Memory', memory, `${size(m.memory_total - m.memory_used)} free`),
    full.length ? el('p', { class: 'low' }, `Almost full: ${full.join(', ')}`) : null,
    forecast(computer).length ? el('p', { class: 'low' }, `If it goes on like this: ${forecast(computer).join(', ')}`) : null,
    computer.paused ? el('p', { class: 'about' }, `The hub is paused here until ${when(computer.paused)}`) : null);
}

function sorted(all) {
  const [first, apps] = [all.filter(needsYou), all.filter((a) => !needsYou(a))];
  return [...(first.length ? [['Needs you', first]] : []), ...inOrder(apps)];
}

function inOrder(apps) {
  const by = { memory: (a) => a.status?.use?.memory ?? 0, cpu: (a) => a.status?.use?.cpu ?? 0 }[view.order];
  return by ? [['', [...apps].sort((a, b) => by(b) - by(a))]] : [...new Set(apps.map((a) => a.group))].map((g) => [g, apps.filter((a) => a.group === g)]);
}

export function headline(house) {
  const away = house.computers.filter((c) => c.reachable === false);
  const attention = house.apps.filter(needsYou);
  const unknown = house.computers.filter((c) => c.reachable === null);
  if (!house.apps.length && !away.length && !unknown.length) return ['Welcome', 'The hub is running. Now it needs to know your apps.', attention];
  if (unknown.length) return [`Checking the ${unknown.map((c) => c.name).join(' and the ')}`, 'This takes a few seconds.', attention];
  if (away.length) return [`The ${away.map((c) => c.name).join(' and the ')} does not answer`, away[0].at ? `Last seen ${when(away[0].at)}. It may be off or without internet.` : 'It may be off or without internet.', attention];
  if (attention.length) return [attention.length === 1 ? '1 app needs you' : `${attention.length} apps need you`, attention.map((a) => place(house, a)).join(', '), attention];
  const full = house.computers.filter((c) => isShort(c) || fullDrives(c).length);
  if (full.length) return [`The ${full.map((c) => c.name).join(' and the ')} ${full.length > 1 ? 'are' : 'is'} nearly full`, full.map((c) => [isShort(c) ? `${size(freeMemory(c))} of memory free` : '', ...fullDrives(c)].filter(Boolean).join(', ')).join('. '), attention];
  const on = house.apps.filter(isOn).length;
  return ['All good', `${on} of ${house.apps.length} apps are on. The rest are off because you do not need them now.`, attention];
}

const needsYou = (app) => !app.busy && (app.missing || ['not_answering', 'problem'].includes(app.status?.state));

export function drawApps(house, open, after, redraw) {
  groups = [...new Set(house.apps.map((a) => a.group))];
  const pick = (key) => (value) => { view[key] = value; redraw(); };
  const words = view.search.trim().toLowerCase();
  const shown = house.apps.filter((a) => (view.computer === 'all' || a.machine === view.computer) && (!words || `${a.name} ${a.about}`.toLowerCase().includes(words)));
  const missing = house.apps.filter((a) => a.missing && a.can_start);
  const startAll = async () => {
    if (!await ask('Turn on what should be on?', missing.map((a) => place(house, a)).join(', '), 'Turn on')) return;
    try { await call('/api/start-missing', {}); toast('Turning them on one by one'); } catch (error) { toast(error.message); }
    after();
  };
  if (!house.apps.length) return [drawWelcome(house, after), el('div', { class: 'machines' }, house.computers.map(health))];
  return [
    el('div', { class: 'machines' }, house.computers.map(health)),
    house.sets.length ? drawSets(house, after) : null,
    el('div', { class: 'tools' },
      house.computers.length < 2 ? null : choice('Computer', [['all', house.computers.length > 2 ? 'All' : 'Both'], ...house.computers.map((c) => [c.id, c.name])], view.computer, pick('computer')),
      el('select', { 'aria-label': 'Order', onchange: (e) => pick('order')(e.target.value) }, [['group', 'By kind'], ['memory', 'Most memory first'], ['cpu', 'Busiest first']].map(([v, t]) => el('option', { value: v, selected: v === view.order }, t))),
      el('input', { type: 'search', placeholder: 'Find an app', 'aria-label': 'Find an app', value: view.search, oninput: (e) => pick('search')(e.target.value) }),
      missing.length ? el('button', { class: 'strong', disabled: house.computers.some((c) => c.starting_all), onclick: startAll }, 'Turn on what should be on') : null),
    shown.length ? null : el('p', { class: 'empty' }, `No app matches "${view.search}".`),
    sorted(shown).map(([title, list]) => el('section', { class: 'group' }, title ? el('h2', {}, title) : null, el('ul', { class: 'panel apps' }, list.map((a) => row(house, a, open, after))))),
    house.sets.length ? null : el('div', { class: 'group' }, drawSets(house, after)),
  ];
}
