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
                await openswimRequest('/api/openswim/clear', {episode_ids: [Number(episodeId)], delete_source: true, renumber: true});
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
        rows().forEach((row, index) => {
            const above = row.querySelector('[data-remove-above]');
            if (above) above.hidden = index === 0;  // nothing above the first row
        });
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
        const group = selectedIds();
        if (group.length > 1 && group.includes(dragId)) {
            // Dragging a ticked row carries every ticked row, keeping their relative order.
            if (group.includes(targetId)) return false;
            const rest = ids.filter(id => !group.includes(id));
            rest.splice(rest.indexOf(targetId) + (after ? 1 : 0), 0, ...group);
            if (rest.join(',') === ids.join(',')) return false;
            placeRows(rest);
            return true;
        }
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

    // --- Selection: move or remove several rows at once --------------------------------------------
    const checkboxes = () => rows().map(row => row.querySelector('.export-select')).filter(Boolean);
    function selectedIds() {
        return rows().filter(row => row.querySelector('.export-select')?.checked).map(row => Number(row.dataset.episodeId));
    }
    function refreshSelection() {
        const count = selectedIds().length;
        const total = checkboxes().length;
        const bar = document.getElementById('selection-bar');
        if (bar) { bar.hidden = !count; bar.classList.toggle('hidden', !count); }
        const label = document.getElementById('selection-count');
        if (label) label.textContent = `${count} selected`;
        const all = document.getElementById('select-all-exports');
        if (all) { all.checked = total > 0 && count === total; all.indeterminate = count > 0 && count < total; }
        rows().forEach(row => row.classList.toggle('is-selected', Boolean(row.querySelector('.export-select')?.checked)));
        return count;
    }
    function setSelection(ids) {
        const wanted = new Set(ids.map(Number));
        checkboxes().forEach(box => { box.checked = wanted.has(Number(box.value)); });
        return refreshSelection();
    }

    // Move every selected row together. up/down move the block one place (rows at an edge stay put);
    // top/bottom gather them at that end. Relative order is always kept.
    function moveSelected(direction) {
        const ids = currentIds();
        const chosen = new Set(selectedIds());
        if (!chosen.size) return false;
        let next = ids.slice();
        if (direction === 'top') next = [...ids.filter(id => chosen.has(id)), ...ids.filter(id => !chosen.has(id))];
        else if (direction === 'bottom') next = [...ids.filter(id => !chosen.has(id)), ...ids.filter(id => chosen.has(id))];
        else if (direction === 'up') {
            for (let i = 1; i < next.length; i++) {
                if (chosen.has(next[i]) && !chosen.has(next[i - 1])) [next[i - 1], next[i]] = [next[i], next[i - 1]];
            }
        } else if (direction === 'down') {
            for (let i = next.length - 2; i >= 0; i--) {
                if (chosen.has(next[i]) && !chosen.has(next[i + 1])) [next[i], next[i + 1]] = [next[i + 1], next[i]];
            }
        } else return false;
        if (next.join(',') === ids.join(',')) return false;
        placeRows(next);
        return true;
    }

    const titleOf = id => document.querySelector(`tr[data-episode-id="${id}"] .font-semibold`)?.textContent?.trim() || 'this episode';

    async function removeEpisodes(ids, question) {
        if (!ids.length) return false;
        if (refreshOrderState()) {
            appToast('Save or undo your order change first, then remove.', {type: 'error'});
            return false;
        }
        if (!await appConfirm(question, {danger: true})) return false;
        try {
            const data = await openswimRequest('/api/openswim/clear', {episode_ids: ids, delete_source: true, renumber: true});
            appToast(`Removed ${data.cleared} episode(s) from the folder and the app. The rest are renumbered from 001.`, {type: 'success'});
        } catch (error) {
            appToast(error.message, {type: 'error'});
            return false;
        }
        window.location.reload();
        return true;
    }
    function removeSelected() {
        const ids = selectedIds();
        return removeEpisodes(ids, `Remove ${ids.length} selected episode(s) from the OpenSwim folder and delete them from the app? Your resume points are kept.`);
    }
    function removeAbove(episodeId) {
        const ids = currentIds();
        const index = ids.indexOf(Number(episodeId));
        if (index <= 0) return Promise.resolve(false);
        return removeEpisodes(ids.slice(0, index),
            `Remove the ${index} episode(s) above "${titleOf(episodeId)}" from the OpenSwim folder and delete them from the app? Your resume points are kept.`);
    }

    document.addEventListener('change', event => {
        if (event.target.id === 'select-all-exports') {
            const on = event.target.checked;
            checkboxes().forEach(box => { box.checked = on; });
            refreshSelection();
        } else if (event.target.classList?.contains('export-select')) {
            refreshSelection();
        }
    });

    Object.assign(window, {openswimSelectedIds: selectedIds, openswimSetSelection: setSelection,
        openswimMoveSelected: moveSelected, openswimRemoveSelected: removeSelected, openswimRemoveAbove: removeAbove});

    Object.assign(window, {openswimMoveToEdge: moveToEdge, openswimMoveRow: moveRow, openswimMoveBefore: moveBefore, openswimSortRows: sortRows,
        openswimSortedIds: sortedIds, openswimSaveOrder: saveOrder, openswimUndoOrder: undoOrder,
        openswimRefreshOrder: refreshOrderState});

    document.addEventListener('click', event => {
        const selectionAction = event.target.closest('[data-selection-action]');
        if (selectionAction) {
            const what = selectionAction.dataset.selectionAction;
            if (what === 'remove') removeSelected();
            else if (what === 'clear') setSelection([]);
            else moveSelected(what);
            return;
        }
        const above = event.target.closest('[data-remove-above]');
        if (above) { removeAbove(above.closest('tr')?.dataset.episodeId || above.dataset.removeAbove); return; }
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
        const group = selectedIds();
        const dragging = group.length > 1 && group.includes(Number(dragId)) ? group : [Number(dragId)];
        rows().forEach(r => { if (dragging.includes(Number(r.dataset.episodeId))) r.classList.add('opacity-50'); });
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
