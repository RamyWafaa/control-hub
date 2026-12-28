/** Messages on this phone or computer. */
import { ask, call, el, flip, toast } from './kit.js';

const NAMES = [[/iPhone/, 'iPhone'], [/iPad/, 'iPad'], [/Android/, 'Android phone'], [/Macintosh/, 'Mac'], [/Windows/, 'Windows computer']];
const mine = () => localStorage.getItem('device');
const isApp = () => navigator.standalone || matchMedia('(display-mode: standalone)').matches;
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const hour = (h) => `${String(h).padStart(2, '0')}:00`;

function toBytes(text) {
  const plain = atob(text.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(text.length / 4) * 4, '='));
  return Uint8Array.from(plain, (c) => c.charCodeAt(0));
}

/** The browser needs the tap itself, so nothing slow may happen before the question. */
async function turnOn(messages, after) {
  try {
    if (await Notification.requestPermission() !== 'granted') { toast('This device does not allow it. Turn on notifications for Control Hub in its settings.'); return; }
    const worker = await navigator.serviceWorker.ready;
    let subscription = await worker.pushManager.getSubscription();
    if (subscription && !messages.devices[mine()]) { await subscription.unsubscribe(); subscription = null; }
    subscription ??= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(messages.key) });
    const { id } = await call('/api/device', { subscription: subscription.toJSON(), name: NAMES.find(([look]) => look.test(navigator.userAgent))?.[1] ?? 'This device',
      zone: zone(), kinds: Object.keys(messages.kinds), quiet: [23, 8], summary: 9 });
    localStorage.setItem('device', id);
    const { sent } = await call('/api/device/try', { id });
    toast(sent ? 'Messages are on. A first one is on its way.' : 'Saved, but the first message did not go out. Try again in a minute.');
  } catch (error) { toast(`Messages could not be turned on: ${error.message}`); }
  after();
}

async function save(id, device, changes, after) {
  try { await call('/api/device', { ...device, ...changes, id, ...(id === mine() ? { zone: zone() } : {}) }); toast('Saved'); } catch (error) { toast(error.message); }
  after();
}

async function remove(id, device, after) {
  if (!await ask(`Stop messages to ${device.name}?`, 'You can turn them on again on that device.', 'Stop')) return;
  try {
    await call('/api/device/remove', { id });
    if (id === mine()) { localStorage.removeItem('device'); await (await (await navigator.serviceWorker.ready).pushManager.getSubscription())?.unsubscribe(); }
    toast('Stopped');
  } catch (error) { toast(error.message); }
  after();
}

const hours = (label, now, none, pick) => el('select', { 'aria-label': label, onchange: (e) => pick(e.target.value === '' ? null : Number(e.target.value)) },
  none ? el('option', { value: '', selected: now === null }, none) : null, [...Array(24).keys()].map((h) => el('option', { value: h, selected: h === now }, hour(h))));

function drawDevice(id, device, kinds, after) {
  const change = (changes) => save(id, device, changes, after);
  const quiet = device.quiet;
  return el('div', { class: 'panel' },
    el('div', { class: 'option roomy' }, el('div', {}, el('b', {}, `${device.name}${id === mine() ? ', this device' : ''}`), el('p', { class: 'about' }, `Times are in ${device.zone.replace('_', ' ')}`)),
      el('div', { class: 'buttons' }, el('button', { onclick: async () => { try { const { sent } = await call('/api/device/try', { id }); toast(sent ? 'Sent' : 'It could not be sent. Turn messages on again on that device.'); } catch (error) { toast(error.message); } after(); } }, 'Try'),
        el('button', { onclick: () => remove(id, device, after) }, 'Stop'))),
    Object.entries(kinds).map(([kind, text]) => el('div', { class: 'option' }, el('span', {}, text),
      flip(device.kinds.includes(kind), `${text}: ${device.name}`, () => change({ kinds: device.kinds.includes(kind) ? device.kinds.filter((k) => k !== kind) : [...device.kinds, kind] })))),
    el('div', { class: 'option' }, el('div', {}, 'Daily summary', el('p', { class: 'about' }, 'One message about how everything is doing.')), hours(`Daily summary: ${device.name}`, device.summary, 'Never', (h) => change({ summary: h }))),
    el('div', { class: 'option roomy' }, el('div', {}, 'Quiet hours', el('p', { class: 'about' }, 'What happens then is sent as one message afterwards.')),
      el('div', { class: 'buttons' }, flip(Boolean(quiet), `Quiet hours: ${device.name}`, () => change({ quiet: quiet ? null : [23, 8] })),
        quiet ? [hours(`Quiet from: ${device.name}`, quiet[0], '', (h) => change({ quiet: [h, quiet[1]] })), 'to', hours(`Quiet until: ${device.name}`, quiet[1], '', (h) => change({ quiet: [quiet[0], h] }))] : null)));
}

export function drawPhone(messages, after) {
  const known = messages.devices[mine()];
  const able = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const iphone = /iPhone|iPad/.test(navigator.userAgent);
  const why = able ? '' : iphone && !isApp() ? 'On an iPhone, first add the hub to your Home Screen and open it from there.' : 'This browser cannot show messages. Open the hub with its secure address, or in another browser.';
  return el('section', { class: 'group' }, el('h2', {}, 'Messages to your phone'),
    known ? null : el('div', { class: 'panel welcome' }, el('p', {}, 'The hub can tell you when an app stops, when a computer goes away, or when memory or a drive is nearly full. Also when the hub is closed.'),
      why ? el('p', { class: 'about' }, why) : el('div', { class: 'buttons' }, el('button', { class: 'strong', onclick: () => turnOn(messages, after) }, 'Turn on messages here'))),
    Object.entries(messages.devices).sort(([a]) => (a === mine() ? -1 : 1)).map(([id, d]) => drawDevice(id, d, messages.kinds, after)));
}
