const byId = id => document.getElementById(id);
const integer = new Intl.NumberFormat('en-IN');
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const session = sessionStorage.getItem('market-session') || crypto.randomUUID();
sessionStorage.setItem('market-session', session);
const state = { view: '', page: 1, query: {}, demo: false, benchmark: null };
const requests = new Map();
const views = { catalogue: 'Catalogue', exact: 'Exact services', probabilistic: 'Approximate analytics', events: 'Event buffer', fingerprints: 'Fingerprints', benchmarks: 'Benchmarks' };

function html(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]);
}

function fmt(value) { return integer.format(value); }
function time(value) { return Number(value).toLocaleString('en-IN', { maximumFractionDigits: 3 }); }
function selectedDataset() { return byId('dataset').value; }
function status(id, passed, good, bad) {
  const element = byId(id);
  element.textContent = passed ? good : bad;
  element.classList.toggle('bad', !passed);
  element.hidden = false;
}

function metrics(container, entries) {
  byId(container).innerHTML = entries.map(([label, value]) => `<div class="metric"><span>${html(label)}</span><strong>${html(value)}</strong></div>`).join('');
}

function table(headers, rows) {
  return `<table><thead><tr>${headers.map(header => `<th scope="col">${html(header)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function showError(container, error) {
  byId(container).innerHTML = `<p class="error" role="alert">${html(error.message)}</p>`;
}

async function api(path, params, options = {}) {
  const query = params ? `?${new URLSearchParams(params)}` : '';
  const response = await fetch(`/api/${path}${query}`, {
    ...options, headers: { 'X-Market-Session': session, ...options.headers },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The request failed. Try again.');
  return result;
}

async function latest(key, load, render, errorContainer, onError = () => {}) {
  const controller = new AbortController();
  requests.get(key)?.abort();
  requests.set(key, controller);
  try {
    const result = await load(controller.signal);
    if (!controller.signal.aborted) render(result);
  } catch (error) {
    if (!controller.signal.aborted) {
      showError(errorContainer, error);
      onError();
    }
  } finally {
    if (requests.get(key) === controller) requests.delete(key);
  }
}

function queryFromForm() {
  return { category: byId('category').value, max_price: byId('max-price').value, stock: byId('stock-only').checked ? '1' : '0', text: byId('query-text').value, sort: byId('sort').value };
}

function loadCatalogue() {
  byId('result-caption').textContent = 'Checking inventory…';
  byId('oracle-state').hidden = true;
  byId('prev-page').disabled = true;
  byId('next-page').disabled = true;
  return latest('catalogue', signal => api('catalogue', { ...state.query, dataset: selectedDataset(), page: state.page }, { signal }), renderCatalogue, 'catalogue-table', () => {
    byId('result-caption').textContent = 'Catalogue unavailable';
    byId('catalogue-metrics').replaceChildren();
    byId('page-label').textContent = '';
  });
}

function renderCatalogue(result) {
  state.page = result.page;
  const category = byId('category');
  const selected = state.query.category ?? '';
  category.replaceChildren(new Option('All categories', ''), ...result.categories.map(value => new Option(value, value)));
  category.value = result.categories.includes(selected) ? selected : '';
  metrics('catalogue-metrics', [['Products in catalogue', fmt(result.total)], ['Products in stock', fmt(result.available)], ['Categories', fmt(result.categories.length)]]);
  const matches = `${fmt(result.result_count)} ${result.result_count === 1 ? 'match' : 'matches'} across ${fmt(result.total)} ${result.total === 1 ? 'product' : 'products'}`;
  byId('result-caption').textContent = result.version ? `${matches} · Inventory V${result.version}` : matches;
  status('oracle-state', result.verified, '✓ Reference verified', 'Reference mismatch');
  byId('catalogue-table').innerHTML = result.products.length ? table(['PRODUCT', 'ID', 'CATEGORY', 'PRICE', 'STOCK', 'VERSION'], result.products.map(product => [
    `<span class="product-name">${html(product.title)}</span><span class="product-description">${html(product.description)}</span>`,
    `<span class="product-id">${html(product.id)}</span>`, html(product.category), `<span class="price">${money.format(product.price)}</span>`,
    `<span class="stock${product.stock ? '' : ' empty'}">${product.stock ? `${fmt(product.stock)} available` : 'Out of stock'}</span>`, fmt(product.version),
  ])) : '<p class="empty-message">No products match these filters.</p>';
  const first = (result.page - 1) * result.page_size + 1;
  const last = Math.min(result.page * result.page_size, result.result_count);
  byId('page-label').textContent = result.result_count ? `Showing ${fmt(first)}–${fmt(last)} of ${fmt(result.result_count)}` : '0 results';
  byId('prev-page').disabled = result.page <= 1;
  byId('next-page').disabled = result.page >= result.page_count;
}

async function runFixture() {
  byId('dataset').value = '20';
  resetExactDataset();
  byId('query-text').value = '';
  byId('max-price').value = '60000';
  byId('stock-only').checked = true;
  byId('sort').value = 'id';
  state.query = { ...queryFromForm(), category: 'Laptops', version: '0' };
  state.page = 1;
  const panel = byId('fixture-result');
  panel.hidden = false;
  panel.textContent = 'Loading the fixture trace…';
  await Promise.all([loadCatalogue(), latest('fixture', signal => api('fixture', null, { signal }), result => {
    const trace = result.trace;
    panel.innerHTML = `<h2>Session 1 fixture ${result.passed ? '· Passed' : '· Failed'}</h2>
      <p>In-stock laptops at ₹60,000 or less. ${fmt(trace.predicate_checks)} active predicate checks and ${fmt(trace.block_reads)} simulated block reads at ${fmt(trace.block_size)} records per block.</p>
      <p><b>Hand-checked IDs</b> ${html(result.expected_ids.join(', '))}<br><b>Observed IDs</b> ${html(result.observed_ids.join(', '))}</p>
      <details><summary>Show the 20-record scan trace</summary>${scrollTable(['ROW', 'PRODUCT ID', 'BLOCK', 'OUTCOME'], trace.steps.map(step => [fmt(step.position), html(step.id), fmt(step.block), html(step.outcome)]))}</details>
      <details><summary>Compare the same filter at all three sizes</summary>${scrollTable(['PRODUCTS', 'MATCHES', 'PREDICATE CHECKS', 'SIMULATED BLOCKS', 'EXACT'], result.scales.map(row => [fmt(row.size), fmt(row.matches), fmt(row.checks), fmt(row.blocks), row.verified ? '✓' : 'Mismatch']))}</details>`;
  }, 'fixture-result')]);
}

function loadEvents() {
  byId('event-status').hidden = true;
  return latest('events', signal => api('events', { dataset: selectedDataset(), count: byId('event-count').value }, { signal }), result => {
    metrics('event-metrics', [['Events appended', fmt(result.total_appends)], ['Final capacity', fmt(result.final_capacity)], ['Records copied', fmt(result.total_copies)]]);
    status('event-status', result.verified, '✓ Bounds verified', 'Trace mismatch');
    byId('events-table').innerHTML = table(['APPEND', 'EVENT', 'ACTION', 'PRODUCT', 'CAPACITY', 'COPIES', 'ACTUAL COST', 'CREDIT', 'POTENTIAL', 'AMORTISED COST'], result.steps.map((row, index) => {
      const event = result.events[index];
      return [fmt(row.append), `<span title="${html(event.timestamp)} · ${html(event.user_id)}">${html(event.id)}</span>`, html(event.action), html(event.product_id), `${fmt(row.capacity_before)} → ${fmt(row.capacity)}`, fmt(row.copies), fmt(row.actual_cost), fmt(row.credit), fmt(row.potential), fmt(row.amortized_cost)];
    }));
    byId('event-note').textContent = `Maximum actual append cost: ${fmt(result.max_actual_cost)}. Maximum amortised cost: ${fmt(result.max_amortized_cost)}. Total copies ${fmt(result.total_copies)} ≤ the bound ${fmt(result.copy_bound)}.`;
  }, 'events-table', () => {
    byId('event-metrics').replaceChildren();
    byId('event-note').textContent = 'The event trace is unavailable.';
  });
}

function loadFingerprints() {
  byId('hash-caption').textContent = 'Checking fingerprints and exact descriptions…';
  byId('hash-status').hidden = true;
  return latest('hash', signal => api('fingerprints', { dataset: selectedDataset(), bits: byId('hash-bits').value, demo: state.demo ? '1' : '0' }, { signal }), result => {
    metrics('hash-metrics', [['Candidate comparisons', fmt(result.candidate_checks)], ['Unequal collisions', fmt(result.collision_count)], ['Exact duplicate pairs', fmt(result.exact_match_pairs)]]);
    byId('hash-title').textContent = state.demo ? 'Forced collision demo' : 'Duplicate check';
    byId('hash-caption').textContent = `${fmt(result.product_count)} products · ${result.bits}-bit fingerprint · ${fmt(result.naive_checks)} naïve pairwise comparisons`;
    status('hash-status', result.verified, '✓ Exact groups verified', 'Group mismatch');
    const groups = result.duplicate_groups.slice(0, 10).map(group => {
      const ids = group.ids.slice(0, 8).map(html).join(', ');
      const extra = group.ids.length > 8 ? ` and ${fmt(group.ids.length - 8)} more` : '';
      return `<li><b>${ids}${extra}</b> · ${html(group.description.slice(0, 160))}</li>`;
    });
    const collisions = result.collision_pairs.slice(0, 10).map(pair => `<li><span class="sample-num">Hash ${fmt(pair.fingerprint)}</span> ${html(pair.left_id)} and ${html(pair.right_id)} have different descriptions.</li>`);
    byId('hash-details').innerHTML = `<section class="detail-card"><h3>Exact duplicate groups</h3>${groups.length ? `<ul>${groups.join('')}</ul><p>Showing ${fmt(groups.length)} of ${fmt(result.duplicate_groups.length)} groups.</p>` : '<p>No identical descriptions were found.</p>'}</section>
      <section class="detail-card"><h3>Unequal collision examples</h3>${collisions.length ? `<ul>${collisions.join('')}</ul><p>Showing ${fmt(collisions.length)} of ${fmt(result.collision_count)} collisions.</p>` : '<p>No unequal descriptions shared a fingerprint.</p>'}</section>`;
  }, 'hash-details', () => {
    byId('hash-metrics').replaceChildren();
    byId('hash-caption').textContent = 'Choose a new width or use the collision demo.';
  });
}

function panel(title, subtitle, content) {
  return `<div class="panel"><div class="panel-header"><div><h2>${html(title)}</h2><p>${html(subtitle)}</p></div></div>${content}</div>`;
}

function scrollTable(headers, rows) { return `<div class="table-scroll">${table(headers, rows)}</div>`; }

function profile(title, rows) {
  return `<details><summary>${html(title)}</summary>${scrollTable(['FUNCTION', 'CALLS', 'SELF (ms)', 'CUMULATIVE (ms)'], rows.map(row => [html(row.function), html(row.calls), time(row.self_ms), time(row.cumulative_ms)]))}</details>`;
}

function renderBenchmarks(report) {
  state.benchmark = report;
  const { hardware, settings, layout, optimization, milestone } = report;
  const modelNotes = Array.isArray(milestone.model_notes) ? milestone.model_notes : Object.values(milestone.model_notes);
  const layoutTable = scrollTable(['PRODUCTS', 'SEQUENTIAL (ms)', 'SCATTERED (ms)', 'SIM. SEQUENTIAL BLOCKS', 'SIM. SCATTERED BLOCKS', 'PACKED BYTES', 'MATCHES'], layout.rows.map(row => [fmt(row.size), time(row.sequential_ms), time(row.scattered_ms), fmt(row.simulated_sequential_transfers), fmt(row.simulated_scattered_transfers), fmt(row.packed_bytes), fmt(row.match_count)]));
  const hardwareDetails = `<details><summary>View hardware reasoning and simulated traces</summary>${layout.hardware_traces.map(trace => `<p class="prose"><strong>${html(trace.topic)}</strong> · ${html(trace.scenario)} ${html(trace.result)}</p>`).join('')}</details>`;
  const optMaximum = Math.max(optimization.before_ms, optimization.after_ms, .0001);
  const bars = `<div class="benchbars">${[['Baseline', optimization.before_ms], ['Changed loop', optimization.after_ms]].map(([name, value]) => `<div class="benchbar"><span>${html(name)}</span><span class="benchbar-track" aria-hidden="true"><span class="benchbar-fill" style="width:${Math.max(0, Number(value)) / optMaximum * 100}%"></span></span><b>${time(value)} ms</b></div>`).join('')}</div>`;
  const milestoneTable = scrollTable(['PRODUCTS', 'SCAN (µs)', 'WARM HASH (µs)', 'SCAN BATCH (ms)', 'HASH BATCH (ms)', 'FUSED BATCH (ms)', 'HASH BUILD (ms)', 'CATALOGUE BYTES', 'EXTRA HASH BYTES', 'EST. BREAK-EVEN', 'EXACT'], milestone.rows.map(row => [
    fmt(row.size), time(row.scan_us), time(row.hash_us), time(row.batch_scan_ms), time(row.batch_hash_ms), time(row.fused_batch_ms), time(row.hash_build_ms), fmt(row.catalogue_bytes), fmt(row.hash_extra_bytes), row.break_even_queries === null ? '—' : `${fmt(row.break_even_queries)} queries`, row.correctness ? '✓' : 'Mismatch',
  ]));
  const machine = `${hardware.system} · ${hardware.processor || hardware.machine} · ${hardware.logical_cpus} logical CPUs · Python ${hardware.python}`;
  byId('benchmark-content').innerHTML = `<div class="benchmark-stack">
    ${panel('Session 6 · Scan, hashing and batching', `${settings.trials} timing trials · ${settings.batch_size} queries per batch`, milestoneTable + `<p class="panel-note">${html(milestone.recommendation)}</p><details><summary>View RAM, I/O and parallel-model notes</summary>${modelNotes.map(note => `<p class="prose">${html(note)}</p>`).join('')}</details>`)}
    ${panel('Session 2 · Sequential and scattered access', 'Same records, different traversal orders', layoutTable + `<p class="prose">${html(layout.summary)} ${html(layout.method)}</p>${hardwareDetails}`)}
    ${panel('Session 5 · Profiling and optimisation', `${fmt(optimization.size)} products · ${optimization.result_ids_equal ? 'Exact IDs agree' : 'Result mismatch'}`, bars + `<p class="prose">${html(optimization.bottleneck.replace(/\.?$/, '.'))} ${html(optimization.change)}</p>${profile('Baseline cProfile trace', optimization.before_profile)}${profile('Changed loop cProfile trace', optimization.after_profile)}`)}
    ${panel('Measurement environment', machine, `<p class="panel-note">${html(hardware.measurement_scope)} ${html(settings.timing_protocol)}</p>`)}
  </div>`;
}

function loadBenchmarks() {
  if (state.benchmark) return;
  byId('benchmark-content').textContent = 'Loading the benchmark report…';
  return latest('benchmark', signal => api('benchmarks', null, { signal }), renderBenchmarks, 'benchmark-content');
}

const loaders = { catalogue: loadCatalogue, exact: loadExact, probabilistic: loadProbabilistic, events: loadEvents, fingerprints: loadFingerprints, benchmarks: loadBenchmarks };

function changeView() {
  const candidate = location.hash.slice(1);
  const view = Object.hasOwn(views, candidate) ? candidate : 'catalogue';
  if (view === state.view) return;
  if (state.view) window.scrollTo(0, 0);
  state.view = view;
  byId('breadcrumb').textContent = views[view];
  for (const name of Object.keys(views)) {
    byId(`view-${name}`).hidden = name !== view;
    const link = document.querySelector(`[data-view="${name}"]`);
    if (name === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  loaders[view]();
}

function resetDatasetView() {
  byId('category').value = '';
  byId('fixture-result').hidden = true;
  state.query = queryFromForm();
  state.page = 1;
  state.demo = false;
  resetExactDataset();
  resetProbabilisticDataset();
  loaders[state.view]();
}

byId('search-form').addEventListener('submit', event => {
  event.preventDefault();
  state.query = queryFromForm();
  state.page = 1;
  byId('fixture-result').hidden = true;
  loadCatalogue();
});
byId('prev-page').addEventListener('click', () => { state.page -= 1; loadCatalogue(); });
byId('next-page').addEventListener('click', () => { state.page += 1; loadCatalogue(); });
byId('fixture-button').addEventListener('click', runFixture);
byId('dataset').addEventListener('change', resetDatasetView);
byId('event-form').addEventListener('submit', event => { event.preventDefault(); loadEvents(); });
byId('hash-form').addEventListener('submit', event => { event.preventDefault(); state.demo = false; loadFingerprints(); });
byId('collision-demo').addEventListener('click', () => { state.demo = true; loadFingerprints(); });
byId('import-open').addEventListener('click', () => byId('import-dialog').showModal());
byId('import-close').addEventListener('click', () => byId('import-dialog').close());
byId('import-form').addEventListener('submit', async event => {
  event.preventDefault();
  const file = byId('import-file').files[0];
  const feedback = byId('import-status');
  const submit = event.currentTarget.querySelector('button[type="submit"]');
  if (!file || file.size > 8 * 1024 * 1024) { feedback.textContent = 'Choose a CSV file under 8 MB.'; return; }
  feedback.textContent = 'Validating catalogue…';
  submit.disabled = true;
  try {
    const csv = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
    const result = await api('import', null, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ csv }) });
    byId('dataset').querySelector('option[value="imported"]')?.remove();
    byId('dataset').add(new Option(`Import · ${fmt(result.count)} products`, 'imported'));
    byId('dataset').value = 'imported';
    byId('import-file').value = '';
    feedback.textContent = '';
    byId('import-dialog').close();
    resetDatasetView();
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
window.addEventListener('hashchange', changeView);
setupExact();
setupProbabilistic();
state.query = queryFromForm();
changeView();
