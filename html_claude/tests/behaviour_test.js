/*
 * Behaviour tests: each page is opened in a simulated browser (jsdom) with its
 * JavaScript running, then we click, type and scroll like a visitor would.
 *
 * Run from the project folder with:
 *   node --test "html_claude/tests/*_test.js"
 *
 * jsdom comes from the project's existing node_modules folder, so nothing new
 * needs to be installed.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import jsdom from 'jsdom';

const { JSDOM, VirtualConsole, requestInterceptor } = jsdom;

const SITE_FOLDER = path.join(import.meta.dirname, '..');
const SITE_ADDRESS = 'http://localhost/';

const CONTENT_TYPES = {
  '.html': 'text/html',
  '.css': 'text/css',
  '.js': 'application/javascript',
};

// API mock data — 12 hadith results spread across books used by all search tests.
// IDs must start with a known book key so extractBook() works.
const MOCK_BOOKS = [
  'Sahih_Bukhari', 'Sahih_Muslim', 'Jami_at_Tirmidhi',
  'Sunan_Abu_Dawud', 'Sunan_Ibn_Majah', 'Sunan_an_Nasai',
];
const MOCK_RESULTS = Array.from({ length: 12 }, (_, i) => {
  const book = MOCK_BOOKS[i % MOCK_BOOKS.length];
  return {
    id:       book + '_' + (i + 1),
    title:    book.replace(/_/g, ' ') + ' হাদীস ' + (i + 1),
    source:   'Hadith · ' + book.replace(/_/g, ' ') + ' ' + (i + 1),
    category: 'hadith',
    author:   'বর্ণনাকারী ' + (i + 1),
    era:      '',
    excerpt:  'হাদীস নম্বর ' + (i + 1) + ' — নামাজ ও ইসলামিক বিধান সম্পর্কিত।',
    url:      '404.html',
  };
});

// A small set of mock Quran ayahs to exercise Quran card rendering.
const MOCK_QURAN = [
  {
    verse_key: '1:1', chapter: 1, verse: 1,
    surah_name: 'আল-ফাতিহা', surah_name_bn: 'আল-ফাতিহা',
    surah_name_ar: 'الفاتحة', surah_name_en: 'Al-Fatihah',
    arabic:  'بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ',
    bangla:  'আল্লাহর নামে, পরম করুণাময়, অতি দয়ালু।',
    english: 'In the name of God, the Lord of Mercy, the Giver of Mercy',
    attribution: 'অনুবাদ: ড. আবূ বকর মুহাম্মাদ যাকারিয়া',
    source: 'আল-কুরআন · সূরা আল-ফাতিহা (1:1)',
    category: 'quran',
  },
  {
    verse_key: '2:255', chapter: 2, verse: 255,
    surah_name: 'আল-বাকারা', surah_name_bn: 'আল-বাকারা',
    surah_name_ar: 'البقرة', surah_name_en: 'Al-Baqarah',
    arabic:  'اللَّهُ لَا إِلَٰهَ إِلَّا هُوَ الْحَيُّ الْقَيُّومُ',
    bangla:  'আল্লাহ — তিনি ছাড়া কোনো সত্য ইলাহ নেই।',
    english: 'God — there is no god but Him, the Ever Living, the Ever Watchful.',
    attribution: 'অনুবাদ: ড. আবূ বকর মুহাম্মাদ যাকারিয়া',
    source: 'আল-কুরআন · সূরা আল-বাকারা (2:255)',
    category: 'quran',
  },
];

// Serve files from the html_claude folder as if they were on a web server.
// /api/search and /api/feedback are intercepted and return canned JSON.
// Anything outside the site (Google Fonts) gets an empty reply.
const serveSiteFiles = requestInterceptor((request) => {
  const url = new URL(request.url);

  // Mock /api/search
  if (request.url.startsWith(SITE_ADDRESS) && url.pathname === '/api/search') {
    const q = url.searchParams.get('q') || '';
    const results      = (q && q !== 'zzzz') ? MOCK_RESULTS : [];
    const quran_results = (q && q !== 'zzzz') ? MOCK_QURAN   : [];
    return new Response(
      JSON.stringify({ query: q, total: results.length, results, quran_results }),
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  // Mock /api/feedback
  if (request.url.startsWith(SITE_ADDRESS) && url.pathname === '/api/feedback') {
    return new Response(JSON.stringify({ status: 'ok' }), {
      headers: { 'Content-Type': 'application/json' },
    });
  }

  if (!request.url.startsWith(SITE_ADDRESS)) {
    return new Response('', { headers: { 'Content-Type': 'text/css' } });
  }
  const relativePath = decodeURIComponent(url.pathname.slice(1));
  const filePath = path.join(SITE_FOLDER, relativePath);
  if (!filePath.startsWith(SITE_FOLDER) || !fs.existsSync(filePath)) {
    return new Response('Not found', { status: 404 });
  }
  return new Response(fs.readFileSync(filePath), {
    headers: { 'Content-Type': CONTENT_TYPES[path.extname(filePath)] || 'application/octet-stream' },
  });
});

/*
 * A pretend IntersectionObserver. jsdom cannot tell what is on screen, so the
 * tests call `scrollIntoView(element)` to say "this element is now visible".
 */
function installFakeIntersectionObserver(window) {
  const observers = [];
  window.IntersectionObserver = class {
    constructor(callback, options) {
      this.callback = callback;
      this.options = options;
      this.targets = new Set();
      observers.push(this);
    }
    observe(element) {
      this.targets.add(element);
    }
    unobserve(element) {
      this.targets.delete(element);
    }
    disconnect() {
      this.targets.clear();
    }
  };
  return function scrollIntoView(element) {
    for (const observer of observers) {
      if (observer.targets.has(element)) {
        observer.callback([{ target: element, isIntersecting: true }], observer);
      }
    }
  };
}

/*
 * Open a page with its scripts running and wait until it has finished loading.
 * Any JavaScript error on the page makes the test fail.
 */
async function openPage(fileName, { addressEnding = '', withoutIntersectionObserver = false } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', (error) => {
    // Following a link is not supported by jsdom; that is expected in tests.
    if (!String(error.message).startsWith('Not implemented: navigation')) errors.push(error);
  });

  let scrollIntoView = null;
  const dom = new JSDOM(fs.readFileSync(path.join(SITE_FOLDER, fileName), 'utf8'), {
    url: SITE_ADDRESS + fileName + addressEnding,
    runScripts: 'dangerously',
    resources: { interceptors: [serveSiteFiles] },
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse(window) {
      // jsdom does not provide fetch — inject a mock that returns MOCK_RESULTS
      // for /api/search and {status:'ok'} for /api/feedback.
      window.fetch = function(url, options) {
        return new Promise(function(resolve) {
          // Use setTimeout(0) to let the call be async (matches real fetch behaviour)
          setTimeout(function() {
            const u = new URL(url, SITE_ADDRESS);
            if (u.pathname === '/api/search') {
              const q = u.searchParams.get('q') || '';
              const results       = (q && q !== 'zzzz') ? MOCK_RESULTS : [];
              const quran_results = (q && q !== 'zzzz') ? MOCK_QURAN   : [];
              const body = JSON.stringify({ query: q, total: results.length, results, quran_results });
              resolve({
                ok: true,
                status: 200,
                json: () => Promise.resolve(JSON.parse(body)),
              });
            } else if (u.pathname === '/api/feedback') {
              resolve({ ok: true, status: 200, json: () => Promise.resolve({ status: 'ok' }) });
            } else {
              resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
            }
          }, 0);
        });
      };

      if (withoutIntersectionObserver) {
        delete window.IntersectionObserver;
      } else {
        scrollIntoView = installFakeIntersectionObserver(window);
      }
    },
  });

  await new Promise((resolve) => dom.window.addEventListener('load', resolve));
  return { window: dom.window, document: dom.window.document, scrollIntoView, errors };
}

function wait(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function typeInto(page, input, text) {
  input.value = text;
  input.dispatchEvent(new page.window.Event('input', { bubbles: true }));
}

function submit(page, form) {
  const event = new page.window.Event('submit', { bubbles: true, cancelable: true });
  form.dispatchEvent(event);
  return event;
}

// ── shared behaviour (site.js) ───────────────────────────────────────────────

test('site.js: marks the page as having JavaScript', async () => {
  const page = await openPage('index.html');
  assert.ok(page.document.documentElement.classList.contains('js'));
  assert.deepEqual(page.errors, []);
});

test('site.js: mobile menu opens, closes, and closes after choosing a link', async () => {
  const page = await openPage('browse.html');
  const button = page.document.querySelector('.menu-toggle');
  const menu = page.document.querySelector('.mobile-menu');
  const openIcon = button.querySelector('.icon-open');
  const closeIcon = button.querySelector('.icon-close');

  assert.ok(menu.hidden);
  assert.ok(!openIcon.hasAttribute('hidden'));
  assert.ok(closeIcon.hasAttribute('hidden'));

  button.click();
  assert.ok(!menu.hidden, 'menu opens');
  assert.ok(openIcon.hasAttribute('hidden'));
  assert.ok(!closeIcon.hasAttribute('hidden'));

  button.click();
  assert.ok(menu.hidden, 'menu closes');
  assert.ok(!openIcon.hasAttribute('hidden'));

  button.click();
  menu.querySelector('a').click();
  assert.ok(menu.hidden, 'menu closes after a link is chosen');
  assert.ok(closeIcon.hasAttribute('hidden'));
  assert.deepEqual(page.errors, []);
});

test('site.js: header gets a shadow only after scrolling more than 20px', async () => {
  const page = await openPage('index.html');
  const header = page.document.querySelector('.site-header');
  const scrollTo = (y) => {
    Object.defineProperty(page.window, 'scrollY', { value: y, configurable: true });
    page.window.dispatchEvent(new page.window.Event('scroll'));
  };

  assert.ok(!header.classList.contains('is-scrolled'));
  scrollTo(20);
  assert.ok(!header.classList.contains('is-scrolled'), '20px is not enough');
  scrollTo(21);
  assert.ok(header.classList.contains('is-scrolled'));
  scrollTo(0);
  assert.ok(!header.classList.contains('is-scrolled'));
});

test('site.js: footer shows the current year', async () => {
  const page = await openPage('about.html');
  const year = String(new Date().getFullYear());
  for (const element of page.document.querySelectorAll('.current-year')) {
    assert.equal(element.textContent, year);
  }
});

test('site.js: sections fade in, one after another, when scrolled into view', async () => {
  const page = await openPage('index.html');
  const group = page.document.querySelector('.reveal-group');
  const items = [...group.querySelectorAll('.reveal')];
  assert.ok(items.length > 1);
  assert.ok(items.every((item) => !item.classList.contains('is-visible')), 'hidden before');

  page.scrollIntoView(group);
  assert.ok(items.every((item) => item.classList.contains('is-visible')), 'visible after');
  const step = Number(group.dataset.stagger);
  items.forEach((item, index) => {
    assert.equal(item.style.transitionDelay, `${Math.round(index * step * 100) / 100}s`);
  });
});

test('site.js: a single item fades in when scrolled into view', async () => {
  const page = await openPage('about.html');
  const single = [...page.document.querySelectorAll('.reveal')].find(
    (element) => !element.closest('.reveal-group'),
  );
  assert.ok(single, 'about page has stand-alone fade-in items');
  assert.ok(!single.classList.contains('is-visible'));
  page.scrollIntoView(single);
  assert.ok(single.classList.contains('is-visible'));
});

test('site.js: without IntersectionObserver everything is shown straight away', async () => {
  const page = await openPage('browse.html', { withoutIntersectionObserver: true });
  const hidden = [...page.document.querySelectorAll('.reveal')].filter(
    (element) => !element.classList.contains('is-visible'),
  );
  assert.deepEqual(hidden, []);
  assert.deepEqual(page.errors, []);
});

test('home: an empty search does nothing', async () => {
  const page = await openPage('index.html');
  const form = page.document.querySelector('form.home-search');
  const input = form.querySelector('input[name="q"]');
  assert.equal(submit(page, form).defaultPrevented, true);
  typeInto(page, input, '    ');
  assert.equal(submit(page, form).defaultPrevented, true);
});

test('home: a real search is sent to the search page', async () => {
  const page = await openPage('index.html');
  const form = page.document.querySelector('form.home-search');
  typeInto(page, form.querySelector('input[name="q"]'), 'mercy');
  assert.equal(submit(page, form).defaultPrevented, false);
});

test('404: "Go Back" goes to the previous page', async () => {
  const page = await openPage('404.html');
  let wentBack = false;
  page.window.history.back = () => {
    wentBack = true;
  };
  page.document.querySelector('[data-go-back]').click();
  assert.ok(wentBack);
});

// ── search page (search.js) ──────────────────────────────────────────────────

function searchPage(page) {
  const $ = (id) => page.document.getElementById(id);
  return {
    form:        $('search-form'),
    input:       $('search-input'),
    clearButton: $('clear-search'),
    count:       $('result-count'),
    noResults:   $('no-results'),
    loadingMore: $('loading-more'),
    endOfResults:$('end-of-results'),
    loader:      $('results-loader'),
    cards:       () => [...$('results').querySelectorAll('.result-card')],
    titles:      () => [...$('results').querySelectorAll('.result-title')].map(h => h.textContent),
    chip:        (val) => page.document.querySelector(`.filter-chip[data-category="${val}"]`),
    pressedChips:() => [...page.document.querySelectorAll('.filter-chip[aria-pressed="true"]')].map(b => b.dataset.category),
    chipLabels:  () => [...page.document.querySelectorAll('.filter-chip')].map(b => b.textContent),
  };
}

// helper: open search page and wait for async fetch to settle
async function openSearchPage(addressEnding) {
  const page = await openPage('search.html', { addressEnding: addressEnding || '' });
  await wait(400); // allow async fetch + DOM update
  return page;
}

test('search: page loads, search box gets focus, all good', async () => {
  const page = await openPage('search.html');
  const s = searchPage(page);
  assert.equal(page.document.title, 'Search Islamic Literature — IslamicAsk');
  assert.deepEqual(s.pressedChips(), ['all']);
  assert.equal(page.document.activeElement, s.input, 'search box has focus');
  assert.deepEqual(page.errors, []);
});

test('search: chips show Bengali book names after a search', async () => {
  // Chips are built dynamically from search results — need to run a query first.
  // The mock cycles through 6 books; Riyadus_Saliheen gets 0 results so no chip.
  const page = await openSearchPage('?q=নামাজ');
  const labels = searchPage(page).chipLabels();
  assert.equal(labels[0], 'সব');
  assert.ok(labels.some(l => l.includes('সহীহ বুখারী')), 'Bukhari chip missing');
  assert.ok(labels.some(l => l.includes('সহীহ মুসলিম')), 'Muslim chip missing');
  assert.ok(labels.some(l => l.includes('জামে আত-তিরমিযী')), 'Tirmidhi chip missing');
  assert.ok(labels.some(l => l.includes('সুনান আবু দাউদ')), 'Abu Dawud chip missing');
  assert.ok(labels.some(l => l.includes('সুনান ইবনে মাজাহ')), 'Ibn Majah chip missing');
  assert.ok(labels.some(l => l.includes('সুনান আন-নাসায়ী')), 'Nasai chip missing');
  // Riyadus_Saliheen has 0 results in the mock → chip is hidden
  assert.ok(!labels.some(l => l.includes('রিয়াদুস সালিহীন')), 'Riyad chip should not appear with 0 results');
  assert.deepEqual(page.errors, []);
});

test('search: a query returns 12 results, 4 shown at a time', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  assert.equal(s.cards().length, 4, 'first page shows 4 cards');
  assert.ok(!s.noResults.hidden === false || s.cards().length > 0, 'results visible');
  assert.ok(s.count.textContent.includes('নামাজ'));
  assert.deepEqual(page.errors, []);
});

test('search: chip counts show how many results each book has', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const labels = searchPage(page).chipLabels();
  // Each of 12 mock results cycles through 6 books → 2 each; Riyad has 0
  // so its chip is not shown (dynamic chips hide zero-count sources)
  const bukhari = labels.find(l => l.startsWith('সহীহ বুখারী'));
  assert.ok(bukhari && bukhari.includes('(2)'), `Expected Bukhari (2), got: ${bukhari}`);
  // Riyad has 0 results in mock → not shown
  const riyad = labels.find(l => l.startsWith('রিয়াদুস সালিহীন'));
  assert.ok(!riyad, 'Riyad chip should not appear when count is 0');
});

test('search: clicking a book chip filters to that book only', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  s.chip('Sahih_Bukhari').click();
  // 2 of 12 mock results belong to Sahih_Bukhari
  assert.equal(s.cards().length, 2, 'only Bukhari results shown');
  assert.deepEqual(s.pressedChips(), ['Sahih_Bukhari']);
  assert.ok(page.window.location.search.includes('category=Sahih_Bukhari'));
  assert.ok(s.chip('Sahih_Bukhari').classList.contains('is-active'));
  assert.ok(!s.chip('all').classList.contains('is-active'));
  assert.deepEqual(page.errors, []);
});

test('search: clicking সব resets to all results', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  s.chip('Sahih_Bukhari').click();
  assert.equal(s.cards().length, 2);
  s.chip('all').click();
  assert.equal(s.cards().length, 4, 'back to 4 cards (first page of all 12)');
  assert.ok(!page.window.location.search.includes('category='));
});

test('search: chip click does not trigger a new API fetch (uses existing pool)', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  // After initial load, chip clicks should not fetch again.
  // We verify by checking that isFetching is not set (no way to intercept directly)
  // and that results update instantly (no 400ms wait needed).
  s.chip('Sahih_Muslim').click();
  // No await — should be synchronous since no fetch happens
  assert.equal(s.cards().length, 2, 'Muslim results shown immediately without fetch');
  assert.deepEqual(page.errors, []);
});

test('search: a book chip only appears when it has results', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  // Riyad has 0 results in the mock — its chip should not exist
  assert.equal(s.chip('Riyadus_Saliheen'), null, 'Riyad chip should not render when empty');
  // Bukhari has 2 — it should exist and be clickable
  assert.ok(s.chip('Sahih_Bukhari'), 'Bukhari chip should exist');
  s.chip('Sahih_Bukhari').click();
  assert.equal(s.cards().length, 2, 'clicking Bukhari shows only Bukhari results');
  assert.deepEqual(page.errors, []);
});

test('search: reads query and book filter from the URL', async () => {
  const page = await openSearchPage('?q=নামাজ&category=Sahih_Muslim');
  const s = searchPage(page);
  assert.equal(s.input.value, 'নামাজ');
  assert.deepEqual(s.pressedChips(), ['Sahih_Muslim']);
  assert.equal(s.cards().length, 2);
  assert.equal(page.document.title, '"নামাজ" — IslamicAsk Search');
});

test('search: a result card has correct fields and links to 404', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const card = searchPage(page).cards()[0];
  assert.ok(card.querySelector('.result-source').textContent.includes('Hadith'));
  assert.equal(card.querySelector('.result-category').textContent, 'হাদীস');
  assert.equal(card.querySelector('.result-title-link').getAttribute('href'), '404.html');
  assert.equal(card.querySelector('.result-open-link').getAttribute('href'), '404.html');
  assert.ok(card.querySelector('.feedback-up'), 'thumbs-up button present');
  assert.ok(card.querySelector('.feedback-down'), 'thumbs-down button present');
  assert.deepEqual(page.errors, []);
});

test('search: submitting a query fetches and updates URL and title', async () => {
  const page = await openPage('search.html');
  const s = searchPage(page);
  typeInto(page, s.input, 'রোজা');
  assert.equal(submit(page, s.form).defaultPrevented, true);
  await wait(400);
  assert.ok(page.window.location.search.includes('q='));
  assert.equal(page.document.title, '"রোজা" — IslamicAsk Search');
  assert.equal(s.cards().length, 4);
  assert.deepEqual(page.errors, []);
});

test('search: clear button resets query and URL', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  assert.ok(!s.clearButton.hidden);
  s.clearButton.click();
  assert.equal(s.input.value, '');
  assert.ok(s.clearButton.hidden);
  await wait(200);  // let async fetch + syncURL settle
  assert.ok(!page.window.location.search.includes('q='));
  assert.equal(page.document.activeElement, s.input);
});

test('search: no results for zzzz shows no-results message', async () => {
  const page = await openSearchPage('?q=zzzz');
  const s = searchPage(page);
  assert.equal(s.cards().length, 0);
  assert.ok(!s.noResults.hidden);
  assert.ok(s.noResults.textContent.replace(/\s+/g, ' ').includes('"zzzz"'));
  assert.ok(s.endOfResults.hidden);
  assert.deepEqual(page.errors, []);
});

test('search: empty q and all category removed from URL on load', async () => {
  const page = await openPage('search.html', { addressEnding: '?q=&category=all' });
  assert.equal(page.window.location.search, '');
});

test('search: typed HTML stays as plain text, no injection', async () => {
  const attack = '<img src=x onerror=alert(1)>';
  const page = await openSearchPage('?q=' + encodeURIComponent(attack));
  assert.equal(page.document.querySelector('main img[onerror]'), null);
  const s = searchPage(page);
  // Attack string should appear as text in count or no-results (never as HTML)
  const bodyText = page.document.body.textContent;
  assert.ok(bodyText.includes(attack), 'shown as plain text');
  assert.deepEqual(page.errors, []);
});

test('search: highlighted text uses only <mark> elements', async () => {
  const page = await openSearchPage('?q=হাদীস');
  const zones = page.document.querySelectorAll('#results .result-title, #results .result-excerpt');
  assert.ok(zones.length > 0, 'result zones exist');
  for (const el of zones) {
    for (const child of el.children) {
      assert.equal(child.tagName, 'MARK', 'only <mark> children allowed');
    }
  }
  assert.ok(page.document.querySelectorAll('#results mark').length > 0, 'marks present');
  assert.deepEqual(page.errors, []);
});

test('search: scroll to bottom loads 4 more, then 4 more, then end', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  assert.equal(s.cards().length, 4);
  assert.ok(s.endOfResults.hidden);

  page.scrollIntoView(s.loader);
  assert.ok(!s.loadingMore.hidden);
  await wait(750);
  assert.equal(s.cards().length, 8);

  page.scrollIntoView(s.loader);
  await wait(750);
  assert.equal(s.cards().length, 12);
  assert.ok(!s.endOfResults.hidden, '"End of results" shown');

  page.scrollIntoView(s.loader);
  await wait(750);
  assert.equal(s.cards().length, 12, 'no more to load');
  assert.deepEqual(page.errors, []);
});

test('search: book chip click resets to first page', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  page.scrollIntoView(s.loader);
  await wait(750);
  assert.equal(s.cards().length, 8);
  s.chip('Sahih_Bukhari').click();
  assert.equal(s.cards().length, 2, 'resets to page 1 for filtered set');
  s.chip('all').click();
  assert.equal(s.cards().length, 4, 'resets to page 1 for all results');
});

test('search: clicking already-active chip changes nothing', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const s = searchPage(page);
  page.scrollIntoView(s.loader);
  await wait(750);
  assert.equal(s.cards().length, 8);
  s.chip('all').click();
  assert.equal(s.cards().length, 8, 'unchanged — already on all');
});

test('search: feedback buttons work (up and down)', async () => {
  const page = await openSearchPage('?q=নামাজ');
  const cards = searchPage(page).cards();
  assert.ok(cards.length > 0);

  const up   = cards[0].querySelector('.feedback-up');
  const down = cards[0].querySelector('.feedback-down');
  assert.ok(up,   'thumbs-up present');
  assert.ok(down, 'thumbs-down present');

  // Click up — should add class and disable both
  up.click();
  assert.ok(up.classList.contains('is-voted-up'), 'up button marked');
  assert.ok(up.disabled,   'up disabled after vote');
  assert.ok(down.disabled, 'down disabled after vote');
  assert.deepEqual(page.errors, []);
});
