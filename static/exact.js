const exactPanels = ['inventory', 'substring', 'category', 'offline'];
const exactVersionFields = ['inventory', 'substring', 'category'];
const exactMethods = { suffix_array: 'Suffix array', automaton: 'Suffix automata', scan: 'Direct scan' };
const exactState = { panel: 'inventory', dataset: null, epoch: 0, inventory: null, category: null };

function exactValue(id) { return byId(`exact-${id}`).value; }
function exactNumber(id) { return byId(`exact-${id}`).valueAsNumber; }
function exactFmt(value) { return fmt(typeof value === 'string' && /^-?\d+$/.test(value) ? BigInt(value) : value); }

function exactVersion(panel) {
  const field = exactValue(`${panel}-version`);
  return field === '' ? {} : { version: Number(field) };
}

function exactSummary(message, verified) {
  const badge = verified ? '✓ Reference verified' : 'Reference mismatch';
  return `<div class="exact-result-summary"><p>${html(message)}</p><span class="status${verified ? '' : ' bad'}">${badge}</span></div>`;
}

function exactRead(panel, endpoint, params, message, render) {
  const resultId = `exact-${panel}-result`;
  byId(resultId).innerHTML = `<p class="prose">${html(message)}</p>`;
  return latest(`exact-${panel}`, signal => api(`exact/${endpoint}`, { dataset: selectedDataset(), ...params }, { signal }), render, resultId);
}

function exactPost(endpoint, payload, signal) {
  return api(`exact/${endpoint}`, null, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dataset: selectedDataset(), ...payload }),
  });
}

function exactEvaluate(panel, endpoint, payload, message, render) {
  const resultId = `exact-${panel}-result`;
  byId(resultId).innerHTML = `<p class="prose">${html(message)}</p>`;
  return latest(`exact-${panel}`, signal => exactPost(endpoint, payload, signal), render, resultId);
}

function exactFeedback(id, message, failed = false) {
  const feedback = byId(`exact-${id}`);
  feedback.textContent = message;
  feedback.classList.toggle('bad', failed);
}

function exactIntervalLabel(start, end) {
  return end < start ? `empty at ${fmt(start)}` : `${fmt(start)}–${fmt(end)}`;
}

function exactVersionOptions(latestVersion) {
  for (const panel of exactVersionFields) {
    const select = byId(`exact-${panel}-version`);
    const selected = select.value;
    const versions = Array.from({ length: latestVersion + 1 }, (_, index) => latestVersion - index);
    select.replaceChildren(new Option(`Latest (V${latestVersion})`, ''), ...versions.map(version => new Option(`V${version}`, String(version))));
    select.value = Number(selected) <= latestVersion ? selected : '';
  }
}

function renderExactInventory(result) {
  exactState.inventory = result;
  exactVersionOptions(result.latest);
  byId('exact-inventory-start').value = result.start;
  byId('exact-inventory-end').value = result.end;
  for (const id of ['inventory-start', 'inventory-end', 'stock-position']) {
    const input = byId(`exact-${id}`);
    input.max = result.size + (id === 'inventory-start' ? 1 : 0);
    if (input.valueAsNumber > Number(input.max)) input.value = input.max;
  }
  const rows = result.products.map(product => [fmt(product.position), html(product.id), html(product.title), fmt(product.stock)]);
  const tableMarkup = rows.length ? scrollTable(['POSITION', 'PRODUCT ID', 'PRODUCT', 'STOCK'], rows) : '';
  const interval = exactIntervalLabel(result.start, result.end);
  const shown = result.end - result.start + 1 > rows.length ? `Showing the first ${fmt(rows.length)} products. ` : '';
  byId('exact-inventory-result').innerHTML = exactSummary(
    `V${result.version} stock total is ${exactFmt(result.total)} (${interval}). The reference has ${exactFmt(result.expected)}.`,
    result.verified,
  ) + tableMarkup + `<p class="panel-note">${shown}Path copying retains ${fmt(result.retained_nodes)} tree nodes across versions V0–V${result.latest}.</p>`;
}

function loadExactInventory() {
  const params = exactState.inventory ? { ...exactVersion('inventory'), start: exactNumber('inventory-start') } : {};
  const end = exactNumber('inventory-end');
  if (exactState.inventory && Number.isFinite(end)) params.end = end;
  return exactRead('inventory', 'inventory', params, 'Reading the catalogue snapshot…', renderExactInventory);
}

async function exactMutation(form, feedbackId, endpoint, payload, onSuccess) {
  const submit = form.querySelector('button[type="submit"]');
  const epoch = exactState.epoch;
  submit.disabled = true;
  exactFeedback(feedbackId, 'Saving…');
  try {
    const result = await exactPost(endpoint, payload);
    if (epoch === exactState.epoch) await onSuccess(result);
  } catch (error) {
    if (epoch === exactState.epoch) exactFeedback(feedbackId, error.message, true);
  } finally {
    submit.disabled = false;
  }
}

function saveExactStock(form) {
  const snapshot = exactState.inventory;
  if (!snapshot) {
    exactFeedback('stock-status', 'Read a catalogue snapshot before saving stock.', true);
    return;
  }
  return exactMutation(form, 'stock-status', 'inventory', {
    generation: snapshot.generation, version: snapshot.latest,
    position: exactNumber('stock-position'), stock: exactNumber('stock-value'),
  }, async result => {
    exactFeedback('stock-status', `Saved stock in V${result.version ?? result.latest}. Earlier snapshots are available in the version selector.`);
    byId('exact-inventory-version').value = '';
    exactState.category = null;
    await loadExactInventory();
    if (exactState.panel === 'category') loadExactCategory();
  });
}

function updateExactRangeControls() {
  const sales = exactValue('range-lab') === 'sales';
  const end = byId('exact-range-update-end');
  end.disabled = sales;
  const label = end.closest('label');
  if (label) label.hidden = sales;
}

function runExactRanges() {
  const lab = exactValue('range-lab');
  const start = exactNumber('range-start');
  const end = exactNumber('range-end');
  const updateStart = exactNumber('range-update-start');
  const updateEnd = exactNumber('range-update-end');
  const delta = exactNumber('range-delta');
  const updates = [];
  if (Number.isFinite(delta)) {
    if (!Number.isInteger(updateStart) || (lab === 'stock' && !Number.isInteger(updateEnd))) {
      showError('exact-range-result', new Error('Enter an update position or both stock range bounds.'));
      return;
    }
    if (lab === 'sales') updates.push({ position: updateStart, delta });
    else updates.push({ start: updateStart, end: updateEnd, delta });
  }
  return exactEvaluate('range', 'aggregate', { lab, start, end, ...exactVersion('inventory'), updates }, 'Comparing the range with a direct sum…', result => {
    const dimension = result.lab === 'sales' ? 'days' : 'positions';
    const values = result.values;
    const valueTable = values.length ? scrollTable([dimension.toUpperCase(), 'VALUE AFTER UPDATE'], values.map((value, index) => [
      fmt(result.start + index), fmt(value),
    ])) : '';
    byId('exact-range-result').innerHTML = exactSummary(
      `The ${dimension === 'days' ? 'sales' : 'stock'} total changed from ${exactFmt(result.before)} to ${exactFmt(result.total)} (${exactIntervalLabel(result.start, result.end)}). The reference has ${exactFmt(result.expected)}.`,
      result.verified,
    ) + valueTable + (result.end - result.start + 1 > values.length ? `<p class="panel-note">Showing the first ${fmt(values.length)} values in the range.</p>` : '');
  });
}

function runExactSubstring() {
  const pattern = exactValue('substring-pattern');
  const method = exactValue('substring-method');
  return exactRead('substring', 'substring', { ...exactVersion('substring'), pattern, method },
    method === 'scan' ? 'Scanning descriptions…' : 'Loading the index and checking exact matches…', result => {
      const statistics = Object.entries(result.stats ?? {}).map(([label, value]) => `${label.replaceAll('_', ' ')} ${typeof value === 'number' ? fmt(value) : String(value)}`);
      const matches = result.matches;
      const rows = matches.length ? scrollTable(['PRODUCT ID', 'PRODUCT', 'DESCRIPTION', 'STOCK'], matches.map(match => [
        html(match.id), html(match.title), html(match.description), fmt(match.stock),
      ])) : '<p class="empty-message">No descriptions contain this exact text.</p>';
      const preview = result.count > matches.length ? `<p class="panel-note">Showing ${fmt(matches.length)} of ${fmt(result.count)} matches.</p>` : '';
      const stats = statistics.length ? `<p class="panel-note">${html(statistics.join(' · '))}</p>` : '';
      const label = exactMethods[result.method] ?? result.method;
      byId('exact-substring-result').innerHTML = exactSummary(
        `${label} found ${fmt(result.count)} ${result.count === 1 ? 'match' : 'matches'} for “${result.pattern}” in V${result.version}.`,
        result.verified,
      ) + rows + preview + stats;
    });
}

function exactCategoryOptions(id, names, active) {
  const select = byId(`exact-${id}`);
  select.replaceChildren(...names.map(name => new Option(name, name)));
  select.value = names.includes(active) ? active : names[0] ?? '';
}

function renderExactCategory(result) {
  exactState.category = result;
  const names = Object.keys(result.parents);
  const child = exactValue('move-child');
  const parent = exactValue('move-parent');
  exactCategoryOptions('category-from', names, result.from);
  exactCategoryOptions('category-to', names, result.to);
  const movable = names.filter(name => name !== result.root);
  exactCategoryOptions('move-child', movable, child);
  exactCategoryOptions('move-parent', names, parent || result.root);
  byId('exact-move-form').querySelector('button[type="submit"]').disabled = !movable.length;
  const intervals = result.segments.map(([start, end]) => `[${fmt(start)}, ${fmt(end)})`);
  const rows = names.map(name => [html(name), html(result.parents[name] ?? 'Root'), exactFmt(result.weights[name])]);
  byId('exact-category-result').innerHTML = exactSummary(
    `V${result.version} path ${result.from} → ${result.to} totals ${exactFmt(result.total)} units. The reference has ${exactFmt(result.expected)}.`,
    result.verified,
  ) + `<p class="prose">${html(result.nodes.join(' → '))}</p>` + `<p class="prose">Zero-based heavy-light segments ${html(intervals.join(', '))}</p>` +
    `<details class="prose"><summary>Category parents and stock weights</summary>${scrollTable(['CATEGORY', 'PARENT', 'STOCK UNITS'], rows)}</details>`;
}

function loadExactCategory() {
  const params = { ...exactVersion('category') };
  for (const field of ['from', 'to']) {
    const value = exactValue(`category-${field}`);
    if (value) params[field] = value;
  }
  return exactRead('category', 'category', params, 'Reading the category path…', renderExactCategory);
}

function moveExactCategory(form) {
  if (!exactState.category) {
    exactFeedback('move-status', 'Load a category path before moving a category.', true);
    return;
  }
  const child = exactValue('move-child');
  const parent = exactValue('move-parent');
  return exactMutation(form, 'move-status', 'category', {
    ...exactVersion('category'), generation: exactState.category.generation,
    child, parent, from: exactValue('category-from'), to: exactValue('category-to'),
  }, result => {
    requests.get('exact-category')?.abort();
    exactFeedback('move-status', `Moved ${child} under ${parent} and rebuilt the path index.`);
    renderExactCategory(result);
  });
}

function exactIntervals(count) {
  const text = exactValue('offline-intervals').trim();
  if (!text) throw new Error('Enter at least one interval such as 1-20.');
  return text.split(/[,;\n]+/).filter(item => item.trim()).map(item => {
    const match = item.match(/^\s*(\d+)\s*[-–]\s*(\d+)\s*$/);
    if (!match) throw new Error(`Read “${item.trim()}” as a start-end interval, for example 1-20.`);
    const [, from, to] = match.map(Number);
    if (from < 1 || from > count + 1 || to < from - 1 || to > count) {
      throw new Error(`Use positions within events 1–${fmt(count)}. For an empty interval, set the end one position before the start.`);
    }
    return [from, to];
  });
}

function runExactOffline() {
  const count = exactNumber('offline-count');
  let intervals;
  try {
    intervals = exactIntervals(count);
  } catch (error) {
    showError('exact-offline-result', error);
    return;
  }
  const threshold = exactValue('offline-threshold');
  return exactEvaluate('offline', 'offline', { count, intervals, threshold }, 'Ordering the historical query batch…', result => {
    const rows = result.intervals.map(([start, end], index) => [
      fmt(index + 1), exactIntervalLabel(start, end), fmt(result.results[index]), fmt(result.expected[index]),
    ]);
    const sorted = result.sorted;
    const orderedQueries = result.order.map(position => fmt(position + 1)).join(', ');
    const sample = result.events.map(event => html(event.product_id)).join(', ');
    byId('exact-offline-result').innerHTML = exactSummary(
      `${fmt(result.event_count)} view events · ${fmt(result.moves)} window moves · ${fmt(result.naive_visits)} independent visits · block width ${fmt(result.block_size)}`,
      result.verified && sorted.verified,
    ) + scrollTable(['QUERY', 'EVENT INTERVAL', 'MO DISTINCT', 'DIRECT DISTINCT'], rows) +
      `<p class="panel-note">Mo execution order ${html(orderedQueries)}. In query 1, the sorted-block count of IDs at or below ${html(sorted.threshold)} is ${fmt(sorted.count)}. The reference has ${fmt(sorted.expected)}.</p>` +
      (sample ? `<details class="prose"><summary>First ${fmt(result.events.length)} view-event product IDs</summary><p>${sample}</p></details>` : '');
  });
}

function activateExactPanel(panel, focus = false) {
  exactState.panel = panel;
  for (const name of exactPanels) {
    const selected = name === panel;
    const tab = document.querySelector(`[data-exact-panel="${name}"]`);
    tab.setAttribute('aria-pressed', String(selected));
    byId(`exact-${name}-panel`).hidden = !selected;
    if (selected && focus) tab.focus();
  }
  if (panel === 'category' && !exactState.category) loadExactCategory();
}

function resetExactDataset() {
  exactState.dataset = selectedDataset();
  exactState.epoch += 1;
  exactState.inventory = null;
  exactState.category = null;
  for (const panel of [...exactPanels, 'range']) {
    requests.get(`exact-${panel}`)?.abort();
    byId(`exact-${panel}-result`).replaceChildren();
  }
  for (const panel of exactVersionFields) {
    byId(`exact-${panel}-version`).replaceChildren(new Option('Latest version', ''));
  }
  for (const name of ['category-from', 'category-to', 'move-child', 'move-parent']) {
    byId(`exact-${name}`).replaceChildren(new Option('Loading categories…', ''));
  }
  exactFeedback('stock-status', '');
  exactFeedback('move-status', '');
}

function loadExact() {
  if (exactState.dataset !== selectedDataset()) resetExactDataset();
  if (!exactState.inventory) loadExactInventory();
  activateExactPanel(exactState.panel);
}

function setupExact() {
  const actions = {
    'inventory-form': loadExactInventory, 'stock-form': saveExactStock, 'range-form': runExactRanges,
    'substring-form': runExactSubstring, 'category-form': loadExactCategory,
    'move-form': moveExactCategory, 'offline-form': runExactOffline,
  };
  for (const [id, submit] of Object.entries(actions)) {
    byId(`exact-${id}`).addEventListener('submit', event => {
      event.preventDefault();
      submit(event.currentTarget);
    });
  }
  byId('exact-range-lab').addEventListener('change', updateExactRangeControls);
  updateExactRangeControls();
  const tabButtons = document.querySelectorAll('[data-exact-panel]');
  for (const tab of tabButtons) {
    tab.addEventListener('click', () => activateExactPanel(tab.dataset.exactPanel));
    tab.addEventListener('keydown', event => {
      const current = exactPanels.indexOf(tab.dataset.exactPanel);
      const positions = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: exactPanels.length - 1 };
      if (!Object.hasOwn(positions, event.key)) return;
      event.preventDefault();
      activateExactPanel(exactPanels[(positions[event.key] + exactPanels.length) % exactPanels.length], true);
    });
  }
}
