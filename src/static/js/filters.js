/*
   Filtering + Ordered Tag Rendering + Active Filters + Clear-All Reset
*/

(function(){

/* ------------------ Shared State ------------------ */
const ST = window.state || (window.state = {
  includeTags: new Set(),
  excludeTags: new Set(),
  selectedPapers: new Set(),
  onlyShowSelected: false
});

// Deep search is the default: the search box promises title, authors, abstract
// and tags, so it has to actually search them. Unchecking the toggle narrows
// back to title + authors. Both haystacks are precomputed in buildIndex, so the
// wider search costs nothing at query time.
if (ST.deepSearch === undefined) ST.deepSearch = true;

/* ------------------ Selected-only helpers ------------------ */
function setSelectedOnlyButtonUI() {
  const btn = document.querySelector('.show-selected-toggle') || document.querySelector('.selected-only-mode-toggle');
  if (!btn) return;
  btn.classList.toggle('active', !!ST.onlyShowSelected);
  btn.setAttribute('aria-pressed', ST.onlyShowSelected ? 'true' : 'false');
  if (btn.classList.contains('show-selected-toggle')) {
    if (ST.onlyShowSelected) {
      btn.innerHTML = '<i class="fas fa-eye"></i> Show All Papers';
      btn.title = 'Show all papers';
    } else {
      btn.innerHTML = '<i class="fas fa-filter"></i> Show Selected Only';
      btn.title = 'Showing selected papers only';
    }
  } else {
    btn.title = ST.onlyShowSelected ? 'Showing selected papers only' : 'Show Selected Only';
  }
}

function syncSelectedPapersFromDom() {
  const checkedIds = new Set();
  document.querySelectorAll('.paper-row .selection-checkbox:checked').forEach(cb => {
    const row = cb.closest('.paper-row');
    const id = row && row.getAttribute('data-id');
    if (id) checkedIds.add(id);
  });

  ST.selectedPapers.clear();
  checkedIds.forEach(id => ST.selectedPapers.add(id));
}

function toggleSelectedOnly(forceValue) {
  if (typeof forceValue === 'boolean') {
    ST.onlyShowSelected = forceValue;
  } else {
    ST.onlyShowSelected = !ST.onlyShowSelected;
  }
  setSelectedOnlyButtonUI();
  applyFilters();
}
window.toggleSelectedOnly = toggleSelectedOnly;

/* ------------------ Search box helpers ------------------ */
function clearSearch() {
  const input = document.getElementById('searchInput');
  if (!input) return;

  // Clear value
  input.value = '';

  // Hide the X
  const btn = input.parentElement && input.parentElement.querySelector('.clear-search-btn');
  if (btn) btn.style.visibility = 'hidden';

  // Trigger the same pipeline as typing (fires applyFilters and rebuilds chips)
  input.dispatchEvent(new Event('input', { bubbles: true }));

  // Focus back for convenience
  input.focus();
}
window.clearSearch = clearSearch;

function wireSearchBox() {
  const input = document.getElementById('searchInput');
  if (!input) return;
  const btn = input.parentElement && input.parentElement.querySelector('.clear-search-btn');

  const updateBtn = () => {
    if (!btn) return;
    btn.style.visibility = input.value ? 'visible' : 'hidden';
  };

  // Initial state
  updateBtn();

  // Only the clear-button visibility here; filtering is driven by the debounced
  // 'input' listener registered during init, so typing does not filter twice.
  input.addEventListener('input', updateBtn);

  // ESC to clear
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      clearSearch();
    }
  });

  // Also clear on click (works even if inline onclick is removed later)
  if (btn && !btn.__wired) {
    btn.addEventListener('click', (e) => { e.preventDefault(); clearSearch(); });
    btn.__wired = true;
  }
}

// Focus search box (for floating nav button)
function focusSearchBox() {
  const input = document.getElementById('searchInput');
  if (!input) return;
  input.focus({ preventScroll: false });
  const val = input.value;
  try {
    input.setSelectionRange(val.length, val.length);
  } catch (_) {}
}
window.focusSearchBox = focusSearchBox;

// Wire on load (safe even if other init runs too)
document.addEventListener('DOMContentLoaded', wireSearchBox);

/* ------------------ Master Tag Ordering ------------------ */
/* Injected from src/taxonomy.py, which is the single source of truth. This was
   a hardcoded 164-entry copy that had already drifted from the editor's picker. */
const MASTER_TAG_ORDER = window.MASTER_TAG_ORDER || [];
const MASTER_INDEX = MASTER_TAG_ORDER.reduce((m,t,i)=>{m[t]=i;return m;}, {});

/* ------------------ Helpers ------------------ */
function normalizeCategory(c){
  return (c||'Uncategorized').trim().replace(/\s+/g,' ').toLowerCase();
}

function isHighlightedTag(tag){
  const set = window.HIGHLIGHTED_TAGS;
  if (!set) return false;
  if (set.has(tag)) return true;
  const norm = tag.replace(/&/g,'and');
  for (const h of set){
    if (h.replace(/&/g,'and') === norm) return true;
  }
  return false;
}

/* ------------------ Index Builder ------------------ */
/* Walks every card once and caches what filtering needs. Before this, each
   applyFilters() call re-read five attributes and ran JSON.parse on every row
   -- on every keystroke. */
function buildIndex(){
  const rows = Array.from(document.querySelectorAll('.paper-row'));
  const map = { all: new Set() };
  const yearsMap = { all: new Set() };
  const entries = [];

  rows.forEach(r=>{
    const cat = normalizeCategory(r.getAttribute('data-primary-category'));
    r.dataset.primaryKey = cat;
    if(!map[cat]) map[cat]=new Set();
    if(!yearsMap[cat]) yearsMap[cat]=new Set();

    let tags=[];
    try { tags = JSON.parse(r.getAttribute('data-tags')||'[]'); } catch {}
    tags.forEach(t=>{
      map.all.add(t);
      map[cat].add(t);
    });

    const y = r.getAttribute('data-year') || '';
    if (y) { yearsMap.all.add(y); yearsMap[cat].add(y); }

    const title = (r.getAttribute('data-title')||'');
    const authors = (r.getAttribute('data-authors')||'');
    let subthemes = [];
    try { subthemes = JSON.parse(r.getAttribute('data-subthemes') || '[]'); } catch {}
    const primaryCategory = r.getAttribute('data-primary-category') || '';

    entries.push({
      el: r,
      id: r.getAttribute('data-id') || '',
      year: y,
      cat,
      tagSet: new Set(tags),
      subthemeSet: new Set(subthemes),
      type: r.getAttribute('data-type') || 'research',
      // Sort keys, computed once here rather than per comparison
      sortDate: Date.parse(r.getAttribute('data-date') || '') || (parseInt(y, 10) || 0) * 1e10,
      titleKey: title.toLowerCase(),
      addedKey: r.getAttribute('data-added') || '',
      // Precomputed haystacks, lowercased once instead of per keystroke.
      basic: `${title}\n${authors}`.toLowerCase(),
      // Abstracts are appended by ensureAbstractsIndexed() once loaded.
      full: `${title}\n${authors}\n${tags.join(' ')}\n${subthemes.join(' ')}\n${primaryCategory}`.toLowerCase(),
      numberEl: r.querySelector('.paper-number')
    });
  });

  const lists={};
  Object.keys(map).forEach(k=>{
    lists[k]=Array.from(map[k]).sort((a,b)=>a.localeCompare(b));
  });

  const yearLists={};
  Object.keys(yearsMap).forEach(k=>{
    yearLists[k]=Array.from(yearsMap[k]).sort((a,b)=>parseInt(b)-parseInt(a));
  });

  return { rows, entries, categoryTags: lists, categoryYears: yearLists };
}

/* ------------------ Tag Ordering ------------------ */
function orderedTagsSubset(tags){
  const s = new Set(tags);
  const primary = MASTER_TAG_ORDER.filter(t=>s.has(t));
  if (primary.length === tags.length) return primary;
  const leftovers = tags.filter(t=>!(t in MASTER_INDEX)).sort((a,b)=>a.localeCompare(b));
  return [...primary, ...leftovers];
}

/* ------------------ Tag Bar ------------------ */
function renderTagBar(catKey){
  const el = document.getElementById('tagFilters');
  if (!el) return;

  // FIX: normalize key so it matches the index built with normalizeCategory()
  const scopeKey = (!catKey || catKey === 'all') ? 'all' : normalizeCategory(catKey);

  const tags = (window.__FILTER_INDEX?.categoryTags?.[scopeKey]) || [];
  const ordered = orderedTagsSubset(tags);
  el.innerHTML = '';

  const frag = document.createDocumentFragment();
  ordered.forEach(tag=>{
    // <button>, not <div>: these are ~200 interactive controls, and as divs
    // they were unreachable by keyboard and invisible to screen readers.
    const pill = document.createElement('button');
    pill.type = 'button';
    pill.className = 'tag-filter';
    pill.dataset.tag = tag;

    // The +/- prefix carries the include/exclude state without relying on
    // colour alone.
    const marker = document.createElement('span');
    marker.className = 'tag-filter-marker';
    marker.setAttribute('aria-hidden', 'true');
    const label = document.createElement('span');
    label.className = 'tag-filter-label';
    label.textContent = tag;
    pill.append(marker, label);

    if (isHighlightedTag(tag)) pill.classList.add('highlighted');
    if (ST.includeTags.has(tag)) pill.classList.add('include');
    else if (ST.excludeTags.has(tag)) pill.classList.add('exclude');
    applyTagPillState(pill, tag);

    pill.addEventListener('click', ()=>{
      // Tri-state cycle: neutral -> include -> exclude -> neutral
      if (!pill.classList.contains('include') && !pill.classList.contains('exclude')){
        pill.classList.add('include'); ST.includeTags.add(tag);
      } else if (pill.classList.contains('include')){
        pill.classList.remove('include'); pill.classList.add('exclude');
        ST.includeTags.delete(tag); ST.excludeTags.add(tag);
      } else {
        pill.classList.remove('exclude');
        ST.excludeTags.delete(tag);
      }
      applyTagPillState(pill, tag);
      applyFilters();
    });
    frag.appendChild(pill);
  });
  el.appendChild(frag);
  filterTagPills();

  // Purge selections outside scope
  ST.includeTags.forEach(t=>{ if(!tags.includes(t)) ST.includeTags.delete(t); });
  ST.excludeTags.forEach(t=>{ if(!tags.includes(t)) ST.excludeTags.delete(t); });
}

/* Keeps the accessible name and pressed state in step with the visual state,
   so a screen reader announces what activating the pill will do next. */
function applyTagPillState(pill, tag){
  const marker = pill.querySelector('.tag-filter-marker');
  if (pill.classList.contains('include')){
    if (marker) marker.textContent = '+';
    pill.setAttribute('aria-pressed', 'true');
    pill.setAttribute('aria-label', `Including ${tag}. Activate to exclude.`);
  } else if (pill.classList.contains('exclude')){
    if (marker) marker.textContent = '−';
    pill.setAttribute('aria-pressed', 'true');
    pill.setAttribute('aria-label', `Excluding ${tag}. Activate to clear.`);
  } else {
    if (marker) marker.textContent = '';
    pill.setAttribute('aria-pressed', 'false');
    pill.setAttribute('aria-label', `Filter by ${tag}`);
  }
}

/* Narrow the visible pills with the tag search box. ~200 tags in a 380px
   scroll area on mobile is otherwise unusable. */
function filterTagPills(){
  const input = document.getElementById('tagSearchInput');
  const el = document.getElementById('tagFilters');
  if (!el) return;
  const term = (input && input.value ? input.value : '').trim().toLowerCase();
  el.querySelectorAll('.tag-filter').forEach(p=>{
    const match = !term || (p.dataset.tag || '').toLowerCase().includes(term);
    p.hidden = !match;
  });
}

function syncTagPillsFromState(){
  const el = document.getElementById('tagFilters');
  if (!el) return;
  el.querySelectorAll('.tag-filter').forEach(p=>{
    const t = p.dataset.tag;
    p.classList.remove('include','exclude');
    if (ST.includeTags.has(t)) p.classList.add('include');
    else if (ST.excludeTags.has(t)) p.classList.add('exclude');
    applyTagPillState(p, t);
  });
}

/* ------------------ Active Filters UI ------------------ */
function buildActiveFilters(){
  const box = document.getElementById('activeFilters');
  if (!box) return;
  box.innerHTML = '';

  const categoryEl = document.getElementById('categoryFilter');
  const yearEl = document.getElementById('yearFilter');
  const searchEl = document.getElementById('searchInput');

  const chips = [];

  if (categoryEl && categoryEl.value && categoryEl.value !== 'all')
    chips.push(makeChip('Category', categoryEl.value,'category'));
  if (yearEl && yearEl.value && yearEl.value !== 'all')
    chips.push(makeChip('Year', yearEl.value,'year'));
  if (searchEl && searchEl.value.trim())
    chips.push(makeChip('Search', searchEl.value.trim(),'search'));
  const subEl = document.getElementById('subthemeFilter');
  if (subEl && subEl.value !== 'all') chips.push(makeChip('Sub-theme', subEl.value, 'subtheme'));
  const typEl = document.getElementById('typeFilter');
  if (typEl && typEl.value !== 'all') chips.push(makeChip('Type', typEl.value, 'type'));

  [...ST.includeTags].sort().forEach(t=>chips.push(makeChip('Include', t, 'include-tag', t)));
  [...ST.excludeTags].sort().forEach(t=>chips.push(makeChip('Exclude', t, 'exclude-tag', t)));

  if (chips.length){
    chips.forEach(c=>box.appendChild(c));
  }
}

function makeChip(label,value,type,dataValue){
  const chip = document.createElement('button');
  chip.className = 'active-filter-chip';
  chip.dataset.type = type;
  if (dataValue) chip.dataset.value = dataValue;
  // Built with DOM APIs, not innerHTML: `value` can come straight from the
  // URL (?search=, ?include=), so it must never be parsed as markup.
  const strong = document.createElement('strong');
  strong.textContent = `${label}:`;
  const x = document.createElement('span');
  x.className = 'x';
  x.textContent = '×';
  chip.append(strong, ` ${value} `, x);
  chip.addEventListener('click', ()=>removeFilter(type,value));
  return chip;
}

/* Setting select.value from code fires no `change` event, so the in-page
   dropdown (dropdown.js) keeps showing the old value on its button until it
   is told to redraw. */
function redrawSelect(el){
  if (el && typeof window.refreshEnhancedSelect === 'function') window.refreshEnhancedSelect(el);
}

function removeFilter(type,value){
  if (type==='category'){
    const el=document.getElementById('categoryFilter');
    if (el){
      el.value='all';
      redrawSelect(el);
      renderTagBar('all');
      // The year list was scoped to the category that just went away.
      __lastCategory = 'all';
      setYearOptionsAll();
    }
  } else if (type==='year'){
    const el=document.getElementById('yearFilter');
    if (el){ el.value='all'; redrawSelect(el); }
  } else if (type==='subtheme' || type==='type'){
    const el=document.getElementById(type==='type' ? 'typeFilter' : 'subthemeFilter');
    if (el){ el.value='all'; el.dispatchEvent(new Event('change', { bubbles: true })); return; }
  } else if (type==='search'){
    const el=document.getElementById('searchInput'); if (el) el.value='';
  } else if (type==='include-tag'){
    ST.includeTags.delete(value);
  } else if (type==='exclude-tag'){
    ST.excludeTags.delete(value);
  }
  syncTagPillsFromState();
  applyFilters();
}

/* ------------------ Sorting ------------------ */
/* The build emits cards newest-first. Re-sorting client-side reorders the
   existing nodes in one fragment swap rather than re-rendering any markup. */
function applySort(mode){
  const idx = window.__FILTER_INDEX;
  const grid = document.querySelector('.papers-grid');
  if (!idx || !grid) return;

  const comparators = {
    newest: (a, b) => b.sortDate - a.sortDate || a.titleKey.localeCompare(b.titleKey),
    oldest: (a, b) => a.sortDate - b.sortDate || a.titleKey.localeCompare(b.titleKey),
    title:  (a, b) => a.titleKey.localeCompare(b.titleKey),
    added:  (a, b) => b.addedKey.localeCompare(a.addedKey) || b.sortDate - a.sortDate,
  };
  const cmp = comparators[mode] || comparators.newest;

  const ordered = idx.entries.slice().sort(cmp);
  const frag = document.createDocumentFragment();
  ordered.forEach(e => frag.appendChild(e.el));
  grid.appendChild(frag);

  // entries drives numbering, so keep it in the displayed order
  idx.entries = ordered;
  applyFilters();
}
window.applySort = applySort;

/* ------------------ Empty state ------------------ */
function updateEmptyState(visibleCount){
  const grid = document.querySelector('.papers-grid');
  if (!grid) return;
  let panel = document.getElementById('noResults');

  if (visibleCount > 0){
    if (panel) panel.hidden = true;
    return;
  }

  if (!panel){
    panel = document.createElement('div');
    panel.id = 'noResults';
    panel.className = 'no-results';
    panel.innerHTML =
      '<p class="no-results-title">No papers match these filters.</p>' +
      '<p class="no-results-hint">Try removing a tag or widening the year range.</p>';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'control-button primary';
    btn.textContent = 'Clear all filters';
    btn.addEventListener('click', resetAllFilters);
    panel.appendChild(btn);
    grid.insertAdjacentElement('beforebegin', panel);
  }
  panel.hidden = false;
}

/* ------------------ Year dropdown helpers ------------------ */
function setYearOptions(years){
  const el = document.getElementById('yearFilter');
  if (!el) return;
  const prev = el.value || 'all';
  const list = Array.from(new Set(years || [])).sort((a,b)=>parseInt(b)-parseInt(a));
  el.innerHTML = '';
  const optAll = document.createElement('option');
  optAll.value = 'all'; optAll.textContent = 'All Years';
  el.appendChild(optAll);
  list.forEach(y=>{
    const o = document.createElement('option');
    o.value = y; o.textContent = y;
    el.appendChild(o);
  });
  el.value = (prev === 'all' || list.includes(prev)) ? prev : 'all';
  // The year list is rescoped per category; the custom dropdown mirrors it.
  if (typeof window.refreshEnhancedSelect === 'function') window.refreshEnhancedSelect(el);
}

function setYearOptionsAll(){
  const idx = window.__FILTER_INDEX;
  if (!idx) return;
  setYearOptions(idx.categoryYears?.all || []);
}

/* The year dropdown is rebuilt only when the category changes. It used to be
   rebuilt on every filter pass from whichever rows happened to be visible,
   which made options vanish from under the user mid-search. */

/* ------------------ Core Filtering ------------------ */
function applyFilters(){
  const searchEl = document.getElementById('searchInput');
  const yearEl = document.getElementById('yearFilter');
  const categoryEl = document.getElementById('categoryFilter');

  // Keep selected IDs synced with actual checkbox state
  syncSelectedPapersFromDom();

  const term = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
  const yearVal = yearEl ? yearEl.value : 'all';
  const catKey = normalizeCategory(categoryEl ? categoryEl.value : 'all');
  const selectedOnly = !!ST.onlyShowSelected;
  const deepSearch = !!ST.deepSearch;
  const subthemeEl = document.getElementById('subthemeFilter');
  const typeEl = document.getElementById('typeFilter');
  const subthemeVal = subthemeEl ? subthemeEl.value : 'all';
  const typeVal = typeEl ? typeEl.value : 'all';
  if (term && deepSearch) ensureAbstractsIndexed();

  // Snapshot the tag filters once rather than re-spreading the Sets per row.
  const includeTags = [...ST.includeTags];
  const excludeTags = [...ST.excludeTags];

  const entries = window.__FILTER_INDEX.entries;
  let visibleCount = 0, seq = 1;

  for (const e of entries){
    let visible;
    if (selectedOnly){
      visible = !!(e.id && ST.selectedPapers.has(e.id));
    } else {
      visible =
        (!term || (deepSearch ? e.full : e.basic).includes(term)) &&
        (yearVal === 'all' || e.year === yearVal) &&
        (catKey === 'all' || e.cat === catKey) &&
        (subthemeVal === 'all' || e.subthemeSet.has(subthemeVal)) &&
        (typeVal === 'all' || e.type === typeVal) &&
        (includeTags.length === 0 || includeTags.every(t => e.tagSet.has(t))) &&
        (excludeTags.length === 0 || !excludeTags.some(t => e.tagSet.has(t)));
    }

    e.el.classList.toggle('visible', visible);

    // Renumber in the same pass instead of walking every row a second time.
    if (visible){
      visibleCount++;
      if (e.numberEl) e.numberEl.textContent = seq++;
    } else if (e.numberEl){
      e.numberEl.textContent = '';
    }
  }

  const visEl = document.getElementById('visibleCount');
  const totEl = document.getElementById('totalCount');
  if (visEl) visEl.textContent = visibleCount;
  if (totEl) totEl.textContent = entries.length;

  updateEmptyState(visibleCount);
  buildActiveFilters();
  if (typeof updateTagsDrawerToggleText === 'function') updateTagsDrawerToggleText();
  if (typeof window.updateURL === 'function') window.updateURL();
}

/* Deep search covers abstracts, which arrive separately. The first deep search
   triggers the fetch, then filters again once the text is indexed. */
let __abstractsIndexed = false;
let __abstractsIndexing = false;
function ensureAbstractsIndexed(){
  if (__abstractsIndexed || __abstractsIndexing || typeof window.loadAbstracts !== 'function') return;
  __abstractsIndexing = true;
  window.loadAbstracts().then(all => {
    // Only marked as done once the text is really here: after a failed
    // download the next search has to try again.
    __abstractsIndexed = true;
    for (const e of window.__FILTER_INDEX.entries) {
      if (all[e.id]) e.full += `\n${all[e.id].toLowerCase()}`;
    }
    applyFilters();
  }).catch(() => {
    // Search still covers titles, authors and tags; nothing else to do here.
  }).finally(() => { __abstractsIndexing = false; });
}

/* ------------------ FULL RESET (Exposed) ------------------ */
function resetAllFilters(){
  // Clear logical state
  ST.includeTags.clear();
  ST.excludeTags.clear();
  ST.onlyShowSelected = false;

  // Reset inputs
  const searchEl = document.getElementById('searchInput');
  const yearEl = document.getElementById('yearFilter');
  const categoryEl = document.getElementById('categoryFilter');

  if (searchEl) searchEl.value = '';
  if (yearEl) yearEl.value = 'all';          // redrawn by setYearOptionsAll() below
  if (categoryEl) { categoryEl.value = 'all'; redrawSelect(categoryEl); }
  for (const id of ['subthemeFilter', 'typeFilter']) {
    const el = document.getElementById(id);
    if (el) { el.value = 'all'; el.dispatchEvent(new Event('change', { bubbles: true })); }
  }

  // Re-render tag bar (neutral) and restore the full year list
  renderTagBar('all');
  __lastCategory = 'all';
  setYearOptionsAll();

  // Remove any include/exclude classes (safety)
  syncTagPillsFromState();
  setSelectedOnlyButtonUI();

  // One pass rebuilds visibility, numbering, counts, chips and the URL.
  // (updateURL owns the query string, so any active selection is preserved --
  // clearing filters should not silently drop the papers you picked.)
  applyFilters();
}
window.resetAllFilters = resetAllFilters;

/* ------------------ Init ------------------ */
document.addEventListener('DOMContentLoaded', ()=>{
  window.__FILTER_INDEX = buildIndex();
  window.__FILTER_INDEX.rows.forEach(r=>r.classList.add('visible'));

  const categoryEl = document.getElementById('categoryFilter');
  if (categoryEl){
    [...categoryEl.options].forEach(opt=>{
      if (/^\s*All Categories\s*$/i.test(opt.textContent)) opt.value='all';
    });
    if (!categoryEl.value) categoryEl.value='all';
  }

  // Initialize Year dropdown with all years
  setYearOptionsAll();

  renderTagBar('all');
  applyFilters();

  // Keep selected state synced when checkboxes are toggled
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!(t instanceof Element)) return;
    if (!t.matches('.selection-checkbox')) return;
    syncSelectedPapersFromDom();
    if (ST.onlyShowSelected) applyFilters();
  });

  const yearEl = document.getElementById('yearFilter');
  if (yearEl) yearEl.addEventListener('change', applyFilters);
  for (const id of ['subthemeFilter', 'typeFilter']) {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', applyFilters);
  }

  const searchEl = document.getElementById('searchInput');
  if (searchEl){
    let t;
    searchEl.addEventListener('input', ()=>{
      clearTimeout(t);
      t = setTimeout(applyFilters, 140);
    });
  }

  const deepToggle = document.getElementById('deepSearchToggle');
  if (deepToggle){
    deepToggle.checked = !!ST.deepSearch;
    deepToggle.addEventListener('change', ()=>{
      ST.deepSearch = deepToggle.checked;
      applyFilters();
    });
  }

  const tagSearch = document.getElementById('tagSearchInput');
  if (tagSearch){
    let tt;
    tagSearch.addEventListener('input', ()=>{
      clearTimeout(tt);
      tt = setTimeout(filterTagPills, 120);
    });
  }

  const sortEl = document.getElementById('sortSelect');
  if (sortEl) sortEl.addEventListener('change', ()=>applySort(sortEl.value));

  const clearBtn = document.querySelector('[data-action="clear-all"]');
  if (clearBtn){
    clearBtn.addEventListener('click', e=>{
      e.preventDefault();
      resetAllFilters();
    });
  }

  // Reorder in‑card tags once cards are in DOM
  reorderAllPaperTags();
});

// Remember last category to avoid unnecessary work
let __lastCategory = 'all';

// Build Year dropdown for a given category scope (uses the index you already build)
function setYearOptionsForCategory(catKey){
  const yearEl = document.getElementById('yearFilter');
  const idx = window.__FILTER_INDEX;
  if (!yearEl || !idx || !idx.categoryYears) return;

  const key = (!catKey || catKey === 'all') ? 'all' : normalizeCategory(catKey);
  const years = idx.categoryYears[key] || idx.categoryYears.all || [];

  // Rebuild options: All Years + sorted years
  yearEl.innerHTML = '';
  const optAll = document.createElement('option');
  optAll.value = 'all'; optAll.textContent = 'All Years';
  yearEl.appendChild(optAll);

  Array.from(new Set(years))
    .sort((a,b)=>parseInt(b)-parseInt(a))
    .forEach(y=>{
      const o = document.createElement('option');
      o.value = y; o.textContent = y;
      yearEl.appendChild(o);
    });

  // Always reset to All when category changes
  yearEl.value = 'all';
  if (typeof window.refreshEnhancedSelect === 'function') window.refreshEnhancedSelect(yearEl);
}

// Category change: reset Year -> repopulate -> render tags -> filter
function onCategoryChange(){
  const categoryEl = document.getElementById('categoryFilter');
  if (!categoryEl) return;
  const newKey = normalizeCategory(categoryEl.value || 'all');

  if (newKey !== __lastCategory){
    setYearOptionsForCategory(newKey);
    __lastCategory = newKey;
  }

  renderTagBar(newKey);
  applyFilters(); // will rebuild chips and numbering
}

// Wire up safely (does not remove your existing init)
document.addEventListener('DOMContentLoaded', ()=>{
  const categoryEl = document.getElementById('categoryFilter');
  if (categoryEl){
    categoryEl.removeEventListener?.('change', onCategoryChange);
    categoryEl.addEventListener('change', onCategoryChange);
  }
});

/* ---------- In-Card Tag Reordering & Styling ----------*/
function reorderAllPaperTags(){
  const masterIndex = (typeof MASTER_TAG_ORDER !== 'undefined')
        ? MASTER_TAG_ORDER.reduce((m,t,i)=>{m[ norm(t) ]=i;return m;}, {})
        : {};
  const highlighted = window.HIGHLIGHTED_TAGS || new Set();

  function norm(s){
    return (s||'')
      .toLowerCase()
      .replace(/&/g,'and')
      .replace(/\s+/g,' ')
      .trim();
  }

  document.querySelectorAll('.paper-row').forEach(row=>{
    const container = row.querySelector('.paper-tags');
    if(!container) return;

    const primaryRaw = row.getAttribute('data-primary-category') || '';
    const primaryN = norm(primaryRaw);
    if(!primaryN) return;

    const tags = Array.from(container.querySelectorAll('.paper-tag'));
    if(!tags.length){
      // If no tags but we have a primary category, inject it.
      const injected = document.createElement('span');
      injected.className = 'paper-tag tag-primary injected-primary';
      injected.textContent = primaryRaw;
      container.appendChild(injected);
      return;
    }

    let primaryEl = null;
    const highlightedEls = [];
    const otherEls = [];

    tags.forEach(el=>{
      const rawText = el.textContent.trim();
      const nTxt = norm(rawText);

      // Clear any previous classification (allow idempotent re-run)
      el.classList.remove('tag-primary','tag-highlighted-group');

      if(!primaryEl && nTxt === primaryN){
        primaryEl = el;
      } else if (highlighted.has(rawText) || highlighted.has(rawText.replace(/&/g,'and'))){
        highlightedEls.push(el);
      } else {
        otherEls.push(el);
      }
    });

    // If primary tag not present among existing tags -> inject it.
    if(!primaryEl){
      const injected = document.createElement('span');
      injected.className = 'paper-tag tag-primary injected-primary';
      injected.textContent = primaryRaw;
      primaryEl = injected;
    } else {
      primaryEl.classList.add('tag-primary');
      // Ensure it is not also treated as highlighted group
      highlightedEls.forEach((el,i)=>{
        if (el === primaryEl){
          highlightedEls.splice(i,1);
        }
      });
    }

    // Remove any accidental tag-highlighted-group from the primary
    primaryEl.classList.remove('tag-highlighted-group');

    // Sort helper
    function sortByMaster(a,b){
      const ta = norm(a.textContent);
      const tb = norm(b.textContent);
      const ia = (ta in masterIndex) ? masterIndex[ta] : 999999;
      const ib = (tb in masterIndex) ? masterIndex[tb] : 999999;
      if (ia !== ib) return ia - ib;
      return a.textContent.localeCompare(b.textContent);
    }
    highlightedEls.sort(sortByMaster);
    otherEls.sort(sortByMaster);

    // Mark highlighted group headers
    highlightedEls.forEach(el=>el.classList.add('tag-highlighted-group'));

    // Rebuild order
    const newOrder = [primaryEl, ...highlightedEls, ...otherEls];

    // If primary was injected, prepend; else re-append in order
    if (primaryEl.classList.contains('injected-primary') && !primaryEl.isConnected){
      container.prepend(primaryEl);
    }

    newOrder.forEach(el=>{
      if(!el.isConnected) container.appendChild(el);
      else container.appendChild(el); // move to end in new order
    });
  });
}

// Call again after initial load (in case existing call happened before cards ready)
document.addEventListener('DOMContentLoaded', ()=>{
  reorderAllPaperTags();
});

// Tags Drawer toggle helper for mobile viewport
function updateTagsDrawerToggleText() {
  const btn = document.getElementById('tagsDrawerToggle');
  const filters = document.getElementById('tagFilters');
  if (!btn || !filters) return;
  const isShow = filters.classList.contains('show');
  
  const activeCount = ST.includeTags.size + ST.excludeTags.size;
  const suffix = activeCount > 0 ? ` (${activeCount} active)` : '';

  // Wording differs by viewport: on mobile the list is a drawer that opens and
  // closes; on desktop it is always visible but height-capped, so the toggle
  // reads as showing more or fewer.
  const isMobile = window.matchMedia('(max-width: 768px)').matches;
  let label;
  if (isMobile) {
    label = isShow ? 'Hide tag filters' : `Show tag filters${suffix}`;
  } else {
    label = isShow ? 'Show fewer tags' : `Show all tags${suffix}`;
  }

  btn.innerHTML = `<i class="fas fa-tags"></i> ${label}`;
  btn.classList.toggle('active', isShow);
}

function toggleTagsDrawer() {
  const filters = document.getElementById('tagFilters');
  const btn = document.getElementById('tagsDrawerToggle');
  if (filters && btn) {
    const open = filters.classList.toggle('show');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    // The tag search belongs to the drawer, so it hides with it on mobile.
    document.querySelector('.tag-filter-search')?.classList.toggle('show', open);
    updateTagsDrawerToggleText();
  }
}

// Expose globally
window.toggleTagsDrawer = toggleTagsDrawer;
window.updateTagsDrawerToggleText = updateTagsDrawerToggleText;
window.filterPapers = applyFilters;
window.applyFilters = applyFilters;
window.syncTagPills = syncTagPillsFromState;
window.renderTagBar = renderTagBar;

// Expose for debug
window.__reorderAllPaperTags = reorderAllPaperTags;

})(); // end IIFE

