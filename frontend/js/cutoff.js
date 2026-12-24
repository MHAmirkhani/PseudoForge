/* ---------------------------------------------------------------------------
 * cutoff.js -- client logic for /cutoff/ page
 * ------------------------------------------------------------------------- */
'use strict';

(function () {
  const form = document.getElementById('cutoff-form');
  const btn = document.getElementById('btn-cutoff');
  const statusEl = document.getElementById('cut-status');
  const resEl = document.getElementById('cut-result');

  const rangeWfc = document.getElementById('range-wfc');
  const numWfc = document.getElementById('num-wfc');
  const rangeRho = document.getElementById('range-rho');
  const numRho = document.getElementById('num-rho');
  const valDual = document.getElementById('val-dual');
  const cutCmd = document.getElementById('cut-cmd');
  const copyBtn = document.getElementById('btn-copy-cmd');

  let currentElement = 'Fe';
  let currentXc = 'pbe';
  const elementCache = new Map();

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  }

  async function getElementFiles(symbol) {
    const key = String(symbol || '').trim().toLowerCase();
    if (!key) return [];
    if (elementCache.has(key)) return elementCache.get(key);
    try {
      const { status, body } = await API.element(symbol);
      const files = [];
      if (status === 200 && body && body.families) {
        for (const fam of ['paw', 'us', 'nc']) {
          for (const f of (body.families[fam] || [])) {
            files.push({ ...f, family: fam });
          }
        }
      }
      elementCache.set(key, files);
      return files;
    } catch (_) {
      return [];
    }
  }

  function updateCommand() {
    const wfc = parseInt(numWfc.value, 10) || 0;
    const rho = parseInt(numRho.value, 10) || 0;
    const qeBox = document.getElementById('cut-qe-snippet');
    if (wfc > 0 && rho > 0) {
      const ratio = (rho / wfc).toFixed(1);
      valDual.textContent = ratio + 'x';
      const lo = Math.max(20, wfc - 20);
      const mid1 = Math.max(lo + 10, wfc - 10);
      const hi = wfc + 10;
      const ladder = [...new Set([lo, mid1, wfc, hi])].sort((a, b) => a - b).join(',');
      cutCmd.textContent = `pseudoforge generate -e ${currentElement} -x ${currentXc} --cutoff-scan --cutoffs ${ladder}`;
      if (qeBox) {
        qeBox.textContent = `&SYSTEM\n  ecutwfc = ${wfc}.0\n  ecutrho = ${rho}.0\n/`;
      }
    } else {
      valDual.textContent = '--';
      cutCmd.textContent = `pseudoforge generate -e ${currentElement} -x ${currentXc} --cutoff-scan`;
      if (qeBox) qeBox.textContent = '';
    }
  }

  function setCutoffs(wfc, rho) {
    rangeWfc.value = wfc;
    numWfc.value = wfc;
    rangeRho.value = rho;
    numRho.value = rho;
    document.getElementById('val-wfc').textContent = wfc;
    document.getElementById('val-rho').textContent = rho;
    updateCommand();
  }

  rangeWfc.addEventListener('input', () => {
    numWfc.value = rangeWfc.value;
    document.getElementById('val-wfc').textContent = rangeWfc.value;
    updateCommand();
  });
  numWfc.addEventListener('input', () => {
    rangeWfc.value = numWfc.value;
    document.getElementById('val-wfc').textContent = numWfc.value;
    updateCommand();
  });
  rangeRho.addEventListener('input', () => {
    numRho.value = rangeRho.value;
    document.getElementById('val-rho').textContent = rangeRho.value;
    updateCommand();
  });
  numRho.addEventListener('input', () => {
    rangeRho.value = numRho.value;
    document.getElementById('val-rho').textContent = numRho.value;
    updateCommand();
  });

  if (copyBtn) {
    copyBtn.addEventListener('click', () => {
      navigator.clipboard.writeText(cutCmd.textContent).then(() => {
        copyBtn.textContent = 'Copied!';
        setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
      }).catch(() => {});
    });
  }

  async function fetchCutoff() {
    const elRaw = (document.getElementById('cut-el').value || '').trim();
    const acc = document.getElementById('cut-acc').value;
    const xc = document.getElementById('cut-xc').value;

    if (!elRaw) {
      statusEl.textContent = 'Please enter an element symbol.';
      return;
    }

    const el = elRaw.charAt(0).toUpperCase() + elRaw.slice(1).toLowerCase();
    document.getElementById('cut-el').value = el;
    currentElement = el;
    currentXc = xc.toLowerCase();
    statusEl.classList.add('loading');
    statusEl.textContent = 'Looking up…';

    try {
      const resp = await fetch(`/api/cutoff?element=${encodeURIComponent(el)}&accuracy=${encodeURIComponent(acc)}&xc=${encodeURIComponent(xc)}`);
      statusEl.classList.remove('loading');
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        statusEl.textContent = 'Error: ' + (err.message || resp.statusText);
        return;
      }

      const data = await resp.json();
      statusEl.textContent = '';
      resEl.hidden = false;

      document.getElementById('cut-title').textContent =
        `Recommended Cutoff: ${data.element} (${data.accuracy}, ${data.xc})`;
      document.getElementById('val-source').textContent = data.source || '-';
      document.getElementById('val-lib').textContent = data.library || '-';
      document.getElementById('val-prov').textContent = data.provenance || '-';

      setCutoffs(data.ecutwfc || 0, data.ecutrho || 0);

      // Fetch only this element's holdings instead of the full multi-MB store.
      const files = await getElementFiles(data.element || el);
      const provMatch = (data.provenance || '').match(/\(([^)]+)\)/);
      const provFn = provMatch ? provMatch[1].toLowerCase() : '';
      let matches = provFn
        ? files.filter(item => (item.id || '').toLowerCase().includes(provFn) || (item.file || '').toLowerCase() === provFn)
        : [];
      if (!matches.length) {
        matches = files.filter(item =>
          (item.xc || '').toLowerCase() === (data.xc || xc).toLowerCase()
        );
      }

      const btnContainer = document.getElementById('cut-download-btn-container');
      const noteEl = document.getElementById('cut-store-note');
      if (btnContainer) btnContainer.replaceChildren();
      if (noteEl) noteEl.replaceChildren();

      if (matches.length > 0 && btnContainer) {
        const primary = matches[0];
        const link = document.createElement('a');
        link.href = API.downloadUrl(primary.id);
        link.className = 'btn-sm download-btn download-button';
        link.setAttribute('download', '');
        link.textContent = `Download ${primary.file || primary.id}`;
        btnContainer.append(link);

        if (matches.length > 1) {
          const sel = document.createElement('select');
          sel.className = 'more-formats-select';
          sel.setAttribute('aria-label', 'Other matching files');
          const first = document.createElement('option');
          first.value = '';
          first.textContent = `More (${matches.length - 1})…`;
          sel.append(first);
          for (const m of matches.slice(1, 25)) {
            const opt = document.createElement('option');
            opt.value = API.downloadUrl(m.id);
            opt.textContent = `.${m.format || ''} ${m.file || m.id}`;
            sel.append(opt);
          }
          sel.addEventListener('change', () => {
            if (sel.value) window.location.href = sel.value;
          });
          btnContainer.append(sel);
        }
      } else if (noteEl) {
        noteEl.innerHTML = `<div class="not-in-store-note">Not in the store for ${esc(data.element)}; generate and scan it locally with the command above.</div>`;
      }
    } catch (e) {
      statusEl.classList.remove('loading');
      statusEl.textContent = 'Network error: ' + e.message;
    }
  }

  if (btn) btn.addEventListener('click', fetchCutoff);
  if (form) form.addEventListener('submit', e => { e.preventDefault(); fetchCutoff(); });

  fetchCutoff();
})();
