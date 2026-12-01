/* toggleSelectedOnly lives in filters.js, which owns the filter state and the
   button UI. Defining it here too would silently override that one: every JS
   file is concatenated into a single <script>, so duplicate top-level function
   declarations share one scope and the last one parsed wins. */

function toggleSelectionMode() {
    state.isSelectionMode = !state.isSelectionMode;
    document.body.classList.toggle('selection-mode', state.isSelectionMode);

    // Update toggle button icon, tooltip and accessible state
    const toggleButton = document.querySelector('.selection-mode-toggle');
    if (toggleButton) {
        const label = state.isSelectionMode ? 'Exit selection mode' : 'Enter selection mode';
        const iconName = state.isSelectionMode ? 'times' : 'list-check';
        toggleButton.innerHTML =
            `<svg class="icon" aria-hidden="true" focusable="false"><use href="#icon-${iconName}"></use></svg>` +
            `<span class="tooltip">${label}</span>`;
        toggleButton.setAttribute('aria-label', label);
        toggleButton.setAttribute('aria-pressed', state.isSelectionMode ? 'true' : 'false');
    }

    // Handle visibility and selection display
    if (!state.isSelectionMode) {
        if (state.onlyShowSelected) {
            state.onlyShowSelected = false;
            const button = document.querySelector('.preview-header-right .control-button.show-selected');
            if (button) {
                button.innerHTML = '<i class="fas fa-filter"></i> Show Selected Only';
            }
            const url = new URL(window.location.href);
            url.searchParams.delete('show_selected');
            window.history.replaceState({}, '', url.toString());
        }
        filterPapers();
    }

    updateSelectionCount();
}

function clearSelection() {
    state.selectedPapers.clear();
    state.onlyShowSelected = false;
    document.querySelectorAll('.paper-card').forEach(card => {
        card.classList.remove('selected');
        const checkbox = card.querySelector('.selection-checkbox');
        if (checkbox) checkbox.checked = false;
    });
    document.getElementById('selectionPreview').innerHTML = '';
    
    // Update button state
    const button = document.querySelector('.preview-header-right .control-button.show-selected');
    if (button) {
        button.innerHTML = '<i class="fas fa-filter"></i> Show Selected Only';
    }
    
    // Update URL and display
    const url = new URL(window.location.href);
    url.searchParams.delete('show_selected');
    url.searchParams.delete('selected');
    window.history.replaceState({}, '', url.toString());
    
    updateSelectionCount();
    filterPapers();
}

function togglePaperSelection(paperId, checkbox) {
    if (!state.isSelectionMode) return;
    
    const paperCard = checkbox.closest('.paper-card');
    const paperRow = paperCard.closest('.paper-row');

    if (checkbox.checked) {
        // Add to selection
        state.selectedPapers.add(paperId);
        paperCard.classList.add('selected');

        // Create preview item
        const title = paperRow.getAttribute('data-title');
        const authors = paperRow.getAttribute('data-authors');
        const year = paperRow.getAttribute('data-year');

        // Built with DOM APIs rather than innerHTML: titles and author lists
        // contain quotes and ampersands that would break interpolated markup.
        const previewItem = document.createElement('div');
        previewItem.className = 'preview-item';
        previewItem.setAttribute('data-paper-id', paperId);

        const content = document.createElement('div');
        content.className = 'preview-content';
        content.addEventListener('click', () => scrollToPaper(paperId));

        const titleEl = document.createElement('div');
        titleEl.className = 'preview-title';
        titleEl.textContent = `${title} (${year})`;

        const authorsEl = document.createElement('div');
        authorsEl.className = 'preview-authors';
        authorsEl.textContent = authors;

        content.append(titleEl, authorsEl);

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'preview-remove';
        removeBtn.setAttribute('aria-label', `Remove ${title} from selection`);
        removeBtn.innerHTML = '<i class="fas fa-times"></i>';
        removeBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            removeFromSelection(paperId);
        });

        previewItem.append(content, removeBtn);
        document.getElementById('selectionPreview').appendChild(previewItem);
    } else {
        removeFromSelection(paperId);
    }
    updateSelectionCount();
    if (state.onlyShowSelected) {
        filterPapers();
    }
    updateURL();
}

function removeFromSelection(paperId) {
    const checkbox = document.querySelector(`.paper-row[data-id="${CSS.escape(paperId)}"] .selection-checkbox`);
    if (checkbox) {
        checkbox.checked = false;
        state.selectedPapers.delete(paperId);

        const paperCard = checkbox.closest('.paper-card');
        if (paperCard) {
            paperCard.classList.remove('selected');
        }

        const previewItem = document.querySelector(`.preview-item[data-paper-id="${CSS.escape(paperId)}"]`);
        if (previewItem) {
            previewItem.remove();
        }

        updateSelectionCount();
        if (state.onlyShowSelected) {
            filterPapers();
        }
        updateURL();
    }
}

function updateSelectionCount() {
    const counter = document.querySelector('.selection-counter');
    if (!counter) return;
    counter.textContent = `${state.selectedPapers.size} paper${state.selectedPapers.size === 1 ? '' : 's'} selected`;
    persistSelection();
}

/* Selection survives a reload. Building a reading list across 261 papers and
   losing it to an accidental refresh was the obvious failure here. */
const SELECTION_KEY = 'xrai4aec.selection';

function persistSelection() {
    try {
        const ids = Array.from(state.selectedPapers);
        if (ids.length) localStorage.setItem(SELECTION_KEY, JSON.stringify(ids));
        else localStorage.removeItem(SELECTION_KEY);
    } catch (e) {
        // Private mode or a full quota: persistence is a nicety, not a requirement.
    }
}

function restoreSelection() {
    // A ?selected= link is an explicit instruction and wins over stored state.
    if (new URLSearchParams(window.location.search).get('selected')) return;

    let ids = [];
    try {
        ids = JSON.parse(localStorage.getItem(SELECTION_KEY) || '[]');
    } catch (e) {
        return;
    }
    if (!Array.isArray(ids) || !ids.length) return;

    if (!state.isSelectionMode) toggleSelectionMode();
    ids.map(window.resolvePaperId).forEach(id => {
        const row = document.querySelector(`.paper-row[data-id="${CSS.escape(id)}"]`);
        const cb = row && row.querySelector('.selection-checkbox');
        if (cb) {
            cb.checked = true;
            togglePaperSelection(id, cb);
        }
    });
}
window.restoreSelection = restoreSelection;

function handleCheckboxClick(ev, paperId, checkbox) {
    ev.stopPropagation();
    togglePaperSelection(paperId, checkbox);
}

function scrollToPaper(paperId) {
    const paperRow = document.querySelector(`.paper-row[data-id="${CSS.escape(paperId)}"]`);
    if (paperRow) {
        paperRow.scrollIntoView({ behavior: 'smooth', block: 'center' });
        
        const paperCard = paperRow.querySelector('.paper-card');
        if (paperCard) {
            // Reuse the themed pulse class; a hardcoded colour here was
            // unreadable in dark mode.
            paperCard.classList.add('highlight-pulse');
            setTimeout(() => paperCard.classList.remove('highlight-pulse'), 1500);
        }
    }
}