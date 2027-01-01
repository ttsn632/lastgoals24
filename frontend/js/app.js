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
import { flagIcon, leagueLogoIcon, lineIcon, speakerIcon } from "./icons.js";
import { shortTeamNames } from "./names.js";
import { fitTeamNames, MatchRow, teamCrest, teamName } from "./rows.js";
import { GoalSound, soundSettings } from "./sound.js";
import { applyBatch, classifyBatch, dayFromResponse, goalHighlights, goalsMissed, isBehind, matchesForDay, matchesForTab, shownEvents, stateFromSnapshot, tabCounts, unknownLeague, updateDay, visibleLeagueKeys } from "./state.js";
import { LiveSync } from "./sync.js";
import { tvLine } from "./tv.js";
import { dayIn, dayLabel, dayRange, formatDay, isDay, neighbourDay, parseView, viewSearch } from "./view.js";

const ALERT_MAX_AGE_MS = 90_000; // do not ring for goals older than this (e.g. after a reconnect)
const TOAST_MS = 5000;
const DAY_STALE_MS = 10 * 60_000; // another day is loaded again after this long (the server answers from its cache)
const CLOCK_MS = 60_000; // how often to look for midnight and a stale day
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
  view: { day: null, tab: null }, // what the address says, see view.js
  tab: "live", // the tab shown for it, recomputed on every render
  autoTab: null, // the tab today opened with while none is chosen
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
const days = new Map(); // other days loaded so far: "YYYY-MM-DD" -> see dayFromResponse
const dayRequests = new Map(); // day -> "loading" or "failed"
const sound = new GoalSound();
const soundPrefs = soundSettings({ on: prefs.get("soundOn", null), kind: prefs.get("soundKind", null), legacy: prefs.get("sound", null) });

// --- Rendering ------------------------------------------------------------------

const today = () => dayIn(state?.timezone ?? "Europe/Berlin", Date.now() + serverOffsetMs);

/** The other day that is shown, null for today (also when midnight made it today). */
function otherDay() {
  return ui.view.day === today() ? null : ui.view.day;
}

/** The matches of the other day that is shown; undefined for today or while they are not loaded. */
const dayData = () => days.get(otherDay());

function leagueOf(key) {
  return state.leagues.get(key) ?? dayData()?.leagues.get(key) ?? unknownLeague(key);
}

function matchOf(id) {
  return state.matches.get(id) ?? dayData()?.matches.get(id);
}

/** Recompute which leagues are shown (top-league checkboxes, "Nur Top-Ligen"). */
function updateVisibleLeagues() {
  ui.leagues = visibleLeagueKeys(state, ui.filter, dayData());
}

/**
 * Which tab is shown. Unless the visitor chose one, today opens with the running
 * matches, and with all matches if none is running or the last one has ended.
 */
function updateTab() {
  if (ui.view.tab || otherDay() || !state) {
    ui.tab = ui.view.tab ?? (otherDay() ? "all" : "live");
    return;
  }
  if (ui.autoTab !== "all") ui.autoTab = tabCounts(state, { leagues: ui.leagues }).live > 0 ? "live" : "all";
  ui.tab = ui.autoTab;
  if (ui.tab === "all" && parseView(location.search, today()).tab === "live") {
    ui.view = { day: null, tab: "all" };
    history.replaceState(null, "", `${location.pathname}${viewSearch(ui.view, location.search)}${location.hash}`);
  }
}

function shownMatches() {
  const filter = { tab: ui.tab, query: ui.query, leagues: ui.leagues };
  if (!otherDay()) return matchesForTab(state, filter);
  return dayData() ? matchesForDay(dayData(), filter) : [];
}

/** Address of a match page, null for a match that has none. */
function pageUrl(id) {
  const has = state.matches.has(id) || dayData()?.pages.has(id);
  return has ? api(`/spiel/${encodeURIComponent(id)}`) : null;
}

const matchList = new KeyedList($("ticker"), { key: ({ match }) => match.id, create: () => new MatchRow({ pageUrl }) });
let highlightTimer = null;

function renderTicker() {
  const now = Date.now() + serverOffsetMs;
  const highlights = goalHighlights(state, now);
  const matches = shownMatches();
  matchList.render(matches.map((match) => ({ match, league: leagueOf(match.league), goal: highlights.get(match.id), chance: state.chances.get(match.id) })));
  $("ticker").hidden = matches.length === 0;
  $("ticker-empty").hidden = matches.length > 0;
  if (matches.length === 0) setText($("ticker-empty"), emptyText());
  fitTeamNames(matchList.views.values());

  // Take the next goal highlight off when its minute is over.
  clearTimeout(highlightTimer);
  const ends = [...highlights.values()].flatMap((sides) => Object.values(sides));
  if (ends.length) highlightTimer = setTimeout(renderTicker, Math.min(...ends) - now + 50);
}

function initNameFit() {
  const refit = () => fitTeamNames([...matchList.views.values(), ...goalList.views.values()], { all: true });
  let width = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === width) return;
    width = window.innerWidth;
    refit();
  });
  document.fonts.addEventListener("loadingdone", refit);
}

/** Focus a match's score button (after its detail was closed). */
function focusScore(matchId) {
  $("ticker").querySelector(`[data-detail="${CSS.escape(matchId)}"]`)?.focus({ preventScroll: true });
}

function emptyText() {
  const day = otherDay();
  if (day && !dayData()) {
    const { first, last } = shownRange();
    if (day < first || day > last) return `Für diesen Tag gibt es hier keine Spiele. Wählbar ist ${formatDay(first)} bis ${formatDay(last)}.`;
    return dayRequests.get(day) === "failed" ? "Die Spiele dieses Tages lassen sich gerade nicht laden. Wir versuchen es gleich noch mal." : "Lade Spiele…";
  }
  if (ui.query) return `Kein Team gefunden für „${ui.query}“.`;
  if (ui.leagues && ui.leagues.size === 0) return "Keine Liga ausgewählt.";
  if (day && ui.filter.topOnly) return "An diesem Tag keine Spiele in den Top-Ligen. Schalte „Nur Top-Ligen“ aus, um alle Spiele weltweit zu sehen.";
  if (day) return { upcoming: "Keine anstehenden Spiele an diesem Tag.", finished: "Keine beendeten Spiele an diesem Tag." }[ui.tab] ?? "Keine Spiele an diesem Tag.";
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
  const filter = { query: ui.query, leagues: ui.leagues };
  const counts = tabCounts(state, filter); // "Live" always counts today's
  if (otherDay()) {
    for (const tab of ["all", "finished", "upcoming"]) counts[tab] = dayData() && matchesForDay(dayData(), { ...filter, tab }).length;
  }
  for (const tab of document.querySelectorAll(".tab")) {
    const count = counts[tab.dataset.filter];
    setText(tab.querySelector(".tab-n"), count === undefined ? "" : `(${count})`);
  }
  let live = 0;
  for (const match of state.matches.values()) if (phaseOf(match) === "live") live += 1;
  setText($("live-count").querySelector("b"), live);
}

/** The days that can be chosen. */
function shownRange() {
  return dayRange(today(), state?.dayRange ?? { back: 7, ahead: 14 });
}

function renderDayBar({ chosen = false } = {}) {
  const now = today();
  const day = ui.view.day ?? now;
  const range = shownRange();
  const label = dayLabel(day, now);
  setText($("day-name"), label.name);
  setText($("day-date"), label.date);
  $("day-prev").disabled = neighbourDay(day, -1, range) === null;
  $("day-next").disabled = neighbourDay(day, 1, range) === null;
  const input = $("day-input");
  setAttr(input, "min", range.first);
  setAttr(input, "max", range.last);
  if (chosen || document.activeElement !== input) input.value = day; // an update must not disturb typing
}

function renderTabs() {
  for (const tab of document.querySelectorAll(".tab")) setAttr(tab, "aria-selected", String(tab.dataset.filter === ui.tab));
}

function renderAll() {
  renderDayBar();
  if (state) {
    if (dayData()) updateDay(dayData(), state);
    updateVisibleLeagues();
  }
  updateTab();
  renderTabs();
  if (!state) return;
  updateLeagueCount();
  renderTicker();
  renderGoals();
  renderCounts();
  renderDetail();
}

// --- Match detail ("Spielstatistik") ---------------------------------------------
//
// Opened by the score in the middle of a match row (the team names link to the
// match page). Shows the match's timeline
// (goals, cards incl. yellow, substitutions, VAR, missed penalties), which the
// live data already carries; updated live like everything else. Matches that were
// over before the server started have none: the backend loads them on demand.

function openDetail(matchId) {
  ui.detailId = matchId;
  const match = matchOf(matchId);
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
  for (const { matches } of [state, ...days.values()]) {
    const match = matches.get(matchId);
    if (match && timeline.length && !match.timeline?.length) matches.set(matchId, { ...match, timeline });
  }
  if (ui.loadingTimeline !== matchId) return;
  ui.loadingTimeline = null;
  renderDetail();
}

/** The parts of the open dialog that change: { key, teams, score, note, timeline, shownTimeline }. */
let detail = { key: null };

function renderDetail() {
  if (!ui.detailId || !state) return;
  const match = matchOf(ui.detailId);
  if (!match) {
    if (detail.key === "gone") return;
    detail = { key: "gone" };
    $("md-body").replaceChildren(h("p", { class: "md-empty", text: "Dieses Spiel ist nicht mehr in der Liste." }));
    return;
  }
  const phase = phaseOf(match);
  const league = leagueOf(match.league);
  const tv = tvLine(state.tv, league, match);
  // The frame is only built again for another match, at kickoff or when names, crests, the kickoff time or the channels change.
  const key = JSON.stringify([match.id, phase === "upcoming", match.home, match.away, league, match.kickoff, tv]);
  if (detail.key !== key) buildDetail(match, league, tv, key);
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

function buildDetail(match, league, tv, key) {
  const head = h(
    "div",
    { class: "md-league", "--league": league.color },
    leagueLogoIcon(league),
    h("span", { class: "league-name", text: league.name }),
    h("span", { class: "country", text: countryLabel(league) }),
  );
  const channels = tv && h("p", { class: "md-tv" }, tv, h("small", { text: state.tv.note }));
  if (phaseOf(match) === "upcoming") {
    detail = { key };
    $("md-body").replaceChildren(
      head,
      h("div", { class: "md-teams" }, h("span", { class: "md-home", text: match.home.name }), h("span", { class: "md-vs", text: "–" }), h("span", { class: "md-away", text: match.away.name })),
      h("p", { class: "md-kickoff" }, "Anstoß: ", h("b", { text: formatKickoffLong(match.kickoff) })),
      ...(channels ? [channels] : []),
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
  $("md-body").replaceChildren(head, teams, ...(channels ? [channels] : []), timeline);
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
  },
  onConn: setConn,
});

/** Merge the full state into the page. */
function onSnapshot(snapshot) {
  serverOffsetMs = Date.parse(snapshot.generated_at) - Date.now();
  if (state && state.stream === snapshot.stream && snapshot.version < state.version) return; // batches were faster
  const missed = state ? goalsMissed(state, snapshot) : [];
  const first = state === null;
  state = stateFromSnapshot(snapshot);
  if (first) initLeagues();
  updateVisibleLeagues();
  alertGoals(missed);
  renderAll();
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

// --- Day and tab ------------------------------------------------------------------

/** Show a view the visitor chose and put it into the address. */
function choose(view) {
  const search = viewSearch(view, location.search);
  if (search !== viewSearch(ui.view, location.search)) history.pushState(null, "", `${location.pathname}${search}`);
  show(view);
}

function show(view) {
  ui.view = view;
  ui.autoTab = null;
  renderDayBar({ chosen: true });
  renderAll();
  loadDay();
}

/** Show the view in the address. A link to Live opens like today does: with all matches if none is running. */
function showAddress() {
  const view = parseView(location.search, today());
  show({ ...view, tab: view.tab === "live" ? null : view.tab });
}

/** Show a day. The tab stays if that day can have such matches. */
function chooseDay(day) {
  const now = today();
  const pointless = ui.tab === "live" || (ui.tab === "finished" && day > now) || (ui.tab === "upcoming" && day < now);
  choose({ day: day === now ? null : day, tab: pointless ? null : ui.tab });
}

/** Load the other day that is shown, unless it is known and recent. */
async function loadDay() {
  const day = otherDay();
  const { first, last } = shownRange();
  if (!day || day < first || day > last || dayRequests.get(day) === "loading") return;
  if (Date.now() - (days.get(day)?.loadedAt ?? -Infinity) < DAY_STALE_MS) return;
  dayRequests.set(day, "loading");
  try {
    const response = await fetch(api(`/api/days/${day}`), { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    days.set(day, dayFromResponse(await response.json(), Date.now(), days.get(day)));
    dayRequests.delete(day);
  } catch {
    dayRequests.set(day, "failed"); // `initDays` tries again; a day that was loaded before stays
  }
  if (otherDay() === day) renderAll();
}

function initDays() {
  $("day-prev").append(lineIcon("previous"));
  $("day-next").append(lineIcon("next"));
  $("day-pick").prepend(lineIcon("calendar"));
  const step = (by) => {
    const day = neighbourDay(ui.view.day ?? today(), by, shownRange());
    if (day) chooseDay(day);
  };
  $("day-prev").addEventListener("click", () => step(-1));
  $("day-next").addEventListener("click", () => step(1));

  const input = $("day-input");
  input.addEventListener("click", () => {
    try {
      input.showPicker(); // a click opens the calendar by itself only on phones and in Chrome
    } catch {
      // Not available: the date can still be typed.
    }
  });
  input.addEventListener("change", () => {
    if (isDay(input.value)) chooseDay(input.value);
  });
  input.addEventListener("blur", () => renderDayBar());

  window.addEventListener("popstate", () => {
    if (viewSearch(parseView(location.search, today())) !== viewSearch(ui.view)) showAddress(); // not for #impressum and the like
  });
  const tick = () => {
    if (document.hidden) return;
    renderAll(); // midnight changes what "Heute" is
    loadDay();
  };
  document.addEventListener("visibilitychange", tick);
  setInterval(tick, CLOCK_MS);
  showAddress();
}

function initTabs() {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.addEventListener("click", () => {
      const chosen = tab.dataset.filter;
      if (chosen === ui.tab) return;
      choose({ day: chosen === "live" ? null : otherDay(), tab: chosen }); // running matches are always today's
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

$("footer-year").textContent = String(new Date().getFullYear());
initDays();
initTabs();
initSound();
initTheme();
initGoalsBox();
initModals();
initDetail();
initNameFit();
sync.start();
