'use strict';

const PanelAPI = {
  async get(path) {
    const r = await fetch(path);
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || r.statusText);
    return body;
  },
  async send(method, path, payload) {
    const r = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || r.statusText);
    return body;
  },
  jobs: () => PanelAPI.get('/api/jobs'),
  schema: (id) => PanelAPI.get(`/api/jobs/${id}/schema`),
  config: (id) => PanelAPI.get(`/api/jobs/${id}/config`),
  saveConfig: (id, values) => PanelAPI.send('PUT', `/api/jobs/${id}/config`, values),
  schedule: (id) => PanelAPI.get(`/api/jobs/${id}/schedule`),
  previewSchedule: (id, model) => PanelAPI.send('POST', `/api/jobs/${id}/schedule/preview`, model),
  saveSchedule: (id, model) => PanelAPI.send('PUT', `/api/jobs/${id}/schedule`, model),
  action: (id, action) => PanelAPI.send('POST', `/api/jobs/${id}/action`, { action }),
  logs: (id, lines = 200) => PanelAPI.get(`/api/jobs/${id}/log?lines=${lines}`),
  outputs: (id, n = 6) => PanelAPI.get(`/api/jobs/${id}/outputs?n=${n}`),
  previewPrompt: (id, values) => PanelAPI.send('POST', `/api/jobs/${id}/preview`, values),
};

const state = { jobs: [], current: null, tab: 'activity', stream: null };

const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid) node.append(kid.nodeType ? kid : document.createTextNode(kid));
  }
  return node;
};

// Native replaceChildren inserts the literal text "null"/"undefined" for any
// falsy argument instead of skipping it, unlike el()'s own kid handling
// above. Route every replaceChildren call through this so a falsy entry
// (e.g. an optional card that a job doesn't have) is dropped, not rendered.
function setChildren(node, ...children) {
  node.replaceChildren(...children.filter(Boolean));
}

let toastTimer = null;
function toast(message, kind = 'ok') {
  const box = document.getElementById('toast');
  box.textContent = message;
  box.className = kind;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, kind === 'err' ? 9000 : 4000);
}

function dotClass(status) {
  if (!status.loaded) return 'dot down';
  if (status.last_exit) return 'dot error';
  return 'dot up';
}

// GET /api/jobs is polled every 10s and also called ad hoc (job select,
// after an action). Two requests can resolve out of order, so a request
// counter is used to drop any response that isn't the most recent one
// issued — otherwise a slow, superseded response could overwrite the rail
// with stale data after a newer one already rendered.
let jobsRequestId = 0;

async function refreshJobs() {
  const requestId = ++jobsRequestId;
  const { jobs } = await PanelAPI.jobs();
  if (requestId !== jobsRequestId) return; // superseded by a newer refresh
  state.jobs = jobs;
  const list = document.getElementById('job-list');
  setChildren(list, ...jobs.map((job) => {
    const active = job.id === state.current?.id;
    return el('li', {
      class: active ? 'active' : '',
      tabindex: '0',
      role: 'button',
      'aria-current': active ? 'true' : null,
      onclick: () => selectJob(job.id),
      onkeydown: (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
          ev.preventDefault();
          selectJob(job.id);
        }
      },
    },
      el('span', { class: dotClass(job.status) }),
      el('span', { class: 'job-name', text: job.title }),
    );
  }));
  if (state.current) {
    state.current = jobs.find((j) => j.id === state.current.id) || state.current;
  }
}

function job() { return state.current; }

async function selectJob(id) {
  state.current = state.jobs.find((j) => j.id === id);
  document.getElementById('job-title').textContent = state.current.title;
  document.getElementById('tabs').hidden = false;
  for (const button of document.querySelectorAll('#tabs button')) {
    const usable = button.dataset.tab === 'activity'
      || (button.dataset.tab === 'schedule' ? state.current.schedule_editable : state.current.editable);
    button.disabled = !usable;
    button.style.display = usable ? '' : 'none';
  }
  await refreshJobs();
  await showTab(state.current.editable ? 'prompt' : 'activity');
}

async function showTab(name) {
  state.tab = name;
  for (const button of document.querySelectorAll('#tabs button')) {
    button.classList.toggle('active', button.dataset.tab === name);
  }
  for (const section of document.querySelectorAll('.tab')) section.hidden = true;
  const target = document.getElementById(`panel-${name}`);
  target.hidden = false;
  setChildren(target, el('p', { class: 'help', text: 'Loading…' }));
  try {
    if (name === 'activity') await renderActivity(target);
    else if (name === 'prompt') await renderFields(target, 'prompt');
    else if (name === 'settings') await renderFields(target, 'settings');
    else if (name === 'schedule') await renderSchedule(target);
  } catch (e) {
    setChildren(target, el('p', { class: 'warn', text: e.message }));
  }
}

async function renderActivity(root) {
  const current = job();
  const [logs, outputs] = await Promise.all([
    PanelAPI.logs(current.id),
    current.has_outputs ? PanelAPI.outputs(current.id) : Promise.resolve({ outputs: [] }),
  ]);
  const status = current.status;

  const controls = el('div', { class: 'card' },
    el('h3', { text: 'Control' }),
    el('div', { class: 'status-line' },
      el('span', { text: `label ${current.label}` }),
      el('span', { text: `loaded ${status.loaded}` }),
      el('span', { text: `pid ${status.pid ?? '-'}` }),
      el('span', { text: `last exit ${status.last_exit ?? '-'}` }),
    ),
    ...['run', 'start', 'stop', 'reload'].map((action) => el('button', {
      class: `action${action === 'run' ? ' primary' : ''}${action === 'stop' ? ' danger' : ''}`,
      onclick: async (ev) => {
        ev.target.disabled = true;
        try {
          await PanelAPI.action(current.id, action);
          toast(`${action} sent to ${current.title}`);
          await refreshJobs();
          await showTab('activity');
        } catch (e) {
          toast(e.message, 'err');
          ev.target.disabled = false;
        }
      },
      text: action,
    })),
  );

  const logCards = logs.files.map((file) => el('div', { class: 'card' },
    el('h3', { text: file.name }),
    el('pre', { class: 'log', text: file.text || '(empty)' }),
  ));

  const thumbs = outputs.outputs.length
    ? el('div', { class: 'card' },
        el('h3', { text: 'Recent output' }),
        el('div', { class: 'thumbs' }, outputs.outputs.map((o) => el('img', {
          src: `/api/jobs/${current.id}/outputs/${encodeURIComponent(o.name)}`,
          alt: o.name, title: o.name, loading: 'lazy',
        }))))
    : null;

  setChildren(root, controls, thumbs, ...logCards);
}

document.addEventListener('DOMContentLoaded', async () => {
  for (const button of document.querySelectorAll('#tabs button')) {
    button.addEventListener('click', () => showTab(button.dataset.tab));
  }
  await refreshJobs();
  setInterval(refreshJobs, 10000);
});
