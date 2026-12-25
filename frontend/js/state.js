// Pure state helpers: no DOM, no network. Tested with `node --test` (tests/js).
//
// The server decides the order of the match list (see backend/ordering.py) and
// sends it as `layout`: three sections (active, finished, archived), each a list
// of league blocks with match ids. The client only filters it.
//
// Leagues: the fixed top leagues (`top: true`) plus every other competition the
// data provider reports, created on the fly by the backend. New leagues arrive
// in a batch's `leagues` before the matches that need them.

import { matchesFilter, phaseOf } from "./format.js";

/** Build a fresh client state from the GET /api/matches response. */
export function stateFromSnapshot(snapshot) {
  return {
    stream: snapshot.stream,
    version: snapshot.version,
    provider: snapshot.provider,
    leagues: new Map(snapshot.leagues.map((l) => [l.key, l])),
    matches: new Map(snapshot.matches.map((m) => [m.id, m])),
    layout: snapshot.layout,
    recentGoalsLimit: snapshot.recent_goals_limit,
    recentGoals: snapshot.recent_goals.slice(0, snapshot.recent_goals_limit),
  };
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

/** Apply a batch in place. Returns the goal events that are new to this client. */
export function applyBatch(state, batch) {
  for (const league of batch.leagues ?? []) state.leagues.set(league.key, league);
  for (const match of batch.matches) state.matches.set(match.id, match);
  for (const id of batch.removed) state.matches.delete(id);
  if (batch.layout) state.layout = batch.layout;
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
    }
  }
  state.recentGoals.length = Math.min(state.recentGoals.length, state.recentGoalsLimit);
  return freshGoals;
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
 * Filter league blocks: keep matches passing `keep`, drop empty blocks and merge
 * blocks of the same league that became neighbours through filtering.
 */
export function filterBlocks(blocks, matches, keep) {
  const result = [];
  for (const block of blocks) {
    const kept = block.matches.map((id) => matches.get(id)).filter((m) => m && keep(m));
    if (kept.length === 0) continue;
    const last = result[result.length - 1];
    if (last && last.league === block.league) last.matches.push(...kept);
    else result.push({ league: block.league, matches: kept });
  }
  return result;
}

/**
 * Sections to render for a tab. Each section: { key, title, blocks }.
 * - all: live + upcoming on top, recently finished ("Beendet") at the bottom
 * - live / upcoming: only those from the top section
 * - finished: everything finished, including matches already gone from "all"
 */
export function sectionsForTab(state, { tab = "all", query = "", leagues = null } = {}) {
  const { layout, matches } = state;
  const base = (m) => matchesFilter(m, { query, leagues });
  const sections = [];
  const add = (key, title, blocks, keep) => {
    const filtered = filterBlocks(blocks, matches, keep);
    if (filtered.length) sections.push({ key, title, blocks: filtered });
  };
  if (tab === "all") {
    add("active", null, layout.active, base);
    add("finished", "Beendet", layout.finished, base);
  } else if (tab === "live" || tab === "upcoming") {
    add("active", null, layout.active, (m) => base(m) && phaseOf(m) === tab);
  } else {
    add("finished", null, [...layout.finished, ...layout.archived], base);
  }
  return sections;
}

/** Number of matches each tab would show. */
export function tabCounts(state, { query = "", leagues = null } = {}) {
  const counts = {};
  for (const tab of ["all", "live", "finished", "upcoming"]) {
    counts[tab] = sectionsForTab(state, { tab, query, leagues })
      .flatMap((s) => s.blocks)
      .reduce((n, b) => n + b.matches.length, 0);
  }
  return counts;
}

// --- League filter --------------------------------------------------------------
//
// filter = { hiddenTop: Set of top league keys switched off,
//            topOnly: bool ("Nur Top-Ligen", default off = all matches),
//            hiddenCountries: Set of country names switched off (non-top leagues) }

/** A stand-in for a league the client does not know (never expected, but safe). */
export function unknownLeague(key) {
  return { key, name: key, short: key, country: "", flag: "", color: "#555555", top: false, logo: null };
}

/** Is a league shown under the current filter? */
export function leagueVisible(league, { hiddenTop = new Set(), topOnly = false, hiddenCountries = new Set() } = {}) {
  if (league.top) return !hiddenTop.has(league.key);
  return !topOnly && !hiddenCountries.has(league.country ?? "");
}

/** Keys of all leagues (known ones and those of current matches) shown under `filter`. */
export function visibleLeagueKeys(state, filter) {
  const keys = new Set();
  const check = (league) => {
    if (leagueVisible(league, filter)) keys.add(league.key);
  };
  for (const league of state.leagues.values()) check(league);
  for (const match of state.matches.values()) {
    if (!state.leagues.has(match.league)) check(unknownLeague(match.league));
  }
  return keys;
}

/**
 * Non-top leagues that have matches, grouped by country for the filter.
 * Returns [{ country, label, flag, leagues: [league], matches: n }] sorted by label.
 * `label(league)` gives the display name of a league's country.
 */
export function countryGroups(state, label = (league) => league.country) {
  const counts = new Map();
  for (const match of state.matches.values()) counts.set(match.league, (counts.get(match.league) ?? 0) + 1);
  const groups = new Map();
  for (const [key, n] of counts) {
    const league = state.leagues.get(key) ?? unknownLeague(key);
    if (league.top) continue;
    const country = league.country ?? "";
    let group = groups.get(country);
    if (!group) {
      group = { country, label: label(league), flag: league.flag, leagues: [], matches: 0 };
      groups.set(country, group);
    }
    group.leagues.push(league);
    group.matches += n;
  }
  const result = [...groups.values()];
  for (const group of result) group.leagues.sort((a, b) => a.name.localeCompare(b.name, "de"));
  return result.sort((a, b) => a.label.localeCompare(b.label, "de"));
}
