import { $, call, el, toast } from './kit.js';
import { drawApps, headline, isShort } from './apps.js';
import { drawDetail, loadDetail, openDetail } from './detail.js';
import { drawMemory, memoryTitle } from './memory.js';
import { drawActivity, drawSettings, drawUsage } from './pages.js';

const EVERY = 3000;
const TITLES = { usage: 'What uses your computers', activity: 'What happened', settings: 'Settings' };
const NEEDS = { usage: '/api/programs', memory: '/api/memory', activity: '/api/history', settings: '/api/startup' };
const PAGES = ['apps', 'usage', 'memory', 'activity', 'settings'];
let page = 'apps';
let house = null;
let drawn = '';
let rounds = 0;
let known = {}; // what each page showed last, so that changing pages does not wait

const after = () => refresh(true);
const open = (id) => openDetail(house, id, after);

/** Redraw, and keep the keyboard, the search text and opened lists where they were. */
function put(target, nodes) {
  const active = document.activeElement;
  const label = target.contains(active) ? active.getAttribute('aria-label') : null;
  const opened = new Set([...target.querySelectorAll('details[open]')].map((d) => d.dataset.keep));
  target.replaceChildren(...nodes.flat(Infinity).filter(Boolean));
  target.querySelectorAll('details').forEach((d) => { d.open = opened.has(d.dataset.keep); });
  const again = label && [...target.querySelectorAll('[aria-label]')].find((n) => n.getAttribute('aria-label') === label);
  if (!again) return;
  again.focus({ preventScroll: true });
  if (again.type === 'search') again.setSelectionRange(again.value.length, again.value.length);
}

async function draw(force = false) {
  const now = page;
  const [data, messages] = await Promise.all([NEEDS[now] ? call(NEEDS[now]) : null, now === 'settings' ? call('/api/messages') : null]);
  known = { ...known, [now]: [data, messages] };
  if (now === page && house) paint(force);
}

function paint(force) {
  const now = page;
  const [data, messages] = known[now];
  const steady = house.computers.map((c) => ({ ...c, time: Math.floor(c.time / 60), at: 0, process_count: now === 'usage' ? c.process_count : 0, machine: ['usage', 'memory'].includes(now) ? c.machine : null }));
  const key = JSON.stringify([now, data, messages, now === 'settings' ? house.apps.map((a) => ({ ...a, status: null })) : house.apps, house.sets, steady]);
  if (!force && key === drawn) return;
  drawn = key;
  const again = () => paint(true);
  const [title, text] = now === 'apps' ? headline(house) : now === 'memory' ? memoryTitle(house) : [TITLES[now], ''];
  put($('top'), [el('h1', {}, title), text ? el('p', {}, text) : null,
    now === 'apps' && house.computers.some(isShort) ? el('div', { class: 'buttons' }, el('button', { onclick: () => show('memory') }, 'See what can be freed')) : null]);
  put($('page'), now === 'apps' ? drawApps(house, open, after, again) : now === 'usage' ? drawUsage(house, data, again)
    : now === 'memory' ? drawMemory(house, data, after) : now === 'activity' ? drawActivity(house, data) : drawSettings(house, data, messages, after));
}

function lost() {
  const others = JSON.parse(localStorage.getItem('hubs') ?? '[]').filter((h) => new URL(h.address).host !== location.host);
  document.body.classList.add('lost');
  drawn = '';
  $('top').replaceChildren(el('h1', {}, 'The hub does not answer'),
    el('p', {}, 'If you are on your phone, check that Tailscale is on. What you see below is old.'),
    el('div', { class: 'buttons' }, others.map((h) => el('a', { class: 'button strong', href: h.address }, `Use the hub on the ${h.name}`))));
}

async function refresh(force = false) {
  try {
    house = await call('/api/overview');
    localStorage.setItem('hubs', JSON.stringify(house.computers.map(({ name, address }) => ({ name, address }))));
    document.body.classList.remove('lost');
    await draw(force);
    drawDetail(house, after);
    if (rounds % 10 === 0) await loadDetail(house, after);
    rounds += 1;
  } catch (error) {
    if (error.lost) lost(); else toast(error.message);
  }
}

function show(name) {
  page = name;
  history.replaceState(null, '', `#${name}`);
  document.querySelectorAll('.tabs button').forEach((b) => { if (b.dataset.page === name) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  scrollTo(0, 0);
  if (!house) return;
  if (known[name]) paint(true);
  else {
    $('top').replaceChildren(el('h1', {}, TITLES[name] ?? 'Memory'), el('p', {}, 'Looking.'));
    $('page').replaceChildren();
  }
  draw(true).catch((error) => toast(error.message));
}

document.querySelectorAll('.tabs button').forEach((b) => b.addEventListener('click', () => show(b.dataset.page)));
['sheet', 'extra'].forEach((name) => $(name).addEventListener('click', (event) => { if (event.target === $(name)) $(name).close(); }));
navigator.serviceWorker?.addEventListener('message', (event) => { if (PAGES.includes(event.data?.page)) show(event.data.page); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
navigator.serviceWorker?.register('/worker.js').catch(() => {});

async function loop() {
  if (!document.hidden) await refresh();
  setTimeout(loop, EVERY);
}
show(PAGES.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'apps');
loop();
