// Fork (roadmap P2): OpenSwim export page actions.
(function () {
    async function openswimRequest(url, body) {
        const options = {method: 'POST', headers: {Accept: 'application/json'}};
        if (body !== undefined) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        const response = await fetch(url, options);
        let data;
        try { data = await response.json(); } catch { throw new Error('Unexpected response. Reload and try again.'); }
        if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
        return data;
    }

    async function openswimAction(action, episodeId) {
        try {
            if (action === 'sync') {
                const data = await openswimRequest('/api/openswim/sync');
                appToast(`${data.exported} exported; ${data.failed} failed.`, {type: data.failed ? 'error' : 'success'});
            } else if (action === 'reexport' || action === 'reexport-now') {
                if (action === 'reexport' && !await appConfirm('Rebuild every file in the OpenSwim folder at its current number, using the current export settings?')) return false;
                const data = await openswimRequest('/api/openswim/reexport');
                appToast(`${data.exported} re-exported; ${data.failed} failed.`, {type: data.failed ? 'error' : 'success'});
            } else if (action === 'retry') {
                const data = await openswimRequest('/api/openswim/retry');
                appToast(`${data.exported} exported; ${data.failed} still failing.`, {type: data.failed ? 'error' : 'success'});
            } else if (action === 'remove') {
                if (!await appConfirm('Remove this episode from the OpenSwim folder and delete it from the app? Your resume point is kept, and you can download it again later.', {danger: true})) return false;
                await openswimRequest('/api/openswim/clear', {episode_ids: [Number(episodeId)], delete_source: true});
                appToast('Removed from the folder and the app.', {type: 'success'});
            } else if (action === 'clear-all') {
                if (!await appConfirm('Delete every episode in the OpenSwim folder, both the copies and the episodes in the app? Do this after loading the headphones. Your resume points are kept.', {danger: true})) return false;
                const data = await openswimRequest('/api/openswim/clear', {episode_ids: null, delete_source: true});
                appToast(`Cleared ${data.cleared} episode(s); deleted ${data.deleted} from the app.`, {type: 'success'});
            } else {
                return false;
            }
        } catch (error) {
            appToast(error.message, {type: 'error'});
            return false;
        }
        window.location.reload();
        return true;
    }
    window.openswimAction = openswimAction;

    // --- Uploads (your own files) ---------------------------------------------------------------------
    async function uploadFiles(form) {
        const files = form.elements.files.files;
        if (!files || !files.length) { appToast('Choose one or more audio files first.', {type: 'error'}); return false; }
        const body = new FormData();
        for (const file of files) body.append('files', file);
        body.append('kind', form.querySelector('input[name="kind"]:checked')?.value || 'podcast');
        body.append('name', form.elements.name.value || '');
        const status = document.getElementById('upload-status');
        const button = form.querySelector('button[type="submit"]');
        if (button) button.disabled = true;
        if (status) status.textContent = `Uploading ${files.length} file(s)…`;
        try {
            const response = await fetch('/api/openswim/uploads', {method: 'POST', headers: {Accept: 'application/json'}, body});
            let data;
            try { data = await response.json(); } catch { throw new Error('Unexpected response. Reload and try again.'); }
            if (!response.ok) throw new Error(data.detail || `Upload failed (${response.status})`);
            const next = data.kind === 'clean' ? 'They will appear in the folder shortly.' : 'Ads are being removed; they join the folder when done.';
            appToast(`Added ${data.created.length} file(s). ${next}${data.errors.length ? ' Skipped: ' + data.errors.join('; ') : ''}`,
                {type: data.errors.length ? 'error' : 'success', timeout: 10000});
            form.reset();
            if (status) status.textContent = '';
            return data;
        } catch (error) {
            appToast(error.message, {type: 'error'});
            if (status) status.textContent = '';
            return false;
        } finally {
            if (button) button.disabled = false;
        }
    }
    window.openswimUploadFiles = uploadFiles;
    document.addEventListener('submit', event => {
        if (event.target.id !== 'upload-form') return;
        event.preventDefault();
        uploadFiles(event.target);
    });

    // --- Export settings (fork roadmap P5) ---------------------------------------------------------
    async function saveExportSettings(form) {
        const values = {
            max_part_minutes: Number(form.elements.max_part_minutes.value),
            loudness: form.elements.loudness.value,
            audio_format: form.elements.audio_format.value,
        };
        try {
            await openswimRequest('/api/openswim/settings', values);
        } catch (error) {
            appToast(error.message, {type: 'error'});
            return false;
        }
        const hasFiles = Boolean(document.querySelector('#openswim-rows tr[data-episode-id]'));
        if (hasFiles && await appConfirm('Settings saved. Re-export the files already in the folder with the new settings now?')) {
            return openswimAction('reexport-now');
        }
        appToast('Settings saved. New exports will use them.', {type: 'success'});
        return true;
    }
    window.openswimSaveSettings = saveExportSettings;
    document.addEventListener('submit', event => {
        if (event.target.id !== 'export-settings-form') return;
        event.preventDefault();
        saveExportSettings(event.target);
    });

    // --- Ordering (fork roadmap P3) ---------------------------------------------------------------
    const tbody = () => document.getElementById('openswim-rows');
    const rows = () => Array.from(tbody()?.querySelectorAll('tr[data-episode-id]') || []);
    const currentIds = () => rows().map(row => Number(row.dataset.episodeId));
    let savedIds = null;

    function refreshOrderState() {
        if (savedIds === null) savedIds = currentIds();
        rows().forEach((row, index) => {
            const cell = row.querySelector('[data-position-cell]');
            if (cell) cell.textContent = String(index + 1).padStart(3, '0');
        });
        const dirty = currentIds().join(',') !== savedIds.join(',');
        const bar = document.getElementById('order-bar');
        if (bar) { bar.hidden = !dirty; bar.classList.toggle('hidden', !dirty); }  // class beats .flex display
        return dirty;
    }

    function placeRows(ids) {
        if (savedIds === null) savedIds = currentIds();  // capture the saved order before the first change
        const body = tbody();
        const byId = new Map(rows().map(row => [Number(row.dataset.episodeId), row]));
        ids.forEach(id => { const row = byId.get(Number(id)); if (row) body.appendChild(row); });
        return refreshOrderState();
    }

    function moveRow(episodeId, delta) {
        const ids = currentIds();
        const from = ids.indexOf(Number(episodeId));
        const to = from + Number(delta);
        if (from < 0 || to < 0 || to >= ids.length) return false;
        ids.splice(to, 0, ids.splice(from, 1)[0]);
        placeRows(ids);
        return true;
    }

    // Send a row straight to the top or bottom of the list.
    function moveToEdge(episodeId, edge) {
        const ids = currentIds();
        const id = Number(episodeId);
        const from = ids.indexOf(id);
        if (from < 0 || !['top', 'bottom'].includes(edge)) return false;
        if ((edge === 'top' && from === 0) || (edge === 'bottom' && from === ids.length - 1)) return false;
        ids.splice(from, 1);
        if (edge === 'top') ids.unshift(id); else ids.push(id);
        placeRows(ids);
        return true;
    }

    function moveBefore(dragId, targetId, after = false) {
        const ids = currentIds();
        dragId = Number(dragId); targetId = Number(targetId);
        if (dragId === targetId || !ids.includes(dragId) || !ids.includes(targetId)) return false;
        ids.splice(ids.indexOf(dragId), 1);
        ids.splice(ids.indexOf(targetId) + (after ? 1 : 0), 0, dragId);
        placeRows(ids);
        return true;
    }

    // Undated episodes sort last; ISO timestamps compare correctly as strings.
    const byDate = (a, b) => (a.dataset.date || '\uffff').localeCompare(b.dataset.date || '\uffff');

    function sortedIds(mode) {
        const list = rows();
        if (mode === 'release') return list.sort(byDate).map(r => Number(r.dataset.episodeId));
        if (mode === 'show') {
            return list.sort((a, b) => (a.dataset.show || '').localeCompare(b.dataset.show || '', undefined, {sensitivity: 'base'}) || byDate(a, b))
                .map(r => Number(r.dataset.episodeId));
        }
        if (mode === 'interleave') {
            // Round-robin across shows, each show in release order; shows ordered by their earliest episode.
            const groups = new Map();
            list.sort(byDate).forEach(row => {
                const key = row.dataset.show || '';
                if (!groups.has(key)) groups.set(key, []);
                groups.get(key).push(Number(row.dataset.episodeId));
            });
            const queues = Array.from(groups.values());
            const result = [];
            while (queues.some(q => q.length)) queues.forEach(q => { if (q.length) result.push(q.shift()); });
            return result;
        }
        return currentIds();
    }

    function sortRows(mode) { return placeRows(sortedIds(mode)); }
    function undoOrder() { if (savedIds) placeRows(savedIds); }

    async function saveOrder() {
        try {
            const data = await openswimRequest('/api/openswim/order', {episode_ids: currentIds()});
            appToast(`Order saved; ${data.renamed} file(s) renumbered.`, {type: 'success'});
        } catch (error) {
            appToast(error.message, {type: 'error'});
            return false;
        }
        savedIds = currentIds();
        refreshOrderState();
        window.location.reload();
        return true;
    }

    Object.assign(window, {openswimMoveToEdge: moveToEdge, openswimMoveRow: moveRow, openswimMoveBefore: moveBefore, openswimSortRows: sortRows,
        openswimSortedIds: sortedIds, openswimSaveOrder: saveOrder, openswimUndoOrder: undoOrder,
        openswimRefreshOrder: refreshOrderState});

    document.addEventListener('click', event => {
        const edge = event.target.closest('[data-order-edge]');
        if (edge) { moveToEdge(edge.closest('tr').dataset.episodeId, edge.dataset.orderEdge); edge.focus(); return; }
        const move = event.target.closest('[data-order-move]');
        if (move) { moveRow(move.closest('tr').dataset.episodeId, move.dataset.orderMove); move.focus(); return; }
        const sort = event.target.closest('[data-order-sort]');
        if (sort) { sortRows(sort.dataset.orderSort); return; }
        const action = event.target.closest('[data-order-action]');
        if (action?.dataset.orderAction === 'undo') undoOrder();
        if (action?.dataset.orderAction === 'save') { action.disabled = true; saveOrder().finally(() => { action.disabled = false; }); }
    });

    let dragId = null;
    document.addEventListener('dragstart', event => {
        const row = event.target.closest?.('tr[data-episode-id]');
        if (!row) return;
        dragId = row.dataset.episodeId;
        row.classList.add('opacity-50');
        if (event.dataTransfer) { event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', dragId); }
    });
    document.addEventListener('dragover', event => {
        if (dragId && event.target.closest?.('tr[data-episode-id]')) event.preventDefault();
    });
    document.addEventListener('drop', event => {
        const row = event.target.closest?.('tr[data-episode-id]');
        if (!dragId || !row) return;
        event.preventDefault();
        const rect = row.getBoundingClientRect();
        moveBefore(dragId, row.dataset.episodeId, event.clientY > rect.top + rect.height / 2);
    });
    document.addEventListener('dragend', () => {
        rows().forEach(row => row.classList.remove('opacity-50'));
        dragId = null;
    });
    document.addEventListener('DOMContentLoaded', () => { if (tbody()) refreshOrderState(); });

    document.addEventListener('click', event => {
        const button = event.target.closest('[data-openswim-action]');
        if (!button) return;
        event.preventDefault();
        button.disabled = true;
        openswimAction(button.dataset.openswimAction, button.dataset.episodeId).finally(() => { button.disabled = false; });
    });
})();
