// Single global state (attach to window so other scripts share it)
window.state = window.state || {
  includeTags: new Set(),
  excludeTags: new Set(),
  selectedPapers: new Set(),
  onlyShowSelected: false
};

/* HIGHLIGHTED_TAGS is injected in <head> from helper.py's HIGHLIGHTED_TAGS,
   which is the single source of truth. Only fall back to an empty set so a
   missing injection degrades quietly instead of throwing. */
window.HIGHLIGHTED_TAGS = window.HIGHLIGHTED_TAGS || new Set();

function clearAllFilters() {
  window.resetAllFilters();
}
window.clearAllFilters = clearAllFilters;
