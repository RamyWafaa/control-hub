import { ask, bar, call, el, flip, lasting, size, toast } from './kit.js';
import { freeMemory, isOn, isShort, power, tooBig } from './apps.js';
import { setting } from './detail.js';

const LARGE = 300 * 1024 ** 2;
const HALF_HOUR = 1800;
const TIPS = {
  'chrome.exe': ['Chrome', 'Close tabs you finished with, or turn on Memory Saver in Chrome under Settings, Performance.'],
  'claude.exe': ['Claude', 'Close chats and sessions you finished with.'],
  'ChatGPT.exe': ['ChatGPT', 'Close it if you are done.'],
  'node.exe': ['Website and tool servers', 'These belong to projects that are open. Close the projects you finished with.'],
  'Illustrator.exe': ['Illustrator', 'Save your work and close it if you are done.'],
  'Obsidian.exe': ['Obsidian', 'Close it if you are done.'],
  vmmemWSL: ['Docker and Linux', 'Docker Desktop uses this. Turning Docker off gives it back.'],
};
const working = new Set();
const cardsOf = (computer) => computer.machine.cards.filter((c) => c.total);
const freeCard = (computer) => Math.max(0, ...cardsOf(computer).map((c) => (c.total - c.used) * 1048576));

export function memoryTitle(house) {
  const known = house.computers.filter((c) => c.reachable && c.machine);
  if (!known.length) return ['Memory', 'Still checking.'];
  const short = known.filter(isShort);
  const [best] = [...known].sort((a, b) => freeMemory(b) - freeMemory(a));
  const advice = known.length > 1 ? `The ${best.name} has the most room: ${size(freeMemory(best))} of memory${cardsOf(best).length ? ` and ${size(freeCard(best))} on its graphics card` : ''}. Give it the next heavy job.` : '';
  return [short.length ? `The ${short.map((c) => c.name).join(' and the ')} ${short.length > 1 ? 'are' : 'is'} short on memory` : 'There is room to work', advice];
}

async function free(computer, what, question, after) {
  if (!await ask(question.title, question.text, question.yes)) return;
  const key = computer.id + what;
  working.add(key);
  after();
  try { toast((await call('/api/free', { machine: computer.id, what })).message); } catch (error) { toast(error.message); }
  working.delete(key);
  after();
}

function room(computer) {
  const m = computer.machine;
  const level = (label, used, total) => el('div', { class: 'gauge' }, el('p', {}, label, el('strong', {}, `${size(total - used)} free of ${size(total)}`)),
    bar(used / total * 100, used / total > 0.95 ? 'full' : used / total > 0.88 ? 'high' : 'memory'));
  return el('div', { class: 'panel gauges wide' }, level('Memory', m.memory_used, m.memory_total),
    cardsOf(computer).map((c) => level(c.name.replace('NVIDIA GeForce ', 'Graphics '), c.used * 1048576, c.total * 1048576)));
}

function engine(house, computer, look, app, after) {
  const jobs = look.engines[app.id];
  const quiet = look.quiet[app.id];
  const use = app.status.use;
  const held = `${size(use.memory)}${use.gpu_memory > 5e7 ? `, and ${size(use.gpu_memory)} on the graphics card` : ''}`;
  const why = jobs === null ? 'It does not say if it is working, so it is left alone.' : jobs ? `Working on ${jobs} ${jobs === 1 ? 'job' : 'jobs'}, so it is left alone.`
    : quiet < look.quiet_needed ? `Its queue is empty. It can be freed after ${Math.round(look.quiet_needed / 60)} quiet minutes, now ${Math.floor(quiet / 60)}.` : `Quiet for ${lasting(quiet)}.`;
  const ready = jobs === 0 && quiet >= look.quiet_needed;
  const question = { title: `Free the memory of ${app.name} on the ${computer.name}?`, text: 'It stays on and nothing is lost. Its next job takes longer to begin, because it loads its models again.', yes: 'Free it' };
  return el('li', { class: 'option' },
    el('div', {}, el('b', {}, `${app.name} holds ${held}`), el('p', { class: 'about' }, why),
      el('label', { class: 'auto' }, flip(app.tidy, `Free ${app.name} by itself when memory is low`, setting(app, 'tidy', after)), 'By itself, when memory is low and it has been quiet for 30 minutes')),
    el('button', { class: ready ? 'strong' : undefined, disabled: !ready || working.has(computer.id + app.id), onclick: () => free(computer, app.id, question, after) }, working.has(computer.id + app.id) ? 'Freeing' : 'Free it'));
}

function leftovers(computer, left, after) {
  const question = { title: `Close ${left.count} forgotten programs on the ${computer.name}?`, text: 'They were left behind by finished work more than a day ago and do nothing. No app of yours uses them.', yes: 'Close them' };
  return el('li', { class: 'option' }, el('div', {}, el('b', {}, `${left.count} forgotten programs hold ${size(left.memory)}`), el('p', { class: 'about' }, 'Left behind by finished work more than a day ago. They do nothing.')),
    el('button', { class: 'strong', disabled: working.has(`${computer.id}leftovers`), onclick: () => free(computer, 'leftovers', question, after) }, 'Close them'));
}

function safe(house, computer, look, after) {
  const engines = house.apps.filter((a) => a.machine === computer.id && a.can_free && a.status?.state === 'running');
  const rows = [...engines.map((a) => engine(house, computer, look, a, after)), look.leftovers.count ? leftovers(computer, look.leftovers, after) : null].filter(Boolean);
  return [el('h3', {}, 'Safe to free'), rows.length ? el('ul', { class: 'panel' }, rows) : el('p', { class: 'empty' }, 'Nothing now. Everything that holds memory is in use or yours to decide.')];
}

function quietApps(house, computer, look, after) {
  const list = house.apps.filter((a) => a.machine === computer.id && isOn(a) && a.can_stop && !a.can_free && a.status.use.memory > LARGE && look.quiet[a.id] > HALF_HOUR)
    .sort((a, b) => b.status.use.memory - a.status.use.memory).slice(0, 5);
  if (!list.length) return null;
  return [el('h3', {}, 'Quiet apps'), el('p', { class: 'about indent' }, 'On, but not working for half an hour. They may still be waiting for something, so you decide.'),
    el('ul', { class: 'panel' }, list.map((a) => el('li', { class: 'option' }, el('div', {}, el('b', {}, `${a.name}, ${size(a.status.use.memory)}`), el('p', { class: 'about' }, `Quiet for ${lasting(look.quiet[a.id])}. ${a.about}`)), power(house, a, after))))];
}

function yours(programs) {
  const list = programs.filter((p) => TIPS[p.name] && p.memory > 1024 ** 3).slice(0, 5);
  if (!list.length) return null;
  return [el('h3', {}, 'Only you can free these'), el('ul', { class: 'panel' }, list.map((p) => el('li', { class: 'option' }, el('div', {}, el('b', {}, TIPS[p.name][0]), el('p', { class: 'about' }, TIPS[p.name][1])), el('strong', {}, size(p.memory)))))];
}

function heavy(house) {
  const list = house.apps.filter((a) => a.needs && a.status && !isOn(a));
  if (!list.length) return null;
  return el('section', { class: 'group' }, el('h2', {}, 'Room for heavy apps'), el('ul', { class: 'panel' }, list.map((a) => {
    const problem = tooBig(house, a);
    return el('li', { class: `option ${problem ? 'bad' : 'good'}` }, el('div', {}, el('b', {}, `${a.name} on the ${house.computers.find((c) => c.id === a.machine).name}`),
      el('p', { class: 'about' }, problem || `It needs about ${a.needs.memory} GB and there is room.`)), el('span', { class: 'state' }, el('b', {}, problem ? 'No room now' : 'Fits')));
  })));
}

export function drawMemory(house, data, after) {
  return [
    el('div', { class: 'two' }, house.computers.map((computer) => {
      const look = data[computer.id];
      const known = computer.reachable && computer.machine && look;
      return el('section', {}, el('header', { class: 'computer' }, el('h2', {}, computer.name)),
        known ? [room(computer), safe(house, computer, look, after), quietApps(house, computer, look, after), yours(look.programs)]
          : el('p', { class: 'empty' }, computer.error || 'Still checking.'));
    })),
    heavy(house),
    el('p', { class: 'about indent' }, 'The hub never moves or stops running work to make room. An app that needs more memory than there is does not start by itself until there is room.'),
  ];
}
