/*
 * search-logic.js — small helper functions for the Search page.
 *
 * None of these functions touch the page itself: they take values in and
 * give values back. That keeps them easy to read and easy to test
 * (see tests/search-logic_test.js). search.js uses them to update the page.
 */

// How many results are shown at a time.
const PAGE_SIZE = 4;

// Browser tab title when nothing has been searched for.
const SEARCH_PAGE_TITLE = 'Search Islamic Literature — IslamicAsk';

/*
 * Returns the results that match the search text and the chosen category.
 *   results  - the full list (SEARCH_RESULTS from search-data.js)
 *   query    - what the visitor typed
 *   category - "all", or one category such as "hadith"
 * Matching ignores upper/lower case and looks in the title, excerpt, author
 * and source.
 */
function filterResults(results, query, category) {
  const searchText = query.toLowerCase().trim();

  return results.filter(function (result) {
    const inCategory = category === 'all' || result.category === category;
    if (searchText === '') return inCategory;

    const matchesSearch =
      result.title.toLowerCase().includes(searchText) ||
      result.excerpt.toLowerCase().includes(searchText) ||
      result.author.toLowerCase().includes(searchText) ||
      result.source.toLowerCase().includes(searchText);

    return inCategory && matchesSearch;
  });
}

/*
 * Counts how many results match the search text in each tradition,
 * e.g. countByTradition(SEARCH_RESULTS, 'prophet') gives
 *   { quran: 0, hadith: 1, tafsir: 0, fiqh: 0, seerah: 2, kalam: 0 }
 * The chosen filter is ignored, so each count shows what that filter would find.
 */
function countByTradition(results, query) {
  const counts = {};
  results.forEach(function (result) {
    counts[result.category] = 0; // start every tradition at 0
  });
  filterResults(results, query, 'all').forEach(function (result) {
    counts[result.category] = counts[result.category] + 1;
  });
  return counts;
}

// Text for a filter button, e.g. buildChipLabel('Quran', 2) gives 'Quran (2)'.
function buildChipLabel(label, count) {
  return label + ' (' + count + ')';
}

/*
 * The small grey line above the results, for example:
 *   'Showing 12 texts'
 *   'Showing all 2 hadith texts'
 *   '1 result for "mercy"'
 *   '2 results for "ghazali" in kalam'
 */
function buildCountLabel(query, category, count) {
  if (query) {
    let label = count + ' result' + (count === 1 ? '' : 's') + ' for "' + query + '"';
    if (category !== 'all') label += ' in ' + category;
    return label;
  }
  if (category !== 'all') {
    return 'Showing all ' + count + ' ' + category + ' texts';
  }
  return 'Showing ' + count + ' texts';
}

// Text for the browser tab.
function buildPageTitle(query) {
  if (query) return '"' + query + '" — IslamicAsk Search';
  return SEARCH_PAGE_TITLE;
}

// Puts a "\" in front of characters that have a special meaning in a
// regular expression, so they are searched for as ordinary characters.
function escapeForRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/*
 * Splits text into pieces so the matching words can be highlighted.
 * Example: splitForHighlight('Hadith on Mercy', 'mercy') returns
 *   [ { text: 'Hadith on ', isMatch: false },
 *     { text: 'Mercy',      isMatch: true  } ]
 * search.js turns the isMatch pieces into <mark> elements.
 */
function splitForHighlight(text, query) {
  if (query.trim() === '') {
    return [{ text: text, isMatch: false }];
  }

  // The brackets in the pattern make split() keep the matches as well,
  // so every second piece (index 1, 3, 5 …) is a match.
  const pattern = new RegExp('(' + escapeForRegExp(query) + ')', 'gi');
  const pieces = text.split(pattern);

  const parts = [];
  pieces.forEach(function (piece, index) {
    if (piece === '') return;
    parts.push({ text: piece, isMatch: index % 2 === 1 });
  });
  return parts;
}

/*
 * Reads the search and category from the page address,
 * e.g. '?q=mercy&category=hadith' gives { query: 'mercy', category: 'hadith' }.
 */
function readSearchAddress(searchPart) {
  const params = new URLSearchParams(searchPart);
  const query = params.get('q');
  const category = params.get('category');

  return {
    query: query === null ? '' : query,
    category: category === null ? 'all' : category,
  };
}

/*
 * Builds the page address for a search, leaving out empty values,
 * e.g. ('mercy', 'all') gives 'search.html?q=mercy'.
 */
function buildSearchAddress(query, category) {
  const params = new URLSearchParams();
  if (query) params.set('q', query);
  if (category !== 'all') params.set('category', category);

  const queryString = params.toString();
  return queryString ? 'search.html?' + queryString : 'search.html';
}

// 'quran' becomes 'Quran'.
function capitalise(word) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

/*
 * Where a result links to. The pages for individual texts have not been
 * built yet, so every result opens the "Page not found" page — the same as
 * the original site. When those pages exist, return result.url here instead.
 */
function resultLink(result) {
  return '404.html';
}
