import { $, call, el, flip, percent, size, toast, when } from './kit.js';
import { drawDays, drawPlans, openLogs, removeApp } from './more.js';
import { computerOf, condition, icon, isOn, linkOf, press } from './apps.js';

const NOTHING = { trend: [], events: [], days: [] };
const WIDE = 300;
const HIGH = 56;
let shown = null;
let extra = NOTHING;

/** A small line of the last three hours. */
function line(points, pick, top, kind) {
  if (points.length < 2) return el('p', { class: 'about' }, 'The line appears after a few minutes.');
  const [first, last] = [points[0][0], points.at(-1)[0]];
  const place = points.map((p) => `${((p[0] - first) / (last - first || 1) * WIDE).toFixed(1)},${(HIGH - 2 - Math.min(1, pick(p) / top) * (HIGH - 6)).toFixed(1)}`);
  return el('svg', { viewBox: `0 0 ${WIDE} ${HIGH}`, class: `line ${kind}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': `From ${when(first)} until now` },
    el('path', { class: 'under', d: `M0,${HIGH} L${place.join(' L')} L${WIDE},${HIGH} Z` }), el('path', { d: `M${place.join(' L')}` }));
}

function measure(title, now, pick, floor, kind, name) {
  const highest = Math.max(...extra.trend.map(pick), 0);
  return el('div', { class: 'measure' }, el('p', {}, title, el('strong', {}, now)), line(extra.trend, pick, Math.max(highest, floor), kind),
    extra.trend.length > 1 ? el('p', { class: 'about' }, `Highest since ${when(extra.trend[0][0])}: ${name(highest)}`) : null);
}

export function setting(app, field, after) {
  return async () => {
    try { await call('/api/choice', { app: app.id, field, value: !app[field] }); toast('Saved'); } catch (error) { toast(error.message); }
    after();
  };
}

export function drawDetail(house, after) {
  const app = house?.apps.find((a) => a.id === shown);
  if (!app || !$('sheet').open) return;
  const computer = computerOf(house, app);
  const [kind, word, more] = condition(house, app);
  const use = app.status?.use;
  const link = linkOf(house, app);
  const blocked = Boolean(app.busy) || !computer.reachable;
  const on = isOn(app);
  const act = (action, text, strong) => el('button', { class: strong ? 'strong' : undefined, disabled: blocked, onclick: () => press(house, app, action, after) }, text);
  const option = (field, title, text) => el('div', { class: 'option' }, el('div', {}, el('b', {}, title), el('p', { class: 'about' }, text)),
    flip(app[field], `${title}: ${app.name}`, setting(app, field, after), !computer.reachable));
  $('sheet').replaceChildren(...[
    el('header', { class: kind }, icon(app), el('div', {}, el('h2', { id: 'sheet-title' }, app.name), el('p', { class: 'state' }, el('b', {}, word), more ? ` ${more}` : '')),
      el('button', { class: 'close', 'aria-label': 'Close', onclick: () => $('sheet').close() }, 'Close')),
    el('p', {}, `${app.about} It runs on the ${computer.name}.`),
    app.last && !app.last.ok ? el('p', { class: 'failed' }, `Last try, ${when(app.last.time)}: ${app.last.message}`) : null,
    el('div', { class: 'buttons' },
      link && on ? el('a', { class: 'button strong', href: link, target: '_blank', rel: 'noopener noreferrer' }, 'Open it') : null,
      !on && app.can_start ? act('start', 'Turn on', true) : null,
      on && app.can_start && app.can_stop && !app.periodic ? act('restart', 'Restart') : null,
      on && app.can_stop ? act('stop', 'Turn off') : null,
      app.has_logs ? el('button', { disabled: !computer.reachable, onclick: () => openLogs(app) }, 'Read its log') : null),
    app.url && !link && on ? el('p', { class: 'about' }, `Its own page only opens at the ${computer.name} itself.`) : null,
    use?.memory ? el('section', {}, el('h3', {}, 'What it uses'),
      measure('Processor', percent(use.cpu), (p) => p[1], 5, 'cpu', percent),
      measure('Memory', size(use.memory), (p) => p[2], 1e8, 'memory', size),
      use.gpu_memory > 5e7 || use.gpu >= 1 ? measure('Graphics memory', size(use.gpu_memory), (p) => p[4], 1e8, 'gpu', size) : null) : null,
    drawDays(extra.days, app),
    el('section', {}, el('h3', {}, 'Settings'), option('tell', 'Tell me when it stops', 'A message to your phone. Turn on messages in Settings first.')),
    app.can_start ? el('section', {},
      option('autostart', 'Start with the hub', app.status?.starts_itself ? 'Windows already starts this one. The hub then only checks that it worked.' : 'The hub turns it on after the computer starts.'),
      option('keep_on', 'Keep it on', 'If it stops by itself, the hub turns it on again.')) : null,
    app.can_start || app.can_stop ? drawPlans(app, computer, after) : null,
    extra.events.length ? el('section', {}, el('h3', {}, 'Lately'), el('ul', { class: 'events' }, extra.events.map((e) => el('li', {}, el('time', {}, when(e.time)), e.text)))) : null,
    app.added ? el('div', { class: 'buttons' }, el('button', { disabled: !computer.reachable, onclick: () => removeApp(app, after) }, 'Remove from the hub')) : null,
  ].filter(Boolean));
}

export async function openDetail(house, id, after) {
  shown = id;
  extra = NOTHING;
  $('sheet').showModal();
  drawDetail(house, after);
  await loadDetail(house, after);
}

export async function loadDetail(house, after) {
  const app = house?.apps.find((a) => a.id === shown);
  if (!app || !$('sheet').open) return;
  try {
    const [trend, history, days] = await Promise.all([call('/api/trend'), call('/api/history'), call('/api/days')]);
    if (shown !== app.id) return;
    extra = { trend: trend[app.machine]?.[app.id] ?? [], events: (history[app.machine] ?? []).filter((e) => e.app === app.id).slice(0, 6), days: days[app.machine]?.[app.id] ?? [] };
    drawDetail(house, after);
  } catch (error) { toast(error.message); }
}
