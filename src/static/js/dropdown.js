/* Accessible in-page dropdowns for the filter <select>s.

   Why not just use the native control: a <select>'s open list is an OS-drawn
   popup window, sized by the browser. On some display configurations (reported
   on a 1920x1200 monitor in landscape, fine on the same panel in portrait)
   Chrome sizes it wrong and truncates the list mid-row, hiding options. Nothing
   in CSS can reach that window, so the list has to be drawn in the page where
   we control its height, scrolling and flip direction.

   The native <select> stays in the DOM as the single source of truth: it holds
   the value, and selecting through the custom UI writes to it and dispatches a
   real `change` event. Every existing reader of `#categoryFilter.value` and the
   listeners bound to those elements keep working untouched. If this script
   fails to run, the plain <select> is still there and still works.
*/

(function () {

  const MAX_LIST_HEIGHT = 340;   // px, before available space is considered
  const VIEWPORT_MARGIN = 12;    // keep the list clear of the viewport edge
  let idCounter = 0;

  const registry = new Map();    // select element -> controller

  function measureWidestOption(select, button, floor = 0) {
    // Size the trigger to the longest option so the row does not reflow when
    // the value changes.
    const probe = document.createElement('span');
    const cs = getComputedStyle(button);
    probe.style.cssText =
      `position:absolute;visibility:hidden;white-space:nowrap;` +
      `font:${cs.font};letter-spacing:${cs.letterSpacing};`;
    document.body.appendChild(probe);
    let widest = 0;
    for (const opt of select.options) {
      probe.textContent = opt.textContent;
      widest = Math.max(widest, probe.offsetWidth);
    }
    probe.remove();
    // text + horizontal padding + room for the chevron, never narrower than
    // the native control it replaced (keeps the swap free of layout shift)
    return Math.ceil(Math.max(widest + 56, floor));
  }

  function create(select) {
    if (registry.has(select)) return registry.get(select);

    const id = select.id || `select-${++idCounter}`;
    // Captured before the native control is hidden, so the replacement can
    // occupy exactly the same width and the row never reflows.
    const nativeWidth = select.getBoundingClientRect().width;

    const wrap = document.createElement('div');
    wrap.className = 'select-wrap';

    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);

    // Keep the native control for its value, but take it out of the a11y tree
    // and the tab order -- the button below is the real control now.
    select.classList.add('native-select');
    select.setAttribute('tabindex', '-1');
    select.setAttribute('aria-hidden', 'true');

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'filter-select select-button';
    button.id = `${id}-button`;
    button.setAttribute('aria-haspopup', 'listbox');
    button.setAttribute('aria-expanded', 'false');
    button.setAttribute('aria-controls', `${id}-list`);

    // Name the button from the existing <label> *plus* its own visible text.
    // An aria-label of just "Filter by category" would replace the visible
    // "All Categories", which fails WCAG 2.5.3 (Label in Name) and breaks
    // voice control -- saying "click All Categories" would not match.
    const label = document.querySelector(`label[for="${CSS.escape(select.id)}"]`);
    if (label) {
      if (!label.id) label.id = `${id}-label`;
      button.setAttribute('aria-labelledby', `${label.id} ${button.id}`);
    }

    const text = document.createElement('span');
    text.className = 'select-button-text';
    button.appendChild(text);

    const list = document.createElement('div');
    list.className = 'select-list';
    list.id = `${id}-list`;
    list.setAttribute('role', 'listbox');
    list.hidden = true;
    if (label) list.setAttribute('aria-label', label.textContent.trim());

    wrap.append(button, list);

    const controller = { select, wrap, button, list, text, nativeWidth,
                         activeIndex: -1, typeahead: '', typeaheadTimer: null };
    registry.set(select, controller);

    build(controller);
    wireEvents(controller);
    return controller;
  }

  function build(c) {
    const { select, list, text, button } = c;
    list.textContent = '';

    Array.from(select.options).forEach((opt, i) => {
      const item = document.createElement('div');
      item.className = 'select-option';
      item.id = `${list.id}-opt-${i}`;
      item.setAttribute('role', 'option');
      item.dataset.value = opt.value;
      item.dataset.index = String(i);
      item.textContent = opt.textContent;
      item.setAttribute('aria-selected', opt.selected ? 'true' : 'false');
      if (opt.selected) item.classList.add('is-selected');
      list.appendChild(item);
    });

    text.textContent = select.options[select.selectedIndex]?.textContent ?? '';
    button.style.minWidth = `${measureWidestOption(select, button, c.nativeWidth)}px`;
  }

  function isOpen(c) {
    return !c.list.hidden;
  }

  function position(c) {
    const { button, list } = c;
    const rect = button.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - VIEWPORT_MARGIN;
    const above = rect.top - VIEWPORT_MARGIN;

    list.style.maxHeight = 'none';
    const needed = Math.min(list.scrollHeight, MAX_LIST_HEIGHT);

    // Open downward unless there is genuinely more room above. Either way the
    // height is clamped to the space that exists, so the list scrolls instead
    // of being cut off -- which is the whole point of not using the native popup.
    if (needed > below && above > below) {
      list.classList.add('drops-up');
      list.style.maxHeight = `${Math.max(120, Math.min(needed, above))}px`;
    } else {
      list.classList.remove('drops-up');
      list.style.maxHeight = `${Math.max(120, Math.min(needed, below))}px`;
    }
  }

  function open(c) {
    if (isOpen(c)) return;
    closeAll(c);
    c.list.hidden = false;
    c.button.setAttribute('aria-expanded', 'true');
    position(c);
    setActive(c, c.select.selectedIndex, { scroll: true });
  }

  function close(c, { focusButton = false } = {}) {
    if (!isOpen(c)) return;
    c.list.hidden = true;
    c.button.setAttribute('aria-expanded', 'false');
    c.button.removeAttribute('aria-activedescendant');
    c.activeIndex = -1;
    c.list.querySelectorAll('.is-active').forEach(el => el.classList.remove('is-active'));
    if (focusButton) c.button.focus();
  }

  function closeAll(except) {
    registry.forEach(c => { if (c !== except) close(c); });
  }

  function setActive(c, index, { scroll = false } = {}) {
    const items = c.list.children;
    if (!items.length) return;
    const i = Math.max(0, Math.min(index, items.length - 1));
    Array.from(items).forEach(el => el.classList.remove('is-active'));
    const el = items[i];
    el.classList.add('is-active');
    c.activeIndex = i;
    c.button.setAttribute('aria-activedescendant', el.id);
    if (scroll) el.scrollIntoView({ block: 'nearest' });
  }

  function choose(c, index) {
    const opt = c.select.options[index];
    if (!opt) return;
    c.select.selectedIndex = index;
    // A real event, so every existing listener behaves as if the native
    // control had been used.
    c.select.dispatchEvent(new Event('change', { bubbles: true }));
    sync(c);
    close(c, { focusButton: true });
  }

  function sync(c) {
    const { select, list, text } = c;
    text.textContent = select.options[select.selectedIndex]?.textContent ?? '';
    Array.from(list.children).forEach((el, i) => {
      const selected = i === select.selectedIndex;
      el.setAttribute('aria-selected', selected ? 'true' : 'false');
      el.classList.toggle('is-selected', selected);
    });
  }

  function typeahead(c, char) {
    clearTimeout(c.typeaheadTimer);
    c.typeahead += char.toLowerCase();
    c.typeaheadTimer = setTimeout(() => { c.typeahead = ''; }, 700);

    const options = Array.from(c.select.options);
    const start = c.activeIndex >= 0 ? c.activeIndex : c.select.selectedIndex;
    // Search from just after the active item so repeated letters cycle.
    const order = options.map((_, i) => (start + 1 + i) % options.length);
    const hit = order.find(i => options[i].textContent.trim().toLowerCase().startsWith(c.typeahead));
    if (hit !== undefined) setActive(c, hit, { scroll: true });
  }

  function wireEvents(c) {
    const { button, list } = c;

    button.addEventListener('click', () => {
      isOpen(c) ? close(c, { focusButton: true }) : open(c);
    });

    button.addEventListener('keydown', (e) => {
      switch (e.key) {
        case 'ArrowDown':
        case 'ArrowUp':
          e.preventDefault();
          if (!isOpen(c)) { open(c); return; }
          setActive(c, c.activeIndex + (e.key === 'ArrowDown' ? 1 : -1), { scroll: true });
          break;
        case 'Home':
          if (isOpen(c)) { e.preventDefault(); setActive(c, 0, { scroll: true }); }
          break;
        case 'End':
          if (isOpen(c)) { e.preventDefault(); setActive(c, c.list.children.length - 1, { scroll: true }); }
          break;
        case 'Enter':
        case ' ':
          e.preventDefault();
          if (isOpen(c)) choose(c, c.activeIndex);
          else open(c);
          break;
        case 'Escape':
          if (isOpen(c)) { e.preventDefault(); close(c, { focusButton: true }); }
          break;
        case 'Tab':
          close(c);
          break;
        default:
          if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) {
            if (!isOpen(c)) open(c);
            typeahead(c, e.key);
          }
      }
    });

    list.addEventListener('click', (e) => {
      const item = e.target.closest('.select-option');
      if (item) choose(c, Number(item.dataset.index));
    });

    list.addEventListener('mousemove', (e) => {
      const item = e.target.closest('.select-option');
      if (item) setActive(c, Number(item.dataset.index));
    });

    // Options are rebuilt at runtime (the year list is rescoped when the
    // category changes), and other code sets .value directly.
    c.select.addEventListener('change', () => sync(c));
  }

  /* Rebuild a dropdown after its <option> list was replaced. */
  function refresh(select) {
    const c = registry.get(select);
    if (!c) return;
    const wasOpen = isOpen(c);
    build(c);
    if (wasOpen) position(c);
  }

  function init() {
    document.querySelectorAll('select.filter-select').forEach(create);

    document.addEventListener('click', (e) => {
      if (!e.target.closest('.select-wrap')) closeAll(null);
    });
    window.addEventListener('resize', () => registry.forEach(c => { if (isOpen(c)) position(c); }));
    window.addEventListener('scroll', () => registry.forEach(c => { if (isOpen(c)) position(c); }), { passive: true });
  }

  /* Run as soon as the markup exists rather than waiting for DOMContentLoaded.
     The bundle is inlined at the end of <body>, so the selects are already
     parsed; enhancing now means the swap happens before first paint instead of
     reflowing the filter row afterwards, which showed up as layout shift on a
     throttled CPU. */
  if (document.readyState === 'loading' && !document.querySelector('select.filter-select')) {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  window.refreshEnhancedSelect = refresh;

})();
