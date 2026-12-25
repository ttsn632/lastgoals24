// Version 2: login, "Meine Scheine" and the assistant. Loaded by app.js only when
// the server has it switched on (ENABLE_ACCOUNTS).
//
// The address decides what is shown (#scheine, #schein/12, #schein-neu, #assistent,
// #konto, #login=<token>; everything else is the match list). A view is an object
// { node, onSlips?() }; `onSlips` runs when the user's slips changed.
//
// The server evaluates the tips. When a match of an own slip changes in the live
// stream, the slips are loaded again and compared with what was shown before.

import { backHead, busy, dangerButton, errorLine, RequestError } from "./account-ui.js";
import { chatView } from "./chat.js";
import { h } from "./dom.js";
import { changedTips, concerns, parseRoute, tipStateText } from "./slip-format.js";
import { slipListView, slipView, slipFormView } from "./slips.js";

const REFRESH_DELAY_MS = 200; // several matches often change together
const RETRY_MS = 10_000;

const VIEWS = {
  scheine: slipListView,
  schein: slipView,
  "schein-neu": slipFormView,
  assistent: chatView,
  konto: accountView,
  login: loginView,
};
const MODALS = ["impressum", "datenschutz"]; // open above whatever is shown

async function send(method, path, body) {
  const options = { method, headers: { Accept: "application/json" } };
  if (body instanceof Blob) options.body = body;
  else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new RequestError(0, "Keine Verbindung zum Server. Versuch es noch mal.");
  }
  const data = await response.json().catch(() => null); // 204 has no body
  if (response.ok) return data;
  const detail = typeof data?.detail === "string" ? data.detail : "Das hat nicht geklappt. Prüf bitte deine Angaben.";
  throw new RequestError(response.status, detail);
}

/**
 * Start the account area.
 * @param {{ recentGoals: () => object[], onMatchList: () => void, notify: (badge: string, head: string, line: string) => void }} page
 */
export function initAccounts(page) {
  const layout = document.getElementById("layout");
  const main = h("main", { class: "wrap account", id: "account", hidden: true });
  const nav = h(
    "nav",
    { class: "mainnav", "aria-label": "Bereiche" },
    h("a", { href: "#spiele", text: "Spiele" }),
    h("a", { href: "#scheine", text: "Meine Scheine" }),
  );
  loadStyles();
  layout.after(main);
  document.getElementById("conn").after(nav);
  for (const el of document.querySelectorAll("[data-accounts]")) el.hidden = el.dataset.accounts !== "on";

  let view = null;
  let shownHash = null;
  let refreshTimer = null;
  let refreshes = 0;

  const app = {
    account: null, // GET /api/account
    slips: null, // GET /api/slips; null until loaded
    recentGoals: page.recentGoals,

    /** Call the API; a lost session leads back to the login. */
    async request(method, path, body) {
      try {
        return await send(method, path, body);
      } catch (error) {
        if (error.status === 401 && app.account?.email) {
          app.account.email = null;
          app.slips = null;
          show(location.hash);
        }
        throw error;
      }
    },

    /** Open another view. `replace` leaves the current one out of the browser history. */
    go(hash, { replace = false } = {}) {
      history[replace ? "replaceState" : "pushState"](null, "", hash);
      show(hash);
    },

    /** Load the slips again. `quiet`: the user changed them, so that is no news. */
    async refresh({ quiet = false } = {}) {
      if (!app.account?.email) return;
      const run = (refreshes += 1);
      const slips = await app.request("GET", "/api/slips");
      if (run !== refreshes || !app.account?.email) return; // a newer answer is on its way
      const before = app.slips;
      app.slips = slips;
      if (before && !quiet) tell(changedTips(before, slips));
      if (JSON.stringify(before) !== JSON.stringify(slips)) view?.onSlips?.();
    },

    async loadAccount() {
      app.account = await send("GET", "/api/account");
      app.slips = null;
      await app.refresh();
    },
  };

  /** Ding and toast for own tips that changed their status. */
  function tell(changes) {
    if (changes.length === 0) return;
    const [{ slip, tip }] = changes;
    const more = changes.length > 1 ? ` (+${changes.length - 1} weitere)` : "";
    page.notify("TIPP", `${slip.name}${more}`, `${tip.home} – ${tip.away}, ${tip.label}: ${tipStateText(tip)}`);
  }

  function show(hash) {
    const { name, arg } = parseRoute(hash);
    if (MODALS.includes(name)) return;
    const create = VIEWS[name];
    main.hidden = !create;
    const back = layout.hidden && !create;
    layout.hidden = Boolean(create);
    if (back) page.onMatchList();
    document.body.classList.toggle("in-account", Boolean(create));
    for (const link of nav.children) {
      const current = (link.getAttribute("href") === "#scheine") === Boolean(create);
      if (current) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    view = null;
    if (!create) {
      main.replaceChildren();
    } else if (!app.account) {
      main.replaceChildren(h("p", { class: "ac-note", text: "Lade …" }));
    } else {
      view = (app.account.email || name === "login" ? create : loginView)(app, arg);
      main.replaceChildren(view.node, legalNote());
    }
    if (shownHash !== null && shownHash !== hash) window.scrollTo(0, 0);
    shownHash = hash;
  }

  async function start() {
    try {
      await app.loadAccount();
    } catch {
      setTimeout(start, RETRY_MS);
      return;
    }
    show(location.hash);
  }

  window.addEventListener("hashchange", () => show(location.hash));
  show(location.hash);
  start();

  return {
    /** Matches changed in the live stream; without ids: possibly all of them. */
    onMatches(ids) {
      if (!app.slips || (ids && !concerns(app.slips, ids))) return;
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(() => app.refresh().catch(() => {}), REFRESH_DELAY_MS);
    },
  };
}

/** account.css, with the same version as this module (see backend/static_files.py). */
function loadStyles() {
  const url = new URL("../css/account.css", import.meta.url);
  url.search = new URL(import.meta.url).search;
  document.head.append(h("link", { rel: "stylesheet", href: url.href }));
}

function legalNote() {
  return h(
    "p",
    { class: "ac-legal" },
    "Lastgoals24 bietet keine Wetten an und zeigt nur deine eigenen Scheine. Nur ab 18. Spielen kann süchtig machen · Hilfe: ",
    h("a", { href: "https://www.buwei.de", target: "_blank", rel: "noopener noreferrer", text: "buwei.de" }),
  );
}

// --- Login ----------------------------------------------------------------------------

/** Ask for the mail address, or (with the token of a mail) finish the login. */
function loginView(app, token) {
  return { node: token ? confirmLogin(app, token) : askForLink(app) };
}

function askForLink(app) {
  const error = errorLine();
  const input = h("input", { type: "email", class: "ac-input", name: "email", autocomplete: "email", required: true, placeholder: "deine@email.de", "aria-label": "E-Mail-Adresse" });
  const button = h("button", { class: "ac-btn ac-primary", text: "Anmeldelink schicken" });
  const form = h("form", { class: "ac-form" }, input, button, error.node);
  const card = h(
    "section",
    { class: "ac-card ac-login" },
    h("h1", { text: "Meine Scheine" }),
    h("p", { text: "Leg deine Wettscheine als digitale Kopie ab und sieh live, wie jeder Tipp steht. Melde dich mit deiner E-Mail-Adresse an, ein Passwort brauchst du nicht." }),
    form,
    h("p", { class: "ac-small" }, "Nur ab 18 Jahren. Welche Daten wir speichern, steht im ", h("a", { href: "#datenschutz", text: "Datenschutz" }), "."),
  );
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    busy(button, error, async () => {
      await app.request("POST", "/api/account/login-link", { email: input.value });
      card.replaceChildren(
        h("h1", { text: "Schau in dein Postfach" }),
        h("p", {}, "Wir haben einen Link an ", h("b", { text: input.value.trim() }), " geschickt. Er gilt 20 Minuten. Nichts da? Sieh im Spam-Ordner nach."),
        h("a", { class: "ac-btn", href: "#spiele", text: "Zu den Spielen" }),
      );
    });
  });
  return card;
}

function confirmLogin(app, token) {
  const error = errorLine();
  const adult = h("input", { type: "checkbox", name: "adult" });
  const age = h("label", { class: "ac-check", hidden: true }, adult, h("span", { text: "Ich bin 18+ (mindestens 18 Jahre alt)" }));
  const button = h("button", { class: "ac-btn ac-primary", text: "Jetzt anmelden" });
  const form = h("form", { class: "ac-form" }, age, button, error.node);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    busy(button, error, async () => {
      try {
        await app.request("POST", "/api/account/login", { token, adult: adult.checked });
      } catch (problem) {
        if (problem.status === 409) {
          const first = age.hidden;
          age.hidden = false; // a new account: the token is still good
          adult.focus();
          if (first) return;
        }
        throw problem;
      }
      await app.loadAccount();
      app.go("#scheine", { replace: true });
    });
  });
  return h(
    "section",
    { class: "ac-card ac-login" },
    h("h1", { text: "Anmelden" }),
    h("p", { text: "Fast geschafft: Bestätige die Anmeldung in diesem Browser." }),
    form,
    h("a", { class: "ac-small", href: "#scheine", text: "Neuen Link anfordern" }),
  );
}

// --- Account --------------------------------------------------------------------------

function accountView(app) {
  const error = errorLine();
  const { email, scan, chat } = app.account;
  const logout = h("button", { type: "button", class: "ac-btn", text: "Abmelden" });
  const leave = async () => {
    await app.loadAccount();
    app.go("#spiele", { replace: true });
  };
  logout.addEventListener("click", () =>
    busy(logout, error, async () => {
      await app.request("POST", "/api/account/logout");
      await leave();
    }),
  );
  const left = [scan.available && `${scan.left_today} Fotos`, chat.available && `${chat.left_today} Fragen an den Assistenten`].filter(Boolean);
  const node = h(
    "div",
    {},
    backHead("Konto", "#scheine"),
    h(
      "section",
      { class: "ac-card" },
      h("p", {}, "Angemeldet als ", h("b", { text: email })),
      left.length > 0 && h("p", { class: "ac-small", text: `Heute noch frei: ${left.join(", ")}` }),
      logout,
    ),
    h(
      "section",
      { class: "ac-card" },
      h("h2", { text: "Konto löschen" }),
      h("p", { text: "Löscht dein Konto mit allen Scheinen, Nachrichten und Anmeldungen, sofort und endgültig." }),
      dangerButton("Konto löschen", "Wirklich alles löschen?", error, async () => {
        await app.request("DELETE", "/api/account");
        await leave();
      }),
    ),
    error.node,
  );
  return { node };
}
