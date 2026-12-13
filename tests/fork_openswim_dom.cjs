// Fork roadmap P2: run the shipped openswim.js against the rendered OpenSwim page (no browser).
const {JSDOM, VirtualConsole} = require('jsdom');
const fs = require('node:fs');
const assert = require('node:assert/strict');

async function main() {
  const virtualConsole = new VirtualConsole();  // swallow jsdom's "navigation not implemented" on reload
  const dom = new JSDOM(fs.readFileSync(0, 'utf8'), {url: 'http://localhost/openswim', runScripts: 'outside-only', virtualConsole});
  const w = dom.window;
  const calls = [];
  const messages = [];
  let confirmAnswer = true;
  const confirms = [];
  w.appConfirm = async (text, options) => { confirms.push({text, options}); return confirmAnswer; };
  w.appToast = (message, options) => messages.push({message, type: options?.type});
  w.fetch = async (url, options) => {
    calls.push({url, method: options.method, body: options.body ? JSON.parse(options.body) : undefined});
    if (url === '/api/openswim/sync') return Response.json({status: 'ok', exported: 1, failed: 0});
    if (url === '/api/openswim/clear') return Response.json({status: 'ok', cleared: 2});
    return Response.json({detail: 'nope'}, {status: 409});
  };
  w.eval(fs.readFileSync('app/web/static/js/openswim.js', 'utf8'));

  assert.equal(await w.openswimAction('sync'), true);
  assert.deepEqual(calls.at(-1), {url: '/api/openswim/sync', method: 'POST', body: undefined});
  assert.equal(messages.at(-1).message, '1 exported; 0 failed.');

  const removeButton = w.document.querySelector('[data-openswim-action="remove"]');
  const id = Number(removeButton.dataset.episodeId);
  assert.equal(await w.openswimAction('remove', String(id)), true);
  assert.deepEqual(calls.at(-1).body, {episode_ids: [id], delete_source: true, renumber: true});

  // Declining the confirmation sends nothing; clear-all asks with danger styling and sends null.
  confirmAnswer = false;
  calls.length = 0;
  assert.equal(await w.openswimAction('clear-all'), false);
  assert.equal(calls.length, 0);
  assert.equal(confirms.at(-1).options.danger, true);
  confirmAnswer = true;
  assert.equal(await w.openswimAction('clear-all'), true);
  assert.deepEqual(calls.at(-1).body, {episode_ids: null, delete_source: true});

  // Server errors surface as toasts.
  assert.equal(await w.openswimAction('retry'), false);
  assert.deepEqual(messages.at(-1), {message: 'nope', type: 'error'});
  assert.equal(await w.openswimAction('bogus'), false);

  // --- P3 ordering. Rendered rows: episode 2 (#001), episode 1 (#002), one show.
  const body = w.document.getElementById('openswim-rows');
  const ids = () => Array.from(body.querySelectorAll('tr[data-episode-id]'), r => Number(r.dataset.episodeId));
  const numbers = () => Array.from(body.querySelectorAll('[data-position-cell]'), c => c.textContent);
  const bar = w.document.getElementById('order-bar');
  const barShown = () => !bar.hidden && !bar.classList.contains('hidden');
  assert.deepEqual(ids(), [2, 1]);
  assert.equal(barShown(), false);
  assert.equal(w.openswimMoveRow(1, -1), true);
  assert.deepEqual(ids(), [1, 2]);
  assert.deepEqual(numbers(), ['001', '002']);
  assert.equal(barShown(), true);
  assert.equal(w.openswimMoveRow(1, -1), false);  // already first
  w.openswimUndoOrder();
  assert.deepEqual(ids(), [2, 1]);
  assert.equal(barShown(), false);

  // Buttons are wired through the delegated click handler.
  body.querySelector('tr[data-episode-id="2"] [data-order-move="1"]').click();
  assert.deepEqual(ids(), [1, 2]);
  w.openswimUndoOrder();

  // Top/bottom buttons: one click to either end; no-op when already there.
  body.querySelector('tr[data-episode-id="1"] [data-order-edge="top"]').click();
  assert.deepEqual(ids(), [1, 2]);
  assert.deepEqual(numbers(), ['001', '002']);
  assert.equal(barShown(), true);
  assert.equal(w.openswimMoveToEdge(1, 'top'), false);
  body.querySelector('tr[data-episode-id="1"] [data-order-edge="bottom"]').click();
  assert.deepEqual(ids(), [2, 1]);
  assert.equal(barShown(), false);  // back to the saved order
  assert.equal(w.openswimMoveToEdge(1, 'bottom'), false);
  assert.equal(w.openswimMoveToEdge(1, 'sideways'), false);
  assert.equal(w.openswimMoveToEdge(999, 'top'), false);

  // Drag placement: before/after the drop target.
  assert.equal(w.openswimMoveBefore(1, 2, false), true);
  assert.deepEqual(ids(), [1, 2]);
  assert.equal(w.openswimMoveBefore(1, 2, true), true);
  assert.deepEqual(ids(), [2, 1]);
  assert.equal(w.openswimMoveBefore(1, 1, true), false);

  // Quick sorts, using extra rows for two more shows.
  const template = body.querySelector('tr[data-episode-id="1"]');
  const extra = [[10, 'Alpha', '2023-05-01T00:00:00Z'], [11, 'Alpha', '2023-01-01T00:00:00Z'], [12, 'Zulu', ''], [13, 'Zulu', '2022-01-01T00:00:00Z']];
  for (const [id, show, date] of extra) {
    const row = template.cloneNode(true);
    row.dataset.episodeId = String(id); row.dataset.show = show; row.dataset.date = date;
    body.appendChild(row);
  }
  // Fixture rows: 1 = Café (2024-01), 2 = Café (2024-02).
  for (const row of body.querySelectorAll('tr[data-episode-id="1"], tr[data-episode-id="2"]')) row.dataset.show = 'Cafe';
  body.querySelector('tr[data-episode-id="1"]').dataset.date = '2024-01-01T00:00:00Z';
  body.querySelector('tr[data-episode-id="2"]').dataset.date = '2024-02-01T00:00:00Z';
  assert.deepEqual([...w.openswimSortedIds('release')], [13, 11, 10, 1, 2, 12]);        // undated last
  assert.deepEqual([...w.openswimSortedIds('show')], [11, 10, 1, 2, 13, 12]);           // Alpha, Cafe, Zulu
  assert.deepEqual([...w.openswimSortedIds('interleave')], [13, 11, 1, 12, 10, 2]);     // round-robin by earliest show
  w.document.querySelector('[data-order-sort="release"]').click();
  assert.deepEqual(ids(), [13, 11, 10, 1, 2, 12]);
  assert.deepEqual(numbers(), ['001', '002', '003', '004', '005', '006']);

  // Save posts the on-screen order.
  calls.length = 0;
  w.fetch = async (url, options) => {
    calls.push({url, body: JSON.parse(options.body)});
    return Response.json({status: 'ok', episodes: 6, renamed: 4, moved: 4});
  };
  assert.equal(await w.openswimSaveOrder(), true);
  assert.deepEqual(calls, [{url: '/api/openswim/order', body: {episode_ids: [13, 11, 10, 1, 2, 12]}}]);
  assert.equal(messages.at(-1).message, 'Order saved; 4 file(s) renumbered.');
  assert.equal(barShown(), false);

  // --- P5 export settings form.
  const form = w.document.getElementById('export-settings-form');
  form.elements.max_part_minutes.value = '45';
  form.elements.loudness.value = 'standard';
  form.elements.audio_format.value = 'compact';
  calls.length = 0;
  confirmAnswer = true;
  w.fetch = async (url, options) => {
    calls.push({url, body: options.body ? JSON.parse(options.body) : undefined});
    if (url === '/api/openswim/settings') return Response.json({status: 'ok', settings: {}});
    return Response.json({status: 'ok', exported: 2, failed: 0, requeued: 2});
  };
  assert.equal(await w.openswimSaveSettings(form), true);
  assert.deepEqual(calls[0], {url: '/api/openswim/settings', body: {max_part_minutes: 45, loudness: 'standard', audio_format: 'compact'}});
  assert.equal(calls[1].url, '/api/openswim/reexport');  // rows exist and the re-export prompt was accepted
  confirmAnswer = false;
  calls.length = 0;
  assert.equal(await w.openswimSaveSettings(form), true);
  assert.equal(calls.length, 1);
  assert.equal(messages.at(-1).message, 'Settings saved. New exports will use them.');
  w.fetch = async () => Response.json({detail: 'Part length must be 0 (never split) or between 5 and 600 minutes'}, {status: 422});
  assert.equal(await w.openswimSaveSettings(form), false);
  assert.match(messages.at(-1).message, /Part length must be/);

  // --- Selection: group moves, dragging a selection, bulk and "above" removal.
  // Saved order now: 13, 11, 10, 1, 2, 12. Cloned rows share row 1's checkbox value; fix that.
  for (const row of body.querySelectorAll('tr[data-episode-id]')) row.querySelector('.export-select').value = row.dataset.episodeId;
  assert.deepEqual(ids(), [13, 11, 10, 1, 2, 12]);
  const selBar = w.document.getElementById('selection-bar');
  const selShown = () => !selBar.hidden && !selBar.classList.contains('hidden');
  const all = w.document.getElementById('select-all-exports');
  assert.equal(selShown(), false);
  assert.equal(w.openswimSetSelection([10, 2]), 2);
  assert.equal(selShown(), true);
  assert.equal(w.document.getElementById('selection-count').textContent, '2 selected');
  assert.equal(all.indeterminate, true);
  assert.deepEqual([...w.openswimSelectedIds()], [10, 2]);
  assert(body.querySelector('tr[data-episode-id="10"]').classList.contains('is-selected'));

  assert.equal(w.openswimMoveSelected('up'), true);
  assert.deepEqual(ids(), [13, 10, 11, 2, 1, 12]);
  assert.equal(barShown(), true);
  assert.equal(w.openswimMoveSelected('down'), true);
  assert.deepEqual(ids(), [13, 11, 10, 1, 2, 12]);   // back where it started
  assert.equal(barShown(), false);
  w.document.querySelector('[data-selection-action="top"]').click();
  assert.deepEqual(ids(), [10, 2, 13, 11, 1, 12]);
  assert.equal(w.openswimMoveSelected('up'), false);  // already at the top
  w.document.querySelector('[data-selection-action="bottom"]').click();
  assert.deepEqual(ids(), [13, 11, 1, 12, 10, 2]);
  assert.equal(w.openswimMoveSelected('down'), false);
  w.openswimUndoOrder();

  // Dragging a ticked row moves every ticked row; dropping on a ticked row does nothing.
  assert.equal(w.openswimMoveBefore(2, 11, false), true);
  assert.deepEqual(ids(), [13, 10, 2, 11, 1, 12]);
  assert.equal(w.openswimMoveBefore(2, 10, true), false);
  // An unticked row still drags alone.
  assert.equal(w.openswimMoveBefore(12, 13, false), true);
  assert.deepEqual(ids(), [12, 13, 10, 2, 11, 1]);
  // "Remove above" is hidden only on the current first row.
  assert.equal(body.querySelector('tr[data-episode-id="12"] [data-remove-above]').hidden, true);
  assert.equal(body.querySelector('tr[data-episode-id="13"] [data-remove-above]').hidden, false);

  // Removal is refused while the order has unsaved changes.
  calls.length = 0;
  assert.equal(await w.openswimRemoveSelected(), false);
  assert.equal(calls.length, 0);
  assert.match(messages.at(-1).message, /Save or undo your order change first/);
  w.openswimUndoOrder();

  w.fetch = async (url, options) => {
    calls.push({url, body: JSON.parse(options.body)});
    return Response.json({status: 'ok', cleared: 2, deleted: 2, renumbered: 4});
  };
  confirmAnswer = true;
  assert.equal(await w.openswimRemoveSelected(), true);
  assert.deepEqual(calls.at(-1), {url: '/api/openswim/clear', body: {episode_ids: [10, 2], delete_source: true, renumber: true}});
  assert.equal(confirms.at(-1).options.danger, true);
  assert.match(confirms.at(-1).text, /Remove 2 selected episode/);
  // Remove above: everything before episode 1 in the saved order 13, 11, 10, 1, 2, 12.
  assert.equal(await w.openswimRemoveAbove(1), true);
  assert.deepEqual(calls.at(-1).body, {episode_ids: [13, 11, 10], delete_source: true, renumber: true});
  assert.match(confirms.at(-1).text, /Remove the 3 episode\(s\) above/);
  assert.equal(await w.openswimRemoveAbove(13), false);  // nothing above the first row
  // The row button is wired too.
  calls.length = 0;
  body.querySelector('tr[data-episode-id="11"] [data-remove-above]').click();
  await new Promise(resolve => setTimeout(resolve, 0));
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(calls.at(-1).body.episode_ids, [13]);
  // Declining sends nothing.
  confirmAnswer = false;
  calls.length = 0;
  assert.equal(await w.openswimRemoveAbove(2), false);
  assert.equal(calls.length, 0);
  confirmAnswer = true;

  // Select all / clear.
  all.checked = true;
  all.dispatchEvent(new w.Event('change', {bubbles: true}));
  assert.equal(w.openswimSelectedIds().length, 6);
  w.document.querySelector('[data-selection-action="clear"]').click();
  assert.equal(w.openswimSelectedIds().length, 0);
  assert.equal(selShown(), false);

  // --- Uploads: FormData carries every file, the chosen kind and the name.
  const uploadForm = w.document.getElementById('upload-form');
  calls.length = 0;
  assert.equal(await w.openswimUploadFiles(uploadForm), false);  // no files chosen
  assert.equal(calls.length, 0);
  const chosen = [new w.File(['a'], 'Chapter 1.mp3', {type: 'audio/mpeg'}), new w.File(['b'], 'Chapter 2.mp3', {type: 'audio/mpeg'})];
  Object.defineProperty(uploadForm.elements.files, 'files', {value: chosen, configurable: true});
  uploadForm.querySelector('input[name="kind"][value="clean"]').checked = true;
  uploadForm.elements.name.value = 'Big Book';
  let sent;
  w.fetch = async (url, options) => {
    sent = {url, form: options.body};
    return Response.json({status: 'ok', kind: 'clean', created: [{episode_id: 1}, {episode_id: 2}], errors: []});
  };
  const result = await w.openswimUploadFiles(uploadForm);
  assert.equal(sent.url, '/api/openswim/uploads');
  assert.deepEqual(sent.form.getAll('files').map(f => f.name), ['Chapter 1.mp3', 'Chapter 2.mp3']);
  assert.equal(sent.form.get('kind'), 'clean');
  assert.equal(sent.form.get('name'), 'Big Book');
  assert.equal(result.created.length, 2);
  assert.match(messages.at(-1).message, /Added 2 file\(s\)\. They will appear in the folder shortly\./);
  w.fetch = async () => Response.json({detail: 'a.mp3: not a readable audio file'}, {status: 422});
  Object.defineProperty(uploadForm.elements.files, 'files', {value: chosen, configurable: true});
  assert.equal(await w.openswimUploadFiles(uploadForm), false);
  assert.deepEqual(messages.at(-1), {message: 'a.mp3: not a readable audio file', type: 'error'});
  dom.window.close();
}

main().catch(error => { console.error(error); process.exitCode = 1; });
