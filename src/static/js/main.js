document.addEventListener('DOMContentLoaded', function() {
    
    // Initialize theme system
    initializeTheme();

    // Initialize variables
    window.paperCards = document.querySelectorAll('.paper-row');
    window.searchInput = document.getElementById('searchInput');
    window.yearFilter = document.getElementById('yearFilter');
    window.tagFilters = document.querySelectorAll('.tag-filter');
    window.categoryFilter = document.getElementById('categoryFilter'); 

    window.toggleAbstract = async function(button) {
        const abstract = button.parentElement.querySelector('.paper-abstract');
        if (!abstract) return;
        if (!abstract.textContent) {
            // A second click while the text is still downloading would toggle
            // twice and leave the abstract hidden once it arrived.
            if (button.dataset.loading) return;
            button.dataset.loading = '1';
            try {
                const row = button.closest('.paper-row');
                const all = await window.loadAbstracts();
                abstract.textContent = (row && all[row.dataset.id]) || 'Abstract not available.';
            } catch (err) {
                // Nothing is written into the card, so the next click retries.
                showToast('Could not load the abstract. Check your connection and try again.', 'error');
                return;
            } finally {
                delete button.dataset.loading;
            }
        }
        const isShowing = abstract.classList.toggle('show');
        button.innerHTML = isShowing ? '📖 Hide Abstract' : '📖 Show Abstract';
        button.setAttribute('aria-expanded', isShowing ? 'true' : 'false');
    };

    /* Card controls are delegated from the grid rather than carried as inline
       onclick attributes on all 261 cards: one listener instead of ~1000, and
       the page stays compatible with a strict CSP. */
    const grid = document.querySelector('.papers-grid');
    if (grid) {
        grid.addEventListener('click', (ev) => {
            const abstractBtn = ev.target.closest('.abstract-toggle');
            if (abstractBtn) {
                ev.preventDefault();
                window.toggleAbstract(abstractBtn);
                return;
            }
            const shareBtn = ev.target.closest('.share-paper-btn');
            if (shareBtn) {
                ev.preventDefault();
                copyPaperLink(ev, shareBtn.dataset.paperId);
            }
        });

        grid.addEventListener('change', (ev) => {
            const cb = ev.target.closest('.selection-checkbox');
            if (cb) togglePaperSelection(cb.dataset.paperId, cb);
        });
    }

    // Thumbnails use native loading="lazy"; swap in the placeholder if one 404s.
    document.querySelectorAll('.paper-thumbnail img').forEach(img => {
        img.addEventListener('error', () => {
            if (!img.dataset.fallbackApplied) {
                img.dataset.fallbackApplied = '1';
                img.src = 'assets/thumbnails/placeholder.svg';
            }
        }, { once: true });
    });

    // Initialize paper card events
    document.querySelectorAll('.paper-card').forEach(card => {
        card.addEventListener('click', (ev) => {
            if (!state.isSelectionMode) return;
            // if click on link or abstract btn, ignore
            if (
                ev.target.classList.contains('paper-link') ||
                ev.target.closest('.paper-link') ||
                ev.target.classList.contains('abstract-toggle')
            ) {
                return;
            }
            const checkbox = card.querySelector('.selection-checkbox');
            if (checkbox && ev.target !== checkbox) {
                checkbox.checked = !checkbox.checked;
                const pid = card.parentElement.getAttribute('data-id');
                togglePaperSelection(pid, checkbox);
            }
        });
    });

    // Apply URL parameters, then let filter changes start writing to the URL
    applyURLParams();
    restoreSelection();
    window.__URL_SYNC_READY = true;

    // Show initial papers (applyFilters renumbers them itself)
    filterPapers();

    // Expose global functions for HTML onclick handlers
    window.copyBitcoinAddress = copyBitcoinAddress;
    window.clearSearch = clearSearch;
    window.toggleSelectionMode = toggleSelectionMode;
    window.clearSelection = clearSelection;
    window.showShareModal = showShareModal;
    window.hideShareModal = hideShareModal;
    window.copyShareLink = copyShareLink;
    window.removeFromSelection = removeFromSelection;
    window.togglePaperSelection = togglePaperSelection;
    window.handleCheckboxClick = handleCheckboxClick;
    window.scrollToPaper = scrollToPaper;
});
