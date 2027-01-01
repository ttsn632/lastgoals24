// Tests for the pure frontend helpers. Run with: node --test tests/js
import assert from "node:assert/strict";
import { test } from "node:test";

import "./texts.mjs";
import { countryLabel, describeTimelineEvent, emptyTimelineText, eventsMissing, formatMinute, initials, matchesFilter, normalize, phaseOf, readableTextColor, statusLabel, teamColor, varDecision } from "../../frontend/js/format.js";
import { soundSettings } from "../../frontend/js/sound.js";
import { countryCode, leagueCode } from "../../frontend/js/codes.js";
import { applyBatch, classifyBatch, goalHighlights, goalsMissed, isBehind, matchesForTab, shownEvents, stateFromSnapshot, tabCounts, visibleLeagueKeys } from "../../frontend/js/state.js";

const team = (name) => ({ name, code: null });
const match = (id, league, status, extra = {}) => ({
  id, league, status, kickoff: "2026-12-25T14:30:00Z", minute: null, added_time: null,
  home: team(`${id} Heim`), away: team(`${id} Gast`), score: { home: 0, away: 0 },
  halftime_score: null, red_cards: { home: 0, away: 0 }, goals: [], ...extra,
});

function snapshot() {
  return {
    stream: "s1", version: 3, provider: "mock", leagues: [],
    matches: [
      match("a", "bl1", "first_half", { minute: 12 }),
      match("b", "pl", "scheduled"),
      match("c", "bl1", "second_half", { minute: 60 }),
      match("d", "bl1", "finished"),
      match("e", "pl", "finished"),
    ],
    layout: {
      active: [{ league: "bl1", matches: ["a"] }, { league: "pl", matches: ["b"] }, { league: "bl1", matches: ["c"] }],
      finished: [{ league: "bl1", matches: ["d"] }],
      archived: [{ league: "pl", matches: ["e"] }],
    },
    recent_goals: [],
    recent_goals_limit: 10,
    goal_buffer_size: 200,
  };
}

const goal = (id, extra = {}) => ({ id, type: "goal", match_id: "a", league: "bl1", side: "home", score: { home: 1, away: 0 }, detected_at: "2026-12-25T15:00:00Z", ...extra });

test("minute and status labels", () => {
  assert.equal(formatMinute(45, 2), "45+2'");
  assert.equal(formatMinute(67, null), "67'");
  assert.equal(statusLabel(match("x", "bl1", "half_time")), "HZ");
  assert.equal(statusLabel(match("x", "bl1", "finished")), "Ende");
  assert.equal(statusLabel(match("x", "bl1", "scheduled")), "");
  assert.equal(phaseOf(match("x", "bl1", "postponed")), "upcoming");
});

test("search ignores case and accents", () => {
  assert.equal(normalize("Atlético MÜNCHEN"), "atletico munchen");
  const m = match("x", "laliga", "first_half", { home: team("Atlético Madrid") });
  assert.ok(matchesFilter(m, { query: "atletico" }));
  assert.ok(!matchesFilter(m, { query: "atletico", leagues: new Set(["bl1"]) }));
});

test("batches are applied in version order, gaps force a reload", () => {
  const state = stateFromSnapshot(snapshot());
  assert.equal(classifyBatch(state, { stream: "s1", version: 3 }), "ignore");
  assert.equal(classifyBatch(state, { stream: "s1", version: 4 }), "apply");
  assert.equal(classifyBatch(state, { stream: "s1", version: 6 }), "reload");
  assert.equal(classifyBatch(state, { stream: "s2", version: 4 }), "reload");
});

test("applyBatch adds goals newest first, dedupes and marks cancellations", () => {
  const state = stateFromSnapshot(snapshot());
  const fresh = applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [goal("g1")] });
  assert.deepEqual(fresh.map((g) => g.id), ["g1"]);
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: ["b"], events: [goal("g1"), goal("g2")] });
  assert.deepEqual(state.recentGoals.map((g) => g.id), ["g2", "g1"]);
  assert.ok(!state.matches.has("b"));
  applyBatch(state, { stream: "s1", version: 6, matches: [], removed: [], events: [{ type: "goal_cancelled", cancels: "g1" }] });
  assert.equal(state.recentGoals.find((g) => g.id === "g1").cancelled, true);
});

test("a batch match without timeline keeps the known one, a sent timeline replaces it", () => {
  const state = stateFromSnapshot({ ...snapshot(), matches: [match("a", "bl1", "first_half", { minute: 12, timeline: [{ kind: "goal" }] })] });
  const send = (extra) => {
    applyBatch(state, { stream: "s1", version: state.version + 1, matches: [match("a", "bl1", "first_half", extra)], removed: [], events: [] });
    return state.matches.get("a");
  };
  const later = send({ minute: 13 });
  assert.equal(later.minute, 13);
  assert.deepEqual(later.timeline, [{ kind: "goal" }]);
  assert.deepEqual(send({ timeline: [{ kind: "goal" }, { kind: "var" }] }).timeline, [{ kind: "goal" }, { kind: "var" }]);
  assert.deepEqual(send({ timeline: [] }).timeline, []);
});

test("the display limit applies after the league filter, VAR reaches the whole buffer", () => {
  const state = stateFromSnapshot({ ...snapshot(), recent_goals_limit: 2, recent_goals: [goal("old", { league: "pl" })] });
  const events = Array.from({ length: 30 }, (_, i) => goal(`x${i}`));
  applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events });
  assert.deepEqual(shownEvents(state).map((g) => g.id), ["x29", "x28"]);
  assert.deepEqual(shownEvents(state, new Set(["pl"])).map((g) => g.id), ["old"]);
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [{ type: "goal_cancelled", cancels: "old" }] });
  assert.equal(shownEvents(state, new Set(["pl"]))[0].cancelled, true);
});

test("the goal buffer has the server's size", () => {
  const state = stateFromSnapshot({ ...snapshot(), goal_buffer_size: 3, recent_goals: [goal("g3"), goal("g2"), goal("g1")] });
  applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [goal("g4")] });
  assert.deepEqual(state.recentGoals.map((g) => g.id), ["g4", "g3", "g2"]);
});

test("an empty timeline claims 'no events yet' only for a running 0:0", () => {
  const score = { home: 1, away: 0 };
  assert.equal(emptyTimelineText(match("x", "bl1", "first_half")), "Noch keine Ereignisse.");
  assert.equal(emptyTimelineText(match("x", "bl1", "first_half", { score })), "Keine Ereignisdaten verfügbar");
  assert.equal(emptyTimelineText(match("x", "bl1", "finished")), "Keine Ereignisdaten verfügbar");
  assert.ok(!eventsMissing(match("x", "bl1", "scheduled")));
  assert.ok(!eventsMissing(match("x", "bl1", "finished", { timeline: [{ kind: "goal", side: "home", minute: 3 }] })));
});

test("unlinked cancellation marks the goal with the same minute and scorer", () => {
  const state = stateFromSnapshot(snapshot());
  const a = goal("a", { minute: 20, added_time: null, player: "A" });
  const b = goal("b", { minute: 21, added_time: null, player: "B", score: { home: 2, away: 0 } });
  applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [a, b] });
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [
    { type: "goal_cancelled", cancels: null, match_id: "a", side: "home", minute: 20, added_time: null, player: "A" },
  ] });
  assert.deepEqual(state.recentGoals.map((g) => [g.id, !!g.cancelled]), [["b", false], ["a", true]]);
});

test("tabs show one plain list: finished at the bottom of 'all', archived only in 'finished'", () => {
  const state = stateFromSnapshot(snapshot());
  const ids = (tab) => matchesForTab(state, { tab }).map((m) => m.id);
  assert.deepEqual(ids("all"), ["a", "b", "c", "d"]);
  assert.deepEqual(ids("live"), ["a", "c"]);
  assert.deepEqual(ids("upcoming"), ["b"]);
  assert.deepEqual(ids("finished"), ["d", "e"]);
  assert.deepEqual(tabCounts(state), { all: 4, live: 2, finished: 2, upcoming: 1 });
});

test("the server is ahead after a restart or with a higher version", () => {
  const state = stateFromSnapshot(snapshot());
  assert.equal(isBehind(state, { stream: "s1", version: 3 }), false);
  assert.equal(isBehind(state, { stream: "s1", version: 2 }), false);
  assert.equal(isBehind(state, { stream: "s1", version: 4 }), true);
  assert.equal(isBehind(state, { stream: "s2", version: 1 }), true);
});

test("a reload reports the goals the page has not seen, oldest first", () => {
  const state = stateFromSnapshot({ ...snapshot(), recent_goals: [goal("g1")] });
  const later = { ...snapshot(), recent_goals: [goal("g4"), goal("g3", { cancelled: true }), goal("g2"), goal("g1")] };
  assert.deepEqual(goalsMissed(state, later).map((g) => g.id), ["g2", "g4"]);
});

test("a goal is highlighted for a minute, unless VAR takes it back", () => {
  const at = Date.parse("2026-12-25T15:00:00Z");
  const recent_goals = [
    goal("g3", { match_id: "c", cancelled: true }),
    goal("g2", { side: "away", detected_at: new Date(at + 30_000).toISOString() }),
    goal("g1"),
  ];
  const state = stateFromSnapshot({ ...snapshot(), recent_goals });
  assert.deepEqual([...goalHighlights(state, at + 40_000)], [["a", { away: at + 90_000, home: at + 60_000 }]]);
  assert.deepEqual([...goalHighlights(state, at + 60_000)], [["a", { away: at + 90_000 }]]);
  assert.equal(goalHighlights(state, at + 90_000).size, 0);
});

test("red cards are listed among the goals by time and can be taken back", () => {
  const red = (id, time) => ({ ...goal(id), type: "red_card", detected_at: `2026-12-25T15:0${time}:00Z` });
  const state = stateFromSnapshot({ ...snapshot(), recent_goals: [goal("g1")], recent_red_cards: [red("r0", 0)] });
  const fresh = applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [red("r1", 2), red("r1", 2)] });
  assert.deepEqual(fresh, []); // no goal alert
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [goal("g2", { detected_at: "2026-12-25T15:03:00Z" }), { type: "red_card_cancelled", cancels: "r1" }] });
  assert.deepEqual(shownEvents(state).map((e) => [e.id, !!e.cancelled]), [["g2", false], ["r1", true], ["g1", false], ["r0", false]]);
});

test("league block: country and league codes", () => {
  const code = (name, country, flag) => {
    const league = { name, country, flag, top: false };
    return `${countryCode(league)} ${leagueCode(league)}`;
  };
  assert.equal(countryCode({ flag: "de" }), "GER");
  assert.equal(countryCode({ flag: "en" }), "ENG");
  assert.equal(countryCode({ flag: "eu" }), "EUR");
  assert.equal(leagueCode({ top: true, short: "BL1", name: "Bundesliga" }), "BL1");
  assert.equal(code("Pro League", "Saudi-Arabia", "sa"), "KSA PL");
  assert.equal(code("Persian Gulf Pro League", "Iran", "ir"), "IRN PGPL");
  assert.equal(code("Premiership", "Scotland", "gb-sct"), "SCO PRE");
  assert.equal(code("2. Liga", "Austria", "at"), "AUT L2");
  assert.equal(code("Division 2", "Saudi-Arabia", "sa"), "KSA D2");
  assert.equal(code("2nd Division - Group 1", "Denmark", "dk"), "DEN D2");
  assert.equal(code("Liga II", "Romania", "ro"), "ROU L2");
  assert.equal(code("Serie C - Girone A", "Italy", "it"), "ITA SC");
  assert.equal(code("MLS", "USA", "us"), "USA MLS");
  assert.equal(code("U19 Bundesliga", "Germany", "de"), "GER U19");
  assert.equal(code("KNVB Beker", "Netherlands", "nl"), "NED CUP");
  assert.equal(code("Copa do Brasil", "Brazil", "br"), "BRA CUP");
  assert.equal(code("AFC Champions League", "World", ""), "INT ACL");
  assert.equal(code("Friendlies Clubs", "World", null), "INT TEST");
  assert.equal(code("???", "Atlantis", ""), "ATL LIGA");
  assert.equal(code("Liga de Expansión MX", "Mexico", "mx"), "MEX LEM");
});

test("unlinked cancellation of a named goal not in the feed leaves other goals alone", () => {
  const state = stateFromSnapshot(snapshot());
  const b = goal("b", { minute: 21, added_time: null, player: "B", score: { home: 2, away: 0 } });
  applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [b] });
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [
    { type: "goal_cancelled", cancels: null, match_id: "a", side: "home", minute: 20, added_time: null, player: "A" },
  ] });
  assert.equal(state.recentGoals.find((g) => g.id === "b").cancelled, undefined);
});

test("unlinked named cancellation strikes through an anonymous goal of that team", () => {
  const state = stateFromSnapshot(snapshot());
  const anon = goal("anon", { minute: 35, added_time: null, player: null });
  applyBatch(state, { stream: "s1", version: 4, matches: [], removed: [], events: [anon] });
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [
    { type: "goal_cancelled", cancels: null, match_id: "a", side: "home", minute: 33, added_time: null, player: "Mueller" },
  ] });
  assert.equal(state.recentGoals.find((g) => g.id === "anon").cancelled, true);
});

test("crest fallback: initials and readable badge colours", () => {
  assert.equal(initials("Borussia Dortmund"), "BD");
  assert.equal(initials("FC Bayern München"), "BM");
  assert.equal(initials("Arsenal"), "ARS");
  assert.equal(initials("1. FC Köln"), "KÖL");
  assert.equal(initials("Brighton & Hove Albion"), "BHA");
  assert.equal(teamColor({ name: "X", color: "#DC052D" }), "#dc052d");
  assert.match(teamColor({ name: "Unbekannt FC", color: null }), /^#[0-9a-f]{6}$/);
  assert.equal(teamColor({ name: "Same" }), teamColor({ name: "Same" }));
  assert.equal(readableTextColor("#fde100"), "#111827"); // yellow -> dark text
  assert.equal(readableTextColor("#004170"), "#ffffff"); // navy -> white text
});

// --- Leagues worldwide: top leagues plus dynamic ones -----------------------------

const top = (key) => ({ key, name: key.toUpperCase(), country: "Deutschland", flag: "de", color: "#c8102e", top: true, logo: null });
const other = (key, name, country, flag) => ({ key, name, country, flag, color: "#2f5f8f", top: false, logo: null });

function worldSnapshot() {
  return {
    ...snapshot(),
    leagues: [top("bl1"), top("pl"), other("af290", "Persian Gulf Pro League", "Iran", "ir"), other("af233", "Premier League", "Egypt", "eg"), other("af234", "Cup", "Egypt", "eg")],
    matches: [
      match("a", "bl1", "first_half"),
      match("b", "pl", "scheduled"),
      match("i1", "af290", "first_half"),
      match("e1", "af233", "second_half"),
      match("e2", "af233", "scheduled"),
      match("e3", "af234", "scheduled"),
    ],
    layout: {
      active: [{ league: "bl1", matches: ["a"] }, { league: "af290", matches: ["i1"] }, { league: "af233", matches: ["e1", "e2"] }, { league: "af234", matches: ["e3"] }, { league: "pl", matches: ["b"] }],
      finished: [],
      archived: [],
    },
  };
}

test("by default every league is shown, top and others", () => {
  const state = stateFromSnapshot(worldSnapshot());
  const keys = visibleLeagueKeys(state, {});
  assert.deepEqual([...keys].sort(), ["af233", "af234", "af290", "bl1", "pl"]);
  assert.equal(tabCounts(state, { leagues: keys }).all, 6);
});

test("'Nur Top-Ligen' hides every non-top league but keeps the top-league selection", () => {
  const state = stateFromSnapshot(worldSnapshot());
  const keys = visibleLeagueKeys(state, { topOnly: true, hiddenTop: new Set(["pl"]) });
  assert.deepEqual([...keys], ["bl1"]);
  assert.deepEqual(matchesForTab(state, { leagues: keys }).map((m) => m.id), ["a"]);
});

test("a match of a league the client does not know is still shown unless top only", () => {
  const state = stateFromSnapshot(worldSnapshot());
  state.matches.set("x", match("x", "af999", "first_half"));
  assert.ok(visibleLeagueKeys(state, {}).has("af999"));
  assert.ok(!visibleLeagueKeys(state, { topOnly: true }).has("af999"));
});

test("leagues in a batch are merged before its matches", () => {
  const state = stateFromSnapshot(worldSnapshot());
  const algeria = other("af186", "Ligue 1", "Algeria", "dz");
  applyBatch(state, { stream: "s1", version: 4, leagues: [algeria], matches: [match("d1", "af186", "first_half")], removed: [], events: [] });
  assert.equal(state.leagues.get("af186"), algeria);
  assert.ok(visibleLeagueKeys(state, {}).has("af186"));
  // Older servers send no `leagues` at all.
  applyBatch(state, { stream: "s1", version: 5, matches: [], removed: [], events: [] });
  assert.equal(state.version, 5);
});

test("country labels are German", () => {
  assert.equal(countryLabel(other("x", "Ligue 1", "Algeria", "dz")), "Algerien");
  assert.equal(countryLabel(other("x", "Pro League", "Saudi-Arabia", "sa")), "Saudi-Arabien");
  assert.equal(countryLabel(other("x", "Friendlies", "World", "")), "International");
  assert.equal(countryLabel(other("x", "Premiership", "Scotland", "gb-sct")), "Schottland");
  assert.equal(countryLabel(other("x", "Liga", "Atlantis", "")), "Atlantis");
  assert.equal(countryLabel(top("bl1")), "Deutschland");
});

test("sound is on with Ding by default; the old setting is migrated", () => {
  assert.deepEqual(soundSettings({}), { on: true, kind: "ding" });
  assert.deepEqual(soundSettings({ legacy: "mute" }), { on: false, kind: "ding" });
  assert.deepEqual(soundSettings({ legacy: "crowd" }), { on: true, kind: "crowd" });
  assert.deepEqual(soundSettings({ on: false, kind: "crowd", legacy: "ding" }), { on: false, kind: "crowd" });
  assert.deepEqual(soundSettings({ on: null, kind: "bogus" }), { on: true, kind: "ding" });
});

test("timeline entries: names when known, the kind otherwise", () => {
  const d = (event) => describeTimelineEvent(event);
  assert.deepEqual(d({ kind: "goal", player: "A", assist: "B" }), { icon: "goal", label: "Tor", title: "A", lines: ["Vorlage: B"] });
  assert.deepEqual(d({ kind: "goal", player: null, assist: null }).title, "Tor");
  assert.deepEqual(d({ kind: "penalty_goal", player: "C" }).lines, ["Elfmeter"]);
  assert.deepEqual(d({ kind: "own_goal", player: null }), { icon: "own_goal", label: "Eigentor", title: "Eigentor", lines: [] });
  assert.deepEqual(d({ kind: "substitution", player: "In", player_off: "Out" }).title, "▲ In");
  assert.deepEqual(d({ kind: "substitution", player: "In", player_off: "Out" }).lines, ["▼ Out"]);
  assert.equal(d({ kind: "substitution" }).title, "Wechsel");
  assert.equal(d({ kind: "yellow_card", player: null }).title, "Gelbe Karte");
  assert.equal(d({ kind: "second_yellow", player: "X" }).label, "Gelb-Rote Karte");
  assert.deepEqual(d({ kind: "goal", player: "A", cancelled: true }).lines, ["vom VAR aberkannt"]);
  assert.equal(d({ kind: "var", detail: "Goal cancelled" }).title, "Tor aberkannt");
});

test("VAR decisions are translated", () => {
  assert.equal(varDecision("Goal Disallowed - offside"), "Tor aberkannt (Abseits)");
  assert.equal(varDecision("Penalty confirmed"), "Elfmeter bestätigt");
  assert.equal(varDecision("Something new"), "VAR: Something new");
  assert.equal(varDecision(null), "VAR-Überprüfung");
});
