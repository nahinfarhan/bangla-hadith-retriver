/*
 * search.js — Search page behaviour.
 *
 * Filter chips: hadith book selection (Bengali names), not traditions.
 * Data source: GET /api/search?q=&limit=40  (never search-data.js)
 *
 * Flow:
 *   query changes  → fetch new pool from API → re-filter → render
 *   book chip click → re-filter existing pool → render  (no new fetch)
 *   scroll to bottom → show next 4 from already-filtered list (no fetch)
 */

// ── Page elements ─────────────────────────────────────────────────────────────
const searchForm     = document.getElementById('search-form');
const searchInput    = document.getElementById('search-input');
const clearButton    = document.getElementById('clear-search');
const filterChips    = document.getElementById('filter-chips');
const chipScrollLeft = document.getElementById('chip-scroll-left');
const chipScrollRight= document.getElementById('chip-scroll-right');
const resultCount    = document.getElementById('result-count');
const resultsList        = document.getElementById('results');
const quranLocalSection  = document.getElementById('quran-local-results');
const quranMcpSection    = document.getElementById('quran-mcp-results-section');
// Keep old reference alive so any legacy code paths don't break
const quranResults       = quranLocalSection;
const noResults      = document.getElementById('no-results');
const noResultsQuery = document.getElementById('no-results-query');
const resultsLoader  = document.getElementById('results-loader');
const loadingMore    = document.getElementById('loading-more');
const endOfResults   = document.getElementById('end-of-results');
const cardTemplate            = document.getElementById('result-card-template');
const quranCardTemplate       = document.getElementById('quran-card-template');
const quranMcpCardTemplate    = document.getElementById('quran-mcp-card-template');

// ── Status overlay elements ───────────────────────────────────────────────────
const searchStatus  = document.getElementById('search-status');
const stepReframe   = document.getElementById('step-reframe');
const stepSearch    = document.getElementById('step-search');
const stepRank      = document.getElementById('step-rank');

// Timing (ms) at which we advance each status step during a live search.
// Steps are purely cosmetic — they mirror what the backend is doing.
const STEP_TIMINGS = [
  { el: stepReframe, start: 0,    label: 'Query reframing…'         },
  { el: stepSearch,  start: 1800, label: 'Searching Quran & Hadith…' },
  { el: stepRank,    start: 3200, label: 'Ranking results…'          },
];

let _statusTimers = [];

function showStatus() {
  resultsList.replaceChildren();
  quranLocalSection.replaceChildren();
  quranLocalSection.hidden = true;
  quranMcpSection.replaceChildren();
  quranMcpSection.hidden = true;
  resultCount.textContent = '';
  noResults.hidden = true;
  endOfResults.hidden = true;
  searchStatus.hidden = false;

  // Reset all steps
  STEP_TIMINGS.forEach(function (s) {
    s.el.className = 'status-step';
    s.el.querySelector('.step-label').textContent = s.label;
  });

  // Advance steps on a timer
  _statusTimers.forEach(clearTimeout);
  _statusTimers = [];

  STEP_TIMINGS.forEach(function (s, i) {
    const t = setTimeout(function () {
      // Mark previous step done
      if (i > 0) STEP_TIMINGS[i - 1].el.className = 'status-step is-done';
      s.el.className = 'status-step is-active';
    }, s.start);
    _statusTimers.push(t);
  });
}

function hideStatus() {
  _statusTimers.forEach(clearTimeout);
  _statusTimers = [];
  searchStatus.hidden = true;
  STEP_TIMINGS.forEach(function (s) { s.el.className = 'status-step is-done'; });
}

// ── Book filters ──────────────────────────────────────────────────────────────
// Static label map — the actual chips rendered are built dynamically from
// whatever sources come back from the API (see buildDynamicChips).
const BOOK_LABEL = {
  'all':              'সব',
  'quran_local':      'কুরআন (Local)',
  'quran_mcp':        'কুরআন (quran.ai)',
  'Sahih_Bukhari':    'সহীহ বুখারী',
  'Sahih_Muslim':     'সহীহ মুসলিম',
  'Jami_at_Tirmidhi': 'জামে আত-তিরমিযী',
  'Sunan_Abu_Dawud':  'সুনান আবু দাউদ',
  'Sunan_Ibn_Majah':  'সুনান ইবনে মাজাহ',
  'Sunan_an_Nasai':   'সুনান আন-নাসায়ী',
  'Riyadus_Saliheen': 'রিয়াদুস সালিহীন',
};

// Canonical display order for chips (after "সব")
const BOOK_ORDER = [
  'quran_local', 'quran_mcp',
  'Sahih_Bukhari', 'Sahih_Muslim', 'Jami_at_Tirmidhi',
  'Sunan_Abu_Dawud', 'Sunan_Ibn_Majah', 'Sunan_an_Nasai', 'Riyadus_Saliheen',
];

// Keep a flat list of which chip values are currently rendered so extractBook
// can still work during intermediate renders.
let activeBookValues = Object.keys(BOOK_LABEL);

// ── Language detection ────────────────────────────────────────────────────────
// Returns 'bn' if the query contains Bengali script, 'en' otherwise.
// Bengali Unicode block: U+0980–U+09FF
function detectLang(query) {
  return /[\u0980-\u09FF]/.test(query) ? 'bn' : 'en';
}

// ── State ─────────────────────────────────────────────────────────────────────
const _start      = readSearchAddress(window.location.search);
let currentQuery  = _start.query;
let currentBook   = _start.category;   // reuse the ?category= param for book key
let resultPool         = [];   // hadith results from last API call
let quranLocalPool     = [];   // quran_results (local ChromaDB) from last API call
let quranMcpPool       = [];   // quran_mcp page-1 results — shown immediately
let quranMcpExtraPool  = [];   // remaining MCP pages — fetched in background, revealed on scroll
let quranMcpExtraReady = false; // true once background fetch finished
let quranMcpHasMore    = false; // true if page-1 response had a continuation token
// Legacy alias
let quranPool          = [];
let lastFetched   = null; // query that produced resultPool
let matches       = [];   // resultPool filtered by currentBook
let pagesShown    = 1;
let isLoadingMore = false;
let isFetching    = false;

// ── Boot ──────────────────────────────────────────────────────────────────────
searchInput.value = currentQuery;
// Chips are built dynamically after results arrive — render the "সব" chip only
buildInitialChip();
startPage();

async function startPage() {
  await fetchAndRender(currentQuery, currentBook);
  updateClearButton();
  searchInput.focus();
  watchScroll();
}

// ── Search box ────────────────────────────────────────────────────────────────
searchForm.addEventListener('submit', function (e) {
  e.preventDefault();
  const q = searchInput.value.trim();
  changeSearch(q, currentBook);
});

searchInput.addEventListener('input', updateClearButton);

clearButton.addEventListener('click', function () {
  searchInput.value = '';
  updateClearButton();
  changeSearch('', currentBook);
  searchInput.focus();
});

function updateClearButton() {
  clearButton.hidden = searchInput.value === '';
}

// ── Chips ─────────────────────────────────────────────────────────────────────

function buildInitialChip() {
  filterChips.replaceChildren();
  const btn = makeChipBtn('all', BOOK_LABEL['all'], 0, true);
  filterChips.appendChild(btn);
  requestAnimationFrame(updateChipArrows);
}

function makeChipBtn(value, label, count, isAll) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'filter-chip';
  btn.dataset.category = value;
  btn.textContent = isAll ? label : label + ' (' + count + ')';
  btn.addEventListener('click', function () {
    changeSearch(currentQuery, value);
  });
  return btn;
}

// Rebuild chip bar based on what actually came back from the API.
// Only shows "সব" + sources that have ≥ 1 result.
function buildDynamicChips() {
  const counts = {};
  resultPool.forEach(function (r) {
    const k = extractBook(r);
    if (k) counts[k] = (counts[k] || 0) + 1;
  });
  if (quranLocalPool.length > 0) counts['quran_local'] = quranLocalPool.length;
  if (quranMcpPool.length   > 0) counts['quran_mcp']   = quranMcpPool.length;

  activeBookValues = ['all', ...BOOK_ORDER.filter(function (k) { return counts[k] > 0; })];

  filterChips.replaceChildren();
  filterChips.appendChild(makeChipBtn('all', BOOK_LABEL['all'], 0, true));

  BOOK_ORDER.forEach(function (k) {
    if (!counts[k]) return;
    filterChips.appendChild(makeChipBtn(k, BOOK_LABEL[k] || k, counts[k], false));
  });

  if (currentBook !== 'all' && !activeBookValues.includes(currentBook)) {
    currentBook = 'all';
  }

  refreshChipState();
  requestAnimationFrame(updateChipArrows);
}

function refreshChipState() {
  filterChips.querySelectorAll('.filter-chip').forEach(function (btn) {
    const active = btn.dataset.category === currentBook;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-pressed', String(active));
  });
}

// Pull the book key out of a result object.
function extractBook(result) {
  if (!result || !result.id) return '';
  for (const k of BOOK_ORDER) {
    if (result.id.startsWith(k + '_')) return k;
  }
  return '';
}

// ── Chip scroll arrows ────────────────────────────────────────────────────────
const CHIP_SCROLL_PX = 160;   // px scrolled per arrow click

function updateChipArrows() {
  if (!chipScrollLeft || !chipScrollRight) return;
  const atStart = filterChips.scrollLeft <= 2;
  const atEnd   = filterChips.scrollLeft >= filterChips.scrollWidth - filterChips.clientWidth - 2;
  const canScroll = filterChips.scrollWidth > filterChips.clientWidth + 4;

  chipScrollLeft.hidden  = !canScroll || atStart;
  chipScrollRight.hidden = !canScroll || atEnd;
}

if (chipScrollLeft) {
  chipScrollLeft.addEventListener('click', function () {
    filterChips.scrollBy({ left: -CHIP_SCROLL_PX, behavior: 'smooth' });
  });
}
if (chipScrollRight) {
  chipScrollRight.addEventListener('click', function () {
    filterChips.scrollBy({ left: CHIP_SCROLL_PX, behavior: 'smooth' });
  });
}
if (filterChips) {
  filterChips.addEventListener('scroll', updateChipArrows, { passive: true });
  window.addEventListener('resize', updateChipArrows, { passive: true });
}

// ── API fetch ─────────────────────────────────────────────────────────────────

// Map a single quran_mcp result into the shape makeQuranCard expects.
function mapMcpAyah(r) {
  const byLang = {};
  (r.translations || []).forEach(function (t) { byLang[t.lang] = t; });
  const bn  = byLang['bn'];
  const en  = byLang['en'];
  // Pick attribution from whichever translation is available
  const attr = (en || bn || {});

  return {
    verse_key:     r.ayah_key    || '',
    surah_name_en: '',
    surah_name_bn: '',
    arabic:        r.arabic_text || '',
    bangla:        bn ? bn.text  : '',   // Bengali translation (may be empty — MCP rarely has bn)
    english:       en ? en.text  : '',   // English translation
    attribution:   attr.author || attr.edition_name || '',
    source:        'আল-কুরআন · ' + (r.ayah_key || ''),
    category:      'quran',
  };
}

async function fetchResults(query) {
  const empty = { results: [], quran_local: [], quran_mcp: [], quran_mcp_continuation: null };
  if (!query.trim()) return empty;
  try {
    const resp = await fetch('/api/search?' + new URLSearchParams({ q: query, limit: '200' }));
    if (!resp.ok) return empty;
    const data = await resp.json();

    // Local Quran pipeline (ChromaDB + local model)
    const localAyahs = data.quran_results || [];

    // MCP page-1 results
    const mcpData = data.quran_mcp_results || {};
    const mcpAyahs = (
      mcpData.status === 'ok' && Array.isArray(mcpData.results)
    ) ? mcpData.results.map(mapMcpAyah) : [];

    // Continuation token for background fetch of remaining pages
    const continuation = (mcpData.has_more && mcpData.continuation)
      ? mcpData.continuation : null;

    return {
      results:                data.results || [],
      quran_local:            localAyahs,
      quran_mcp:              mcpAyahs,
      quran_mcp_continuation: continuation,
    };
  } catch (_) {
    return empty;
  }
}

// Fire-and-forget background fetch for remaining MCP pages.
// Stores results in quranMcpExtraPool; they are revealed when user scrolls.
function fetchMcpBackground(query, continuation) {
  const capturedQuery = query;
  fetch('/api/mcp-more?' + new URLSearchParams({ q: query, continuation }))
    .then(function (resp) { return resp.ok ? resp.json() : null; })
    .then(function (data) {
      // Discard if the user changed query while this was in flight
      if (capturedQuery !== lastFetched) return;
      if (data && data.status === 'ok' && Array.isArray(data.results)) {
        quranMcpExtraPool  = data.results.map(mapMcpAyah);
        quranMcpExtraReady = true;

        // Update the quran_mcp chip count in the filter bar immediately,
        // without rebuilding every chip (avoids flicker + keeps active state).
        const totalMcp = quranMcpPool.length + quranMcpExtraPool.length;
        const chip = filterChips.querySelector('[data-category="quran_mcp"]');
        if (chip) {
          chip.textContent = BOOK_LABEL['quran_mcp'] + ' (' + totalMcp + ')';
        }
        // If the chip doesn't exist yet (edge case: 0 page-1 results),
        // do a full rebuild so it appears.
        if (!chip && totalMcp > 0) {
          buildDynamicChips();
        }
      }
    })
    .catch(function () {});
}

// ── Main state machine ────────────────────────────────────────────────────────
function changeSearch(query, book) {
  if (query === currentQuery && book === currentBook) return;
  currentQuery = query;
  currentBook  = book;
  (async () => { await fetchAndRender(query, book); })();
}

async function fetchAndRender(query, book) {
  if (query !== lastFetched) {
    if (isFetching) return;
    isFetching = true;
    if (query) showStatus();
    resultsList.replaceChildren();
    quranLocalSection.replaceChildren();
    quranLocalSection.hidden = true;
    quranMcpSection.replaceChildren();
    quranMcpSection.hidden = true;
    resultCount.textContent = '';
    noResults.hidden = true;
    endOfResults.hidden = true;

    // Reset MCP extra state for new query
    quranMcpExtraPool  = [];
    quranMcpExtraReady = false;
    quranMcpHasMore    = false;

    try {
      const data = await fetchResults(query);
      resultPool     = data.results;
      quranLocalPool = data.quran_local;
      quranMcpPool   = data.quran_mcp;
      quranPool      = quranLocalPool;

      // If page 1 has a continuation token, start background fetch immediately
      if (data.quran_mcp_continuation && query) {
        quranMcpHasMore = true;
        fetchMcpBackground(query, data.quran_mcp_continuation);
      }
    } finally {
      isFetching = false;
      hideStatus();
    }
    lastFetched = query;
  }
  applyFilter();
}

function applyFilter() {
  const showLocal = currentBook === 'all' || currentBook === 'quran_local';
  const showMcp   = currentBook === 'all' || currentBook === 'quran_mcp';
  const showHadith = currentBook === 'all' || (
    currentBook !== 'quran_local' && currentBook !== 'quran_mcp'
  );

  // ── Quran local section ───────────────────────────────────────────────────
  renderQuranSection(quranLocalSection, showLocal ? quranLocalPool : [], 'Local DB', 'local');

  // ── Quran MCP section ─────────────────────────────────────────────────────
  renderQuranSection(quranMcpSection, showMcp ? quranMcpPool : [], 'quran.ai MCP', 'mcp');

  // ── Hadith results ────────────────────────────────────────────────────────
  if (showHadith && currentBook !== 'quran_local' && currentBook !== 'quran_mcp') {
    if (currentBook === 'all' || !currentBook) {
      matches = resultPool.slice();
    } else {
      matches = resultPool.filter(function (r) { return extractBook(r) === currentBook; });
    }
  } else {
    matches = [];
  }

  pagesShown = 1;
  resultsList.replaceChildren();
  if (matches.length > 0) renderPage();

  buildDynamicChips();
  renderCountLabel();

  const totalVisible = matches.length + (showLocal ? quranLocalPool.length : 0) + (showMcp ? quranMcpPool.length : 0);
  noResults.hidden = totalVisible > 0 || !currentQuery;
  noResultsQuery.textContent = '"' + currentQuery + '"';
  document.title = buildPageTitle(currentQuery);
  syncURL();
}

// ── Rendering ─────────────────────────────────────────────────────────────────
function renderPage() {
  const upTo = Math.min(pagesShown * PAGE_SIZE, matches.length);
  for (let i = resultsList.children.length; i < upTo; i++) {
    resultsList.appendChild(makeCard(matches[i], i));
  }
  const done = resultsList.children.length >= matches.length;
  endOfResults.hidden = !(done && matches.length > 0);
}

// Render (or clear) a Quran results section.
// container: DOM element to render into
// pool:      array of ayah objects
// label:     section heading text
// pipeline:  'local' | 'mcp' — determines which card template and badge to use
function renderQuranSection(container, pool, label, pipeline) {
  container.replaceChildren();
  if (!pool || pool.length === 0) {
    container.hidden = true;
    return;
  }

  // Section label with pipeline badge + count
  const header = document.createElement('p');
  header.className = 'quran-section-label';
  header.appendChild(document.createTextNode('আল-কুরআন  '));
  const badge = document.createElement('span');
  badge.className = 'pipeline-badge pipeline-badge--' + pipeline;
  badge.textContent = label;
  header.appendChild(badge);
  const countSpan = document.createElement('span');
  countSpan.className = 'quran-section-count';
  countSpan.textContent = '  (' + pool.length + ' আয়াত)';
  header.appendChild(countSpan);
  container.appendChild(header);

  pool.forEach(function (ayah, idx) {
    const card = pipeline === 'mcp'
      ? makeQuranMcpCard(ayah, idx)
      : makeQuranCard(ayah, idx);
    container.appendChild(card);
  });

  // For MCP section: attach a scroll sentinel that appends buffered extras
  if (pipeline === 'mcp' && quranMcpHasMore) {
    attachMcpScrollSentinel(container, countSpan);
  }

  container.hidden = false;
}

// Attach an IntersectionObserver sentinel at the bottom of the MCP section.
// When the sentinel becomes visible AND the background fetch is done, append
// the extra results and update the count label.
function attachMcpScrollSentinel(container, countSpan) {
  const sentinel = document.createElement('div');
  sentinel.className = 'mcp-load-sentinel';
  sentinel.setAttribute('aria-hidden', 'true');
  container.appendChild(sentinel);

  const observer = new IntersectionObserver(function (entries) {
    if (!entries[0].isIntersecting) return;
    if (!quranMcpExtraReady || quranMcpExtraPool.length === 0) return;

    // Disconnect so we don't fire again
    observer.disconnect();

    // Remove sentinel
    sentinel.remove();

    // Append extra cards
    const startIdx = quranMcpPool.length;
    quranMcpExtraPool.forEach(function (ayah, i) {
      container.appendChild(makeQuranMcpCard(ayah, startIdx + i));
    });

    // Merge pools and update count
    quranMcpPool = quranMcpPool.concat(quranMcpExtraPool);
    quranMcpExtraPool  = [];
    quranMcpExtraReady = false;
    quranMcpHasMore    = false;

    if (countSpan) {
      countSpan.textContent = '  (' + quranMcpPool.length + ' আয়াত)';
    }
    renderCountLabel();
  }, { threshold: 0.1 });

  observer.observe(sentinel);
}

function makeQuranCard(ayah, index) {
  if (!quranCardTemplate) return document.createElement('div');
  const card = quranCardTemplate.content.firstElementChild.cloneNode(true);

  card.querySelector('.quran-source').textContent = ayah.source || '';

  // Arabic — always shown
  card.querySelector('.quran-arabic').textContent = ayah.arabic || '';

  const lang        = detectLang(currentQuery);
  const isBengali   = lang === 'bn';
  const banglaEl    = card.querySelector('.quran-bangla');
  const englishEl   = card.querySelector('.quran-english');
  const toggleBtn   = card.querySelector('.quran-english-toggle');

  if (isBengali) {
    // Bengali query → show bangla as main body, hide english toggle
    if (currentQuery) highlight(banglaEl, ayah.bangla || '');
    else banglaEl.textContent = ayah.bangla || '';
    toggleBtn.hidden = true;
    englishEl.hidden = true;
  } else {
    // English query → show english as main body, hide bangla
    banglaEl.hidden = true;
    if (ayah.english) {
      if (currentQuery) highlight(englishEl, ayah.english);
      else englishEl.textContent = ayah.english;
      englishEl.hidden = false;
      englishEl.classList.add('is-visible');
      toggleBtn.hidden = true;   // no toggle needed — English is already the main text
    } else {
      // Fallback: no English available, show bangla
      banglaEl.hidden = false;
      if (currentQuery) highlight(banglaEl, ayah.bangla || '');
      else banglaEl.textContent = ayah.bangla || '';
      toggleBtn.hidden = true;
      englishEl.hidden = true;
    }
  }

  card.querySelector('.quran-attribution').textContent = ayah.attribution || '';

  const verseRef = card.querySelector('.quran-verse-ref');
  if (verseRef) {
    const bn = ayah.surah_name_bn || ayah.surah_name_en || '';
    verseRef.textContent = bn ? bn + ' · ' + ayah.verse_key : ayah.verse_key;
  }

  card.style.animationDelay = (index % PAGE_SIZE) * 0.06 + 's';
  return card;
}

// MCP Quran card — Arabic always shown; translation chosen by query language
function makeQuranMcpCard(ayah, index) {
  if (!quranMcpCardTemplate) return document.createElement('div');
  const card = quranMcpCardTemplate.content.firstElementChild.cloneNode(true);

  card.querySelector('.quran-source').textContent = ayah.source || '';

  // Arabic — always shown
  card.querySelector('.quran-arabic').textContent = ayah.arabic || '';

  const lang      = detectLang(currentQuery);
  const isBengali = lang === 'bn';
  const mainEl    = card.querySelector('.quran-bangla');  // the main translation slot

  if (isBengali) {
    // Bengali query → prefer bangla; fallback to english if no bangla available
    const text = ayah.bangla || ayah.english || '';
    if (currentQuery) highlight(mainEl, text);
    else mainEl.textContent = text;
  } else {
    // English query → prefer english; fallback to bangla
    const text = ayah.english || ayah.bangla || '';
    if (currentQuery) highlight(mainEl, text);
    else mainEl.textContent = text;
  }

  card.querySelector('.quran-attribution').textContent = ayah.attribution || '';

  const verseRef = card.querySelector('.quran-verse-ref');
  if (verseRef) {
    const bn = ayah.surah_name_bn || ayah.surah_name_en || '';
    verseRef.textContent = bn ? bn + ' · ' + ayah.verse_key : ayah.verse_key;
  }

  card.style.animationDelay = (index % PAGE_SIZE) * 0.06 + 's';
  return card;
}

function makeCard(result, index) {  const card = cardTemplate.content.firstElementChild.cloneNode(true);

  card.querySelector('.result-source').textContent = result.source;
  card.querySelector('.result-era').textContent    = result.era;
  highlight(card.querySelector('.result-title'),   result.title);
  highlight(card.querySelector('.result-excerpt'), result.excerpt);
  card.querySelector('.result-author').textContent = result.author;

  const badge = card.querySelector('.result-category');
  badge.textContent      = 'হাদীস';
  badge.dataset.category = 'hadith';

  card.querySelector('.result-title-link').setAttribute('href', resultLink(result));
  const openLink = card.querySelector('.result-open-link');
  openLink.setAttribute('href', resultLink(result));
  openLink.setAttribute('aria-label', 'Open ' + result.title);

  card.style.animationDelay = (index % PAGE_SIZE) * 0.06 + 's';

  // Show More / Show Less toggle — only shown after render if text is clamped
  const excerptEl = card.querySelector('.result-excerpt');
  const toggleBtn = card.querySelector('.excerpt-toggle');
  // Check after the card is inserted into the DOM (via requestAnimationFrame)
  requestAnimationFrame(function () {
    if (excerptEl.scrollHeight > excerptEl.clientHeight + 2) {
      toggleBtn.hidden = false;
    }
  });
  toggleBtn.addEventListener('click', function () {
    const expanded = excerptEl.classList.toggle('is-expanded');
    toggleBtn.classList.toggle('is-expanded', expanded);
    toggleBtn.setAttribute('aria-expanded', String(expanded));
    toggleBtn.querySelector('.toggle-label').textContent = expanded ? 'Show less' : 'Show more';
  });

  wireFeedback(card, result);
  return card;
}

// ── Highlighting ──────────────────────────────────────────────────────────────
function highlight(el, text) {
  el.replaceChildren();
  const q = currentQuery.trim();
  if (!q) { el.appendChild(document.createTextNode(text)); return; }

  // Build terms: full phrase + individual tokens ≥ 2 chars (longest first).
  const terms = [q];
  q.split(/\s+/).forEach(function (t) { if (t.length >= 2 && t !== q) terms.push(t); });
  terms.sort(function (a, b) { return b.length - a.length; });

  const escaped = terms.map(function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); });
  const pieces  = text.split(new RegExp('(' + escaped.join('|') + ')', 'gi'));

  pieces.forEach(function (piece, i) {
    if (!piece) return;
    if (i % 2 === 1) {
      const m = document.createElement('mark');
      m.textContent = piece;
      el.appendChild(m);
    } else {
      el.appendChild(document.createTextNode(piece));
    }
  });
}

// ── Count label ───────────────────────────────────────────────────────────────
function renderCountLabel() {
  let text;
  const bookLabel = BOOK_LABEL[currentBook] || '';

  if (currentBook === 'quran_local') {
    const n = quranLocalPool.length;
    text = currentQuery
      ? n + ' আয়াত "' + currentQuery + '" — Local DB'
      : n + 'টি আয়াত (Local DB)';
  } else if (currentBook === 'quran_mcp') {
    const n = quranMcpPool.length;
    text = currentQuery
      ? n + ' আয়াত "' + currentQuery + '" — quran.ai MCP'
      : n + 'টি আয়াত (quran.ai MCP)';
  } else if (currentBook === 'all') {
    const total = matches.length + quranLocalPool.length + quranMcpPool.length;
    text = currentQuery
      ? total + ' ফলাফল "' + currentQuery + '" এর জন্য'
      : total + 'টি ফলাফল দেখানো হচ্ছে';
  } else {
    const n = matches.length;
    const inBook = currentBook && currentBook !== 'all' ? ' — ' + bookLabel : '';
    text = currentQuery
      ? n + ' ফলাফল "' + currentQuery + '" এর জন্য' + inBook
      : bookLabel + ' — ' + n + 'টি হাদীস';
  }

  resultCount.textContent = text;
  resultCount.classList.remove('fade-in');
  void resultCount.offsetWidth;
  resultCount.classList.add('fade-in');
}

// ── URL sync ──────────────────────────────────────────────────────────────────
function syncURL() {
  try {
    const params = new URLSearchParams();
    if (currentQuery)                           params.set('q',        currentQuery);
    if (currentBook && currentBook !== 'all')   params.set('category', currentBook);
    const qs = params.toString();
    window.history.replaceState(null, '', 'search.html' + (qs ? '?' + qs : ''));
  } catch (_) {}
}

// ── Infinite scroll ───────────────────────────────────────────────────────────
function watchScroll() {
  if (!('IntersectionObserver' in window)) return;
  const observer = new IntersectionObserver(function (entries) {
    if (entries[0].isIntersecting) loadMore(observer);
  }, { threshold: 0.1 });
  observer.observe(resultsLoader);
}

function loadMore(observer) {
  if (resultsList.children.length >= matches.length || isLoadingMore) return;
  isLoadingMore = true;
  loadingMore.hidden = false;
  setTimeout(function () {
    pagesShown++;
    renderPage();
    isLoadingMore = false;
    loadingMore.hidden = true;
    observer.unobserve(resultsLoader);
    observer.observe(resultsLoader);
  }, 700);
}

// ── Feedback (👍 / 👎) ────────────────────────────────────────────────────────
function wireFeedback(card, result) {
  const up   = card.querySelector('.feedback-up');
  const down = card.querySelector('.feedback-down');
  if (!up || !down) return;

  function vote(v) {
    up.disabled = down.disabled = true;
    (v === 'up' ? up : down).classList.add(v === 'up' ? 'is-voted-up' : 'is-voted-down');
    fetch('/api/feedback', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        hadith_id: result.id,
        book:      extractBook(result),
        query:     currentQuery,
        vote:      v,
      }),
    }).catch(function () {});
  }

  up.addEventListener('click',   function () { vote('up');   });
  down.addEventListener('click', function () { vote('down'); });
}
