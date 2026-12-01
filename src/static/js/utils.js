/* Inline toast, replacing alert(). Announced politely so screen-reader users
   get copy/export confirmations too. */
let toastTimer = null;

function showToast(message, kind = 'success') {
    let host = document.getElementById('toastHost');
    if (!host) {
        host = document.createElement('div');
        host.id = 'toastHost';
        host.className = 'toast-host';
        host.setAttribute('role', 'status');
        host.setAttribute('aria-live', 'polite');
        document.body.appendChild(host);
    }
    host.textContent = message;
    host.classList.remove('error', 'success');
    host.classList.add(kind, 'show');

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => host.classList.remove('show'), 2600);
}
window.showToast = showToast;

function debounce(fn, delay) {
    let timeout;
    return (...args) => {
        if (timeout) clearTimeout(timeout);
        timeout = setTimeout(() => fn(...args), delay);
    };
}

/* URL <-> filter state sync.

   Stays inert until applyURLParams() has consumed any incoming query string,
   otherwise the init filter pass would overwrite the very parameters a shared
   link is carrying. */
window.__URL_SYNC_READY = false;

/* Abstracts live in assets/abstracts.json (id -> text), fetched once, on the
   first "Show Abstract" or search, instead of being shipped in every card.

   A failed download rejects and is forgotten, so the next click or search
   tries again. Resolving to {} instead would be cached for the rest of the
   visit: every card would read "Abstract not available." and search would
   quietly stop covering abstracts. */
let __abstractsPromise = null;
window.loadAbstracts = function () {
    if (!__abstractsPromise) {
        __abstractsPromise = fetch('assets/abstracts.json')
            .then(r => {
                if (!r.ok) throw new Error(`abstracts.json: HTTP ${r.status}`);
                return r.json();
            })
            .catch(err => {
                __abstractsPromise = null;
                throw err;
            });
    }
    return __abstractsPromise;
};

function updateURL() {
    if (!window.__URL_SYNC_READY) return;

    const searchEl = document.getElementById('searchInput');
    const yearEl = document.getElementById('yearFilter');
    const categoryEl = document.getElementById('categoryFilter');
    const st = window.state;

    const params = new URLSearchParams();
    if (searchEl && searchEl.value) {
        params.set('search', searchEl.value);
    }
    if (yearEl && yearEl.value !== 'all') {
        params.set('year', yearEl.value);
    }
    if (categoryEl && categoryEl.value !== 'all') {
        params.set('category', categoryEl.value);
    }
    for (const [id, key] of [['subthemeFilter', 'subtheme'], ['typeFilter', 'type']]) {
        const el = document.getElementById(id);
        if (el && el.value !== 'all') params.set(key, el.value);
    }
    if (st.includeTags.size > 0) {
        params.set('include', Array.from(st.includeTags).join(','));
    }
    if (st.excludeTags.size > 0) {
        params.set('exclude', Array.from(st.excludeTags).join(','));
    }
    if (st.selectedPapers.size > 0) {
        params.set('selected', Array.from(st.selectedPapers).join(','));
        if (st.onlyShowSelected) {
            params.set('show_selected', 'true');
        }
    }

    const newSearch = params.toString() ? `?${params.toString()}` : '';
    window.history.replaceState(
        { filters: params.toString() },
        '',
        `${window.location.pathname}${newSearch}${window.location.hash || ''}`
    );
}
window.updateURL = updateURL;
