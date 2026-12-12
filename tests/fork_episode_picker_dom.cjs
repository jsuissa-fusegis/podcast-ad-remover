// Fork roadmap P1: run the shipped episodes.js against the real rendered podcast page (no browser).
const {JSDOM} = require('jsdom');
const fs = require('node:fs');
const assert = require('node:assert/strict');

async function main() {
  const html = fs.readFileSync(0, 'utf8');
  const dom = new JSDOM(html, {url: 'http://localhost/subscriptions/90', runScripts: 'outside-only'});
  const w = dom.window;
  const messages = [];
  const calls = [];
  let confirmText = '';
  w.appConfirm = async text => { confirmText = text; return true; };
  w.appToast = message => messages.push(message);
  let resume = null;
  let resumeHtml = 'No resume point yet.';
  const cardsHtml = w.document.getElementById('episodes-grid').innerHTML;
  w.fetch = async (url, options = {}) => {
    calls.push({url: String(url), method: options.method || 'GET'});
    if (String(url).includes('/resume-point')) {
      if (options.method === 'DELETE') { resume = null; resumeHtml = 'No resume point yet.'; }
      else { resume = {episode_id: 4, title: 'Ep 4', pub_date: '2020-04-01 10:00:00', source: 'manual'}; resumeHtml = 'Resume point: Ep 4 (Apr 1, 2020), marked by you'; }
      return Response.json({status: 'ok', resume, resume_html: resumeHtml});
    }
    if (String(url).includes('/download')) return Response.json({status: 'queued'});
    return Response.json({episodes: [{id: 1}], html: cardsHtml, total: 7, has_more: false, resume, resume_html: resumeHtml});
  };
  w.eval(fs.readFileSync('app/web/static/js/episodes.js', 'utf8'));

  // Server render defaults: oldest first, hiding before the resume point.
  const data = JSON.parse(w.document.getElementById('episode-page-data').textContent);
  assert.equal(data.order, 'oldest');
  assert.equal(data.hideOlder, true);

  // Changing order / hide sends them to the API and remembers them per browser.
  await w.setEpisodeOrder('newest');
  assert.match(calls.at(-1).url, /order=newest/);
  assert.match(calls.at(-1).url, /hide_older=true/);
  assert.equal(w.localStorage.getItem('episode-order-preference'), 'newest');
  await w.setHideOlder(false);
  assert.match(calls.at(-1).url, /hide_older=false/);
  assert.equal(w.localStorage.getItem('episode-hide-older'), 'false');
  w.setEpisodeOrder('bogus');  // ignored, no request
  assert.equal(w.localStorage.getItem('episode-order-preference'), 'newest');

  // Batch download: select 5, 3 (already completed) and 1; queue 1 then 5, skip 3.
  for (const id of [5, 3, 1]) w.document.querySelector(`.episode-checkbox[value="${id}"]`).checked = true;
  calls.length = 0;
  await w.batchDownload();
  const posts = calls.filter(c => c.url.includes('/download'));
  assert.deepEqual(posts.map(c => c.url), ['/episodes/1/download', '/episodes/5/download']);
  assert(posts.every(c => c.method === 'POST'));
  assert.match(confirmText, /2 episode\(s\), oldest first/);
  assert.match(confirmText, /1 already downloaded/);
  assert(messages.at(-1).startsWith('2 queued; 0 failed'));

  // Nothing eligible: completed-only selection queues nothing.
  for (const cb of w.document.querySelectorAll('.episode-checkbox')) cb.checked = false;
  w.document.querySelector('.episode-checkbox[value="3"]').checked = true;
  calls.length = 0;
  await w.batchDownload();
  assert.equal(calls.length, 0);
  assert.match(messages.at(-1), /Nothing to download/);

  // Manual resume point: set, label updates, clear button appears; then clear.
  const clear = w.document.getElementById('clear-resume-point');
  assert.equal(clear.hidden, true);
  calls.length = 0;
  await w.setResumePoint(4);
  assert.equal(calls[0].url, '/api/subscriptions/90/resume-point?episode_id=4');
  assert.equal(calls[0].method, 'POST');
  assert.match(w.document.getElementById('resume-point').textContent, /Ep 4.*marked by you/);
  assert.equal(clear.hidden, false);
  await w.clearResumePoint();
  assert(calls.some(c => c.method === 'DELETE' && c.url === '/api/subscriptions/90/resume-point'));
  assert.match(w.document.getElementById('resume-point').textContent, /No resume point yet/);
  assert.equal(clear.hidden, true);

  // The action sheet offers "Start list here" to managers.
  w.showActionSheet = w.showActionSheet || (() => {});
  const sheet = w.document.getElementById('action-sheet');
  sheet.showModal = () => {};
  w.showActionSheet({stopPropagation() {}}, 4, false, false);
  assert.match(w.document.getElementById('action-sheet-content').innerHTML, /setResumePoint\(4\)/);
  // Fork P2: only finished episodes can be added to the OpenSwim folder.
  assert.doesNotMatch(w.document.getElementById('action-sheet-content').innerHTML, /addToOpenSwim/);
  w.showActionSheet({stopPropagation() {}}, 3, false, false);
  assert.match(w.document.getElementById('action-sheet-content').innerHTML, /addToOpenSwim\(3\)/);
  calls.length = 0;
  w.fetch = async (url, options = {}) => { calls.push({url: String(url), method: options.method}); return Response.json({status: 'ok', exported: 1, failed: 0}); };
  await w.addToOpenSwim(3);
  assert.deepEqual(calls, [{url: '/api/openswim/episodes/3', method: 'POST'}]);
  assert.equal(messages.at(-1), 'Added to the OpenSwim folder.');
  dom.window.close();
}

main().catch(error => { console.error(error); process.exitCode = 1; });
