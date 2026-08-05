// Navigation controls
function scrollToTop() {
    window.scrollTo({
        top: 0,
        behavior: 'smooth'
    });
}

function scrollToBottom() {
    window.scrollTo({
        top: document.documentElement.scrollHeight,
        behavior: 'smooth'
    });
}

/* Scroll progress: reads layout only once per animation frame, on a passive
   listener, so scrolling never blocks or forces a synchronous reflow. */
let progressEl = null;
let progressTicking = false;

function updateScrollProgress() {
    if (!progressEl) progressEl = document.querySelector('.scroll-progress');
    if (!progressEl) return;
    const doc = document.documentElement;
    const height = doc.scrollHeight - doc.clientHeight;
    const scrolled = height > 0 ? Math.round((doc.scrollTop / height) * 100) : 0;
    progressEl.textContent = `${scrolled}%`;
}

function onScroll() {
    if (progressTicking) return;
    progressTicking = true;
    requestAnimationFrame(() => {
        updateScrollProgress();
        progressTicking = false;
    });
}

document.addEventListener('DOMContentLoaded', function() {
    progressEl = document.querySelector('.scroll-progress');
    updateScrollProgress();

    window.addEventListener('scroll', onScroll, { passive: true });

    // Handle direct paper link anchoring with smooth scroll and highlight pulse
    window.addEventListener('hashchange', handleHashNavigation);

    // Check hash on initial load
    setTimeout(handleHashNavigation, 250);
});

function handleHashNavigation() {
    const hash = window.location.hash;
    if (hash && hash.startsWith('#')) {
        const id = hash.substring(1);
        const row = document.querySelector(`.paper-row[data-id="${CSS.escape(id)}"]`);
        if (row) {
            // First reset all filters to ensure it's visible
            if (typeof resetAllFilters === 'function') {
                resetAllFilters();
            }

            // Scroll to the card and flash it
            setTimeout(() => {
                row.scrollIntoView({ behavior: 'smooth', block: 'center' });
                const card = row.querySelector('.paper-card');
                if (card) {
                    card.classList.add('highlight-pulse');
                    setTimeout(() => {
                        card.classList.remove('highlight-pulse');
                    }, 2500);
                }
            }, 100);
        }
    }
}
window.handleHashNavigation = handleHashNavigation;
