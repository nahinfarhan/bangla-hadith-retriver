/*
 * Checks on the HTML files themselves (no JavaScript is run here).
 *
 * Run from the project folder with:
 *   node --test "html_claude/tests/*_test.js"
 *
 * These tests prove that:
 *   - every link and file reference points at something that exists,
 *   - the logo is local and the photos use the agreed addresses,
 *   - there is no tracking, advertising or SEO code,
 *   - every piece of text from the original site is on the right page.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import jsdom from 'jsdom';

const { JSDOM } = jsdom;

const SITE_FOLDER = path.join(import.meta.dirname, '..');
const ORIGINAL_CONTENT = path.join(SITE_FOLDER, '..', 'src', 'content', 'pages');

const PAGES = ['index.html', 'browse.html', 'search.html', 'about.html', '404.html'];

const PAGE_TITLES = {
  'index.html': 'IslamicAsk — Explore Islamic Literature',
  'browse.html': 'Browse Islamic Literature — IslamicAsk',
  'search.html': 'Search Islamic Literature — IslamicAsk',
  'about.html': 'About — IslamicAsk',
  '404.html': 'IslamicAsk — Explore Islamic Literature',
};

// The only addresses outside this folder that the site may use.
const GOOGLE_FONTS =
  'https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600;700&family=Inter:wght@400;500;600&display=swap';
// search.html adds Bengali/Arabic font fallbacks — extended Google Fonts URL
const GOOGLE_FONTS_BN =
  'https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600;700&family=Inter:wght@400;500;600&family=Noto+Serif+Bengali:wght@400;600&family=Hind+Siliguri:wght@400;500;600&display=swap';
const PHOTOS = {
  hero: 'https://img1.wsimg.com/isteam/getty/2188679017',
  manuscript: 'https://img1.wsimg.com/isteam/getty/2272547773',
  library: 'https://img1.wsimg.com/isteam/getty/1460007248',
  quran: 'https://img1.wsimg.com/isteam/getty/2215336378',
};
const ALLOWED_EXTERNAL = [GOOGLE_FONTS, GOOGLE_FONTS_BN, ...Object.values(PHOTOS)];

function readSiteFile(relativePath) {
  return fs.readFileSync(path.join(SITE_FOLDER, relativePath), 'utf8');
}

function openPage(fileName) {
  return new JSDOM(readSiteFile(fileName)).window.document;
}

function readOriginal(name) {
  return JSON.parse(fs.readFileSync(path.join(ORIGINAL_CONTENT, name + '.json'), 'utf8'));
}

// Collapse runs of spaces/new lines so text can be compared reliably.
function normalise(text) {
  return text.replace(/\s+/g, ' ').trim();
}

// Collect every text value from a content file, skipping the keys listed.
function collectTexts(value, skipKeys, found = []) {
  if (typeof value === 'string') {
    found.push(value);
  } else if (Array.isArray(value)) {
    value.forEach((item) => collectTexts(item, skipKeys, found));
  } else if (value && typeof value === 'object') {
    for (const [key, child] of Object.entries(value)) {
      if (!skipKeys.includes(key)) collectTexts(child, skipKeys, found);
    }
  }
  return found;
}

function isExternal(address) {
  return /^(https?:)?\/\//i.test(address);
}

// ── every page: structure ────────────────────────────────────────────────────

for (const page of PAGES) {
  test(`${page}: has the right tab title`, () => {
    assert.equal(openPage(page).title, PAGE_TITLES[page]);
  });

  test(`${page}: header has the logo and the four main links in order`, () => {
    const doc = openPage(page);
    const logo = doc.querySelector('header .logo-link img');
    assert.equal(logo.getAttribute('src'), 'images/logo.png');
    assert.equal(logo.getAttribute('alt'), 'IslamicAsk');
    assert.equal(doc.querySelector('header .logo-link').getAttribute('href'), 'index.html');

    const expected = [
      ['Home', 'index.html'],
      ['Browse', 'browse.html'],
      ['Search', 'search.html'],
      ['About', 'about.html'],
    ];
    for (const selector of ['.main-nav a', '.mobile-menu a']) {
      const links = [...doc.querySelectorAll(selector)].map((a) => [
        a.textContent.trim(),
        a.getAttribute('href'),
      ]);
      assert.deepEqual(links, expected, selector);
    }
    assert.equal(doc.querySelector('.header-search-link').getAttribute('href'), 'search.html');
    assert.ok(doc.querySelector('.mobile-menu').hasAttribute('hidden'), 'mobile menu starts closed');
  });

  test(`${page}: highlights the current page in the menus`, () => {
    const doc = openPage(page);
    const expected = {
      'index.html': 'Home',
      'browse.html': 'Browse',
      'search.html': 'Search',
      'about.html': 'About',
      '404.html': null,
    }[page];
    for (const selector of ['.main-nav a.is-active', '.mobile-menu a.is-active']) {
      const active = [...doc.querySelectorAll(selector)].map((a) => a.textContent.trim());
      assert.deepEqual(active, expected ? [expected] : [], selector);
    }
  });

  test(`${page}: footer has the logo, links, year and legal links`, () => {
    const doc = openPage(page);
    const footer = doc.querySelector('footer');
    assert.equal(footer.querySelector('img').getAttribute('src'), 'images/logo.png');
    const links = [...footer.querySelectorAll('a')].map((a) => [
      a.textContent.trim(),
      a.getAttribute('href'),
    ]);
    assert.deepEqual(links, [
      ['', 'index.html'],
      ['Home', 'index.html'],
      ['Browse', 'browse.html'],
      ['Search', 'search.html'],
      ['About IslamicAsk', 'about.html'],
      ['Quran', 'browse.html#quran'],
      ['Hadith', 'browse.html#hadith'],
      ['Privacy', '404.html'],
      ['Terms', '404.html'],
    ]);
    const footerText = normalise(footer.textContent);
    assert.ok(footerText.includes('islamicask.org'));
    assert.ok(footerText.includes('IslamicAsk. All rights reserved.'));
    assert.ok(footer.querySelector('.current-year'), 'year placeholder exists');
  });

  test(`${page}: every local link and file exists`, () => {
    const doc = openPage(page);
    const references = [
      ...[...doc.querySelectorAll('a[href]')].map((el) => el.getAttribute('href')),
      ...[...doc.querySelectorAll('[src]')].map((el) => el.getAttribute('src')),
      ...[...doc.querySelectorAll('link[href]')].map((el) => el.getAttribute('href')),
      ...[...doc.querySelectorAll('form[action]')].map((el) => el.getAttribute('action')),
    ];
    for (const reference of references) {
      if (isExternal(reference)) continue;
      const [filePart, fragment] = reference.split('#');
      const fileName = filePart.split('?')[0] || page;
      assert.ok(fs.existsSync(path.join(SITE_FOLDER, fileName)), `${reference} should exist`);
      if (fragment) {
        const target = openPage(fileName).getElementById(fragment);
        assert.ok(target, `${reference} should point at an element with id "${fragment}"`);
      }
    }
  });

  test(`${page}: uses no outside addresses except Google Fonts and the photos`, () => {
    const doc = openPage(page);
    const addresses = [...doc.querySelectorAll('[src], [href], [action]')].map(
      (el) => el.getAttribute('src') || el.getAttribute('href') || el.getAttribute('action'),
    );
    for (const address of addresses.filter(isExternal)) {
      assert.ok(ALLOWED_EXTERNAL.includes(address), `unexpected outside address: ${address}`);
    }
    // Compared directly: jsdom's selector engine cannot match this address in a CSS selector.
    const stylesheets = [...doc.querySelectorAll('link[rel="stylesheet"]')].map((link) => link.getAttribute('href'));
    const expectedFont = page === 'search.html' ? GOOGLE_FONTS_BN : GOOGLE_FONTS;
    assert.ok(stylesheets.includes(expectedFont), 'loads Google Fonts');
  });

  test(`${page}: loads only local scripts, with no inline code or styles`, () => {
    const doc = openPage(page);
    const scripts = [...doc.querySelectorAll('script')];
    for (const script of scripts) {
      assert.ok(script.hasAttribute('src'), 'no inline <script> blocks');
      assert.ok(!isExternal(script.getAttribute('src')), 'no outside scripts');
    }
    const expected =
      page === 'search.html'
        ? ['js/site.js', 'js/search-logic.js', 'js/search.js']
        : ['js/site.js'];
    assert.deepEqual(scripts.map((s) => s.getAttribute('src')), expected);
    assert.equal(doc.head.querySelector('script').getAttribute('src'), 'js/site.js');

    for (const element of doc.querySelectorAll('*')) {
      assert.ok(!element.hasAttribute('style'), `no style="" on <${element.tagName.toLowerCase()}>`);
      for (const attribute of element.getAttributeNames()) {
        assert.ok(!attribute.startsWith('on'), `no ${attribute}="" handlers`);
      }
    }
  });

  test(`${page}: has the security policy`, () => {
    const doc = openPage(page);
    const policy = doc
      .querySelector('meta[http-equiv="Content-Security-Policy"]')
      .getAttribute('content');
    // search.html uses connect-src 'self' (needs /api/search); others keep 'none'
    const connectSrc = page === 'search.html' ? "connect-src 'self'" : "connect-src 'none'";
    assert.equal(
      policy,
      "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; " +
        "font-src https://fonts.gstatic.com; img-src 'self' https://img1.wsimg.com; " +
        connectSrc + "; object-src 'none'; base-uri 'none'; form-action 'self'",
    );
  });

  test(`${page}: has no tracking, advertising or SEO tags`, () => {
    const doc = openPage(page);
    assert.equal(doc.querySelector('meta[name="description"]'), null);
    assert.equal(doc.querySelector('meta[name="robots"]'), null);
    assert.equal(doc.querySelector('meta[name^="twitter:"]'), null);
    assert.equal(doc.querySelector('meta[property^="og:"]'), null);
    assert.equal(doc.querySelector('script[type="application/ld+json"]'), null);
    assert.equal(doc.querySelector('link[rel="canonical"]'), null);
    assert.equal(doc.querySelector('iframe'), null);
  });
}

// ── whole folder ─────────────────────────────────────────────────────────────

test('no file in the site mentions tracking or advertising code', () => {
  const banned = [
    'signals/js',
    '_signalsDataLayer',
    'scc-c2',
    'googlesyndication',
    'adsbygoogle',
    'googletagmanager',
    'gtag(',
    'cookie',
  ];
  const files = [...PAGES, 'css/styles.css', 'js/site.js', 'js/search.js', 'js/search-logic.js', 'js/search-data.js'];
  for (const file of files) {
    const text = readSiteFile(file).toLowerCase();
    for (const word of banned) {
      assert.ok(!text.includes(word.toLowerCase()), `${file} mentions "${word}"`);
    }
  }
});

test('no SEO files are included', () => {
  for (const file of ['robots.txt', 'sitemap.xml', 'llms.txt', 'ads.txt']) {
    assert.ok(!fs.existsSync(path.join(SITE_FOLDER, file)), `${file} should not exist`);
  }
});

test('the logo is a real PNG file stored in the folder', () => {
  const bytes = fs.readFileSync(path.join(SITE_FOLDER, 'images', 'logo.png'));
  assert.deepEqual([...bytes.subarray(0, 4)], [0x89, 0x50, 0x4e, 0x47]);
});

test('the favicon is the same file the original site uses', () => {
  const copy = fs.readFileSync(path.join(SITE_FOLDER, 'favicon.ico'));
  const original = fs.readFileSync(path.join(SITE_FOLDER, '..', 'public', 'favicon.ico'));
  assert.ok(copy.equals(original));
});

// ── home page ────────────────────────────────────────────────────────────────

test('home: shows all the original text', () => {
  const doc = openPage('index.html');
  const pageText = normalise(doc.body.textContent);
  const texts = collectTexts(readOriginal('home'), ['id', 'color', 'buttonHref', 'searchPlaceholder']);
  for (const text of texts) {
    assert.ok(pageText.includes(normalise(text)), `missing text: ${text}`);
  }
});

test('home: the four photos use the agreed addresses', () => {
  const doc = openPage('index.html');
  const photo = (name) => doc.querySelector(`img[data-photo="${name}"]`);
  assert.equal(photo('hero').getAttribute('src'), PHOTOS.hero);
  assert.equal(photo('hero').getAttribute('alt'), '');
  assert.equal(photo('manuscript').getAttribute('src'), PHOTOS.manuscript);
  assert.equal(photo('manuscript').getAttribute('alt'), 'Ancient Islamic manuscript');
  assert.equal(photo('library').getAttribute('src'), PHOTOS.library);
  assert.equal(photo('library').getAttribute('alt'), 'Ancient Islamic library');
  assert.equal(photo('quran').getAttribute('src'), PHOTOS.quran);
  assert.equal(photo('quran').getAttribute('alt'), '');
});

test('home: search box sends the search to the search page', () => {
  const doc = openPage('index.html');
  const form = doc.querySelector('form.home-search');
  assert.equal(form.getAttribute('action'), 'search.html');
  assert.equal(form.getAttribute('method'), 'get');
  const input = form.querySelector('input[name="q"]');
  assert.equal(input.getAttribute('placeholder'), readOriginal('home').hero.searchPlaceholder);
  assert.equal(input.getAttribute('aria-label'), 'Search Islamic literature');
});

test('home: each category card links to its section on the browse page', () => {
  const doc = openPage('index.html');
  const cards = [...doc.querySelectorAll('.category-card')];
  const expected = readOriginal('home').categories.items.map(
    (item) => 'browse.html#' + item.title.toLowerCase(),
  );
  assert.deepEqual(cards.map((card) => card.getAttribute('href')), expected);
});

test('home: "Explore this work" and "Start Exploring" go to the browse page', () => {
  const doc = openPage('index.html');
  const links = [...doc.querySelectorAll('a')].filter((a) =>
    ['Explore this work', 'Start Exploring'].includes(a.textContent.trim()),
  );
  assert.equal(links.length, 3);
  for (const link of links) assert.equal(link.getAttribute('href'), 'browse.html');
});

// ── browse page ──────────────────────────────────────────────────────────────

test('browse: shows all the original text', () => {
  const doc = openPage('browse.html');
  const pageText = normalise(doc.body.textContent);
  for (const text of collectTexts(readOriginal('browse'), ['id', 'color'])) {
    assert.ok(pageText.includes(normalise(text)), `missing text: ${text}`);
  }
});

test('browse: each tradition has its own section and two links to its search', () => {
  const doc = openPage('browse.html');
  for (const category of readOriginal('browse').categories) {
    const section = doc.getElementById(category.id);
    assert.ok(section, `section #${category.id}`);
    const links = [...section.querySelectorAll('a')].map((a) => [
      normalise(a.textContent),
      a.getAttribute('href'),
    ]);
    assert.deepEqual(links, [
      [`Explore ${category.title}`, `search.html?category=${category.id}`],
      [`View all ${category.title} works →`, `search.html?category=${category.id}`],
    ]);
  }
});

test('browse: the search links go to the search page', () => {
  const doc = openPage('browse.html');
  const main = doc.querySelector('main');
  const plainSearchLinks = [...main.querySelectorAll('a[href="search.html"]')].map((a) =>
    normalise(a.textContent),
  );
  assert.deepEqual(plainSearchLinks, ['Search across all traditions', 'Go to Search']);
});

// ── about page ───────────────────────────────────────────────────────────────

test('about: shows all the original text', () => {
  const doc = openPage('about.html');
  const pageText = normalise(doc.body.textContent);
  for (const text of collectTexts(readOriginal('about'), ['id', 'color'])) {
    assert.ok(pageText.includes(normalise(text)), `missing text: ${text}`);
  }
  for (const heading of [
    'Fourteen centuries of scholarship, open to everyone.',
    'What each tradition covers',
    'Four ways to explore the collection',
  ]) {
    assert.ok(pageText.includes(heading), `missing heading: ${heading}`);
  }
});

test('about: the two buttons go to search and browse', () => {
  const doc = openPage('about.html');
  const main = doc.querySelector('main');
  assert.equal(
    [...main.querySelectorAll('a')].find((a) => a.textContent.includes('Search the library')).getAttribute('href'),
    'search.html',
  );
  assert.equal(
    [...main.querySelectorAll('a')].find((a) => a.textContent.includes('Browse traditions')).getAttribute('href'),
    'browse.html',
  );
});

// ── search page ──────────────────────────────────────────────────────────────

test('search: the search data is exactly the original search.json', () => {
  const sandbox = vm.createContext({});
  vm.runInContext(readSiteFile('js/search-data.js'), sandbox);
  const original = readOriginal('search');
  const filters = JSON.parse(JSON.stringify(vm.runInContext('SEARCH_FILTERS', sandbox)));
  const results = JSON.parse(JSON.stringify(vm.runInContext('SEARCH_RESULTS', sandbox)));
  assert.deepEqual(filters, original.filters);
  assert.deepEqual(results, original.results);
});

test('search: has the search box, filters area, results area and card template', () => {
  const doc = openPage('search.html');
  assert.equal(doc.querySelector('h1').textContent.trim(), 'Search Islamic Literature — IslamicAsk');
  const input = doc.getElementById('search-input');
  assert.equal(input.getAttribute('placeholder'), 'Search the Quran, Hadith, Tafsir, and more…');
  assert.equal(input.getAttribute('aria-label'), 'Search Islamic literature');
  assert.ok(doc.getElementById('clear-search').hasAttribute('hidden'));
  assert.equal(doc.getElementById('filter-chips').getAttribute('aria-label'), 'Filter by tradition');
  assert.ok(doc.getElementById('results'));
  assert.ok(doc.getElementById('no-results').hasAttribute('hidden'));
  assert.ok(doc.getElementById('loading-more').hasAttribute('hidden'));
  assert.ok(doc.getElementById('end-of-results').hasAttribute('hidden'));
  assert.ok(doc.getElementById('result-card-template'));
});

// ── 404 page ─────────────────────────────────────────────────────────────────

test('404: shows the message and the two buttons', () => {
  const doc = openPage('404.html');
  const text = normalise(doc.querySelector('main').textContent);
  assert.ok(text.includes('404'));
  assert.ok(text.includes('Page Not Found'));
  assert.ok(text.includes("Sorry, the page you're looking for doesn't exist or has been moved."));
  const home = [...doc.querySelectorAll('main a')].find((a) => a.textContent.includes('Go Home'));
  assert.equal(home.getAttribute('href'), 'index.html');
  const back = doc.querySelector('main button[data-go-back]');
  assert.ok(back.textContent.includes('Go Back'));
});
