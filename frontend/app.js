'use strict';

/* PulmoAI single-page frontend. No build step and no inline scripts or styles,
   so the strict Content-Security-Policy stays in force. */

const state = {
  user: null,
  csrf: null,
  models: [],
  threshold: 0.6,
  maxUploadMb: 10,
};

const CLASS_ORDER = ['normal', 'benign', 'malignant'];
const CLASS_LABEL = { normal: 'Normal', benign: 'Benign', malignant: 'Malignant' };
const SEX_LABEL = { female: 'Female', male: 'Male', other: 'Other', not_recorded: 'Not recorded' };

/* ------------------------------------------------------------------ helpers */
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (value === true) node.setAttribute(key, '');
      else node.setAttribute(key, String(value));
    }
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function fmtPct(value) {
  if (typeof value !== 'number' || !isFinite(value)) return '—';
  return (value * 100).toFixed(1) + '%';
}

function fmtMaybePct(value) {
  if (value === null || value === undefined) return '—';
  return fmtPct(Number(value));
}

function fmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  return (n / (1024 * 1024)).toFixed(2) + ' MB';
}

function fmtDate(iso) {
  const date = new Date(iso);
  if (isNaN(date.getTime())) return '—';
  return date.toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = {};
  if (method !== 'GET') headers['X-CSRF-Token'] = state.csrf || '';
  let body;
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.json);
  } else if (options.form !== undefined) {
    body = options.form;
  }
  return fetch(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store' })
    .then(async (res) => {
      let data = null;
      try { data = await res.json(); } catch (_) { data = null; }
      if (!res.ok) {
        if (res.status === 401 && path !== '/api/auth/login') onSignedOut();
        let message = `The request failed (${res.status}).`;
        if (data && typeof data.detail === 'string') {
          message = data.detail;
        } else if (data && Array.isArray(data.detail) && data.detail.length) {
          message = data.detail.map((item) => item.msg || 'Invalid value.').join(' ');
        }
        const err = new Error(message);
        err.status = res.status;
        throw err;
      }
      return data;
    })
    .catch((err) => {
      if (err && err.status) throw err;
      const network = new Error('Cannot reach the server. Check that it is running and try again.');
      throw network;
    });
}

let toastTimer = null;
function toast(message, kind) {
  const node = document.getElementById('toast');
  node.textContent = message;
  node.className = 'toast' + (kind === 'error' ? ' toast-error' : '');
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 4000);
}

let activePreviewUrl = null;
function releasePreview() {
  if (activePreviewUrl) {
    URL.revokeObjectURL(activePreviewUrl);
    activePreviewUrl = null;
  }
}

function setActive(name) {
  document.querySelectorAll('[data-route-link]').forEach((link) => {
    if (link.dataset.routeLink === name) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
}

function setView(nodes) {
  const view = document.getElementById('view');
  view.replaceChildren(...nodes.flat(Infinity).filter(Boolean));
  view.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

function showLogin() {
  releasePreview();
  document.getElementById('app-shell').hidden = true;
  document.getElementById('login-screen').hidden = false;
  document.title = 'Sign in · PulmoAI';
  const signupForm = document.getElementById('signup-form');
  const loginForm = document.getElementById('login-form');
  if (signupForm) signupForm.hidden = true;
  if (loginForm) loginForm.hidden = false;
  const username = document.getElementById('login-username');
  if (username) username.focus();
}

function showApp() {
  document.getElementById('login-screen').hidden = true;
  document.getElementById('app-shell').hidden = false;
  const chip = document.getElementById('user-chip');
  chip.replaceChildren(
    el('strong', { text: state.user.display_name }),
    el('span', { class: 'muted', text: ` · ${state.user.role}` }),
  );
}

function onSignedOut() {
  if (!state.user) return;
  state.user = null;
  state.csrf = null;
  showLogin();
}

/* ------------------------------------------------------------------ router */
async function route() {
  if (!state.user) return;
  const hash = location.hash.replace(/^#\/?/, '');
  const parts = hash.split('/');
  const name = parts[0] || 'overview';
  try {
    if (name === 'result' && parts[1]) {
      setActive('records');
      await renderResult(decodeURIComponent(parts[1]));
      return;
    }
    if (name === 'new') {
      setActive('new');
      setView([el('p', { class: 'loading', text: 'Loading…' })]);
      await renderNew();
      return;
    }
    if (name === 'records') {
      setActive('records');
      setView([el('p', { class: 'loading', text: 'Loading…' })]);
      await renderRecords();
      return;
    }
    if (name === 'performance') {
      setActive('performance');
      setView([el('p', { class: 'loading', text: 'Loading…' })]);
      await renderPerformance();
      return;
    }
    if (name === 'audit') {
      setActive('audit');
      setView([el('p', { class: 'loading', text: 'Loading…' })]);
      await renderAudit();
      return;
    }
    setActive('overview');
    setView([el('p', { class: 'loading', text: 'Loading…' })]);
    await renderOverview();
  } catch (err) {
    if (!state.user) return;
    setView([
      el('div', { class: 'card empty-state' },
        el('h2', { text: 'This page could not be loaded' }),
        el('p', { class: 'muted', text: (err && err.message) || 'Try again.' }),
        el('a', { class: 'btn btn-primary', href: '#/overview', text: 'Back to overview' }),
      ),
    ]);
  }
}

/* ------------------------------------------------------------------ overview */
function renderDatasetGrid(dataset) {
  const counts = dataset.counts || {};
  return el('div', { class: 'dataset-grid' },
    CLASS_ORDER.map((name) => el('div', { class: 'dataset-item' },
      el('span', { class: `badge badge-${name}`, text: CLASS_LABEL[name] }),
      el('span', { class: 'dataset-count', text: String(counts[name] ?? 0) }),
      el('span', { class: 'muted small', text: 'slices' }),
    )),
    el('div', { class: 'dataset-item' },
      el('span', { class: 'stat-label', text: 'Total' }),
      el('span', { class: 'dataset-count', text: String(dataset.total ?? 0) }),
      el('span', { class: 'muted small', text: 'slices' }),
    ),
  );
}

async function renderOverview() {
  document.title = 'Overview · PulmoAI';
  const data = await api('/api/dashboard');
  state.models = data.models || [];
  state.threshold = data.threshold;
  const stats = data.stats || {};
  const evaluation = data.evaluation || { runs: [], mean: {}, std: {} };
  const dataset = data.dataset || { counts: {}, total: 0 };

  const statCard = (label, value, hint) => el('div', { class: 'stat-card' },
    el('span', { class: 'stat-label', text: label }),
    el('span', { class: 'stat-value', text: String(value) }),
    hint ? el('span', { class: 'stat-hint', text: hint }) : null,
  );

  const statsGrid = el('div', { class: 'stats-grid' },
    statCard('Total analyses', stats.total ?? 0),
    statCard('Last 7 days', stats.last_7_days ?? 0),
    statCard('Malignant', stats.malignant ?? 0, 'predicted class'),
    statCard('Benign', stats.benign ?? 0, 'predicted class'),
    statCard('Normal', stats.normal ?? 0, 'predicted class'),
    statCard('Low confidence', stats.low_confidence ?? 0, `below ${Math.round(state.threshold * 100)}%`),
  );

  const recent = data.recent || [];
  const recentBody = recent.length
    ? el('div', { class: 'table-wrap' }, el('table', { class: 'table' },
      el('thead', null, el('tr', null,
        el('th', { text: 'Accession' }),
        el('th', { text: 'Patient ref' }),
        el('th', { text: 'Result' }),
        el('th', { text: 'Confidence' }),
        el('th', { text: 'Model' }),
        el('th', { text: 'Date' }),
      )),
      el('tbody', null, recent.map((item) => el('tr', null,
        el('td', null, el('a', { href: `#/result/${item.id}`, text: item.accession })),
        el('td', { text: item.patient_ref }),
        el('td', null, el('span', { class: `badge badge-${item.label}`, text: CLASS_LABEL[item.label] || item.label })),
        el('td', null, fmtPct(item.confidence), item.low_confidence ? el('span', { class: 'flag-low', text: 'low' }) : null),
        el('td', { text: item.model_key }),
        el('td', { text: fmtDate(item.created_at) }),
      ))),
    ))
    : el('p', { class: 'muted', text: 'No analyses yet. Run your first analysis to see it here.' });

  const metricRow = (label, key) => {
    const mean = evaluation.mean[key];
    const std = evaluation.std[key];
    return el('div', { class: 'mini-metric' },
      el('span', { class: 'mini-label', text: label }),
      el('span', { class: 'mini-value', text: mean === undefined ? '—' : `${fmtPct(mean)}${std !== undefined ? ` ± ${fmtPct(std)}` : ''}` }),
    );
  };

  const runCount = evaluation.runs.length;
  const snapshot = el('div', { class: 'mini-metrics' },
    metricRow('Accuracy', 'accuracy'),
    metricRow('Macro F1', 'macro_f1'),
    metricRow('Macro ROC-AUC', 'macro_roc_auc'),
    metricRow('Malignant recall', 'malignant_recall'),
  );

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('h1', { text: 'Overview' }),
        el('p', { class: 'muted', text: `Welcome back, ${state.user.display_name}. Review recent activity or start a new analysis.` }),
      ),
      el('a', { class: 'btn btn-primary', href: '#/new', text: 'New analysis' }),
    ),
    statsGrid,
    el('div', { class: 'grid-2' },
      el('section', { class: 'card' },
        el('h2', { text: 'Recent analyses' }),
        recentBody,
      ),
      el('div', { class: 'stack' },
        el('section', { class: 'card' },
          el('h2', { text: 'Validation snapshot' }),
          snapshot,
          el('p', { class: 'muted small', text: `${runCount} run${runCount === 1 ? '' : 's'} on the held-out test split. Open Model performance for full details.` }),
        ),
        el('section', { class: 'card' },
          el('h2', { text: 'Dataset' }),
          renderDatasetGrid(dataset),
          el('p', { class: 'muted small', text: `Source: ${dataset.source || 'not found'}${dataset.patients ? ` · ${dataset.patients} patients` : ''}` }),
        ),
      ),
    ),
  ]);
}

/* ------------------------------------------------------------------ new analysis */
async function renderNew() {
  document.title = 'New analysis · PulmoAI';
  const meta = await api('/api/models');
  state.models = meta.models || [];
  state.threshold = meta.threshold;
  state.maxUploadMb = meta.max_upload_mb || 10;

  const patientRef = el('input', {
    id: 'patient-ref', name: 'patient_ref', type: 'text', required: true,
    minlength: '2', maxlength: '32', pattern: '[A-Za-z0-9][A-Za-z0-9._\\-]{1,31}',
    autocomplete: 'off', placeholder: 'PT-0001',
  });
  const age = el('input', { id: 'age', name: 'age', type: 'number', required: true, min: '0', max: '120', inputmode: 'numeric' });
  const sex = el('select', { id: 'sex', name: 'sex', required: true },
    el('option', { value: 'female', text: 'Female' }),
    el('option', { value: 'male', text: 'Male' }),
    el('option', { value: 'other', text: 'Other' }),
    el('option', { value: 'not_recorded', text: 'Not recorded' }),
  );
  const referring = el('input', { id: 'referring-clinician', name: 'referring_clinician', type: 'text', maxlength: '80', autocomplete: 'off' });
  const indication = el('textarea', { id: 'clinical-indication', name: 'clinical_indication', maxlength: '300', rows: '3' });

  const modelKey = el('select', { id: 'model-key', name: 'model_key', required: true },
    state.models.map((model) => el('option', { value: model.key, text: `${model.display_name} (${model.size_mb} MB)`, selected: model.is_default })),
  );
  if (!state.models.length) {
    modelKey.append(el('option', { value: '', text: 'No models available' }));
  }

  const defaultFileHint = `Only axial chest CT slices, JPG or PNG, up to ${state.maxUploadMb} MB.`;
  const fileInput = el('input', { id: 'image', name: 'image', type: 'file', accept: 'image/jpeg,image/png', required: true, 'aria-label': 'CT slice image' });
  const fileInfo = el('p', { class: 'hint', text: defaultFileHint });
  const preview = el('img', { class: 'upload-preview', alt: 'Preview of the selected CT slice', hidden: true });
  const dropzone = el('div', { class: 'dropzone' },
    fileInput,
    el('span', { class: 'dropzone-title', text: 'Choose a CT slice image' }),
    el('span', { class: 'dropzone-sub', text: 'Click the box or drop a JPG or PNG file here' }),
  );

  const attestation = el('input', { id: 'attestation', name: 'attestation', type: 'checkbox', required: true });
  const errorBox = el('p', { class: 'form-error', role: 'alert', hidden: true });
  const submitBtn = el('button', { class: 'btn btn-primary', type: 'submit', text: 'Run analysis' });

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
  }
  function hideError() {
    errorBox.textContent = '';
    errorBox.hidden = true;
  }

  function handleFile() {
    hideError();
    const file = fileInput.files && fileInput.files[0];
    releasePreview();
    if (!file) {
      preview.hidden = true;
      preview.removeAttribute('src');
      fileInfo.textContent = defaultFileHint;
      return;
    }
    const okType = ['image/jpeg', 'image/png'].includes(file.type) || /\.(jpe?g|png)$/i.test(file.name);
    if (!okType) {
      fileInput.value = '';
      preview.hidden = true;
      fileInfo.textContent = defaultFileHint;
      showError('Only JPG and PNG images are accepted.');
      return;
    }
    if (file.size > state.maxUploadMb * 1024 * 1024) {
      fileInput.value = '';
      preview.hidden = true;
      fileInfo.textContent = defaultFileHint;
      showError(`The image is larger than the ${state.maxUploadMb} MB limit.`);
      return;
    }
    activePreviewUrl = URL.createObjectURL(file);
    preview.src = activePreviewUrl;
    preview.hidden = false;
    fileInfo.textContent = `${file.name} · ${fmtBytes(file.size)}`;
  }

  fileInput.addEventListener('change', handleFile);
  dropzone.addEventListener('dragover', (ev) => { ev.preventDefault(); dropzone.classList.add('drag'); });
  dropzone.addEventListener('dragleave', () => { dropzone.classList.remove('drag'); });
  dropzone.addEventListener('drop', (ev) => {
    ev.preventDefault();
    dropzone.classList.remove('drag');
    if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length) {
      fileInput.files = ev.dataTransfer.files;
      handleFile();
    }
  });

  const form = el('form', { id: 'analysis-form', novalidate: false },
    errorBox,
    el('div', { class: 'form-grid' },
      el('div', { class: 'field' },
        el('label', { for: 'patient-ref', text: 'Patient reference' }),
        patientRef,
        el('p', { class: 'hint', text: 'Pseudonymous code only, for example PT-0001. Do not enter a name or medical record number.' }),
      ),
      el('div', { class: 'field' },
        el('label', { for: 'age', text: 'Age (years)' }),
        age,
      ),
      el('div', { class: 'field' },
        el('label', { for: 'sex', text: 'Sex' }),
        sex,
      ),
      el('div', { class: 'field' },
        el('label', { for: 'referring-clinician', text: 'Referring clinician (optional)' }),
        referring,
      ),
      el('div', { class: 'field span-2' },
        el('label', { for: 'clinical-indication', text: 'Clinical indication (optional)' }),
        indication,
      ),
      el('div', { class: 'field span-2' },
        el('label', { for: 'model-key', text: 'Model' }),
        modelKey,
      ),
      el('div', { class: 'field span-2' },
        el('label', { for: 'image', text: 'CT slice image' }),
        dropzone,
        fileInfo,
        preview,
      ),
    ),
    el('label', { class: 'attest', for: 'attestation' },
      attestation,
      el('span', { text: 'I confirm that this image is for research or education use, the patient reference is pseudonymous, and this output will not be used for diagnosis or treatment.' }),
    ),
    el('div', { class: 'form-actions' },
      submitBtn,
      el('a', { class: 'btn btn-secondary', href: '#/overview', text: 'Cancel' }),
    ),
  );

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    hideError();
    if (!state.models.length) {
      showError('No trained model is available. Add a model file to the models folder and restart the server.');
      return;
    }
    if (!form.reportValidity()) return;
    const file = fileInput.files && fileInput.files[0];
    if (!file) {
      showError('Choose a CT slice image (JPG or PNG).');
      return;
    }
    const body = new FormData();
    body.append('patient_ref', patientRef.value.trim());
    body.append('age', age.value);
    body.append('sex', sex.value);
    body.append('referring_clinician', referring.value.trim());
    body.append('clinical_indication', indication.value.trim());
    body.append('model_key', modelKey.value);
    body.append('attestation', attestation.checked ? 'true' : 'false');
    body.append('image', file, file.name);

    submitBtn.disabled = true;
    submitBtn.textContent = 'Analysing…';
    try {
      const result = await api('/api/analyses', { method: 'POST', form: body });
      releasePreview();
      location.hash = `#/result/${encodeURIComponent(result.id)}`;
    } catch (err) {
      showError(err.message);
      submitBtn.disabled = false;
      submitBtn.textContent = 'Run analysis';
    }
  });

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('h1', { text: 'New analysis' }),
        el('p', { class: 'muted', text: 'Enter patient context, upload one CT slice, and run the selected model.' }),
      ),
      el('a', { class: 'btn btn-secondary', href: '#/records', text: 'View records' }),
    ),
    el('div', { class: 'result-grid' },
      el('section', { class: 'card' }, form),
      el('aside', { class: 'card' },
        el('h2', { text: 'Before you upload' }),
        el('ul', { class: 'guidance-list' },
          el('li', { text: 'Use one axial chest CT slice in JPG or PNG format. Other images are rejected.' }),
          el('li', { text: 'Use a pseudonymous patient code. Do not enter a name or medical record number.' }),
          el('li', { text: 'Grad-CAM shows the regions that influenced the model. It does not prove that the result is correct.' }),
          el('li', { text: `A result below the ${Math.round(state.threshold * 100)}% confidence threshold is flagged for careful review.` }),
          el('li', { text: 'The original file is re-encoded for safety. Images are stored privately and never served without sign-in.' }),
          el('li', { text: 'First use of a model takes longer while the model loads into memory.' }),
        ),
        el('p', { class: 'muted small', text: 'Research and education use only. Not a medical device. Not for diagnosis.' }),
      ),
    ),
  ]);
}

/* ------------------------------------------------------------------ result */
async function renderResult(id) {
  document.title = 'Analysis result · PulmoAI';
  const item = await api('/api/analyses/' + encodeURIComponent(id));
  const probabilities = item.probabilities || {};
  const thresholdPct = Math.round((item.threshold ?? state.threshold) * 100);
  const canDelete = state.user.role === 'admin' || (item.created_by_username && item.created_by_username === state.user.username);

  const deleteBtn = canDelete
    ? el('button', { class: 'btn btn-danger', type: 'button', text: 'Delete record' })
    : null;
  if (deleteBtn) {
    deleteBtn.addEventListener('click', async () => {
      if (!window.confirm(`Delete ${item.accession}? The record and both images will be removed permanently.`)) return;
      deleteBtn.disabled = true;
      try {
        await api('/api/analyses/' + encodeURIComponent(item.id), { method: 'DELETE' });
        toast('Analysis deleted.');
        location.hash = '#/records';
      } catch (err) {
        deleteBtn.disabled = false;
        toast(err.message, 'error');
      }
    });
  }

  const lowBanner = item.low_confidence
    ? el('div', { class: 'banner banner-warn', role: 'status' },
      el('strong', { text: 'Low confidence. ' }),
      `The top class (${CLASS_LABEL[item.label] || item.label}) is below the ${thresholdPct}% threshold. Review the probabilities and the image carefully. Do not rely on this result alone.`,
    )
    : null;

  const bars = el('ul', { class: 'prob-list' }, CLASS_ORDER.map((name) => {
    const value = typeof probabilities[name] === 'number' ? probabilities[name] : 0;
    const isTop = name === item.label;
    return el('li', { class: 'prob-item' + (isTop ? ' prob-top' : '') },
      el('div', { class: 'prob-head' },
        el('span', { class: 'prob-name', text: CLASS_LABEL[name] || name }),
        el('span', { class: 'prob-value', text: fmtPct(value) }),
      ),
      el('progress', {
        class: `prob-bar bar-${name}`,
        max: '100',
        value: String(Math.round(value * 1000) / 10),
        'aria-label': `${CLASS_LABEL[name] || name} probability`,
      }),
    );
  }));

  const figures = el('div', { class: 'image-pair' },
    el('figure', { class: 'image-card' },
      el('img', { src: item.image_url, alt: `Original CT slice ${item.image.filename}` }),
      el('figcaption', null,
        el('strong', { text: 'Original slice' }),
        el('span', { class: 'muted small', text: `${item.image.filename} · ${item.image.width} × ${item.image.height} px` }),
      ),
    ),
    el('figure', { class: 'image-card' },
      el('img', { src: item.heatmap_url, alt: 'Grad-CAM heatmap overlay on the CT slice' }),
      el('figcaption', null,
        el('strong', { text: 'Grad-CAM overlay' }),
        el('span', { class: 'muted small', text: 'Red areas had the most influence on the predicted class.' }),
      ),
    ),
  );

  const detailRows = [
    ['Patient reference', item.patient_ref],
    ['Age', `${item.age} years`],
    ['Sex', SEX_LABEL[item.sex] || item.sex],
    ['Referring clinician', item.referring_clinician || '—'],
    ['Clinical indication', item.clinical_indication || '—'],
    ['Accession', item.accession],
    ['Created', fmtDate(item.created_at)],
    ['Created by', item.created_by_name],
    ['Model', `${item.model.display_name} (${item.model.filename})`],
    ['Processing time', `${item.processing_ms} ms`],
    ['Decision threshold', `${thresholdPct}%`],
    ['Image', `${item.image.width} × ${item.image.height} px · ${fmtBytes(item.image.bytes)}`],
    ['Original SHA-256', item.image.sha256],
    ['Retention', item.retention_days > 0 ? `Deleted automatically after ${item.retention_days} days` : 'Kept until deleted manually'],
  ];
  const details = el('dl', { class: 'detail-list' },
    detailRows.flatMap(([key, value]) => [
      el('dt', { text: key }),
      el('dd', { class: key === 'Original SHA-256' ? 'mono' : '', text: String(value) }),
    ]),
  );

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('a', { class: 'back-link', href: '#/records', text: '← Records' }),
        el('h1', { text: item.accession }),
        el('p', { class: 'muted', text: `Patient ${item.patient_ref} · ${fmtDate(item.created_at)} · ${item.created_by_name}` }),
      ),
      deleteBtn,
    ),
    lowBanner,
    el('div', { class: 'result-grid' },
      el('div', { class: 'stack' },
        el('section', { class: 'card' },
          el('div', { class: 'result-head' },
            el('div', null,
              el('p', { class: 'eyebrow', text: 'Predicted class' }),
              el('div', { class: 'result-label' },
                el('span', { class: `badge badge-lg badge-${item.label}`, text: CLASS_LABEL[item.label] || item.label }),
              ),
              el('p', { class: 'result-conf', text: `${fmtPct(item.confidence)} confidence` }),
            ),
            el('p', { class: 'muted small', text: `${item.model.display_name} · ${item.processing_ms} ms` }),
          ),
          bars,
        ),
        el('section', { class: 'card' },
          el('h2', { text: 'Images' }),
          figures,
          el('p', { class: 'muted small', text: 'Grad-CAM highlights the regions that contributed most to the predicted class. It does not prove that the prediction is correct.' }),
        ),
      ),
      el('div', { class: 'stack' },
        el('section', { class: 'card' },
          el('h2', { text: 'Record details' }),
          details,
        ),
        el('section', { class: 'card disclaimer' },
          el('h2', { text: 'Research use only' }),
          el('p', { text: 'This output comes from a research prototype. It is not a medical device and it is not a diagnosis. A qualified clinician must review the images and all clinical information.' }),
        ),
      ),
    ),
  ]);
}

/* ------------------------------------------------------------------ records */
async function renderRecords() {
  document.title = 'Records · PulmoAI';
  const search = el('input', {
    type: 'search', id: 'record-search', placeholder: 'Search accession, patient ref, or model',
    'aria-label': 'Search records', maxlength: '80', autocomplete: 'off',
  });
  const filter = el('select', { id: 'record-filter', 'aria-label': 'Filter by result' },
    el('option', { value: '', text: 'All results' }),
    CLASS_ORDER.map((name) => el('option', { value: name, text: CLASS_LABEL[name] })),
  );
  const count = el('p', { class: 'muted small', 'aria-live': 'polite' });
  const tbody = el('tbody');
  const moreWrap = el('div', { class: 'load-more' });
  const tableWrap = el('div', { class: 'table-wrap' }, el('table', { class: 'table' },
    el('thead', null, el('tr', null,
      el('th', { text: 'Accession' }),
      el('th', { text: 'Patient ref' }),
      el('th', { text: 'Age / sex' }),
      el('th', { text: 'Result' }),
      el('th', { text: 'Confidence' }),
      el('th', { text: 'Model' }),
      el('th', { text: 'Date' }),
    )),
    tbody,
  ));

  const LIMIT = 25;
  let offset = 0;
  let total = 0;
  let seq = 0;

  const rowFor = (item) => el('tr', null,
    el('td', null, el('a', { href: `#/result/${item.id}`, text: item.accession })),
    el('td', { text: item.patient_ref }),
    el('td', { text: `${item.age} / ${SEX_LABEL[item.sex] || item.sex}` }),
    el('td', null, el('span', { class: `badge badge-${item.label}`, text: CLASS_LABEL[item.label] || item.label })),
    el('td', null, fmtPct(item.confidence), item.low_confidence ? el('span', { class: 'flag-low', text: 'low confidence' }) : null),
    el('td', { text: item.model_key }),
    el('td', { text: fmtDate(item.created_at) }),
  );

  async function load(reset) {
    const mySeq = ++seq;
    if (reset) {
      offset = 0;
      tbody.replaceChildren(el('tr', null, el('td', { colspan: '7', class: 'muted', text: 'Loading…' })));
    }
    const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
    const q = search.value.trim();
    if (q) params.set('q', q);
    const label = filter.value;
    if (label) params.set('label', label);
    try {
      const data = await api('/api/analyses?' + params.toString());
      if (mySeq !== seq) return;
      total = data.total;
      if (reset) tbody.replaceChildren();
      if (data.items.length) {
        tbody.append(...data.items.map(rowFor));
      } else if (offset === 0) {
        tbody.replaceChildren(el('tr', null, el('td', { colspan: '7', class: 'empty-cell' },
          el('p', { class: 'muted', text: 'No analyses found.' }),
          el('a', { class: 'btn btn-primary', href: '#/new', text: 'New analysis' }),
        )));
      }
      offset += data.items.length;
      count.textContent = total === 0 ? 'No analyses' : `Showing ${Math.min(offset, total)} of ${total} analyses`;
      moreWrap.replaceChildren();
      if (offset < total) {
        const moreBtn = el('button', { class: 'btn btn-secondary', type: 'button', text: 'Load more' });
        moreBtn.addEventListener('click', () => {
          moreBtn.disabled = true;
          load(false);
        });
        moreWrap.append(moreBtn);
      }
    } catch (err) {
      if (mySeq !== seq) return;
      if (state.user) count.textContent = err.message || 'The records could not be loaded.';
    }
  }

  let searchTimer = null;
  search.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => load(true), 300);
  });
  filter.addEventListener('change', () => {
    clearTimeout(searchTimer);
    load(true);
  });

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('h1', { text: 'Records' }),
        el('p', { class: 'muted', text: 'All saved analyses, newest first.' }),
      ),
      el('a', { class: 'btn btn-primary', href: '#/new', text: 'New analysis' }),
    ),
    el('section', { class: 'card' },
      el('div', { class: 'toolbar' }, search, filter, count),
      tableWrap,
      moreWrap,
    ),
  ]);
  await load(true);
}

/* ------------------------------------------------------------------ performance */
async function renderPerformance() {
  document.title = 'Model performance · PulmoAI';
  const data = await api('/api/dashboard');
  state.models = data.models || [];
  state.threshold = data.threshold;
  const evaluation = data.evaluation || { runs: [], mean: {}, std: {} };
  const models = state.models;
  const dataset = data.dataset || { counts: {}, total: 0 };

  const metricDefs = [
    ['Accuracy', 'accuracy'],
    ['Macro F1', 'macro_f1'],
    ['Macro ROC-AUC', 'macro_roc_auc'],
    ['Malignant recall', 'malignant_recall'],
    ['Benign recall', 'benign_recall'],
    ['Normal recall', 'normal_recall'],
  ];

  const summaryTable = el('div', { class: 'table-wrap' }, el('table', { class: 'table' },
    el('thead', null, el('tr', null,
      el('th', { text: 'Metric' }),
      el('th', { class: 'num', text: 'Mean' }),
      el('th', { class: 'num', text: 'SD' }),
    )),
    el('tbody', null, metricDefs.map(([label, key]) => el('tr', null,
      el('td', { text: label }),
      el('td', { class: 'num', text: fmtMaybePct(evaluation.mean[key]) }),
      el('td', { class: 'num', text: fmtMaybePct(evaluation.std[key]) }),
    ))),
  ));

  const runs = evaluation.runs || [];
  const runsTable = el('div', { class: 'table-wrap' }, el('table', { class: 'table' },
    el('thead', null, el('tr', null,
      el('th', { text: 'Run' }),
      el('th', { class: 'num', text: 'Seed' }),
      el('th', { class: 'num', text: 'Accuracy' }),
      el('th', { class: 'num', text: 'Macro F1' }),
      el('th', { class: 'num', text: 'ROC-AUC' }),
      el('th', { class: 'num', text: 'Malignant recall' }),
      el('th', { class: 'num', text: 'Test slices' }),
    )),
    el('tbody', null, runs.length
      ? runs.map((run) => el('tr', null,
        el('td', { class: 'mono', text: run.run }),
        el('td', { class: 'num', text: run.seed ?? '—' }),
        el('td', { class: 'num', text: fmtMaybePct(run.accuracy) }),
        el('td', { class: 'num', text: fmtMaybePct(run.macro_f1) }),
        el('td', { class: 'num', text: fmtMaybePct(run.macro_roc_auc) }),
        el('td', { class: 'num', text: fmtMaybePct(run.malignant_recall) }),
        el('td', { class: 'num', text: run.n_test ?? '—' }),
      ))
      : el('tr', null, el('td', { colspan: '7', class: 'muted', text: 'No evaluation results found.' }))),
  ));

  const splitModes = Array.from(new Set(runs.map((run) => run.split_mode).filter(Boolean)));
  const splitNote = el('p', { class: 'muted small', text: splitModes.includes('slice_level')
    ? 'Important: these runs use slice-level splits. Slices from the same patient can fall in both the training and test sets, so these numbers are probably optimistic. Treat them as a development signal, not clinical performance.'
    : 'These runs use patient-grouped splits where possible. Results still come from one dataset and need external validation.' });

  const modelSelect = el('select', { id: 'model-select', 'aria-label': 'Choose a model' },
    models.map((model) => el('option', { value: model.key, text: model.display_name })),
  );
  const modelDetail = el('div', { class: 'model-detail' });

  function renderModelDetail() {
    const model = models.find((entry) => entry.key === modelSelect.value);
    modelDetail.replaceChildren();
    if (!model) {
      modelDetail.append(el('p', { class: 'muted', text: 'No trained models are available.' }));
      return;
    }
    const metrics = model.metrics;
    if (!metrics) {
      modelDetail.append(el('p', { class: 'muted', text: 'No metrics file exists for this model.' }));
      return;
    }
    const cm = metrics.confusion_matrix;
    if (Array.isArray(cm) && cm.length === 3) {
      const cmTable = el('table', { class: 'table cm-table' },
        el('thead', null, el('tr', null,
          el('th', { text: 'True \\ Predicted' }),
          CLASS_ORDER.map((name) => el('th', { class: 'num', text: CLASS_LABEL[name] })),
        )),
        el('tbody', null, CLASS_ORDER.map((trueName, i) => el('tr', null,
          el('th', { scope: 'row', text: CLASS_LABEL[trueName] }),
          CLASS_ORDER.map((_, j) => el('td', {
            class: 'num' + (i === j ? ' diag' : ''),
            text: String(cm[i] && cm[i][j] !== undefined ? cm[i][j] : '—'),
          })),
        ))),
      );
      modelDetail.append(el('h3', { text: 'Confusion matrix (test split)' }), el('div', { class: 'table-wrap' }, cmTable));
    }
    if (metrics.per_class) {
      const perClassTable = el('table', { class: 'table' },
        el('thead', null, el('tr', null,
          el('th', { text: 'Class' }),
          el('th', { class: 'num', text: 'Precision' }),
          el('th', { class: 'num', text: 'Recall' }),
          el('th', { class: 'num', text: 'F1' }),
        )),
        el('tbody', null, CLASS_ORDER.map((name) => {
          const pc = metrics.per_class[name] || {};
          return el('tr', null,
            el('td', { text: CLASS_LABEL[name] }),
            el('td', { class: 'num', text: fmtMaybePct(pc.precision) }),
            el('td', { class: 'num', text: fmtMaybePct(pc.recall) }),
            el('td', { class: 'num', text: fmtMaybePct(pc['f1-score'] ?? pc.f1) }),
          );
        })),
      );
      modelDetail.append(el('h3', { text: 'Per-class metrics' }), el('div', { class: 'table-wrap' }, perClassTable));
    }
    modelDetail.append(el('p', {
      class: 'muted small',
      text: `Test slices: ${metrics.n_test ?? '—'} · Split mode: ${metrics.split_mode || '—'} · File: ${model.filename}`,
    }));
  }
  modelSelect.addEventListener('change', renderModelDetail);
  renderModelDetail();

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('h1', { text: 'Model performance' }),
        el('p', { class: 'muted', text: `Evaluation over ${runs.length} run${runs.length === 1 ? '' : 's'} on the held-out test split.` }),
      ),
    ),
    el('div', { class: 'grid-2' },
      el('section', { class: 'card' },
        el('h2', { text: 'Summary (mean ± SD)' }),
        summaryTable,
        splitNote,
      ),
      el('section', { class: 'card' },
        el('h2', { text: 'Dataset' }),
        renderDatasetGrid(dataset),
        el('p', { class: 'muted small', text: `Source: ${dataset.source || 'not found'}${dataset.patients ? ` · ${dataset.patients} patients` : ''}` }),
      ),
    ),
    el('section', { class: 'card' },
      el('h2', { text: 'Runs' }),
      runsTable,
    ),
    el('section', { class: 'card' },
      el('h2', { text: 'Per-model detail' }),
      el('div', { class: 'field inline-field' },
        el('label', { for: 'model-select', text: 'Model' }),
        modelSelect,
      ),
      modelDetail,
    ),
  ]);
}

/* ------------------------------------------------------------------ audit */
async function renderAudit() {
  document.title = 'Audit trail · PulmoAI';
  const data = await api('/api/audit?limit=100');
  const items = data.items || [];
  const scopeNote = data.scope === 'workspace'
    ? 'Workspace scope: all events for all users.'
    : 'Account scope: events for your account.';

  const outcomeBadge = (outcome) => el('span', {
    class: 'badge ' + (outcome === 'failure' ? 'badge-failure' : 'badge-success'),
    text: outcome === 'failure' ? 'Failure' : 'Success',
  });

  const table = items.length
    ? el('div', { class: 'table-wrap' }, el('table', { class: 'table' },
      el('thead', null, el('tr', null,
        el('th', { text: 'Time' }),
        el('th', { text: 'User' }),
        el('th', { text: 'Action' }),
        el('th', { text: 'Outcome' }),
        el('th', { text: 'Entity' }),
        el('th', { text: 'Detail' }),
        el('th', { text: 'IP' }),
      )),
      el('tbody', null, items.map((row) => el('tr', null,
        el('td', { text: fmtDate(row.created_at) }),
        el('td', { text: row.username }),
        el('td', { text: String(row.action || '').replace(/_/g, ' ') }),
        el('td', null, outcomeBadge(row.outcome)),
        el('td', { text: row.entity_type ? `${row.entity_type}${row.entity_id ? ' · ' + String(row.entity_id).slice(0, 8) : ''}` : '—' }),
        el('td', { text: row.detail || '—' }),
        el('td', { class: 'mono', text: row.ip_address || '—' }),
      ))),
    ))
    : el('p', { class: 'muted', text: 'No audit events yet.' });

  setView([
    el('div', { class: 'page-head' },
      el('div', null,
        el('h1', { text: 'Audit trail' }),
        el('p', { class: 'muted', text: `${scopeNote} The latest 100 events are shown, newest first.` }),
      ),
    ),
    el('section', { class: 'card' }, table),
  ]);
}

/* ------------------------------------------------------------------ startup */
async function boot() {
  try {
    const me = await api('/api/auth/me');
    state.user = me.user;
    state.csrf = me.csrf_token;
    showApp();
    if (!location.hash) history.replaceState(null, '', '#/overview');
    await route();
  } catch (err) {
    const box = document.getElementById('login-error');
    if (err && !err.status) {
      box.textContent = err.message;
      box.hidden = false;
    }
    showLogin();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const loginForm = document.getElementById('login-form');
  const loginError = document.getElementById('login-error');
  const loginSubmit = document.getElementById('login-submit');
  const signupForm = document.getElementById('signup-form');
  const signupError = document.getElementById('signup-error');
  const signupSubmit = document.getElementById('signup-submit');

  const showCard = (form) => {
    loginForm.hidden = form !== loginForm;
    signupForm.hidden = form !== signupForm;
    loginError.hidden = true;
    signupError.hidden = true;
    const first = form.querySelector('input');
    if (first) first.focus();
  };
  document.getElementById('show-signup').addEventListener('click', () => showCard(signupForm));
  document.getElementById('show-login').addEventListener('click', () => showCard(loginForm));

  loginForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    loginError.hidden = true;
    const username = document.getElementById('login-username').value.trim();
    const password = document.getElementById('login-password').value;
    if (!username || !password) {
      loginError.textContent = 'Enter your username and password.';
      loginError.hidden = false;
      return;
    }
    loginSubmit.disabled = true;
    loginSubmit.textContent = 'Signing in…';
    try {
      const data = await api('/api/auth/login', { method: 'POST', json: { username, password } });
      state.csrf = data.csrf_token;
      state.user = data.user;
      loginForm.reset();
      showApp();
      if (!location.hash) history.replaceState(null, '', '#/overview');
      await route();
    } catch (err) {
      loginError.textContent = err.message || 'Sign-in failed.';
      loginError.hidden = false;
    } finally {
      loginSubmit.disabled = false;
      loginSubmit.textContent = 'Sign in';
    }
  });

  signupForm.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    signupError.hidden = true;
    const displayName = document.getElementById('signup-name').value.trim();
    const username = document.getElementById('signup-username').value.trim();
    const password = document.getElementById('signup-password').value;
    if (!displayName || !username || !password) {
      signupError.textContent = 'Fill in your name, username, and password.';
      signupError.hidden = false;
      return;
    }
    if (password.length < 10) {
      signupError.textContent = 'Password must be at least 10 characters.';
      signupError.hidden = false;
      return;
    }
    signupSubmit.disabled = true;
    signupSubmit.textContent = 'Creating account…';
    try {
      const data = await api('/api/auth/register', {
        method: 'POST',
        json: { display_name: displayName, username, password },
      });
      state.csrf = data.csrf_token;
      state.user = data.user;
      signupForm.reset();
      showApp();
      if (!location.hash) history.replaceState(null, '', '#/overview');
      await route();
      toast('Account created.');
    } catch (err) {
      signupError.textContent = err.message || 'Sign-up failed.';
      signupError.hidden = false;
    } finally {
      signupSubmit.disabled = false;
      signupSubmit.textContent = 'Create account';
    }
  });

  document.getElementById('logout-btn').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch (_) { /* session may already be gone */ }
    onSignedOut();
    toast('Signed out.');
  });

  window.addEventListener('hashchange', route);
  boot();
});
