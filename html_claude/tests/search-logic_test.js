/*
 * Unit tests for js/search-logic.js
 *
 * Run from the project folder with:
 *   node --test "html_claude/tests/*_test.js"
 *
 * The expected results below were worked out from the ORIGINAL React search
 * page (src/pages/search.tsx), so these tests prove the new search behaves
 * exactly the same way.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const SITE_FOLDER = path.join(import.meta.dirname, '..');

// Load the two browser scripts into a sandbox, the same way <script> tags
// would load them in a browser, and return the sandbox.
function loadSearchScripts() {
  const sandbox = vm.createContext({ URLSearchParams: URLSearchParams });
  for (const file of ['js/search-data.js', 'js/search-logic.js']) {
    const code = fs.readFileSync(path.join(SITE_FOLDER, file), 'utf8');
    vm.runInContext(code, sandbox, { filename: file });
  }
  return sandbox;
}

// Values created inside the sandbox belong to a different "realm", so we
// turn them into plain values before comparing them.
function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

const sandbox = loadSearchScripts();
const RESULTS = vm.runInContext('SEARCH_RESULTS', sandbox);
const PAGE_SIZE = vm.runInContext('PAGE_SIZE', sandbox);
const {
  filterResults,
  buildCountLabel,
  buildPageTitle,
  splitForHighlight,
  readSearchAddress,
  buildSearchAddress,
  capitalise,
  resultLink,
  countByTradition,
  buildChipLabel,
} = sandbox;

function ids(list) {
  return plain(list).map((result) => result.id);
}

const ALL_IDS = [
  'r-001', 'r-002', 'r-003', 'r-004', 'r-005', 'r-006',
  'r-007', 'r-008', 'r-009', 'r-010', 'r-011', 'r-012',
];

// ── filterResults ────────────────────────────────────────────────────────────

test('filterResults: empty search and "all" returns every result in order', () => {
  assert.deepEqual(ids(filterResults(RESULTS, '', 'all')), ALL_IDS);
});

test('filterResults: category on its own keeps only that category', () => {
  assert.deepEqual(ids(filterResults(RESULTS, '', 'hadith')), ['r-002', 'r-008']);
});

test('filterResults: matches the title', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'incoherence', 'all')), ['r-006']);
});

test('filterResults: matches the excerpt', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'cave of thawr', 'all')), ['r-011']);
});

test('filterResults: matches the author', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'safi-ur-rahman', 'all')), ['r-011']);
  assert.deepEqual(ids(filterResults(RESULTS, 'revelation', 'all')), ['r-001', 'r-007']);
});

test('filterResults: matches the source', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'al-raheeq', 'all')), ['r-011']);
  assert.deepEqual(ids(filterResults(RESULTS, 'surah 2', 'all')), ['r-003', 'r-007']);
});

test('filterResults: ignores upper/lower case and surrounding spaces', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'MERCY', 'all')), ['r-008']);
  assert.deepEqual(ids(filterResults(RESULTS, '  MeRcY  ', 'all')), ['r-008']);
});

test('filterResults: search and category together', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'ghazali', 'kalam')), ['r-006', 'r-009']);
  assert.deepEqual(ids(filterResults(RESULTS, 'ghazali', 'quran')), []);
});

test('filterResults: no match gives an empty list', () => {
  assert.deepEqual(ids(filterResults(RESULTS, 'zzzz', 'all')), []);
});

test('filterResults: unknown or empty category gives an empty list (same as the original)', () => {
  assert.deepEqual(ids(filterResults(RESULTS, '', 'unknown')), []);
  assert.deepEqual(ids(filterResults(RESULTS, '', '')), []);
});

test('filterResults: does not change the list it is given', () => {
  const before = JSON.stringify(RESULTS);
  filterResults(RESULTS, 'mercy', 'hadith');
  assert.equal(JSON.stringify(RESULTS), before);
});

// ── buildCountLabel ──────────────────────────────────────────────────────────

test('buildCountLabel: no search, all categories', () => {
  assert.equal(buildCountLabel('', 'all', 12), 'Showing 12 texts');
});

test('buildCountLabel: no search, one category', () => {
  assert.equal(buildCountLabel('', 'hadith', 2), 'Showing all 2 hadith texts');
});

test('buildCountLabel: search with exactly one result uses "result"', () => {
  assert.equal(buildCountLabel('mercy', 'all', 1), '1 result for "mercy"');
});

test('buildCountLabel: search with several or zero results uses "results"', () => {
  assert.equal(buildCountLabel('prophet', 'all', 3), '3 results for "prophet"');
  assert.equal(buildCountLabel('zzzz', 'all', 0), '0 results for "zzzz"');
});

test('buildCountLabel: search inside a category names the category', () => {
  assert.equal(buildCountLabel('ghazali', 'kalam', 2), '2 results for "ghazali" in kalam');
});

// ── buildPageTitle ───────────────────────────────────────────────────────────

test('buildPageTitle: without a search', () => {
  assert.equal(buildPageTitle(''), 'Search Islamic Literature — IslamicAsk');
});

test('buildPageTitle: with a search', () => {
  assert.equal(buildPageTitle('mercy'), '"mercy" — IslamicAsk Search');
});

// ── splitForHighlight ────────────────────────────────────────────────────────

test('splitForHighlight: empty or blank search returns the text unchanged', () => {
  assert.deepEqual(plain(splitForHighlight('Hadith on Mercy', '')), [
    { text: 'Hadith on Mercy', isMatch: false },
  ]);
  assert.deepEqual(plain(splitForHighlight('Hadith on Mercy', '   ')), [
    { text: 'Hadith on Mercy', isMatch: false },
  ]);
});

test('splitForHighlight: marks the match and keeps the original letter case', () => {
  assert.deepEqual(plain(splitForHighlight('Hadith on Mercy — Sahih Muslim', 'mercy')), [
    { text: 'Hadith on ', isMatch: false },
    { text: 'Mercy', isMatch: true },
    { text: ' — Sahih Muslim', isMatch: false },
  ]);
});

test('splitForHighlight: marks every match', () => {
  assert.deepEqual(plain(splitForHighlight('the Entirely Merciful, the Especially Merciful', 'merciful')), [
    { text: 'the Entirely ', isMatch: false },
    { text: 'Merciful', isMatch: true },
    { text: ', the Especially ', isMatch: false },
    { text: 'Merciful', isMatch: true },
  ]);
});

test('splitForHighlight: no match returns the text unchanged', () => {
  assert.deepEqual(plain(splitForHighlight('Surah Al-Fatiha', 'zzzz')), [
    { text: 'Surah Al-Fatiha', isMatch: false },
  ]);
});

test('splitForHighlight: special characters are matched literally and never throw', () => {
  assert.deepEqual(plain(splitForHighlight('a.*b and axxb', '.*')), [
    { text: 'a', isMatch: false },
    { text: '.*', isMatch: true },
    { text: 'b and axxb', isMatch: false },
  ]);
  for (const query of ['(', '[', '*', '?', '\\', '$', '^', '|', ')']) {
    assert.doesNotThrow(() => splitForHighlight('Surah 2:255 (Ayat al-Kursi)', query));
  }
  assert.deepEqual(plain(splitForHighlight('Surah 2:255 (Ayat al-Kursi)', '(')), [
    { text: 'Surah 2:255 ', isMatch: false },
    { text: '(', isMatch: true },
    { text: 'Ayat al-Kursi)', isMatch: false },
  ]);
});

test('splitForHighlight: HTML in the text or search stays as plain text', () => {
  assert.deepEqual(plain(splitForHighlight('a <b>bold</b> word', '<b>')), [
    { text: 'a ', isMatch: false },
    { text: '<b>', isMatch: true },
    { text: 'bold</b> word', isMatch: false },
  ]);
});

// ── readSearchAddress / buildSearchAddress ───────────────────────────────────

test('readSearchAddress: nothing in the address means no search and "all"', () => {
  assert.deepEqual(plain(readSearchAddress('')), { query: '', category: 'all' });
});

test('readSearchAddress: reads the search and the category', () => {
  assert.deepEqual(plain(readSearchAddress('?q=mercy&category=hadith')), {
    query: 'mercy',
    category: 'hadith',
  });
});

test('readSearchAddress: decodes spaces and special characters', () => {
  assert.equal(readSearchAddress('?q=two+words').query, 'two words');
  assert.equal(readSearchAddress('?q=%3Cscript%3E').query, '<script>');
});

test('readSearchAddress: keeps spaces and an empty category as written (same as the original)', () => {
  assert.equal(readSearchAddress('?q=%20mercy%20').query, ' mercy ');
  assert.equal(readSearchAddress('?category=').category, '');
});

test('buildSearchAddress: leaves out empty values', () => {
  assert.equal(buildSearchAddress('', 'all'), 'search.html');
  assert.equal(buildSearchAddress('mercy', 'all'), 'search.html?q=mercy');
  assert.equal(buildSearchAddress('', 'fiqh'), 'search.html?category=fiqh');
});

test('buildSearchAddress: encodes special characters', () => {
  assert.equal(
    buildSearchAddress('two words & more', 'hadith'),
    'search.html?q=two+words+%26+more&category=hadith',
  );
});

// ── small helpers ────────────────────────────────────────────────────────────

test('capitalise: makes the first letter upper case', () => {
  assert.equal(capitalise('quran'), 'Quran');
  assert.equal(capitalise('seerah'), 'Seerah');
});

test('resultLink: every result opens the "page not found" page, like the original', () => {
  for (const result of RESULTS) {
    assert.equal(resultLink(result), '404.html');
  }
});

test('PAGE_SIZE: results are shown four at a time', () => {
  assert.equal(PAGE_SIZE, 4);
});

// ── countByTradition / buildChipLabel ────────────────────────────────────────

const NO_MATCHES = { quran: 0, hadith: 0, tafsir: 0, fiqh: 0, seerah: 0, kalam: 0 };

test('countByTradition: with no search every tradition counts all its texts', () => {
  assert.deepEqual(plain(countByTradition(RESULTS, '')), {
    quran: 2, hadith: 2, tafsir: 2, fiqh: 2, seerah: 2, kalam: 2,
  });
});

test('countByTradition: counts only the texts that match the search', () => {
  assert.deepEqual(plain(countByTradition(RESULTS, 'ghazali')), { ...NO_MATCHES, kalam: 2 });
  assert.deepEqual(plain(countByTradition(RESULTS, 'prophet')), { ...NO_MATCHES, hadith: 1, seerah: 2 });
});

test('countByTradition: ignores upper/lower case and surrounding spaces', () => {
  assert.deepEqual(plain(countByTradition(RESULTS, '  PROPHET  ')), { ...NO_MATCHES, hadith: 1, seerah: 2 });
});

test('countByTradition: no match gives 0 for every tradition', () => {
  assert.deepEqual(plain(countByTradition(RESULTS, 'zzzz')), NO_MATCHES);
});

test('countByTradition: does not change the list it is given', () => {
  const before = JSON.stringify(RESULTS);
  countByTradition(RESULTS, 'mercy');
  assert.equal(JSON.stringify(RESULTS), before);
});

test('buildChipLabel: puts the count in brackets after the name', () => {
  assert.equal(buildChipLabel('Quran', 2), 'Quran (2)');
  assert.equal(buildChipLabel('Kalam', 0), 'Kalam (0)');
});
