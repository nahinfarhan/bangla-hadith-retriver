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
const resultsList    = document.getElementById('results');
const quranResults   = document.getElementById('quran-results');
const noResults      = document.getElementById('no-results');
const noResultsQuery = document.getElementById('no-results-query');
const resultsLoader  = document.getElementById('results-loader');
const loadingMore    = document.getElementById('loading-more');
const endOfResults   = document.getElementById('end-of-results');
const cardTemplate        = document.getElementById('result-card-template');
const quranCardTemplate   = document.getElementById('quran-card-template');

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
  quranResults.replaceChildren();
  quranResults.hidden = true;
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
  'quran':            'আল-কুরআন',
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
  'quran',
  'Sahih_Bukhari', 'Sahih_Muslim', 'Jami_at_Tirmidhi',
  'Sunan_Abu_Dawud', 'Sunan_Ibn_Majah', 'Sunan_an_Nasai', 'Riyadus_Saliheen',
];

// Keep a flat list of which chip values are currently rendered so extractBook
// can still work during intermediate renders.
let activeBookValues = Object.keys(BOOK_LABEL);

// ── State ─────────────────────────────────────────────────────────────────────
const _start      = readSearchAddress(window.location.search);
let currentQuery  = _start.query;
let currentBook   = _start.category;   // reuse the ?category= param for book key
let resultPool    = [];   // raw results from last API call (up to 40)
let quranPool     = [];   // quran_results from last API call (up to 8)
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
  // Count per hadith book
  const counts = {};
  resultPool.forEach(function (r) {
    const k = extractBook(r);
    if (k) counts[k] = (counts[k] || 0) + 1;
  });
  if (quranPool.length > 0) counts['quran'] = quranPool.length;

  activeBookValues = ['all', ...BOOK_ORDER.filter(function (k) { return counts[k] > 0; })];

  filterChips.replaceChildren();

  // Always show "সব" first
  filterChips.appendChild(makeChipBtn('all', BOOK_LABEL['all'], 0, true));

  // Then only the sources that have results, in canonical order
  BOOK_ORDER.forEach(function (k) {
    if (!counts[k]) return;
    filterChips.appendChild(makeChipBtn(k, BOOK_LABEL[k] || k, counts[k], false));
  });

  // If the currently-active filter was removed (no results), reset to 'all'
  if (currentBook !== 'all' && !activeBookValues.includes(currentBook)) {
    currentBook = 'all';
  }

  refreshChipState();
  // Update arrow visibility after chips settle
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

// ── Layout picker (column count) ──────────────────────────────────────────────
const resultsArea    = document.querySelector('.results-area');
const layoutButtons  = document.querySelectorAll('.layout-btn');
const COLS_PREF_KEY  = 'islamicask-cols';

function applyColCount(cols) {
  // Clamp to 1–3
  const c = Math.max(1, Math.min(3, Number(cols) || 1));
  if (resultsArea) {
    resultsArea.style.setProperty('--result-cols', c);
    resultsArea.dataset.cols = c;
  }
  layoutButtons.forEach(function (btn) {
    const active = Number(btn.dataset.cols) === c;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-pressed', String(active));
  });
  try { localStorage.setItem(COLS_PREF_KEY, c); } catch (_) {}
}

// Restore saved preference, default 1
(function () {
  let saved = 1;
  try { saved = Number(localStorage.getItem(COLS_PREF_KEY)) || 1; } catch (_) {}
  applyColCount(saved);
}());

layoutButtons.forEach(function (btn) {
  btn.addEventListener('click', function () {
    applyColCount(Number(btn.dataset.cols));
  });
});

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
async function fetchResults(query) {
  if (!query.trim()) return { results: [], quran_results: [] };
  try {
    const resp = await fetch('/api/search?' + new URLSearchParams({ q: query, limit: '200' }));
    if (!resp.ok) return { results: [], quran_results: [] };
    const data = await resp.json();
    return {
      results:       data.results       || [],
      quran_results: data.quran_results || [],
    };
  } catch (_) {
    return { results: [], quran_results: [] };
  }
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
    quranResults.replaceChildren();
    quranResults.hidden = true;
    resultCount.textContent = '';
    noResults.hidden = true;
    endOfResults.hidden = true;
    try {
      const data = await fetchResults(query);
      resultPool = data.results;
      quranPool  = data.quran_results;
    } finally {
      isFetching = false;
      hideStatus();
    }
    lastFetched = query;
    // After a new fetch, rebuild chips to reflect actual sources
    // (applyFilter calls buildDynamicChips, but we need it after pool update)
  }
  applyFilter();
}

function applyFilter() {
  // Filter pool by selected book (or show all).
  if (currentBook === 'quran') {
    // Show only Quran results, hide hadith results
    matches = [];
    resultsList.replaceChildren();
    renderQuranSection(quranPool, /*isolated*/ true);
  } else {
    // Hide the quran section from the hadith results list; it shows inline in 'all' mode
    if (currentBook === 'all' || !currentBook) {
      matches = resultPool.slice();
    } else {
      matches = resultPool.filter(function (r) {
        return extractBook(r) === currentBook;
      });
    }
    // Quran section is hidden when a specific hadith book is selected
    if (currentBook === 'all' || !currentBook) {
      renderQuranSection(quranPool, /*isolated*/ false);
    } else {
      quranResults.replaceChildren();
      quranResults.hidden = true;
    }
  }

  pagesShown = 1;
  if (currentBook !== 'quran') {
    resultsList.replaceChildren();
    renderPage();
  }

  buildDynamicChips();
  renderCountLabel();

  const totalVisible = (currentBook === 'quran')
    ? quranPool.length
    : matches.length + (currentBook === 'all' ? quranPool.length : 0);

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

// Render (or clear) the Quran results section.
// isolated=true: quranResults is the only content shown (Quran filter selected).
// isolated=false: quranResults appears above the hadith results (already true in DOM).
function renderQuranSection(pool, isolated) {
  quranResults.replaceChildren();
  if (!pool || pool.length === 0) {
    quranResults.hidden = true;
    return;
  }

  // Section label
  const label = document.createElement('p');
  label.className = 'quran-section-label';
  label.textContent = 'আল-কুরআন';
  quranResults.appendChild(label);

  pool.forEach(function (ayah, idx) {
    quranResults.appendChild(makeQuranCard(ayah, idx));
  });

  quranResults.hidden = false;
}

function makeQuranCard(ayah, index) {
  if (!quranCardTemplate) return document.createElement('div');
  const card = quranCardTemplate.content.firstElementChild.cloneNode(true);

  // Source line: "আল-কুরআন · সূরা আল-ফাতিহা (1:1)"
  card.querySelector('.quran-source').textContent = ayah.source || '';

  // Arabic text — no translation, RTL
  const arabicEl = card.querySelector('.quran-arabic');
  arabicEl.textContent = ayah.arabic || '';

  // Bangla translation
  const banglaEl = card.querySelector('.quran-bangla');
  if (currentQuery) {
    highlight(banglaEl, ayah.bangla || '');
  } else {
    banglaEl.textContent = ayah.bangla || '';
  }

  // English toggle
  const englishEl  = card.querySelector('.quran-english');
  const toggleBtn  = card.querySelector('.quran-english-toggle');
  if (ayah.english) {
    englishEl.textContent = ayah.english;
    toggleBtn.addEventListener('click', function () {
      const open = !englishEl.classList.contains('is-visible');
      englishEl.classList.toggle('is-visible', open);
      englishEl.hidden = !open;
      toggleBtn.classList.toggle('is-open', open);
      toggleBtn.setAttribute('aria-expanded', String(open));
    });
  } else {
    toggleBtn.hidden = true;
    englishEl.hidden = true;
  }

  // Attribution
  card.querySelector('.quran-attribution').textContent = ayah.attribution || '';

  // Verse reference in author slot
  const verseRef = card.querySelector('.quran-verse-ref');
  if (verseRef) {
    const bn = ayah.surah_name_bn || ayah.surah_name_en || '';
    verseRef.textContent = bn ? bn + ' · ' + ayah.verse_key : ayah.verse_key;
  }

  card.style.animationDelay = (index % PAGE_SIZE) * 0.06 + 's';
  return card;
}

function makeCard(result, index) {
  const card = cardTemplate.content.firstElementChild.cloneNode(true);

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

  if (currentBook === 'quran') {
    const n = quranPool.length;
    text = currentQuery
      ? n + ' আয়াত "' + currentQuery + '" এর জন্য'
      : n + 'টি আয়াত দেখানো হচ্ছে';
  } else {
    const n = matches.length;
    const inBook = currentBook && currentBook !== 'all' ? ' — ' + bookLabel : '';
    if (currentQuery) {
      text = n + ' ফলাফল "' + currentQuery + '" এর জন্য' + inBook;
    } else if (currentBook && currentBook !== 'all') {
      text = bookLabel + ' — ' + n + 'টি হাদীস';
    } else {
      text = n + 'টি হাদীস দেখানো হচ্ছে';
    }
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
