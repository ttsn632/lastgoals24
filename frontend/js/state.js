// Pure state helpers: no DOM, no network. Tested with `node --test` (tests/js).
//
// The server decides the order of the match list (see backend/ordering.py) and
// sends it as `layout`: three sections (active, finished, archived), each a list
// of league blocks with match ids. The client filters it and shows one plain list.
//
// Leagues: the fixed top leagues (`top: true`) plus every other competition the
// data provider reports, created on the fly by the backend. New leagues arrive
// in a batch's `leagues` before the matches that need them.

import { matchesFilter } from "./format.js";

/** Build a fresh client state from the GET /api/matches response. */
export function stateFromSnapshot(snapshot) {
  return {
    stream: snapshot.stream,
    version: snapshot.version,
    provider: snapshot.provider,
    leagues: new Map(snapshot.leagues.map((l) => [l.key, l])),
    matches: new Map(snapshot.matches.map((m) => [m.id, m])),
    layout: snapshot.layout,
    chances: chancesByMatch(snapshot.chances),
    tv: snapshot.tv ?? null, // channels by country and league, see tv.js
    recentGoalsLimit: snapshot.recent_goals_limit,
    goalBufferSize: snapshot.goal_buffer_size,
    timezone: snapshot.timezone ?? "Europe/Berlin", // an older backend does not send these three
    dayRange: { back: snapshot.days_back ?? 0, ahead: snapshot.days_ahead ?? 0 },
    recentGoals: [...snapshot.recent_goals],
    recentRedCards: [...(snapshot.recent_red_cards ?? [])],
  };
}

/** Running goal teasers: match id -> side of the team with the "Großchance". */
function chancesByMatch(chances = []) {
  return new Map(chances.map((chance) => [chance.match_id, chance.side]));
}

/**
 * Decide what to do with an incoming SSE `changes` batch.
 * Returns "apply", "ignore" (old or duplicate) or "reload" (gap / server restart).
 */
export function classifyBatch(state, batch) {
  if (!state || batch.stream !== state.stream) return "reload";
  if (batch.version <= state.version) return "ignore";
  if (batch.version === state.version + 1) return "apply";
  return "reload";
}

/** Does the server (its greeting or a batch) know more than this state? */
export function isBehind(state, { stream, version }) {
  return stream !== state.stream || version > state.version;
}

/**
 * Goals a full reload brings that this client has not seen yet, oldest first.
 * They were missed while the page was asleep or arrived together with the reload.
 */
export function goalsMissed(state, snapshot) {
  const known = new Set(state.recentGoals.map((g) => g.id));
  return snapshot.recent_goals.filter((g) => !g.cancelled && !known.has(g.id)).reverse();
}

export const GOAL_HIGHLIGHT_MS = 60_000;

/**
 * Which matches had a goal within the last minute: match id -> { home, away },
 * each the time the highlight ends (absent when that side did not score).
 * A goal taken back by VAR does not count.
 */
export function goalHighlights(state, now) {
  const highlights = new Map();
  for (const goal of state.recentGoals) {
    const until = Date.parse(goal.detected_at) + GOAL_HIGHLIGHT_MS;
    if (goal.cancelled || !(until > now)) continue;
    const sides = highlights.get(goal.match_id) ?? {};
    sides[goal.side] = Math.max(sides[goal.side] ?? 0, until);
    highlights.set(goal.match_id, sides);
  }
  return highlights;
}

/** Apply a batch in place. Returns the goal events that are new to this client. */
export function applyBatch(state, batch) {
  for (const league of batch.leagues ?? []) state.leagues.set(league.key, league);
  for (const match of batch.matches) {
    // A match without `timeline` has the same events as before.
    state.matches.set(match.id, match.timeline ? match : { ...match, timeline: state.matches.get(match.id)?.timeline });
  }
  for (const id of batch.removed) state.matches.delete(id);
  if (batch.layout) state.layout = batch.layout;
  if (batch.chances) state.chances = chancesByMatch(batch.chances); // always all that are running
  state.version = batch.version;

  const freshGoals = [];
  for (const event of batch.events) {
    if (event.type === "goal") {
      if (state.recentGoals.some((g) => g.id === event.id)) continue;
      state.recentGoals.unshift(event);
      freshGoals.push(event);
    } else if (event.type === "goal_cancelled") {
      const target = event.cancels
        ? state.recentGoals.find((g) => g.id === event.cancels)
        : cancelledGoal(state.recentGoals, event);
      if (target) target.cancelled = true;
    } else if (event.type === "red_card") {
      if (!state.recentRedCards.some((c) => c.id === event.id)) state.recentRedCards.unshift(event);
    } else if (event.type === "red_card_cancelled") {
      const target = state.recentRedCards.find((c) => c.id === event.cancels);
      if (target) target.cancelled = true;
    }
  }
  state.recentRedCards.length = Math.min(state.recentRedCards.length, state.goalBufferSize);
  state.recentGoals.length = Math.min(state.recentGoals.length, state.goalBufferSize);
  return freshGoals;
}

/**
 * Entries for the "Letzte Tore" box, newest first: goals and red cards. The league
 * filter comes first, then the display limit. Of the same poll, goals come first.
 */
export function shownEvents(state, leagues = null) {
  const events = [...state.recentGoals, ...state.recentRedCards].filter((e) => !leagues || leagues.has(e.league));
  // Array.sort is stable, so goals keep the server's order among themselves.
  return events.sort((a, b) => Date.parse(b.detected_at) - Date.parse(a.detected_at)).slice(0, state.recentGoalsLimit);
}

/**
 * Same order as the server, among the open goals of that match and team, newest first:
 * same minute and scorer, else same scorer, else the newest goal without a scorer,
 * else (only for a cancellation without a scorer) the newest open goal.
 */
function cancelledGoal(recentGoals, event) {
  const open = recentGoals.filter((g) => g.match_id === event.match_id && g.side === event.side && !g.cancelled);
  const player = event.player ?? null;
  const rules = [
    (g) => g.minute === event.minute && (g.added_time ?? null) === (event.added_time ?? null) && (g.player ?? null) === player,
    (g) => player !== null && g.player === player,
    (g) => g.player == null,
    () => player === null,
  ];
  for (const rule of rules) {
    const target = open.find(rule);
    if (target) return target;
  }
  return undefined;
}

/**
 * Matches to list for a tab, top to bottom, as one list without any groups.
 * - all: live + upcoming, then the recently finished ones
 * - live / upcoming: only those
 * - finished: everything finished, including matches already gone from "all"
 */
export function matchesForTab(state, { tab = "all", query = "", leagues = null } = {}) {
  const { active, finished, archived } = state.layout;
  const blocks = { all: [...active, ...finished], finished: [...finished, ...archived] }[tab] ?? active;
  const phaseTab = tab === "finished" ? "all" : tab; // the server decides what counts as finished
  return blocks
    .flatMap((block) => block.matches)
    .map((id) => state.matches.get(id))
    .filter((match) => match && matchesFilter(match, { tab: phaseTab, query, leagues }));
}

/** Number of matches each tab would show. */
export function tabCounts(state, { query = "", leagues = null } = {}) {
  const count = (tab) => matchesForTab(state, { tab, query, leagues }).length;
  return { all: count("all"), live: count("live"), finished: count("finished"), upcoming: count("upcoming") };
}

// --- Other days -------------------------------------------------------------------
//
// The live state only holds today. Another day is loaded once (GET /api/days/{day})
// and shown as one list in the server's order, finished matches included.

/**
 * Build a day from the GET /api/days/{day} response. It never carries events, so those
 * that `known`, the day as it was loaded before, already has are kept.
 */
export function dayFromResponse(response, loadedAt, known = null) {
  const withEvents = (match) => {
    const timeline = known?.matches.get(match.id)?.timeline;
    return timeline?.length && !match.timeline?.length ? { ...match, timeline } : match;
  };
  return {
    day: response.day,
    leagues: new Map(response.leagues.map((l) => [l.key, l])),
    matches: new Map(response.matches.map((m) => [m.id, withEvents(m)])), // in display order
    pages: new Set(response.pages), // ids of the matches with a match page
    loadedAt,
  };
}

/**
 * Take over matches of the day that are in the live state: yesterday's late matches
 * are still running after midnight. They keep their last state when they leave it.
 */
export function updateDay(day, state) {
  for (const id of day.matches.keys()) {
    const live = state.matches.get(id);
    if (live) day.matches.set(id, live);
  }
}

/** Matches of another day to list for a tab. */
export function matchesForDay(day, { tab = "all", query = "", leagues = null } = {}) {
  return [...day.matches.values()].filter((match) => matchesFilter(match, { tab, query, leagues }));
}

// --- League filter --------------------------------------------------------------
//
// filter = { hiddenTop: Set of top league keys switched off,
//            topOnly: bool ("Nur Top-Ligen", default off = all matches) }

/** A stand-in for a league the client does not know (never expected, but safe). */
export function unknownLeague(key) {
  return { key, name: key, short: key, country: "", flag: "", color: "#555555", top: false, logo: null };
}

/** Is a league shown under the current filter? */
export function leagueVisible(league, { hiddenTop = new Set(), topOnly = false } = {}) {
  if (league.top) return !hiddenTop.has(league.key);
  return !topOnly;
}

/** Keys of all leagues (known ones, those of current matches and of `day`) shown under `filter`. */
export function visibleLeagueKeys(state, filter, day = null) {
  const keys = new Set();
  const check = (league) => {
    if (leagueVisible(league, filter)) keys.add(league.key);
  };
  for (const league of state.leagues.values()) check(league);
  for (const league of day?.leagues.values() ?? []) check(league);
  for (const match of state.matches.values()) {
    if (!state.leagues.has(match.league)) check(unknownLeague(match.league));
  }
  return keys;
}
