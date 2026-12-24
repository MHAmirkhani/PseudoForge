/* ---------------------------------------------------------------------------
 * search.js -- client-side full-text search using MkDocs search_index.json
 * ------------------------------------------------------------------------- */
'use strict';

(function () {
  const queryInput = document.getElementById('search-query');
  const btnSearch = document.getElementById('btn-search');
  const statsEl = document.getElementById('search-stats');
  const resultsEl = document.getElementById('search-results');
  const noticeEl = document.getElementById('search-notice');

  let docs = [];
  let indexLoaded = false;
  let indexError = null;

  function stripHtml(html) {
    if (!html) return '';
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    return tmp.textContent || tmp.innerText || '';
  }

  function esc(s) {
    if (!s) return '';
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  const HIDDEN_DOCS = new Set([
    'contributing/engine-portfolio',
    'contributing/evidence-status',
    'contributing/nine-engine-calibration',
    'contributing/domain-of-applicability',
    'contributing/single-engine-control',
    'contributing/v1.4.0-verification',
    'contributing/v1.4.0-progress',
    'contributing/cpc-execution-plan',
    'contributing/final-release-plan',
  ]);

  function isHiddenDoc(loc) {
    const clean = String(loc || '').split('#')[0].replace(/^\/+|\/+$/g, '');
    return HIDDEN_DOCS.has(clean);
  }

  async function loadIndex() {
    try {
      const resp = await fetch('/docs/search/search_index.json');
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      docs = (data.docs || [])
        .filter(d => !isHiddenDoc(d.location))
        .map(d => ({
          location: d.location || '',
          title: stripHtml(d.title || 'Untitled'),
          text: stripHtml(d.text || '')
        }));
      indexLoaded = true;
      indexError = null;

      // If initial query exists in input, run search
      if (queryInput.value.trim()) {
        performSearch(queryInput.value.trim());
      }
    } catch (e) {
      indexLoaded = false;
      indexError = e;
      noticeEl.hidden = false;
      noticeEl.innerHTML = `
        <h3 style="margin-top:0;">Documentation index not available</h3>
        <p>The search index could not be loaded from <code>/docs/search/search_index.json</code> (${e.message}).</p>
        <p>To generate the search index, build the documentation using:
           <br><code style="display:inline-block;margin-top:0.5rem;padding:0.3rem 0.6rem;background:var(--bg-alt);border-radius:4px;">mkdocs build --strict --site-dir site</code>
        </p>`;
    }
  }

  function highlight(text, terms) {
    const list = (Array.isArray(terms) ? terms : [terms])
      .filter(Boolean)
      .sort((a, b) => b.length - a.length)
      .map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    if (!list.length) return esc(text);
    const regex = new RegExp(`(${list.join('|')})`, 'gi');
    let out = '';
    let last = 0;
    const raw = String(text || '');
    for (const m of raw.matchAll(regex)) {
      const idx = m.index || 0;
      out += esc(raw.slice(last, idx)) + '<mark>' + esc(m[0]) + '</mark>';
      last = idx + m[0].length;
    }
    return out + esc(raw.slice(last));
  }

  function getSnippet(fullText, terms) {
    if (!fullText) return '';
    const list = Array.isArray(terms) ? terms : [terms];
    const tLower = fullText.toLowerCase();
    let idx = -1;
    let firstLen = 0;
    for (const t of list) {
      const pos = tLower.indexOf(t.toLowerCase());
      if (pos !== -1 && (idx === -1 || pos < idx)) {
        idx = pos;
        firstLen = t.length;
      }
    }

    if (idx === -1) {
      return esc(fullText.slice(0, 160)) + (fullText.length > 160 ? '…' : '');
    }

    const start = Math.max(0, idx - 60);
    const end = Math.min(fullText.length, idx + firstLen + 80);
    const snippet = (start > 0 ? '…' : '') + fullText.slice(start, end) + (end < fullText.length ? '…' : '');
    return highlight(snippet, list);
  }

  function performSearch(q) {
    if (!indexLoaded) {
      if (indexError) return;
      statsEl.textContent = 'Loading index...';
      return;
    }

    const query = q.trim();
    if (!query) {
      statsEl.textContent = '';
      resultsEl.innerHTML = '';
      return;
    }

    // Update URL query string
    const u = new URL(window.location);
    u.searchParams.set('q', query);
    window.history.replaceState({}, '', u);

    const qLower = query.toLowerCase();
    const terms = qLower.split(/\s+/).filter(Boolean);

    const matches = [];
    for (const d of docs) {
      const titleLower = d.title.toLowerCase();
      const textLower = d.text.toLowerCase();

      // Check if all terms appear in either title or text
      let allMatch = true;
      let score = 0;

      for (const t of terms) {
        const inTitle = titleLower.includes(t);
        const inText = textLower.includes(t);
        if (!inTitle && !inText) {
          allMatch = false;
          break;
        }
        if (inTitle) score += 10;
        if (inText) score += 2;
      }

      if (allMatch) {
        matches.push({ doc: d, score });
      }
    }

    // Sort by relevance score descending
    matches.sort((a, b) => b.score - a.score);

    statsEl.textContent = `${matches.length} result${matches.length === 1 ? '' : 's'} for "${query}"`;

    if (matches.length === 0) {
      resultsEl.innerHTML = `<div class="search-notice">No documentation pages matched "${esc(query)}". Try different keywords or broader terms.</div>`;
      return;
    }

    let html = '';
    matches.slice(0, 50).forEach(m => {
      const d = m.doc;
      const href = `/docs/${d.location}`;
      const titleHighlight = highlight(d.title, terms);
      const snippet = getSnippet(d.text, terms);

      html += `
        <article class="search-item">
          <h3><a href="${href}">${titleHighlight}</a></h3>
          <div class="search-item-location">${esc(d.location || 'index.html')}</div>
          <div class="search-item-snippet">${snippet}</div>
        </article>`;
    });

    resultsEl.innerHTML = html;
  }

  // Handle URL query on load
  const urlParams = new URLSearchParams(window.location.search);
  const initialQ = urlParams.get('q');
  if (initialQ) {
    queryInput.value = initialQ;
  }

  let debounceTimer = null;
  queryInput.addEventListener('input', () => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      performSearch(queryInput.value);
    }, 200);
  });

  queryInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      clearTimeout(debounceTimer);
      performSearch(queryInput.value);
    }
  });

  if (btnSearch) {
    btnSearch.addEventListener('click', () => {
      performSearch(queryInput.value);
    });
  }

  loadIndex();
})();
