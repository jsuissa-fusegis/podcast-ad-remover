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
  assert.deepEqual(calls.at(-1).body, {episode_ids: [id], delete_source: true});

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
  dom.window.close();
}

main().catch(error => { console.error(error); process.exitCode = 1; });
