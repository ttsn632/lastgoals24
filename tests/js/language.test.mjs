// The language menu and the hint about the visitor's language (frontend/js/language.js).
import assert from "node:assert/strict";
import { test } from "node:test";

import { FakeElement } from "./fake-dom.mjs";

let starts = 0;

/** A page in `language` with a menu of three languages; `browser` are the visitor's. */
async function open(language, { browser = ["de-DE"], stored = null, pathname = "/", search = "", storage = new Map() } = {}) {
  if (stored) storage.set("lg24.lang", stored);
  const menu = new FakeElement("details");
  menu.append(new FakeElement("summary"));
  const links = Object.fromEntries(
    Object.entries({ de: "/", en: "/en/", tr: "/tr/" }).map(([code, href]) => {
      const link = new FakeElement("a");
      for (const [name, value] of Object.entries({ href, hreflang: code, "data-text": `text ${code}`, "data-accept": `accept ${code}`, "data-dismiss": `dismiss ${code}` })) link.setAttribute(name, value);
      link.pathname = href;
      if (code === language) link.setAttribute("aria-current", "true");
      menu.append(link);
      return [code, link];
    }),
  );
  const hints = [];
  const topbar = { after: (hint) => hints.push(hint) };
  const listeners = {};
  const globals = {
    document: {
      getElementById: (id) => (id === "lang-menu" ? menu : null),
      querySelector: () => topbar,
      createElement: (tag) => new FakeElement(tag),
      createTextNode: (text) => ({ textContent: text }),
      addEventListener: (type, listener) => (listeners[type] = listener),
    },
    Node: Object.getPrototypeOf(FakeElement),
    navigator: { languages: browser },
    location: { pathname, search },
    localStorage: storage === "blocked" ? undefined : { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
  };
  for (const [name, value] of Object.entries(globals)) Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  await import(`../../frontend/js/language.js?start=${(starts += 1)}`);
  return { menu, links, hint: hints[0], storage, listeners };
}

test("a visitor with another language gets one hint in it, never a redirect", async () => {
  const { hint } = await open("de", { browser: ["fr-FR", "tr-TR", "en"] });
  assert.equal(hint.getAttribute("lang"), "tr"); // French is not offered, Turkish comes next
  assert.equal(hint.textContent, "text traccept trdismiss tr");
  assert.equal(hint.querySelector("a").getAttribute("href"), "/tr/");
  assert.equal(location.pathname, "/");
});

test("no hint if the page is in the visitor's language or that language is missing", async () => {
  assert.equal((await open("de", { browser: ["de-AT", "en"] })).hint, undefined);
  assert.equal((await open("en", { browser: ["ja-JP"] })).hint, undefined);
});

test("closing the hint is remembered", async () => {
  const { hint, storage } = await open("de", { browser: ["tr"] });
  const parent = new FakeElement("body");
  parent.append(hint);
  await hint.querySelector("button").fire("click");
  assert.equal(parent.children.length, 0);
  assert.equal(storage.get("lg24.lang"), "de");
  assert.equal((await open("de", { browser: ["tr"], storage })).hint, undefined);
});

test("a chosen language counts more than that of the browser", async () => {
  const { links, storage } = await open("de");
  await links.tr.fire("click");
  assert.equal(storage.get("lg24.lang"), "tr");
  assert.equal((await open("tr", { storage })).hint, undefined);
  assert.equal((await open("de", { storage })).hint.getAttribute("lang"), "tr");
});

test("day and tab stay when the list changes its language", async () => {
  const { links } = await open("de", { search: "?date=2026-12-26" });
  await links.en.fire("click");
  assert.equal(links.en.search, "?date=2026-12-26");
  const match = await open("de", { pathname: "/spiel/unknown", search: "?x=1" }); // e.g. the page of an unknown match
  await match.links.en.fire("click");
  assert.equal(match.links.en.search, undefined);
});

test("blocked storage does no harm", async () => {
  const { hint, links } = await open("de", { browser: ["tr"], storage: "blocked" });
  assert.equal(hint.getAttribute("lang"), "tr");
  await links.en.fire("click");
});

test("a click elsewhere or Escape closes the menu", async () => {
  const { menu, listeners } = await open("de");
  menu.open = true;
  listeners.click({ target: menu.children[0] });
  assert.equal(menu.open, true);
  listeners.click({ target: new FakeElement("p") });
  assert.equal(menu.open, false);
  menu.open = true;
  globalThis.document.activeElement = null;
  listeners.keydown({ key: "Escape" });
  assert.equal(menu.open, false);
});
