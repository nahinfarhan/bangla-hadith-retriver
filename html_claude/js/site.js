/*
 * site.js — behaviour shared by every page.
 *
 *   - opens and closes the phone menu
 *   - adds a shadow under the header once the page is scrolled
 *   - fills in the current year in the footer
 *   - fades sections in as they scroll into view
 *   - stops the home page search box from sending an empty search
 *   - makes the "Go Back" button on the "Page not found" page work
 *
 * This file is loaded in the <head> of each page, so everything below waits
 * until the page has finished loading (DOMContentLoaded) before it runs.
 */

// Tell the CSS that JavaScript is running. Items that fade in only start
// hidden when this class is present, so pages still work without JavaScript.
document.documentElement.classList.add('js');

document.addEventListener('DOMContentLoaded', function () {
  setUpMobileMenu();
  setUpHeaderShadow();
  showCurrentYear();
  setUpFadeIn();
  setUpHomeSearch();
  setUpGoBackButton();
});

// ── Phone menu ───────────────────────────────────────────────────────────────
function setUpMobileMenu() {
  const button = document.querySelector('.menu-toggle');
  const menu = document.querySelector('.mobile-menu');
  if (!button || !menu) return;

  const openIcon = button.querySelector('.icon-open');
  const closeIcon = button.querySelector('.icon-close');

  function setMenuOpen(isOpen) {
    menu.hidden = !isOpen;
    openIcon.hidden = isOpen; // ☰ shows while the menu is closed
    closeIcon.hidden = !isOpen; // ✕ shows while the menu is open
  }

  button.addEventListener('click', function () {
    setMenuOpen(menu.hidden);
  });

  // Close the menu when one of its links is chosen.
  menu.querySelectorAll('a').forEach(function (link) {
    link.addEventListener('click', function () {
      setMenuOpen(false);
    });
  });
}

// ── Header shadow ────────────────────────────────────────────────────────────
function setUpHeaderShadow() {
  const header = document.querySelector('.site-header');
  if (!header) return;

  window.addEventListener('scroll', function () {
    header.classList.toggle('is-scrolled', window.scrollY > 20);
  });
}

// ── Footer year ──────────────────────────────────────────────────────────────
function showCurrentYear() {
  const year = String(new Date().getFullYear());
  document.querySelectorAll('.current-year').forEach(function (element) {
    element.textContent = year;
  });
}

// ── Fade-in on scroll ────────────────────────────────────────────────────────
// Two kinds of fade-in items:
//   .reveal-group  a block whose .reveal children fade in one after another
//                  when the block scrolls into view. data-stagger sets the
//                  pause (in seconds) between each child.
//   .reveal        on its own (not inside a group): fades in by itself.
function setUpFadeIn() {
  const groups = Array.from(document.querySelectorAll('.reveal-group'));
  const singles = Array.from(document.querySelectorAll('.reveal')).filter(function (item) {
    return !item.closest('.reveal-group');
  });

  // Very old browsers cannot tell when something is on screen,
  // so just show everything straight away.
  if (!('IntersectionObserver' in window)) {
    document.querySelectorAll('.reveal').forEach(function (item) {
      item.classList.add('is-visible');
    });
    return;
  }

  const observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      observer.unobserve(entry.target); // only fade in once

      if (entry.target.classList.contains('reveal-group')) {
        showGroup(entry.target);
      } else {
        entry.target.classList.add('is-visible');
      }
    });
  });

  groups.concat(singles).forEach(function (item) {
    observer.observe(item);
  });
}

function showGroup(group) {
  const step = Number(group.dataset.stagger || 0.1);
  group.querySelectorAll('.reveal').forEach(function (item, index) {
    // Round to 2 decimal places, e.g. 0.30000000000000004 becomes 0.3
    const delay = Math.round(index * step * 100) / 100;
    item.style.transitionDelay = delay + 's';
    item.classList.add('is-visible');
  });
}

// ── Home page search box ─────────────────────────────────────────────────────
// The form itself sends the visitor to search.html?q=... (see index.html).
// This only stops an empty search from being sent.
function setUpHomeSearch() {
  const form = document.querySelector('.home-search');
  if (!form) return;

  form.addEventListener('submit', function (event) {
    const searchText = form.querySelector('input[name="q"]').value;
    if (searchText.trim() === '') {
      event.preventDefault();
    }
  });
}

// ── "Go Back" button on the "Page not found" page ────────────────────────────
function setUpGoBackButton() {
  const button = document.querySelector('[data-go-back]');
  if (!button) return;

  button.addEventListener('click', function () {
    window.history.back();
  });
}
