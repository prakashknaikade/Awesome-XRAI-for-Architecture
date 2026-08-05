/* BibTeX: per-paper citation dialog and bulk export for the current selection.

   Entries live in assets/bibtex.json rather than in the page, and are fetched
   once on first use. */

(function () {

  const BIBTEX_URL = 'assets/bibtex.json';
  let cache = null;
  let inflight = null;
  let lastTrigger = null;

  function loadEntries() {
    if (cache) return Promise.resolve(cache);
    if (inflight) return inflight;
    inflight = fetch(BIBTEX_URL)
      .then(r => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then(data => { cache = data; inflight = null; return data; })
      .catch(err => { inflight = null; throw err; });
    return inflight;
  }

  function dialog() {
    return document.getElementById('bibtexDialog');
  }

  function openDialog(title, body) {
    const dlg = dialog();
    if (!dlg) return;
    dlg.querySelector('.bibtex-dialog-title').textContent = title;
    dlg.querySelector('#bibtexContent').value = body;
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute('open', '');
    }
  }

  function closeDialog() {
    const dlg = dialog();
    if (!dlg) return;
    if (typeof dlg.close === 'function') dlg.close();
    else dlg.removeAttribute('open');
  }

  async function showForPaper(paperId, trigger) {
    lastTrigger = trigger || null;
    try {
      const entries = await loadEntries();
      const entry = entries[paperId];
      if (!entry) {
        window.showToast?.('No BibTeX entry for this paper.', 'error');
        return;
      }
      const row = document.querySelector(`.paper-row[data-id="${CSS.escape(paperId)}"]`);
      const title = row ? row.getAttribute('data-title') : 'BibTeX';
      openDialog(title, entry);
    } catch (err) {
      window.showToast?.(`Could not load citations: ${err.message}`, 'error');
    }
  }

  function selectedIds() {
    const st = window.state;
    if (st && st.selectedPapers.size) return Array.from(st.selectedPapers);
    return Array.from(document.querySelectorAll('.paper-row .selection-checkbox:checked'))
      .map(cb => cb.closest('.paper-row')?.getAttribute('data-id'))
      .filter(Boolean);
  }

  async function collectSelected() {
    const ids = selectedIds();
    if (!ids.length) {
      window.showToast?.('Select at least one paper first.', 'error');
      return null;
    }
    const entries = await loadEntries();
    // Keep the on-page order rather than selection order, so the exported
    // file reads the same way as the list it came from.
    const ordered = Array.from(document.querySelectorAll('.paper-row'))
      .map(r => r.getAttribute('data-id'))
      .filter(id => ids.includes(id) && entries[id]);
    return { text: ordered.map(id => entries[id]).join('\n\n') + '\n', count: ordered.length };
  }

  async function showSelected(trigger) {
    lastTrigger = trigger || null;
    try {
      const result = await collectSelected();
      if (!result) return;
      openDialog(`BibTeX for ${result.count} selected paper${result.count === 1 ? '' : 's'}`,
                 result.text);
    } catch (err) {
      window.showToast?.(`Could not load citations: ${err.message}`, 'error');
    }
  }

  async function downloadSelected() {
    try {
      const result = await collectSelected();
      if (!result) return;
      const blob = new Blob([result.text], { type: 'application/x-bibtex;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'xrai4aec-selection.bib';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      window.showToast?.(`Downloaded ${result.count} entr${result.count === 1 ? 'y' : 'ies'}.`);
    } catch (err) {
      window.showToast?.(`Could not build the .bib file: ${err.message}`, 'error');
    }
  }

  async function copyDialogContent() {
    const field = document.getElementById('bibtexContent');
    if (!field) return;
    const ok = await window.copyTextToClipboard(field.value);
    window.showToast?.(ok ? 'BibTeX copied to clipboard.' : 'Copy failed — select the text and copy manually.',
                       ok ? 'success' : 'error');
  }

  document.addEventListener('DOMContentLoaded', () => {
    // Delegated so the 261 cards do not each carry their own listener.
    document.addEventListener('click', (e) => {
      const btn = e.target.closest('.bibtex-btn');
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      showForPaper(btn.dataset.paperId, btn);
    });

    document.getElementById('bibtexCopy')?.addEventListener('click', copyDialogContent);
    document.getElementById('bibtexClose')?.addEventListener('click', closeDialog);
    document.getElementById('bibtexSelected')?.addEventListener('click', (e) => showSelected(e.currentTarget));
    document.getElementById('bibtexDownload')?.addEventListener('click', downloadSelected);

    const dlg = dialog();
    if (dlg) {
      // Restore focus to whatever opened the dialog.
      dlg.addEventListener('close', () => {
        if (lastTrigger && document.contains(lastTrigger)) lastTrigger.focus();
        lastTrigger = null;
      });
      // Clicking the backdrop closes it.
      dlg.addEventListener('click', (e) => {
        if (e.target === dlg) closeDialog();
      });
    }
  });

  window.showBibtexForPaper = showForPaper;
  window.showBibtexForSelection = showSelected;
  window.downloadBibtexForSelection = downloadSelected;

})();
