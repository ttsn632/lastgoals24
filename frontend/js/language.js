// The language menu in the top bar and the hint that the site exists in the visitor's
// language. On every page. The menu itself is made of plain links by the backend
// (backend/pages/links.py); without the backend there is none, and this does nothing.
//
// The visitor is never sent to another language: the address decides, and the hint only
// offers a link. What they choose is remembered as `lg24.lang`.

import { h } from "./dom.js";

const KEY = "lg24.lang";

function remembered() {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null; // storage blocked
  }
}

function remember(code) {
  try {
    localStorage.setItem(KEY, code);
  } catch {
    // Storage full or blocked: the hint comes again next time.
  }
}

/** The first of the visitor's languages ("tr-TR") that the site has, by code; undefined without one. */
export function preferredLanguage(wanted, available) {
  return wanted.map((tag) => tag.toLowerCase().split("-")[0]).find((code) => available.includes(code));
}

/** Language of a link in the menu. */
const codeOf = (link) => link.getAttribute("hreflang");

function initMenu(menu, links, current) {
  for (const link of links) {
    link.addEventListener("click", () => {
      remember(codeOf(link));
      // Day and tab are in the address: keep them when the list is shown in another language.
      if (current.pathname === location.pathname) link.search = location.search;
    });
  }
  document.addEventListener("click", (e) => {
    if (menu.open && !menu.contains(e.target)) menu.open = false;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !menu.open) return;
    menu.open = false;
    menu.querySelector("summary").focus();
  });
}

/** One line below the top bar, in the language it offers. */
function showHint(link, current) {
  const accept = h("a", { class: "lang-hint-link", href: link.getAttribute("href"), hreflang: codeOf(link), text: link.dataset.accept });
  accept.addEventListener("click", () => {
    remember(codeOf(link));
    if (current.pathname === location.pathname) accept.search = location.search;
  });
  const dismiss = h("button", { type: "button", class: "link-btn", text: link.dataset.dismiss });
  const hint = h("aside", { class: "lang-hint", lang: codeOf(link) }, h("div", { class: "wrap" }, h("span", { text: link.dataset.text }), accept, dismiss));
  dismiss.addEventListener("click", () => {
    remember(codeOf(current));
    hint.remove();
  });
  document.querySelector(".topbar").after(hint);
}

function init() {
  const menu = document.getElementById("lang-menu");
  if (!menu) return;
  const links = [...menu.querySelectorAll("a")];
  const current = links.find((link) => link.getAttribute("aria-current"));
  if (!current) return;
  initMenu(menu, links, current);

  const codes = links.map(codeOf);
  const stored = remembered();
  const preferred = codes.includes(stored) ? stored : preferredLanguage(navigator.languages ?? [navigator.language], codes);
  const offer = links.find((link) => codeOf(link) === preferred);
  if (offer && offer !== current) showHint(offer, current);
}

if (typeof document !== "undefined") init();
