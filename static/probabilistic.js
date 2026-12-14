const approxPanels = ['replay', 'membership', 'duplicates'];
const approxState = { dataset: null, panel: 'replay', loaded: new Set() };
const approxNumber = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
const approxPercent = new Intl.NumberFormat('en-IN', { style: 'percent', maximumFractionDigits: 3 });

function approxValue(value) { return value == null ? '—' : approxNumber.format(value); }
function approxRate(value) { return value == null ? '—' : approxPercent.format(value); }
function approxStatus(verified, good = 'Reference checked') {
  return `<span class="status${verified ? '' : ' bad'}">${verified ? `✓ ${html(good)}` : 'Check failed'}</span>`;
}

function approxRead(panel, endpoint, params, message, render) {
  const result = `approx-${panel}-result`;
  const status = byId('approx-replay-status');
  if (panel === 'replay') status.textContent = message;
  else byId(result).innerHTML = `<p class="prose">${html(message)}</p>`;
  return latest(`approx-${panel}`, signal => api(`probabilistic/${endpoint}`, { dataset: selectedDataset(), ...params }, { signal }), data => {
    render(data);
    approxState.loaded.add(panel);
  }, result, () => { if (panel === 'replay') status.textContent = 'Replay unavailable'; });
}

function approxForm(id) { return Object.fromEntries(new FormData(byId(`approx-${id}-form`))); }

function approxCard(label, value, detail) {
  return `<article class="approx-card"><span>${html(label)}</span><strong>${html(value)}</strong><small>${html(detail)}</small></article>`;
}

function approxPanel(label, heading, content, note) {
  return `<div class="panel approx-panel"><div class="panel-header"><div><h2>${html(heading)}</h2><p>${html(label)}</p></div></div>${content}<p class="panel-note">${html(note)}</p></div>`;
}

function renderApproxReplay(result) {
  const { visitors, frequency, latency, heavy_hitters: heavy, titles } = result;
  const percentile = latency.rows.find(row => row.label === 'p95') ?? latency.rows[1];
  const probe = frequency.probe ?? frequency.rows[0];
  byId('approx-replay-status').innerHTML = `<span>${fmt(result.count)} synthetic events · Seed ${fmt(result.seed)} · ${fmt(result.catalogue_size)} catalogue products</span>${approxStatus(result.verified, 'Exact references checked')}`;
  const visitorRows = scrollTable(['MEASURE', 'OBSERVED'], [
    ['HyperLogLog estimate', approxValue(visitors.estimate)], ['Exact visitors', fmt(visitors.exact)],
    ['Absolute relative error', approxRate(Math.abs(visitors.relative_error))], ['Typical relative error', approxRate(visitors.expected_relative_error)],
    ['Register payload', `${fmt(visitors.memory_bytes)} bytes`], ['Merged sketch', visitors.merge_matches ? 'Same registers' : 'Mismatch'],
  ]);
  const frequencyRows = scrollTable(['QUERY', 'EXACT', 'ESTIMATE', 'EXCESS'], [probe, ...frequency.rows.filter(row => row.key !== probe.key).slice(0, 3)].map(row => [
    html(row.key), fmt(row.exact), fmt(row.estimate), fmt(row.error),
  ]));
  const latencyRows = scrollTable(['PERCENTILE', 'EXACT (ms)', 'ESTIMATE (ms)', 'RANK ERROR'], latency.rows.map(row => [
    html(row.label), approxValue(row.exact), approxValue(row.estimate), approxRate(Math.abs(row.rank_error)),
  ]));
  const exact = heavy.exact.slice(0, 5);
  const misra = new Map(heavy.misra_gries.rows.map(row => [row.key, row.estimate]));
  const space = new Map(heavy.space_saving.rows.map(row => [row.key, row.estimate]));
  const heavyRows = scrollTable(['PRODUCT', 'EXACT', 'MISRA–GRIES', 'SPACE-SAVING'], exact.map(row => [
    html(titles[row.key] ?? row.key), fmt(row.exact), approxValue(misra.get(row.key)), approxValue(space.get(row.key)),
  ]));
  const heavyDetails = `<details class="approx-candidates"><summary>Show retained candidate preview</summary>${['misra_gries', 'space_saving'].map(method => {
    const label = method === 'misra_gries' ? 'Misra–Gries' : 'Space-Saving';
    return `<h3>${label}</h3>${scrollTable(['PRODUCT', 'EXACT', 'ESTIMATE'], heavy[method].rows.map(row => [html(titles[row.key] ?? row.key), fmt(row.exact), fmt(row.estimate)]))}`;
  }).join('')}</details>`;
  byId('approx-replay-result').innerHTML = `<div class="approx-cards">
    ${approxCard('Unique visitors · HyperLogLog', approxValue(visitors.estimate), `Exact ${fmt(visitors.exact)} · ${approxRate(Math.abs(visitors.relative_error))} relative error`)}
    ${approxCard('p95 search latency · t-digest', `${approxValue(percentile.estimate)} ms`, `Exact ${approxValue(percentile.exact)} ms`)}
    ${approxCard('Query frequency · Count-Min', approxValue(probe.estimate), `${probe.key} · Exact ${fmt(probe.exact)}`)}
  </div><div class="approx-results-grid">
    ${approxPanel('HyperLogLog · Session 14', 'Visitor estimate', visitorRows, `${fmt(visitors.registers)} registers. Error varies with the workload and hash.`)}
    ${approxPanel('Count-Min Sketch · Session 15', 'Search frequency', frequencyRows, `${frequency.width} × ${frequency.depth} counters · ${fmt(frequency.counter_bytes)} payload bytes. Counts can overestimate for nonnegative updates.`)}
    ${approxPanel('t-digest · Session 16', 'Latency percentiles', latencyRows, `${fmt(latency.centroids)} centroids · ${fmt(latency.memory_bytes)} estimated retained bytes. Errors shown are empirical.`)}
    ${approxPanel('Misra–Gries and Space-Saving · Session 18', 'Most viewed products', heavyRows + heavyDetails, `${fmt(heavy.counters)} counters per method. An empty estimate means the product was outside the retained candidates.`)}
  </div>`;
}

function runApproxReplay() {
  return approxRead('replay', 'analytics', approxForm('replay'), 'Replaying events and computing references…', renderApproxReplay);
}

function renderApproxMembership(result) {
  const rows = result.results.map(row => [html(row.id), row.maybe ? 'Possibly present' : 'Definitely absent', row.known ? 'Known' : 'Absent']);
  byId('approx-membership-result').innerHTML = `<div class="approx-cards approx-inline-cards">
    ${approxCard('Exact ID checks skipped', fmt(result.saved_checks), `${fmt(result.exact_checks)} exact checks for ${fmt(result.candidates)} probes`)}
    ${approxCard('False positives', fmt(result.false_positives), `${approxRate(result.observed_fpr)} observed · ${approxRate(result.expected_fpr)} modelled`)}
    ${approxCard('Bloom payload', `${fmt(result.memory_bytes)} bytes`, `${fmt(result.bits)} bits · ${fmt(result.hashes)} hashes`)}
  </div>${scrollTable(['PRODUCT ID', 'BLOOM RESULT', 'EXACT REFERENCE'], rows)}
    <div class="approx-panel-summary"><span>${fmt(result.known)} known catalogue IDs · ${fmt(result.false_negatives)} false negatives in the probes${result.candidates > rows.length ? ` · First ${fmt(rows.length)} probes shown` : ''}</span>${approxStatus(result.verified, 'No false negatives')}</div>`;
}

function runApproxMembership() {
  const { candidate, target_percent: target } = approxForm('membership');
  return approxRead('membership', 'membership', { candidate, target: Number(target) / 100 }, 'Testing product IDs…', renderApproxMembership);
}

function renderApproxDuplicates(result) {
  const methods = [['MinHash / LSH', result.methods.lsh], ['SimHash', result.methods.simhash]];
  const measures = scrollTable(['METHOD', 'CANDIDATES', 'EXACT PASSES', 'PRECISION', 'RECALL', 'MISSES'], methods.map(([label, method]) => [
    label, fmt(method.candidates), fmt(method.accepted), approxRate(method.precision), approxRate(method.recall), fmt(method.misses),
  ]));
  const rows = result.pairs.map(row => [html(row.left), html(row.right), approxRate(row.similarity), fmt(row.hamming),
    [row.lsh ? 'LSH' : '', row.simhash ? 'SimHash' : ''].filter(Boolean).join(' + ') || 'None',
    row.accepted ? 'Passed Jaccard' : row.exact_match ? 'Missed by both' : 'Below cutoff',
  ]);
  const reviewed = rows.length ? scrollTable(['LEFT ID', 'RIGHT ID', 'EXACT JACCARD', 'HAMMING DISTANCE', 'CANDIDATE FROM', 'REVIEW'], rows)
    : '<p class="empty-message">No candidate or exact match pairs in this batch.</p>';
  const sample = result.source === 'catalogue' ? `Catalogue positions ${fmt(result.start)}–${fmt(result.end)} of ${fmt(result.catalogue_size)}.` : 'Labelled listing fixture.';
  const preview = result.pair_rows_total > rows.length ? ` Showing ${fmt(rows.length)} of ${fmt(result.pair_rows_total)} candidate or reference pairs.` : '';
  byId('approx-duplicates-result').innerHTML = `<div class="approx-panel-summary"><span>${html(sample)} ${fmt(result.documents)} descriptions · ${fmt(result.exact_pairs)} exact Jaccard matches.</span>${approxStatus(result.verified)}</div>
    ${measures}<h3 class="approx-table-title">Candidate pairs</h3>${reviewed}<p class="panel-note">Precision and recall use exhaustive Jaccard as the reference. Hamming distance measures differing SimHash bits.${html(preview)}</p>`;
}

function runApproxDuplicates() {
  return approxRead('duplicates', 'duplicates', approxForm('duplicates'), 'Comparing duplicate candidates…', renderApproxDuplicates);
}

const approxLoaders = { replay: runApproxReplay, membership: runApproxMembership, duplicates: runApproxDuplicates };

function activateApproxPanel(panel, focus = false) {
  approxState.panel = panel;
  for (const name of approxPanels) {
    const current = name === panel;
    const button = document.querySelector(`[data-approx-panel="${name}"]`);
    button.setAttribute('aria-pressed', String(current));
    byId(`approx-${name}-panel`).hidden = !current;
    if (current && focus) button.focus();
  }
  if (!approxState.loaded.has(panel)) approxLoaders[panel]();
}

function resetProbabilisticDataset() {
  approxState.dataset = selectedDataset();
  approxState.loaded.clear();
  for (const panel of approxPanels) {
    requests.get(`approx-${panel}`)?.abort();
    byId(`approx-${panel}-result`).replaceChildren();
  }
  byId('approx-replay-status').textContent = '';
  byId('approx-duplicates-form').elements.start.value = 1;
}

function loadProbabilistic() {
  if (approxState.dataset !== selectedDataset()) resetProbabilisticDataset();
  activateApproxPanel(approxState.panel);
}

function setupProbabilistic() {
  for (const panel of approxPanels) {
    byId(`approx-${panel}-form`).addEventListener('submit', event => {
      event.preventDefault();
      approxLoaders[panel]();
    });
    const button = document.querySelector(`[data-approx-panel="${panel}"]`);
    button.addEventListener('click', () => activateApproxPanel(panel));
    button.addEventListener('keydown', event => {
      const index = approxPanels.indexOf(panel);
      const next = { ArrowLeft: index - 1, ArrowRight: index + 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      activateApproxPanel(approxPanels[(next + approxPanels.length) % approxPanels.length], true);
    });
  }
  byId('approx-source').addEventListener('change', event => {
    const enabled = event.target.value === 'catalogue';
    const label = byId('approx-start-label');
    label.hidden = !enabled;
    label.querySelector('input').disabled = !enabled;
  });
}
