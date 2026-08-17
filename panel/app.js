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

const state = { jobs: [], current: null, tab: 'activity' };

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
function toast(message, kind = 'ok', { sticky = false } = {}) {
  const box = document.getElementById('toast');
  box.textContent = message;
  box.className = kind;
  box.hidden = false;
  clearTimeout(toastTimer);
  // sticky: caller (currently only the UNLOADED schedule failure) wants this
  // to stay up until the next toast() call replaces it, not the usual
  // auto-hide -- a closed tab must not be the only way this is ever seen,
  // and the server has already printed the same message to stderr for that.
  if (sticky) return;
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

// --- schema-driven forms -----------------------------------------------------
// Adding a knob to a job is a schema edit plus a CFG.get in the driver. Nothing
// below names a specific field.

const PROMPT_TYPES = new Set(['template']);

// Field types whose fieldInput() output contains more than one focusable or
// labelable control: multiselect builds one <label> per checkbox (so an outer
// <label> would nest <label> inside <label> -- invalid HTML); list[str]
// builds a text input plus a remove button per row, plus an add button (so an
// outer <label> would own several controls at once, with undefined
// click-to-focus target). Either way a click meant for one control can land
// on the wrong one. Those field types get a plain <div class="field">
// wrapper instead, styled the same as <label> in style.css -- each of their
// own inner controls keeps an accessible name some other way (list[str]'s
// row inputs get an explicit aria-label; multiselect's checkboxes keep their
// own per-option <label>). Every other field type keeps the single <label>
// wrapping its single control.
const OWN_LABEL_TYPES = new Set(['multiselect', 'list[str]']);

function fieldInput(field, value) {
  const current = value === undefined ? field.default : value;

  if (field.type === 'template' || field.type === 'text') {
    return el('textarea', { rows: field.rows || 8 }, String(current ?? ''));
  }
  if (field.type === 'int' || field.type === 'float') {
    return el('input', {
      type: 'number', value: current ?? '',
      min: field.min ?? false, max: field.max ?? false,
      step: field.step || (field.type === 'float' ? '0.01' : '1'),
    });
  }
  if (field.type === 'bool') {
    return el('input', { type: 'checkbox', ...(current ? { checked: 'checked' } : {}) });
  }
  if (field.type === 'multiselect') {
    return el('div', { class: 'list-rows' }, field.options.map((option) => el('label', {},
      el('input', {
        type: 'checkbox', 'data-option': option,
        ...((current || []).includes(option) ? { checked: 'checked' } : {}),
      }),
      ` ${option}`,
    )));
  }
  if (field.type === 'list[str]') {
    // No owning <label> here (see OWN_LABEL_TYPES), so each row's input needs
    // its own accessible name instead of inheriting one from a wrapper.
    const rowName = field.label || field.key;
    const rows = el('div', { class: 'list-rows' });
    const addRow = (text) => rows.append(el('div', { class: 'list-row' },
      el('input', { type: 'text', value: text, 'aria-label': rowName }),
      el('button', {
        class: 'action', text: '−',
        onclick: (ev) => { ev.preventDefault(); ev.target.closest('.list-row').remove(); },
      }),
    ));
    (current || []).forEach(addRow);
    return el('div', {}, rows, el('button', {
      class: 'action', text: '+ add',
      onclick: (ev) => { ev.preventDefault(); addRow(''); },
    }));
  }
  return el('input', { type: 'text', value: current ?? '' });
}

// Structural equality for the two shapes a field value takes: a scalar, or a
// list of strings (list[str], multiselect). `collect()` below uses this to
// decide whether a field belongs in the saved config at all -- see its
// comment for why that matters.
function sameAsDefault(value, def) {
  if (Array.isArray(value) || Array.isArray(def)) {
    const a = Array.isArray(value) ? value : [];
    const b = Array.isArray(def) ? def : [];
    return a.length === b.length && a.every((v, i) => v === b[i]);
  }
  return value === def;
}

function readInput(field, wrapper) {
  if (field.type === 'template' || field.type === 'text') {
    return wrapper.querySelector('textarea').value;
  }
  if (field.type === 'int') {
    // Number(), not parseInt(): parseInt truncates "100.5" to 100 with no
    // trace a decimal was ever typed. This panel must never silently change
    // what was typed -- Number() keeps the decimal so jobcfg._check_field
    // rejects it by name ("expected a whole number") instead. An emptied
    // input stays "" -> Number("") is 0, NOT NaN, so that case is guarded
    // explicitly to keep the previous NaN -> JSON null -> clean backend
    // rejection behaviour for a blanked-out field.
    const raw = wrapper.querySelector('input').value;
    return raw === '' ? NaN : Number(raw);
  }
  if (field.type === 'float') return parseFloat(wrapper.querySelector('input').value);
  if (field.type === 'bool') return wrapper.querySelector('input').checked;
  if (field.type === 'multiselect') {
    return [...wrapper.querySelectorAll('input[data-option]')]
      .filter((box) => box.checked).map((box) => box.dataset.option);
  }
  if (field.type === 'list[str]') {
    return [...wrapper.querySelectorAll('.list-row input')]
      .map((input) => input.value.trim()).filter(Boolean);
  }
  return wrapper.querySelector('input').value;
}

async function renderFields(root, group) {
  const current = job();
  const [schema, config] = await Promise.all([
    PanelAPI.schema(current.id), PanelAPI.config(current.id),
  ]);
  const wanted = schema.fields.filter((f) =>
    group === 'prompt'
      ? PROMPT_TYPES.has(f.type) || f.type === 'list[str]'
      : !(PROMPT_TYPES.has(f.type) || f.type === 'list[str]'));

  const wrappers = new Map();
  const card = el('div', { class: 'card' }, el('h3', { text: group }));
  for (const field of wanted) {
    const input = fieldInput(field, config.values[field.key]);
    const heading = [
      el('span', { class: 'name', text: field.label || field.key }),
      field.help ? el('span', { class: 'help', text: field.help }) : null,
    ];
    // See OWN_LABEL_TYPES above: a field whose input holds more than one
    // focusable control must not be wrapped in a <label> itself.
    const wrapper = OWN_LABEL_TYPES.has(field.type)
      ? el('div', { class: 'field' }, ...heading, input)
      : el('label', {}, ...heading, input);
    wrappers.set(field.key, wrapper);
    card.append(wrapper);
  }

  const collect = () => {
    // Only non-default keys get PUT -- jobcfg's config.json is deliberately
    // sparse (see docs/superpowers/specs/2026-08-17-comfyui-job-panel-design.md,
    // "Schema and config"): a field left at its schema default is dropped
    // rather than written back verbatim, so it keeps tracking that default
    // (e.g. a later width/height/steps change in the workflow template JSON)
    // instead of silently pinning whatever value happened to be on screen at
    // save time.
    const values = { ...config.values };
    for (const field of wanted) {
      const value = readInput(field, wrappers.get(field.key));
      if (sameAsDefault(value, field.default)) delete values[field.key];
      else values[field.key] = value;
    }
    return values;
  };

  const save = el('button', {
    class: 'action primary', text: 'Save',
    onclick: async (ev) => {
      ev.target.disabled = true;
      try {
        await PanelAPI.saveConfig(current.id, collect());
        toast('Saved. Takes effect on the next scheduled run.');
      } catch (e) {
        toast(e.message, 'err');
      }
      ev.target.disabled = false;
    },
  });

  const buttons = el('div', {}, save);
  const output = el('pre', { class: 'log', hidden: 'hidden' });

  if (group === 'prompt') {
    buttons.append(el('button', {
      class: 'action', text: 'Preview prompt',
      onclick: async (ev) => {
        ev.target.disabled = true;
        output.hidden = false;
        output.textContent = 'Asking gemma… (a busy render queue can delay this)';
        try {
          const result = await PanelAPI.previewPrompt(current.id, collect());
          output.textContent = result.parsed
            ? JSON.stringify(result.parsed, null, 2)
            : result.text;
        } catch (e) {
          output.textContent = e.message;
        }
        ev.target.disabled = false;
      },
    }));
  }

  root.replaceChildren(card, buttons, output);
}

// --- schedule ----------------------------------------------------------------

const MODES = [
  { id: 'interval', label: 'Every N minutes' },
  { id: 'daily_at', label: 'Daily at a time' },
  { id: 'hourly_at', label: 'Hourly at a minute' },
  { id: 'times', label: 'Specific times' },
  { id: 'watch', label: 'On file change' },
];

function scheduleForm(model, onChange) {
  const wrap = el('div', {});
  const rebuild = (mode) => {
    const fields = el('div', {});
    const value = (id, fallback) => (model.mode === mode ? (model[id] ?? fallback) : fallback);

    if (mode === 'interval') {
      fields.append(el('label', {}, el('span', { class: 'name', text: 'Minutes' }),
        el('input', { type: 'number', min: '1', id: 'sched-minutes',
          value: Math.round(value('seconds', 3600) / 60) })));
    } else if (mode === 'daily_at') {
      fields.append(el('label', {}, el('span', { class: 'name', text: 'Time' }),
        el('input', { type: 'time', id: 'sched-time', value: value('time', '09:00') })));
    } else if (mode === 'hourly_at') {
      const pause = model.mode === 'hourly_at' ? model.pause : null;
      fields.append(
        el('label', {}, el('span', { class: 'name', text: 'Minute past the hour' }),
          el('input', { type: 'number', min: '0', max: '59', id: 'sched-minute',
            value: value('minute', 0) })),
        el('label', {},
          el('input', { type: 'checkbox', id: 'sched-pause-on',
            ...(pause ? { checked: 'checked' } : {}) }),
          ' Pause for part of the day'),
        el('label', {}, el('span', { class: 'name', text: 'Pause from' }),
          el('input', { type: 'time', id: 'sched-pause-from', value: pause?.from || '20:00' })),
        el('label', {}, el('span', { class: 'name', text: 'Pause until' }),
          el('input', { type: 'time', id: 'sched-pause-to', value: pause?.to || '01:30' })),
        el('p', { class: 'help', text:
          'The window is half-open: a run exactly at the "until" time still happens.' }),
      );
    } else if (mode === 'times') {
      const times = (model.mode === 'times' ? model.times : ['09:00']);
      const rows = el('div', { class: 'list-rows', id: 'sched-times' });
      const addRow = (t) => rows.append(el('div', { class: 'list-row' },
        el('input', { type: 'time', value: t }),
        el('button', { class: 'action', text: '−',
          onclick: (ev) => { ev.preventDefault(); ev.target.closest('.list-row').remove(); } })));
      times.forEach(addRow);
      fields.append(rows, el('button', { class: 'action', text: '+ add time',
        onclick: (ev) => { ev.preventDefault(); addRow('09:00'); } }));
    } else if (mode === 'watch') {
      const paths = (model.mode === 'watch' ? model.paths : ['']);
      const rows = el('div', { class: 'list-rows', id: 'sched-paths' });
      paths.forEach((p) => rows.append(el('div', { class: 'list-row' },
        el('input', { type: 'text', value: p }))));
      fields.append(rows);
    }

    wrap.replaceChildren(
      el('label', {}, el('span', { class: 'name', text: 'Mode' }),
        el('select', { id: 'sched-mode',
          onchange: (ev) => { rebuild(ev.target.value); onChange(); } },
          MODES.map((m) => el('option', {
            value: m.id, ...(m.id === mode ? { selected: 'selected' } : {}),
          }, m.label)))),
      fields,
    );
  };
  rebuild(MODES.some((m) => m.id === model.mode) ? model.mode : 'daily_at');
  // Registered once, here, rather than at the end of every rebuild(): 'input'
  // is delegated on `wrap` itself (which rebuild() never replaces, only its
  // children), so one registration keeps catching every field's input across
  // every future mode switch. Re-registering inside rebuild on every switch
  // measurably doubled the resulting schedule/preview calls per switch.
  wrap.addEventListener('input', onChange);
  return wrap;
}

function readSchedule() {
  const mode = document.getElementById('sched-mode').value;
  if (mode === 'interval') {
    return { mode, seconds: parseInt(document.getElementById('sched-minutes').value, 10) * 60 };
  }
  if (mode === 'daily_at') {
    return { mode, time: document.getElementById('sched-time').value };
  }
  if (mode === 'hourly_at') {
    const on = document.getElementById('sched-pause-on').checked;
    return {
      mode,
      minute: parseInt(document.getElementById('sched-minute').value, 10),
      pause: on ? {
        from: document.getElementById('sched-pause-from').value,
        to: document.getElementById('sched-pause-to').value,
      } : null,
    };
  }
  if (mode === 'times') {
    return { mode, times: [...document.querySelectorAll('#sched-times input')].map((i) => i.value) };
  }
  return {
    mode: 'watch',
    paths: [...document.querySelectorAll('#sched-paths input')].map((i) => i.value.trim()).filter(Boolean),
  };
}

async function renderSchedule(root) {
  const current = job();
  const info = await PanelAPI.schedule(current.id);

  if (!info.editable) {
    root.replaceChildren(el('div', { class: 'card' },
      el('h3', { text: 'Schedule' }),
      el('p', { class: 'warn', text:
        `This schedule is not editable from the panel (mode: ${info.schedule.mode}).` }),
      el('pre', { class: 'log', text: info.schedule.raw || info.preview || '' })));
    return;
  }

  const preview = el('pre', { class: 'log', text: info.preview });
  const refreshPreview = async () => {
    try {
      const result = await PanelAPI.previewSchedule(current.id, readSchedule());
      preview.textContent = result.preview;
      preview.classList.remove('warn');
    } catch (e) {
      preview.textContent = e.message;
      preview.classList.add('warn');
    }
  };

  const form = scheduleForm(info.schedule, refreshPreview);

  const save = el('button', {
    class: 'action primary', text: 'Save and reload job',
    onclick: async (ev) => {
      const model = readSchedule();
      if (!window.confirm(
        `Rewrite ${current.label}.plist and reload the job?\n\n` +
        `The previous plist is backed up first, and restored if launchctl ` +
        `rejects the new one.`)) return;
      ev.target.disabled = true;
      try {
        await PanelAPI.saveSchedule(current.id, model);
        toast('Schedule applied and job reloaded.');
        await refreshJobs();
        await showTab('schedule');
      } catch (e) {
        // An "UNLOADED:"-prefixed message means panel_server.py's rollback
        // AND its retry both failed -- the job is now stopped. That must not
        // vanish with the ordinary 9s auto-hide; the server has already
        // printed the same message to logs/panel.err.log (see put_schedule).
        toast(e.message, 'err', { sticky: e.message.startsWith('UNLOADED:') });
        ev.target.disabled = false;
      }
    },
  });

  root.replaceChildren(
    el('div', { class: 'card' }, el('h3', { text: 'Schedule' }), form),
    el('div', { class: 'card' }, el('h3', { text: 'Generated plist' }), preview),
    save,
  );
}
