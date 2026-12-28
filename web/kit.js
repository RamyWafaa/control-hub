/** Small tools every page uses. */
export const $ = (id) => document.getElementById(id);
const SVG = 'http://www.w3.org/2000/svg';
const SHAPES = new Set(['svg', 'path', 'line', 'circle']);
let toastTimer = 0;

/** Build an element. Text always goes in as text, never as HTML. */
export function el(tag, props = {}, ...children) {
  const node = SHAPES.has(tag) ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key.startsWith('--')) node.style.setProperty(key, value);
    else node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export async function call(path, body) {
  const options = body ? { method: 'POST', headers: { 'X-Control-Hub': '1' }, body: JSON.stringify(body) } : {};
  let reply;
  try {
    reply = await (await fetch(path, options)).json();
  } catch {
    const lost = new Error('This hub does not answer.');
    lost.lost = true;
    throw lost;
  }
  if (!reply.ok) throw new Error(reply.error);
  return reply.data;
}

/** Open a side sheet. The back button or back swipe of a phone closes it again. */
export function openSheet(box) {
  if (box.open) return;
  box.showModal();
  history.pushState({ sheet: box.id }, '');
  box.onclose = () => { if (history.state?.sheet === box.id) history.back(); };
}
addEventListener('popstate', () => ['extra', 'sheet'].filter((id) => $(id).open).slice(0, 1).forEach((id) => { if (history.state?.sheet !== id) $(id).close(); }));

export function toast(text) {
  $('toast').textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').textContent = ''; }, 5000);
}

export function ask(title, text, yes) {
  $('ask-title').textContent = title;
  $('ask-text').textContent = text;
  $('ask-yes').textContent = yes;
  const box = $('ask');
  return new Promise((resolve) => {
    const finish = (answer) => { box.onclose = null; box.close(); resolve(answer); };
    $('ask-yes').onclick = () => finish(true);
    $('ask-no').onclick = () => finish(false);
    box.onclose = () => finish(false);
    box.showModal();
    $('ask-no').focus();
  });
}

export function size(bytes) {
  const gb = bytes / 1024 ** 3;
  if (gb >= 1000) return `${(gb / 1024).toFixed(1)} TB`;
  if (gb >= 0.95) return `${gb.toFixed(gb >= 100 ? 0 : 1)} GB`;
  return `${Math.round(bytes / 1024 ** 2)} MB`;
}

export const percent = (value) => (value > 0 && value < 1 ? 'under 1%' : `${Math.round(value)}%`);

export function lasting(seconds) {
  const minutes = Math.max(0, Math.round(seconds / 60));
  if (minutes < 1) return 'less than a minute';
  const [n, word] = minutes < 60 ? [minutes, 'minute'] : minutes < 2880 ? [Math.round(minutes / 60), 'hour'] : [Math.round(minutes / 1440), 'day'];
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

export function when(seconds) {
  const date = new Date(seconds * 1000);
  const clock = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return date.toDateString() === new Date().toDateString() ? clock : `${date.toLocaleDateString([], { day: 'numeric', month: 'short' })}, ${clock}`;
}

export function flip(on, label, onclick, disabled = false) {
  return el('button', { class: 'switch', role: 'switch', 'aria-checked': String(on), 'aria-label': label, disabled, onclick: (event) => { event.stopPropagation(); onclick(); } });
}

export function bar(share, kind = '') {
  return el('span', { class: `bar ${kind}`, 'aria-hidden': 'true', '--share': `${Math.min(100, Math.max(share > 0 ? 1.5 : 0, share))}%` });
}

/** Two or more choices of which one is on. */
export function choice(label, options, now, pick) {
  return el('div', { class: 'choice', role: 'group', 'aria-label': label },
    options.map(([value, text]) => el('button', { 'aria-pressed': String(value === now), onclick: () => pick(value) }, text)));
}
