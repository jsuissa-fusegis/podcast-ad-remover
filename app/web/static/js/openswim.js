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
            } else if (action === 'retry') {
                const data = await openswimRequest('/api/openswim/retry');
                appToast(`${data.exported} exported; ${data.failed} still failing.`, {type: data.failed ? 'error' : 'success'});
            } else if (action === 'remove') {
                if (!await appConfirm('Remove this episode from the OpenSwim folder? The ad-free episode in the app is kept.')) return false;
                await openswimRequest('/api/openswim/clear', {episode_ids: [Number(episodeId)]});
                appToast('Removed from the folder.', {type: 'success'});
            } else if (action === 'clear-all') {
                if (!await appConfirm('Delete every exported file from the OpenSwim folder? Do this after copying them to the headphones. The ad-free episodes in the app are kept.', {danger: true})) return false;
                const data = await openswimRequest('/api/openswim/clear', {episode_ids: null});
                appToast(`Cleared ${data.cleared} episode(s).`, {type: 'success'});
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

    document.addEventListener('click', event => {
        const button = event.target.closest('[data-openswim-action]');
        if (!button) return;
        event.preventDefault();
        button.disabled = true;
        openswimAction(button.dataset.openswimAction, button.dataset.episodeId).finally(() => { button.disabled = false; });
    });
})();
