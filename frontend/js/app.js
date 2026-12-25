// Lastgoals24 frontend: vanilla JS, no build step.
//
// Data flow:
//   1. Open the SSE stream (/api/stream) and buffer what arrives.
//   2. Load the full state once (GET /api/matches).
//   3. Apply buffered and live `changes` batches in version order. On a gap,
//      a server restart or a `resync` message, reload the full state.

import { countryLabel, describeTimelineEvent, goalKindLabel, formatKickoff, formatKickoffLong, formatMinute, initials, readableTextColor, statusLabel, phaseOf, teamColor } from "./format.js";
import { crestIcon, flagIcon, leagueLogoIcon, speakerIcon } from "./icons.js";
import { GoalSound, soundSettings } from "./sound.js";
import { applyBatch, classifyBatch, countryGroups, sectionsForTab, stateFromSnapshot, tabCounts, unknownLeague, visibleLeagueKeys } from "./state.js";

const FLASH_MS = 3600; // must match 6 x 0.6 s in .match.flash
const ALERT_MAX_AGE_MS = 90_000; // do not ring for goals older than this (e.g. after a reconnect)
const TOAST_MS = 5000;
const MOBILE = window.matchMedia("(max-width: 760px)");
const DOCKS = { side: "Seite", top: "Oben", float: "Schwebend" };

// Where the backend lives. Empty = same origin (FastAPI serves this page).
// For a separately hosted frontend set <meta name="lg24-api-base" content="https://api.example.com">.
const API_BASE = (document.querySelector('meta[name="lg24-api-base"]')?.content ?? "").trim().replace(/\/+$/, "");
const api = (path) => `${API_BASE}${path}`;

// --- Preferences (localStorage) ---------------------------------------------

const prefs = {
  get(key, fallback) {
    try {
      const raw = localStorage.getItem(`lg24.${key}`);
      return raw === null ? fallback : JSON.parse(raw);
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(`lg24.${key}`, JSON.stringify(value));
    } catch {
      // Storage full or blocked: settings just will not persist.
    }
  },
};

// --- Small DOM helper -----------------------------------------------------------

/** h("div", { class: "x", text: "hi" }, child1, child2) */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key.startsWith("--")) el.style.setProperty(key, value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

const $ = (id) => document.getElementById(id);

// --- App state ----------------------------------------------------------------

const ui = {
  tab: "all",
  query: "",
  filter: {
    hiddenTop: new Set(), // top league keys switched off
    topOnly: false, // "Nur Top-Ligen"
    hiddenCountries: new Set(), // countries (of non-top leagues) switched off
  },
  leagues: null, // Set of visible league keys, recomputed on every render
  countriesSignature: "", // last rendered country list of the filter
  flashUntil: new Map(), // match id -> timestamp
  freshGoalIds: new Set(),
  unseenGoals: 0,
  sheetOpen: false,
  detailId: null, // match shown in the "Spielstatistik" dialog
  detailMatch: null, // the match object last rendered there
};

let state = null;
let serverOffsetMs = 0; // server clock minus browser clock
const sound = new GoalSound();
const soundPrefs = soundSettings({ on: prefs.get("soundOn", null), kind: prefs.get("soundKind", null), legacy: prefs.get("sound", null) });

// --- Rendering ------------------------------------------------------------------

function leagueOf(key) {
  return state.leagues.get(key) ?? unknownLeague(key);
}

/** Recompute which leagues are shown (top-league checkboxes, "Nur Top-Ligen", countries). */
function updateVisibleLeagues() {
  ui.leagues = visibleLeagueKeys(state, ui.filter);
}

function renderTicker() {
  const ticker = $("ticker");
  const sections = sectionsForTab(state, { tab: ui.tab, query: ui.query, leagues: ui.leagues });
  if (sections.length === 0) {
    ticker.replaceChildren(h("div", { class: "ticker-empty", text: emptyText() }));
    return;
  }
  const now = Date.now();
  const nodes = [];
  for (const section of sections) {
    if (section.title) nodes.push(h("div", { class: "section-bar", role: "row", text: section.title }));
    for (const block of section.blocks) {
      const league = leagueOf(block.league);
      nodes.push(
        h(
          "div",
          { class: "league-bar", role: "row", "--league": league.color },
          leagueLogoIcon(league),
          h("span", { class: "league-name", text: league.name }),
          h("span", { class: "country", text: countryLabel(league) }),
        ),
      );
      block.matches.forEach((match, index) => nodes.push(renderRow(match, index, now)));
    }
  }
  ticker.replaceChildren(...nodes);
}

function emptyText() {
  if (ui.query) return `Kein Team gefunden für „${ui.query}“.`;
  if (ui.leagues && ui.leagues.size === 0) return "Keine Liga ausgewählt.";
  if (ui.filter.topOnly && ui.tab === "all") return "Gerade keine Spiele in den Top-Ligen. Schalte „Nur Top-Ligen“ aus, um alle Spiele weltweit zu sehen.";
  return { live: "Gerade läuft kein Spiel.", upcoming: "Keine anstehenden Spiele.", finished: "Noch keine beendeten Spiele." }[ui.tab] ?? "Keine Spiele.";
}

function renderRow(match, index, now) {
  const phase = phaseOf(match);
  const classes = ["match", `is-${phase}`, index % 2 ? "alt" : ""];
  const flashEnd = ui.flashUntil.get(match.id);
  const flashing = flashEnd && flashEnd > now;
  if (flashing) classes.push("flash");
  const lastGoal = match.goals[match.goals.length - 1];
  // The score in the middle opens the match detail ("Spielstatistik").
  const scoreProps = { type: "button", class: "m-score", "data-detail": match.id, "aria-label": `Spielstatistik: ${match.home.name} gegen ${match.away.name}` };
  const score =
    phase === "upcoming"
      ? h("button", scoreProps, h("span", { class: "sh", text: "-" }), h("span", { class: "sep", text: ":" }), h("span", { class: "sa", text: "-" }))
      : h(
          "button",
          scoreProps,
          h("span", { class: `sh${flashing && lastGoal?.side === "home" ? " scored" : ""}`, text: match.score.home }),
          h("span", { class: "sep", text: ":" }),
          h("span", { class: `sa${flashing && lastGoal?.side === "away" ? " scored" : ""}`, text: match.score.away }),
        );
  const ht = match.halftime_score ? `(${match.halftime_score.home}:${match.halftime_score.away})` : "";
  const row = h(
    "div",
    { class: classes.join(" "), role: "row", "data-id": match.id },
    h("span", { class: "m-kickoff", role: "cell", title: formatKickoffLong(match.kickoff), text: formatKickoff(match.kickoff) }),
    h("span", { class: "m-status", role: "cell", text: statusLabel(match) }),
    renderTeam(match.home, match.red_cards.home, "m-home"),
    score,
    renderTeam(match.away, match.red_cards.away, "m-away"),
    h("span", { class: "m-ht", role: "cell", title: ht ? "Halbzeitstand" : null, text: ht }),
  );
  if (flashing) row.style.animationDelay = `${-(FLASH_MS - (flashEnd - now))}ms`;
  return row;
}

function renderTeam(team, redCards, className) {
  const cards = [];
  if (redCards > 0) {
    cards.push(h("span", { class: "rc", title: `${redCards}× Rote Karte` }));
    if (redCards > 1) cards.push(h("span", { class: "rc-n", text: `×${redCards}` }));
  }
  return h(
    "span",
    { class: `m-team ${className}`, role: "cell" },
    crestIcon(team, () => crestBadge(team)),
    h("span", { class: "m-name", title: team.name, text: team.name }),
    cards,
  );
}

/** Fallback crest: team initials in a circle in the club colour. */
function crestBadge(team) {
  const color = teamColor(team);
  return h("span", {
    class: "crest crest-badge",
    "aria-hidden": "true",
    "--club": color,
    "--club-text": readableTextColor(color),
    text: initials(team.name),
  });
}

function renderGoals() {
  const goals = state.recentGoals.filter((g) => !ui.leagues || ui.leagues.has(g.league));
  $("goals-empty").hidden = goals.length > 0;
  $("goals-list").replaceChildren(...goals.map(renderGoal));
  ui.freshGoalIds.clear();
}

function renderGoal(goal) {
  const league = leagueOf(goal.league);
  const homeScored = goal.side === "home";
  const time = new Date(goal.detected_at).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  return h(
    "li",
    {
      class: `goal${goal.cancelled ? " cancelled" : ""}${ui.freshGoalIds.has(goal.id) ? " fresh" : ""}`,
      "--league": league.color,
    },
    h(
      "div",
      { class: "g-meta" },
      h("span", { class: "g-minute", text: formatMinute(goal.minute, goal.added_time) }),
      h("span", { class: "g-league", text: league.name }),
      goal.cancelled ? h("span", { class: "g-var", text: "VAR: zurückgenommen" }) : null,
      h("span", { class: "g-clock", text: time }),
    ),
    h(
      "div",
      { class: "g-match" },
      h("span", { class: homeScored ? "scored" : "", text: goal.home }),
      " ",
      h(
        "span",
        { class: "g-score" },
        homeScored ? h("b", { text: goal.score.home }) : String(goal.score.home),
        ":",
        homeScored ? String(goal.score.away) : h("b", { text: goal.score.away }),
      ),
      " ",
      h("span", { class: homeScored ? "" : "scored", text: goal.away }),
    ),
    goal.player ? h("div", { class: "g-scorer", text: `⚽ ${goal.player} ${goalKindLabel(goal.goal_kind)}`.trim() }) : null,
  );
}

function renderCounts() {
  const counts = tabCounts(state, { query: ui.query, leagues: ui.leagues });
  for (const tab of document.querySelectorAll(".tab")) {
    tab.querySelector(".tab-n").textContent = `(${counts[tab.dataset.filter]})`;
  }
  let live = 0;
  for (const match of state.matches.values()) if (phaseOf(match) === "live") live += 1;
  $("live-count").querySelector("b").textContent = String(live);
}

function renderAll() {
  if (!state) return;
  updateVisibleLeagues();
  renderCountryFilter();
  updateLeagueCount();
  renderTicker();
  renderGoals();
  renderCounts();
  renderDetail();
}

// --- Match detail ("Spielstatistik") ---------------------------------------------
//
// Opened by the score in the middle of a match row. Shows the match's timeline
// (goals, cards incl. yellow, substitutions, VAR, missed penalties), which the
// live data already carries; updated live like everything else.

function openDetail(matchId) {
  ui.detailId = matchId;
  ui.detailMatch = null;
  renderDetail();
  const dialog = $("match-detail");
  if (!dialog.open) dialog.showModal();
  $("md-close").focus();
}

function renderDetail() {
  if (!ui.detailId || !state) return;
  const match = state.matches.get(ui.detailId);
  if (match === ui.detailMatch) return; // unchanged since the last render
  ui.detailMatch = match;
  const body = $("md-body");
  if (!match) {
    body.replaceChildren(h("p", { class: "md-empty", text: "Dieses Spiel ist nicht mehr in der Liste." }));
    return;
  }
  const league = leagueOf(match.league);
  const phase = phaseOf(match);
  const head = h(
    "div",
    { class: "md-league", "--league": league.color },
    leagueLogoIcon(league),
    h("span", { class: "league-name", text: league.name }),
    h("span", { class: "country", text: countryLabel(league) }),
  );
  if (phase === "upcoming") {
    body.replaceChildren(
      head,
      h("div", { class: "md-teams" }, h("span", { class: "md-home", text: match.home.name }), h("span", { class: "md-vs", text: "–" }), h("span", { class: "md-away", text: match.away.name })),
      h("p", { class: "md-kickoff" }, "Anstoß: ", h("b", { text: formatKickoffLong(match.kickoff) })),
    );
    return;
  }
  const ht = match.halftime_score ? `Halbzeit ${match.halftime_score.home}:${match.halftime_score.away}` : "";
  body.replaceChildren(
    head,
    h(
      "div",
      { class: `md-teams is-${phase}` },
      h("span", { class: "md-home" }, crestIcon(match.home, () => crestBadge(match.home)), h("span", { text: match.home.name })),
      h("span", { class: "md-score" }, h("b", { text: `${match.score.home}:${match.score.away}` }), h("small", { text: [statusLabel(match), ht].filter(Boolean).join(" · ") })),
      h("span", { class: "md-away" }, h("span", { text: match.away.name }), crestIcon(match.away, () => crestBadge(match.away))),
    ),
    renderTimeline(match),
  );
}

function renderTimeline(match) {
  const events = match.timeline ?? [];
  if (events.length === 0) return h("p", { class: "md-empty", text: "Noch keine Ereignisse." });
  const rows = [];
  let secondHalf = false;
  for (const event of events) {
    if (!secondHalf && event.minute > 45) {
      secondHalf = true;
      rows.push(h("li", { class: "md-break", text: "2. Halbzeit" }));
    }
    const info = describeTimelineEvent(event);
    const cell = h(
      "div",
      { class: `md-event${event.cancelled ? " cancelled" : ""}` },
      h("span", { class: `tl-icon tl-${info.icon}`, title: info.label, "aria-label": info.label, role: "img" }),
      h("span", { class: "tl-text" }, h("span", { class: "tl-title", text: info.title }), info.lines.map((line) => h("span", { class: "tl-line", text: line }))),
    );
    const home = event.side === "home";
    rows.push(
      h(
        "li",
        { class: `md-row ${home ? "is-home" : "is-away"}` },
        h("div", { class: "md-side md-side-home" }, home ? cell : null),
        h("span", { class: "md-minute", text: formatMinute(event.minute, event.added_time) }),
        h("div", { class: "md-side md-side-away" }, home ? null : cell),
      ),
    );
  }
  return h("ol", { class: "md-timeline", "aria-label": "Spielverlauf" }, rows);
}

function initDetail() {
  const dialog = $("match-detail");
  $("ticker").addEventListener("click", (e) => {
    const button = e.target.closest?.("[data-detail]");
    if (button) openDetail(button.dataset.detail);
  });
  const close = () => dialog.close();
  $("md-close").addEventListener("click", close);
  $("md-handle").addEventListener("click", close);
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) close(); // click on the backdrop
  });
  dialog.addEventListener("close", () => {
    ui.detailId = null;
    ui.detailMatch = null;
  });
}

// --- Goal alerts ----------------------------------------------------------------

function alertGoals(goals) {
  const now = Date.now() + serverOffsetMs;
  const fresh = goals.filter(
    (g) => (!ui.leagues || ui.leagues.has(g.league)) && now - Date.parse(g.detected_at) < ALERT_MAX_AGE_MS,
  );
  if (fresh.length === 0) return;
  for (const goal of fresh) {
    ui.flashUntil.set(goal.match_id, Date.now() + FLASH_MS);
    ui.freshGoalIds.add(goal.id);
    if (prefs.get("toasts", true) && !ui.sheetOpen) showToast(goal);
  }
  if (soundPrefs.on) sound.play(soundPrefs.kind); // skipped silently until audio is unlocked
  if (MOBILE.matches && !ui.sheetOpen) {
    ui.unseenGoals += fresh.length;
    const badge = $("fab-badge");
    badge.textContent = String(ui.unseenGoals);
    badge.hidden = false;
    const fab = $("goals-fab");
    fab.classList.remove("bump");
    void fab.offsetWidth; // restart the animation
    fab.classList.add("bump");
  }
  if (document.hidden) document.title = `⚽ TOR! ${fresh[fresh.length - 1].home} – ${fresh[fresh.length - 1].away}`;
  setTimeout(renderTicker, FLASH_MS + 50); // drop the flash class afterwards
}

function showToast(goal) {
  const league = leagueOf(goal.league);
  const scorer = goal.player ? ` · ${goal.player}` : "";
  const toast = h(
    "div",
    { class: "toast", role: "status" },
    h(
      "div",
      { class: "toast-head" },
      h("span", { class: "toast-badge", text: "TOR" }),
      h("span", { text: `${league.name} · ${formatMinute(goal.minute, goal.added_time)}${scorer}` }),
    ),
    h("div", { class: "toast-line", text: `${goal.home} ${goal.score.home}:${goal.score.away} ${goal.away}` }),
  );
  const box = $("toasts");
  box.prepend(toast);
  while (box.children.length > 4) box.lastElementChild.remove();
  setTimeout(() => toast.remove(), TOAST_MS);
}

// --- Live sync ------------------------------------------------------------------

const sync = {
  source: null,
  loading: null,
  buffer: [],
  retryMs: 1000,

  start() {
    this.connect();
    this.reload();
    // Browsers retry a broken stream on their own, but give up after some errors
    // (readyState CLOSED). Then we open a new one.
    setInterval(() => {
      if (this.source.readyState === EventSource.CLOSED) this.connect();
    }, 15_000);
  },

  connect() {
    const source = new EventSource(api("/api/stream"));
    this.source = source;
    source.addEventListener("open", () => setConn("live"));
    source.addEventListener("error", () => setConn(source.readyState === EventSource.CLOSED ? "error" : "connecting"));
    source.addEventListener("hello", (e) => {
      const hello = JSON.parse(e.data);
      if (state && !this.loading && (hello.stream !== state.stream || hello.version !== state.version)) this.reload();
    });
    source.addEventListener("resync", () => this.reload());
    source.addEventListener("changes", (e) => this.onBatch(JSON.parse(e.data)));
  },

  onBatch(batch) {
    if (!state || this.loading) {
      this.buffer.push(batch);
      return;
    }
    const verdict = classifyBatch(state, batch);
    if (verdict === "apply") {
      const goals = applyBatch(state, batch);
      updateVisibleLeagues(); // the batch may bring new leagues
      alertGoals(goals);
      renderAll();
    } else if (verdict === "reload") {
      this.reload();
    }
  },

  reload() {
    if (this.loading) return this.loading;
    this.loading = (async () => {
      for (;;) {
        try {
          const response = await fetch(api("/api/matches"), { headers: { Accept: "application/json" } });
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          const snapshot = await response.json();
          serverOffsetMs = Date.parse(snapshot.generated_at) - Date.now();
          const first = state === null;
          state = stateFromSnapshot(snapshot);
          if (first) initLeagues();
          this.retryMs = 1000;
          return;
        } catch {
          setConn("error");
          await new Promise((r) => setTimeout(r, this.retryMs));
          this.retryMs = Math.min(this.retryMs * 2, 30_000);
        }
      }
    })().finally(() => {
      this.loading = null;
      const pending = this.buffer.sort((a, b) => a.version - b.version);
      this.buffer = [];
      renderAll();
      for (const batch of pending) this.onBatch(batch);
    });
    return this.loading;
  },
};

function setConn(conn) {
  const el = $("conn");
  el.dataset.state = conn;
  el.textContent = { live: "live", connecting: "verbinde…", error: "getrennt – neuer Versuch…" }[conn];
}

// --- Controls -------------------------------------------------------------------

function initLeagues() {
  const top = [...state.leagues.values()].filter((l) => l.top);
  const topKeys = top.map((l) => l.key);
  const hidden = prefs.get("hiddenTopLeagues", null);
  const legacy = prefs.get("leagues", null); // old format: list of selected league keys
  if (Array.isArray(hidden)) ui.filter.hiddenTop = new Set(hidden.filter((k) => topKeys.includes(k)));
  else if (Array.isArray(legacy)) ui.filter.hiddenTop = new Set(LEGACY_TOP_KEYS.filter((k) => !legacy.includes(k)));
  ui.filter.topOnly = prefs.get("topOnly", false) === true;
  const countries = prefs.get("hiddenCountries", []);
  ui.filter.hiddenCountries = new Set(Array.isArray(countries) ? countries : []);

  const box = $("league-checks");
  box.replaceChildren(
    h("div", { class: "lf-title", text: "Top-Ligen" }),
    ...top.map((league) =>
      h(
        "label",
        { class: "league-check", "--league": league.color },
        h("input", { type: "checkbox", "data-kind": "top", value: league.key, checked: !ui.filter.hiddenTop.has(league.key) }),
        h("span", { class: "swatch" }),
        flagIcon(league.flag),
        h("span", { text: league.name }),
      ),
    ),
    h(
      "div",
      { class: "league-checks-actions" },
      h("button", { type: "button", class: "link-btn", "data-all": "top-1", text: "alle" }),
      h("button", { type: "button", class: "link-btn", "data-all": "top-0", text: "keine" }),
    ),
    h(
      "label",
      { class: "lf-switch" },
      h("input", { type: "checkbox", role: "switch", "data-kind": "top-only", checked: ui.filter.topOnly }),
      h("span", { class: "lf-switch-track", "aria-hidden": "true" }),
      h("span", { text: "Nur Top-Ligen" }),
    ),
    h(
      "fieldset",
      { class: "lf-others", id: "lf-others", disabled: ui.filter.topOnly },
      h("legend", { class: "lf-title" }, "Weitere Ligen nach Land ", h("span", { class: "lf-n", id: "lf-countries-n" })),
      h("div", { class: "lf-countries", id: "lf-countries" }),
      h(
        "div",
        { class: "league-checks-actions" },
        h("button", { type: "button", class: "link-btn", "data-all": "countries-1", text: "alle" }),
        h("button", { type: "button", class: "link-btn", "data-all": "countries-0", text: "keine" }),
      ),
    ),
  );
  box.addEventListener("change", (e) => {
    const input = e.target;
    const kind = input.dataset?.kind;
    if (kind === "top") toggle(ui.filter.hiddenTop, input.value, !input.checked);
    else if (kind === "country") toggle(ui.filter.hiddenCountries, input.value, !input.checked);
    else if (kind === "top-only") {
      ui.filter.topOnly = input.checked;
      $("lf-others").disabled = input.checked;
    } else return;
    saveLeagues();
  });
  box.addEventListener("click", (e) => {
    const all = e.target.dataset?.all;
    if (all === undefined) return;
    const [group, on] = all.split("-");
    if (group === "top") ui.filter.hiddenTop = new Set(on === "1" ? [] : topKeys);
    else ui.filter.hiddenCountries = new Set(on === "1" ? [] : countryGroups(state, countryLabel).map((g) => g.country));
    for (const input of box.querySelectorAll(`input[data-kind="${group === "top" ? "top" : "country"}"]`)) input.checked = on === "1";
    saveLeagues();
  });
}

// The eight top leagues of the old league filter, for migrating its saved selection.
const LEGACY_TOP_KEYS = ["bl1", "bl2", "pl", "laliga", "seriea", "ligue1", "ucl", "uel"];

function toggle(set, value, present) {
  if (present) set.add(value);
  else set.delete(value);
}

/** Country list of the league filter; rebuilt only when the set of countries changes. */
function renderCountryFilter() {
  const list = $("lf-countries");
  if (!list) return;
  const groups = countryGroups(state, countryLabel);
  const signature = groups.map((g) => `${g.country}:${g.leagues.map((l) => l.key).join(",")}:${g.matches}`).join("|");
  if (signature === ui.countriesSignature) return;
  ui.countriesSignature = signature;
  $("lf-countries-n").textContent = `(${groups.length})`;
  if (groups.length === 0) {
    list.replaceChildren(h("p", { class: "lf-empty", text: "Gerade keine Spiele außerhalb der Top-Ligen." }));
    return;
  }
  list.replaceChildren(
    ...groups.map((group) =>
      h(
        "label",
        { class: "league-check country-check", title: group.leagues.map((l) => l.name).join(", ") },
        h("input", { type: "checkbox", "data-kind": "country", value: group.country, checked: !ui.filter.hiddenCountries.has(group.country) }),
        flagIcon(group.flag),
        h(
          "span",
          { class: "cc-text" },
          h("span", { class: "cc-name", text: group.label }),
          h("span", { class: "cc-leagues", text: group.leagues.map((l) => l.name).join(" · ") }),
        ),
        h("span", { class: "cc-n", text: String(group.matches) }),
      ),
    ),
  );
}

function saveLeagues() {
  prefs.set("hiddenTopLeagues", [...ui.filter.hiddenTop]);
  prefs.set("topOnly", ui.filter.topOnly);
  prefs.set("hiddenCountries", [...ui.filter.hiddenCountries]);
  renderAll();
}

function updateLeagueCount() {
  const { hiddenTop, topOnly, hiddenCountries } = ui.filter;
  let text = "";
  if (topOnly) text = "(nur Top)";
  else if (hiddenTop.size || hiddenCountries.size) text = "(gefiltert)";
  $("league-filter-count").textContent = text;
}

function initTabs() {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.addEventListener("click", () => {
      ui.tab = tab.dataset.filter;
      for (const other of document.querySelectorAll(".tab")) other.setAttribute("aria-selected", String(other === tab));
      renderAll();
    });
  }
  const search = $("search");
  search.addEventListener("input", () => {
    ui.query = search.value;
    renderAll();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && document.activeElement !== search && !e.target.closest?.("input, select, textarea")) {
      e.preventDefault();
      search.focus();
    }
    if (e.key === "Escape" && ui.sheetOpen) setSheet(false);
  });
  // Close the league dropdown when clicking elsewhere.
  document.addEventListener("click", (e) => {
    const details = $("league-filter");
    if (details.open && !details.contains(e.target)) details.open = false;
  });
}

function initSound() {
  const toggleButton = $("sound-toggle");
  const select = $("sound-select");
  select.value = soundPrefs.kind;

  const applyToggle = () => {
    toggleButton.replaceChildren(speakerIcon(soundPrefs.on));
    toggleButton.setAttribute("aria-pressed", String(soundPrefs.on));
    toggleButton.setAttribute("aria-label", soundPrefs.on ? "Ton an" : "Ton aus");
    toggleButton.title = soundPrefs.on ? "Ton an – klicken für stumm" : "Ton aus – klicken für Ton";
  };
  const save = () => {
    prefs.set("soundOn", soundPrefs.on);
    prefs.set("soundKind", soundPrefs.kind);
  };

  toggleButton.addEventListener("click", async () => {
    soundPrefs.on = !soundPrefs.on;
    save();
    applyToggle();
    if (soundPrefs.on && (await sound.unlock())) sound.play(soundPrefs.kind);
  });
  select.addEventListener("change", async () => {
    soundPrefs.kind = select.value === "crowd" ? "crowd" : "ding";
    save();
    if (soundPrefs.on && (await sound.unlock())) sound.play(soundPrefs.kind); // preview
  });

  // Browsers allow audio only after a user gesture. Unlock it silently on the
  // first click, tap or key press anywhere; until then goal sounds are skipped.
  const gestures = ["pointerdown", "pointerup", "touchend", "keydown", "click"];
  const options = { capture: true, passive: true };
  const unlockOnce = () => {
    sound.unlock().then((ok) => {
      if (ok) for (const type of gestures) window.removeEventListener(type, unlockOnce, options);
    });
  };
  for (const type of gestures) window.addEventListener(type, unlockOnce, options);

  applyToggle();

  const toasts = $("toast-toggle");
  toasts.checked = prefs.get("toasts", true);
  toasts.addEventListener("change", () => prefs.set("toasts", toasts.checked));
}

function initTheme() {
  const button = $("theme-toggle");
  const apply = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    button.textContent = dark ? "☀" : "☾";
    button.title = dark ? "Hell" : "Dunkel";
  };
  button.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("lg24.theme", next);
    } catch {
      // ignore
    }
    apply();
  });
  apply();
}

function initGoalsBox() {
  const layout = $("layout");
  const dockButton = $("goals-dock");
  let dock = prefs.get("dock", "side");
  if (!DOCKS[dock]) dock = "side";
  const applyDock = () => {
    layout.dataset.dock = dock;
    dockButton.textContent = DOCKS[dock];
    dockButton.title = "Position der Tor-Box wechseln";
  };
  dockButton.addEventListener("click", () => {
    const keys = Object.keys(DOCKS);
    dock = keys[(keys.indexOf(dock) + 1) % keys.length];
    prefs.set("dock", dock);
    applyDock();
  });
  applyDock();

  $("goals-fab").addEventListener("click", () => setSheet(true));
  $("goals-close").addEventListener("click", () => setSheet(false));
  $("sheet-handle").addEventListener("click", () => setSheet(false));
  $("goals-backdrop").addEventListener("click", () => setSheet(false));
  MOBILE.addEventListener("change", () => setSheet(false));
}

/** Open/close the bottom sheet (mobile only). */
function setSheet(open) {
  ui.sheetOpen = open && MOBILE.matches;
  const goals = $("goals");
  goals.classList.toggle("open", ui.sheetOpen);
  $("goals-backdrop").hidden = !ui.sheetOpen;
  if (ui.sheetOpen) {
    goals.setAttribute("role", "dialog");
    goals.setAttribute("aria-modal", "true");
    ui.unseenGoals = 0;
    $("fab-badge").hidden = true;
    $("toasts").replaceChildren(); // the sheet shows the same goals
    $("goals-close").focus();
  } else {
    goals.removeAttribute("role");
    goals.removeAttribute("aria-modal");
  }
  $("goals-fab").setAttribute("aria-expanded", String(ui.sheetOpen));
}

const MODALS = ["impressum", "datenschutz"];

/** Impressum and Datenschutz: footer links and direct links (#impressum, #datenschutz) open the modal. */
function initModals() {
  const openFromHash = () => {
    const id = location.hash.slice(1);
    if (!MODALS.includes(id)) return;
    for (const other of MODALS) if (other !== id && $(other).open) $(other).close();
    if (!$(id).open) $(id).showModal();
  };
  for (const id of MODALS) {
    const dialog = $(id);
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) dialog.close(); // click on the backdrop
    });
    dialog.addEventListener("close", () => {
      if (location.hash === `#${id}`) history.replaceState(null, "", location.pathname + location.search);
    });
  }
  window.addEventListener("hashchange", openFromHash);
  openFromHash();
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) document.title = "Lastgoals24 – Live-Ergebnisse mit den letzten Toren";
});

initTabs();
initSound();
initTheme();
initGoalsBox();
initModals();
initDetail();
sync.start();
