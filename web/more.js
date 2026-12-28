/** Sets of apps, plans, logs, pause, and finding new apps. They open in their own side sheet. */
import { $, ask, call, el, lasting, toast, when } from './kit.js';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const ACTIONS = { start: 'Turn on', stop: 'Turn off', restart: 'Restart' };

export function openExtra(title, ...content) {
  $('extra').replaceChildren(el('header', { class: 'plain' }, el('h2', { id: 'extra-title' }, title), el('button', { class: 'close', onclick: () => $('extra').close() }, 'Close')),
    ...content.flat(Infinity).filter(Boolean));
  if (!$('extra').open) $('extra').showModal();
}

/** Do it, say so, and show what changed. */
async function doIt(path, body, said, after) {
  try { await call(path, body); if (said) toast(said); return true; } catch (error) { toast(error.message); return false; } finally { after?.(); }
}

const tick = (name, value, label, checked, note) => el('label', { class: 'tick' }, el('input', { type: 'checkbox', name, value, checked }), el('span', {}, label, note ? el('small', {}, note) : null));
const ticked = (form, name) => [...form.querySelectorAll(`input[name="${name}"]:checked`)].map((i) => i.value);

// sets

function editSet(house, after, old) {
  const name = el('input', { type: 'text', maxlength: 40, required: true, 'aria-label': 'Name of the set', placeholder: 'For example: Work', value: old?.name });
  const form = el('form', { onsubmit: async (event) => {
    event.preventDefault();
    const chosen = ticked(form, 'app');
    if (!chosen.length) { toast('Choose at least one app'); return; }
    if (await doIt('/api/set', { name: name.value.trim(), apps: chosen, ...(old ? { id: old.id } : {}) }, 'Saved', after)) $('extra').close();
  } }, el('h3', {}, 'Name'), name,
  house.computers.map((c) => [el('h3', {}, `On the ${c.name}`), house.apps.filter((a) => a.machine === c.id && a.can_start && !a.periodic).map((a) => tick('app', a.id, a.name, old?.apps.includes(a.id)))]),
  el('div', { class: 'buttons' }, el('button', { class: 'strong' }, 'Save'), old ? el('button', { type: 'button', onclick: async () => {
    if (await ask(`Remove the set ${old.name}?`, 'The apps in it are not touched.', 'Remove') && await doIt('/api/set/remove', { id: old.id }, 'Removed', after)) $('extra').close();
  } }, 'Remove this set') : null));
  openExtra(old ? 'Change this set' : 'New set', el('p', {}, 'A set turns several apps on or off with one tap, one after the other.'), form);
}

export function drawSets(house, after) {
  const names = (set) => set.apps.map((id) => house.apps.find((a) => a.id === id)?.name).filter(Boolean);
  const run = (set, action) => async () => {
    const text = `${names(set).join(', ')}. ${action === 'start' ? 'What is already on stays as it is.' : 'Save your work in them first.'}`;
    if (await ask(`${ACTIONS[action]} the set ${set.name}?`, text, ACTIONS[action])) doIt('/api/set/run', { id: set.id, action }, `${action === 'start' ? 'Turning on' : 'Turning off'} ${set.name}, one by one`, after);
  };
  return el('div', { class: 'sets' }, house.sets.map((s) => {
    const on = s.apps.map((id) => house.apps.find((a) => a.id === id)?.status?.state).filter((state) => ['running', 'not_answering', 'problem'].includes(state)).length;
    return el('div', { class: 'panel set' }, el('button', { class: 'name', 'aria-label': `Change the set ${s.name}`, onclick: () => editSet(house, after, s) }, s.name),
      el('span', { class: 'about' }, `${on} of ${s.apps.length} on`),
      el('button', { 'aria-label': `Turn on the set ${s.name}`, disabled: on === s.apps.length, onclick: run(s, 'start') }, 'On'), el('button', { 'aria-label': `Turn off the set ${s.name}`, disabled: !on, onclick: run(s, 'stop') }, 'Off'));
  }), el('button', { class: 'quiet', onclick: () => editSet(house, after) }, house.sets.length ? 'New set' : 'Make a set of apps'));
}

// plans

export const planText = (plan) => `${ACTIONS[plan.action]} at ${plan.time}, ${plan.days.length === 7 ? 'every day' : plan.days.map((d) => DAYS[d]).join(', ')}`;

export function editPlan(app, computer, after) {
  const action = el('select', { 'aria-label': 'What to do' }, Object.entries(ACTIONS).filter(([k]) => (k === 'start' ? app.can_start : k === 'stop' ? app.can_stop : app.can_start && app.can_stop && !app.periodic)).map(([k, t]) => el('option', { value: k }, t)));
  const time = el('input', { type: 'time', required: true, value: '08:00', 'aria-label': 'Time' });
  const form = el('form', { onsubmit: async (event) => {
    event.preventDefault();
    const days = ticked(form, 'day').map(Number);
    if (!days.length) { toast('Choose at least one day'); return; }
    if (await doIt('/api/plan', { app: app.id, action: action.value, time: time.value.slice(0, 5), days }, 'Saved', after)) $('extra').close();
  } }, el('h3', {}, 'What'), action, el('h3', {}, 'When'), time, el('p', { class: 'about' }, `This is the clock of the ${computer.name}, not of your phone.`),
  el('div', { class: 'days' }, DAYS.map((d, i) => tick('day', i, d, true))), el('div', { class: 'buttons' }, el('button', { class: 'strong' }, 'Save')));
  openExtra(`Plan for ${app.name}`, form);
}

export function drawPlans(app, computer, after) {
  return el('section', {}, el('h3', {}, 'Plans'),
    (app.plans ?? []).map((p) => el('div', { class: 'option' }, el('span', {}, planText(p)), el('button', { 'aria-label': `Remove the plan: ${planText(p)}`, onclick: () => doIt('/api/plan/remove', { app: app.id, id: p.id }, 'Removed', after) }, 'Remove'))),
    el('div', { class: 'buttons' }, el('button', { disabled: !computer.reachable, onclick: () => editPlan(app, computer, after) }, 'Add a plan')));
}

// what an app wrote down

export async function openLogs(app) {
  openExtra(`The log of ${app.name}`, el('p', {}, 'Reading its log.'));
  try {
    const { files } = await call('/api/logs', { app: app.id });
    openExtra(`The log of ${app.name}`, el('p', { class: 'about' }, 'The newest lines are at the bottom. Keys and passwords are hidden.'),
      files.map((f, i) => el('details', { open: i === 0 }, el('summary', {}, `${f.name}, ${when(f.changed)}`), el('pre', { tabindex: 0 }, f.lines.join('\n') || 'It is empty.'))));
    $('extra').querySelectorAll('pre').forEach((p) => { p.scrollTop = p.scrollHeight; });
  } catch (error) { openExtra(`The log of ${app.name}`, el('p', {}, error.message)); }
}

// how reliable an app was

export function drawDays(days, app) {
  const known = (days ?? []).filter(([, share]) => share !== null);
  if (!known.length || app.periodic) return null;
  const average = known.reduce((sum, [, share]) => sum + share, 0) / known.length * 100;
  return el('section', {}, el('h3', {}, 'The last 30 days'),
    el('div', { class: 'month', role: 'img', 'aria-label': `On for ${average.toFixed(1)} percent of the time` },
      days.map(([day, share]) => el('span', { class: share === null ? 'unknown' : share > 0.99 ? 'good' : share > 0.5 ? 'some' : 'little', title: `${day}: ${share === null ? 'not known' : `on ${Math.round(share * 100)}% of the day`}` }))),
    el('p', { class: 'about' }, `It was on ${average > 99.9 ? 'all the time' : `${average.toFixed(1)}% of the time`} on the ${known.length} ${known.length === 1 ? 'day' : 'days'} the hub has seen.`));
}

// pause

export function drawPause(house, after) {
  const pause = (c, hours) => () => doIt('/api/pause', { machine: c.id, hours }, 'Saved', after);
  return el('section', { class: 'group' }, el('h2', {}, 'Pause the hub'), el('p', { class: 'about indent' }, 'While it is paused, the hub starts and stops nothing by itself and sends no messages about that computer. The buttons keep working. Use it when you repair or install something.'),
    el('div', { class: 'panel' }, house.computers.map((c) => el('div', { class: 'option' }, el('div', {}, el('b', {}, c.name), el('p', { class: 'about' }, c.paused ? `Paused until ${when(c.paused)}` : 'Not paused')),
      el('div', { class: 'buttons' }, c.paused ? el('button', { class: 'strong', disabled: !c.reachable, onclick: pause(c, 0) }, 'Continue')
        : [[1, '1 hour'], [8, '8 hours'], [72, '3 days']].map(([h, text]) => el('button', { disabled: !c.reachable, 'aria-label': `Pause the ${c.name} for ${text}`, onclick: pause(c, h) }, text)))))));
}

// finding apps

export async function findApps(computer, after, first = false) {
  const title = `Apps on the ${computer.name}`;
  openExtra(title, el('p', {}, 'Looking at what starts with Windows, at timed tasks and at what is running. This takes a few seconds.'));
  try {
    const found = await call('/api/find', { machine: computer.id });
    if (!found.length) { openExtra(title, el('p', {}, 'Nothing new was found. Start the app you miss, then look again.')); return; }
    const form = el('form', { onsubmit: async (event) => {
      event.preventDefault();
      const chosen = ticked(form, 'app');
      if (!chosen.length) { toast('Choose at least one app'); return; }
      if (await doIt('/api/add', { machine: computer.id, apps: chosen }, `${chosen.length} added`, after)) $('extra').close();
    } }, el('div', { class: 'buttons stick' }, el('button', { class: 'strong' }, 'Add the chosen apps')),
    found.map((f) => tick('app', f.id, f.name, first && f.running, [f.running ? 'On now' : 'Off now', ...f.why, f.can_start ? '' : 'The hub can show it and turn it off, but not turn it on', f.command].filter(Boolean).join('. '))));
    openExtra(title, el('p', {}, 'Choose what you want to see in the hub. Adding an app changes nothing about the app itself.'), form);
  } catch (error) { openExtra(title, el('p', {}, error.message)); }
}

export function drawWelcome(house, after) {
  return el('section', { class: 'panel welcome' }, el('h2', {}, 'Let the hub find your apps'),
    el('p', {}, 'It looks at what starts with Windows, at timed tasks and at programs that are running. You choose which of them it shows. Nothing is started, stopped or changed.'),
    el('div', { class: 'buttons' }, house.computers.map((c) => el('button', { class: 'strong', disabled: !c.reachable, onclick: () => findApps(c, after, true) }, `Look on the ${c.name}`))));
}

export function drawFind(house, canSearch, after) {
  const search = async () => {
    toast('Looking for your other computers');
    try { const { found } = await call('/api/search', {}); toast(found.length ? `Found: ${found.join(', ')}` : 'No other computer with the hub was found'); } catch (error) { toast(error.message); }
    after();
  };
  return el('section', { class: 'group' }, el('h2', {}, 'Add to the hub'), el('div', { class: 'panel' },
    house.computers.map((c) => el('div', { class: 'option' }, el('div', {}, el('b', {}, `Apps on the ${c.name}`), el('p', { class: 'about' }, 'Find programs, tasks and servers that are not in the hub yet.')), el('button', { disabled: !c.reachable, onclick: () => findApps(c, after) }, 'Look'))),
    canSearch ? el('div', { class: 'option' }, el('div', {}, el('b', {}, 'Another computer'), el('p', { class: 'about' }, 'Install the hub there too, with the same Tailscale account. Then look for it here.')), el('button', { onclick: search }, 'Look')) : null));
}

export async function removeApp(app, after) {
  if (await ask(`Remove ${app.name} from the hub?`, 'The app itself keeps running and is not deleted. You can add it again later.', 'Remove') && await doIt('/api/remove', { app: app.id }, 'Removed', after)) $('sheet').close();
}

export const forecast = (computer) => Object.entries(computer.full_in ?? {}).map(([drive, days]) => `${drive} ${days < 1 ? 'is full today' : `is full in about ${lasting(days * 86400)}`}`);
