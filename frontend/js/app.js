// Lastgoals24 frontend: vanilla JS, no build step.
//
// Data flow:
//   1. Open the SSE stream (/api/stream) and buffer what arrives.
//   2. Load the full state once (GET /api/matches).
//   3. Apply buffered and live `changes` batches in version order. On a gap,
//      a server restart, a `resync` message or when the visitor comes back,
//      load the full state again (see sync.js).
//   4. Patch the page: rows and goals are kept by id, only changed fields are
//      written (see dom.js and rows.js).

import { countryCode } from "./codes.js";
import { h, KeyedList, setAttr, setClass, setText } from "./dom.js";
import { countryLabel, describeTimelineEvent, emptyTimelineText, eventsMissing, formatKickoffLong, formatMinute, goalKindLabel, phaseOf, splitShootout, statusLabel } from "./format.js";
import { flagIcon, leagueLogoIcon, speakerIcon } from "./icons.js";
import { shortTeamNames } from "./names.js";
import { fitTeamNames, MatchRow, teamCrest, teamName } from "./rows.js";
import { GoalSound, soundSettings } from "./sound.js";
import { applyBatch, classifyBatch, goalHighlights, goalsMissed, isBehind, matchesForTab, shownEvents, stateFromSnapshot, tabCounts, unknownLeague, visibleLeagueKeys } from "./state.js";
import { LiveSync } from "./sync.js";

const ALERT_MAX_AGE_MS = 90_000; // do not ring for goals older than this (e.g. after a reconnect)
const TOAST_MS = 5000;
const MOBILE = window.matchMedia("(max-width: 900px)"); // same as in style.css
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

const $ = (id) => document.getElementById(id);

// --- App state ----------------------------------------------------------------

const ui = {
  tab: "all",
  query: "",
  filter: {
    hiddenTop: new Set(), // top league keys switched off
    topOnly: false, // "Nur Top-Ligen"
  },
  leagues: null, // Set of visible league keys, recomputed on every render
  freshIds: new Set(), // entries of "Letzte Tore" that slide in
  unseenGoals: 0,
  sheetOpen: false,
  detailId: null, // match shown in the "Spielstatistik" dialog
  loadingTimeline: null, // id of the match whose missing events are being loaded
};

let state = null;
let serverOffsetMs = 0; // server clock minus browser clock
const sound = new GoalSound();
const soundPrefs = soundSettings({ on: prefs.get("soundOn", null), kind: prefs.get("soundKind", null), legacy: prefs.get("sound", null) });

// --- Rendering ------------------------------------------------------------------

function leagueOf(key) {
  return state.leagues.get(key) ?? unknownLeague(key);
}

/** Recompute which leagues are shown (top-league checkboxes, "Nur Top-Ligen"). */
function updateVisibleLeagues() {
  ui.leagues = visibleLeagueKeys(state, ui.filter);
}

const matchList = new KeyedList($("ticker"), { key: ({ match }) => match.id, create: () => new MatchRow() });
let highlightTimer = null;

function renderTicker() {
  const now = Date.now() + serverOffsetMs;
  const highlights = goalHighlights(state, now);
  const matches = matchesForTab(state, { tab: ui.tab, query: ui.query, leagues: ui.leagues });
  matchList.render(matches.map((match) => ({ match, league: leagueOf(match.league), goal: highlights.get(match.id) })));
  $("ticker").hidden = matches.length === 0;
  $("ticker-empty").hidden = matches.length > 0;
  if (matches.length === 0) setText($("ticker-empty"), emptyText());
  fitTeamNames(matchList.views.values());

  // Take the next goal highlight off when its minute is over.
  clearTimeout(highlightTimer);
  const ends = [...highlights.values()].flatMap((sides) => Object.values(sides));
  if (ends.length) highlightTimer = setTimeout(renderTicker, Math.min(...ends) - now + 50);
}

/** Fit all names again: the width, the font or the visibility of the match list changed. */
function refitNames() {
  fitTeamNames([...matchList.views.values(), ...goalList.views.values()], { all: true });
}

function initNameFit() {
  let width = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === width) return;
    width = window.innerWidth;
    refitNames();
  });
  document.fonts.addEventListener("loadingdone", refitNames);
}

/** Focus a match's score button (after its detail was closed). */
function focusScore(matchId) {
  $("ticker").querySelector(`[data-detail="${CSS.escape(matchId)}"]`)?.focus({ preventScroll: true });
}

function emptyText() {
  if (ui.query) return `Kein Team gefunden für „${ui.query}“.`;
  if (ui.leagues && ui.leagues.size === 0) return "Keine Liga ausgewählt.";
  if (ui.filter.topOnly && ui.tab === "all") return "Gerade keine Spiele in den Top-Ligen. Schalte „Nur Top-Ligen“ aus, um alle Spiele weltweit zu sehen.";
  return { live: "Gerade läuft kein Spiel.", upcoming: "Keine anstehenden Spiele.", finished: "Noch keine beendeten Spiele." }[ui.tab] ?? "Keine Spiele.";
}

const goalList = new KeyedList($("goals-list"), { key: (event) => event.id, create: () => new GoalEntry() });

function renderGoals() {
  const events = shownEvents(state, ui.leagues);
  $("goals-empty").hidden = events.length > 0;
  goalList.render(events);
  fitTeamNames(goalList.views.values()); // the closed sheet is laid out too, so this also fits it for opening
  ui.freshIds.clear();
}

/** One line of "Letzte Tore": a goal or a red card. It only changes when VAR takes it back or details arrive later. */
class GoalEntry {
  constructor() {
    this.node = h("li");
    this.teams = {}; // names by side, see `fitTeamNames`
    this.shown = null;
  }

  update(event) {
    const league = leagueOf(event.league);
    const shown = JSON.stringify([event, league]);
    if (shown === this.shown) return;
    const fresh = this.shown === null && ui.freshIds.has(event.id);
    this.shown = shown;
    setClass(this.node, `goal${event.cancelled ? " cancelled" : ""}${fresh ? " fresh" : ""}`);
    this.node.style.setProperty("--league", league.color);
    const details = describeEvent(event);
    const time = new Date(event.detected_at).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
    this.node.title = [`${league.name} (${countryLabel(league)})`, details.label, details.player, `${time} Uhr`].filter(Boolean).join(" · ");
    const minute = formatMinute(event.minute, event.added_time);
    const short = shortTeamNames(event.home, event.away);
    const team = (side) => {
      const view = teamName(`g-name${event.side === side ? " g-by" : ""}`);
      setText(view.full, event[side]);
      setText(view.short, short[side]);
      setAttr(view.short, "title", event[side]); // only on the short form: on the desktop the line's own tooltip stays
      this.teams[side] = view;
      return h("span", { class: `g-team g-${side}` }, view.name);
    };
    this.node.replaceChildren(
      h("span", { class: "g-country", text: countryCode(league) }),
      ...(minute ? [h("span", { class: "g-minute", text: minute })] : []),
      team("home"),
      h("b", { class: "g-score", text: `${event.score.home}:${event.score.away}` }),
      team("away"),
      h("span", { class: `tl-icon tl-${details.icon}`, role: "img", "aria-label": details.label }),
      ...(details.player ? [h("span", { class: `g-scorer g-scorer-${event.side}`, text: details.player })] : []),
    );
  }
}

/** Symbol, its name and the player for a line of "Letzte Tore". */
function describeEvent(event) {
  const player = event.player ? `${event.player} ${goalKindLabel(event.goal_kind)}`.trim() : "";
  const red = event.type === "red_card";
  if (event.cancelled) return { icon: "var", label: red ? "Rote Karte vom VAR zurückgenommen" : "Tor vom VAR zurückgenommen", player };
  return red ? { icon: "red_card", label: "Rote Karte", player } : { icon: "goal", label: "Tor", player };
}

function renderCounts() {
  const counts = tabCounts(state, { query: ui.query, leagues: ui.leagues });
  for (const tab of document.querySelectorAll(".tab")) {
    setText(tab.querySelector(".tab-n"), `(${counts[tab.dataset.filter]})`);
  }
  let live = 0;
  for (const match of state.matches.values()) if (phaseOf(match) === "live") live += 1;
  setText($("live-count").querySelector("b"), live);
}

function renderAll() {
  if (!state) return;
  updateVisibleLeagues();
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
// live data already carries; updated live like everything else. Matches that were
// over before the server started have none: the backend loads them on demand.

function openDetail(matchId) {
  ui.detailId = matchId;
  const match = state.matches.get(matchId);
  if (match && eventsMissing(match)) loadTimeline(matchId);
  renderDetail();
  const dialog = $("match-detail");
  if (!dialog.open) dialog.showModal();
  $("md-close").focus();
}

async function loadTimeline(matchId) {
  ui.loadingTimeline = matchId;
  let timeline = [];
  try {
    const response = await fetch(api(`/api/matches/${encodeURIComponent(matchId)}/timeline`), { headers: { Accept: "application/json" } });
    if (response.ok) timeline = await response.json();
  } catch {
    // Offline: the dialog says that there are no event data.
  }
  const match = state.matches.get(matchId);
  if (match && timeline.length && !match.timeline?.length) state.matches.set(matchId, { ...match, timeline });
  if (ui.loadingTimeline !== matchId) return;
  ui.loadingTimeline = null;
  renderDetail();
}

/** The parts of the open dialog that change: { key, teams, score, note, timeline, shownTimeline }. */
let detail = { key: null };

function renderDetail() {
  if (!ui.detailId || !state) return;
  const match = state.matches.get(ui.detailId);
  if (!match) {
    if (detail.key === "gone") return;
    detail = { key: "gone" };
    $("md-body").replaceChildren(h("p", { class: "md-empty", text: "Dieses Spiel ist nicht mehr in der Liste." }));
    return;
  }
  const phase = phaseOf(match);
  const league = leagueOf(match.league);
  // The frame is only built again for another match, at kickoff or when names, crests or the kickoff time change.
  const key = JSON.stringify([match.id, phase === "upcoming", match.home, match.away, league, match.kickoff]);
  if (detail.key !== key) buildDetail(match, league, key);
  if (phase === "upcoming") return;

  const ht = match.halftime_score ? `Halbzeit ${match.halftime_score.home}:${match.halftime_score.away}` : "";
  setClass(detail.teams, `md-teams is-${phase}`);
  setText(detail.score, `${match.score.home}:${match.score.away}`);
  setText(detail.note, [statusLabel(match), ht].filter(Boolean).join(" · "));
  const shownTimeline = JSON.stringify([match.timeline ?? [], ui.loadingTimeline === match.id, emptyTimelineText(match)]);
  if (detail.shownTimeline !== shownTimeline) {
    detail.shownTimeline = shownTimeline;
    detail.timeline.replaceChildren(renderTimeline(match));
  }
}

function buildDetail(match, league, key) {
  const head = h(
    "div",
    { class: "md-league", "--league": league.color },
    leagueLogoIcon(league),
    h("span", { class: "league-name", text: league.name }),
    h("span", { class: "country", text: countryLabel(league) }),
  );
  if (phaseOf(match) === "upcoming") {
    detail = { key };
    $("md-body").replaceChildren(
      head,
      h("div", { class: "md-teams" }, h("span", { class: "md-home", text: match.home.name }), h("span", { class: "md-vs", text: "–" }), h("span", { class: "md-away", text: match.away.name })),
      h("p", { class: "md-kickoff" }, "Anstoß: ", h("b", { text: formatKickoffLong(match.kickoff) })),
    );
    return;
  }
  const score = h("b");
  const note = h("small");
  const teams = h(
    "div",
    {},
    h("span", { class: "md-home" }, teamCrest(match.home), h("span", { text: match.home.name })),
    h("span", { class: "md-score" }, score, note),
    h("span", { class: "md-away" }, h("span", { text: match.away.name }), teamCrest(match.away)),
  );
  const timeline = h("div");
  detail = { key, teams, score, note, timeline, shownTimeline: null };
  $("md-body").replaceChildren(head, teams, timeline);
}

function renderTimeline(match) {
  const timeline = match.timeline ?? [];
  if (timeline.length === 0) {
    return h("p", { class: "md-empty", text: ui.loadingTimeline === match.id ? "Lade Ereignisse…" : emptyTimelineText(match) });
  }
  const { events, shootout } = splitShootout(timeline);
  const rows = [];
  let secondHalf = false;
  for (const event of events) {
    if (!secondHalf && event.minute > 45) {
      secondHalf = true;
      rows.push(h("li", { class: "md-break", text: "2. Halbzeit" }));
    }
    rows.push(renderTimelineRow({ [event.side]: event }, formatMinute(event.minute, event.added_time)));
  }
  if (shootout.length) rows.push(h("li", { class: "md-break", text: "Elfmeterschießen" }));
  shootout.forEach((round, index) => rows.push(renderTimelineRow(round, `${index + 1}.`)));
  return h("ol", { class: "md-timeline", "aria-label": "Spielverlauf" }, rows);
}

function renderTimelineRow({ home, away }, middle) {
  return h(
    "li",
    { class: "md-row" },
    h("div", { class: "md-side md-side-home" }, home && renderTimelineEvent(home)),
    h("span", { class: "md-minute", text: middle }),
    h("div", { class: "md-side md-side-away" }, away && renderTimelineEvent(away)),
  );
}

function renderTimelineEvent(event) {
  const info = describeTimelineEvent(event);
  return h(
    "div",
    { class: `md-event${event.cancelled ? " cancelled" : ""}` },
    h("span", { class: `tl-icon tl-${info.icon}`, title: info.label, "aria-label": info.label, role: "img" }),
    h("span", { class: "tl-text" }, h("span", { class: "tl-title", text: info.title }), info.lines.map((line) => h("span", { class: "tl-line", text: line }))),
  );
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
    if (ui.detailId) focusScore(ui.detailId);
    ui.detailId = null;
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
    ui.freshIds.add(goal.id);
    if (prefs.get("toasts", true) && !ui.sheetOpen) goalToast(goal);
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
}

function goalToast(goal) {
  const league = leagueOf(goal.league);
  const scorer = goal.player ? ` · ${goal.player}` : "";
  showToast("TOR", `${league.name} · ${formatMinute(goal.minute, goal.added_time)}${scorer}`, `${goal.home} ${goal.score.home}:${goal.score.away} ${goal.away}`);
}

/** A small message at the edge of the page: badge, details, and the news itself. */
function showToast(badge, head, line) {
  const toast = h(
    "div",
    { class: "toast", role: "status" },
    h(
      "div",
      { class: "toast-head" },
      h("span", { class: "toast-badge", text: badge }),
      h("span", { text: head }),
    ),
    h("div", { class: "toast-line", text: line }),
  );
  const box = $("toasts");
  box.prepend(toast);
  while (box.children.length > 4) box.lastElementChild.remove();
  setTimeout(() => toast.remove(), TOAST_MS);
}

// --- Live sync ------------------------------------------------------------------

const sync = new LiveSync({
  streamUrl: api("/api/stream"),
  async fetchSnapshot(signal) {
    const response = await fetch(api("/api/matches"), { headers: { Accept: "application/json" }, signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  },
  classify: (batch) => classifyBatch(state, batch),
  isBehind: (hello) => !state || isBehind(state, hello),
  onSnapshot,
  onBatch(batch) {
    const goals = applyBatch(state, batch);
    updateVisibleLeagues(); // the batch may bring new leagues
    alertGoals(goals);
    for (const event of batch.events) if (event.type === "red_card") ui.freshIds.add(event.id); // no sound, no toast
    renderAll();
    accounts?.onMatches(batch.matches.map((match) => match.id));
  },
  onConn: setConn,
});

// --- Version 2: "Meine Scheine" and assistant ---------------------------------------

let accounts = null; // the running account area, see account.js

/** Load the account area. Only when the server has it (ENABLE_ACCOUNTS) and serves this page. */
async function startAccounts() {
  const { initAccounts } = await import("./account.js");
  accounts = initAccounts({
    recentGoals: () => state.recentGoals,
    onMatchList: refitNames, // names that changed while the list was hidden had no width to fit
    /** News about an own tip: always a ding, the toast only if toasts are on. */
    notify(badge, head, line) {
      if (soundPrefs.on) sound.play("ding");
      if (prefs.get("toasts", true)) showToast(badge, head, line);
    },
  });
}

/** Merge the full state into the page. */
function onSnapshot(snapshot) {
  serverOffsetMs = Date.parse(snapshot.generated_at) - Date.now();
  if (state && state.stream === snapshot.stream && snapshot.version < state.version) return; // batches were faster
  const missed = state ? goalsMissed(state, snapshot) : [];
  const first = state === null;
  state = stateFromSnapshot(snapshot);
  if (first) {
    initLeagues();
    if (snapshot.accounts && !API_BASE) startAccounts();
  }
  updateVisibleLeagues();
  alertGoals(missed);
  renderAll();
  accounts?.onMatches();
}

function setConn(conn) {
  const el = $("conn");
  el.dataset.state = conn;
  setText(el, { live: "live", connecting: "verbinde…", error: "getrennt – neuer Versuch…" }[conn]);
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
      h("button", { type: "button", class: "link-btn", "data-all": "1", text: "alle" }),
      h("button", { type: "button", class: "link-btn", "data-all": "0", text: "keine" }),
    ),
    h(
      "label",
      { class: "lf-switch" },
      h("input", { type: "checkbox", role: "switch", "data-kind": "top-only", checked: ui.filter.topOnly }),
      h("span", { class: "lf-switch-track", "aria-hidden": "true" }),
      h("span", { text: "Nur Top-Ligen" }),
    ),
  );
  box.addEventListener("change", (e) => {
    const input = e.target;
    const kind = input.dataset?.kind;
    if (kind === "top") toggle(ui.filter.hiddenTop, input.value, !input.checked);
    else if (kind === "top-only") ui.filter.topOnly = input.checked;
    else return;
    saveLeagues();
  });
  box.addEventListener("click", (e) => {
    const all = e.target.dataset?.all;
    if (all === undefined) return;
    ui.filter.hiddenTop = new Set(all === "1" ? [] : topKeys);
    for (const input of box.querySelectorAll('input[data-kind="top"]')) input.checked = all === "1";
    saveLeagues();
  });
}

// The eight top leagues of the old league filter, for migrating its saved selection.
const LEGACY_TOP_KEYS = ["bl1", "bl2", "pl", "laliga", "seriea", "ligue1", "ucl", "uel"];

function toggle(set, value, present) {
  if (present) set.add(value);
  else set.delete(value);
}

function saveLeagues() {
  prefs.set("hiddenTopLeagues", [...ui.filter.hiddenTop]);
  prefs.set("topOnly", ui.filter.topOnly);
  renderAll();
}

function updateLeagueCount() {
  const { hiddenTop, topOnly } = ui.filter;
  let text = "";
  if (topOnly) text = "(nur Top)";
  else if (hiddenTop.size) text = "(gefiltert)";
  setText($("league-filter-count"), text);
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
  let pageHash = ""; // what was in the address before the modal
  const openFromHash = (e) => {
    const id = location.hash.slice(1);
    if (!MODALS.includes(id)) return;
    const before = e?.oldURL ? new URL(e.oldURL).hash : "";
    if (!MODALS.includes(before.slice(1))) pageHash = before;
    for (const other of MODALS) if (other !== id && $(other).open) $(other).close();
    if (!$(id).open) $(id).showModal();
  };
  for (const id of MODALS) {
    const dialog = $(id);
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) dialog.close(); // click on the backdrop
    });
    dialog.addEventListener("close", () => {
      if (location.hash === `#${id}`) history.replaceState(null, "", location.pathname + location.search + pageHash);
    });
  }
  window.addEventListener("hashchange", openFromHash);
  openFromHash(null);
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) document.title = "Lastgoals24 – Live-Ergebnisse mit den letzten Toren";
});

$("footer-year").textContent = String(new Date().getFullYear());
initTabs();
initSound();
initTheme();
initGoalsBox();
initModals();
initDetail();
initNameFit();
sync.start();
