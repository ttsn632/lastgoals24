// Tests for the pure frontend helpers. Run with: node --test tests/js
import assert from "node:assert/strict";
import { test } from "node:test";

import { formatMinute, matchesFilter, normalize, phaseOf, statusLabel } from "../../frontend/js/format.js";
import { applyBatch, classifyBatch, filterBlocks, sectionsForTab, stateFromSnapshot, tabCounts } from "../../frontend/js/state.js";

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
  };
}

const goal = (id, extra = {}) => ({ id, type: "goal", match_id: "a", league: "bl1", side: "home", score: { home: 1, away: 0 }, ...extra });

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

test("filtering merges blocks of the same league that become neighbours", () => {
  const state = stateFromSnapshot(snapshot());
  const blocks = filterBlocks(state.layout.active, state.matches, (m) => m.league === "bl1" || m.id === "a");
  assert.deepEqual(blocks.map((b) => [b.league, b.matches.map((m) => m.id)]), [["bl1", ["a", "c"]]]);
});

test("tabs: finished at the bottom of 'all', archived only in 'finished'", () => {
  const state = stateFromSnapshot(snapshot());
  const all = sectionsForTab(state, { tab: "all" });
  assert.deepEqual(all.map((s) => s.key), ["active", "finished"]);
  assert.equal(all[1].title, "Beendet");
  const finished = sectionsForTab(state, { tab: "finished" });
  assert.deepEqual(finished[0].blocks.flatMap((b) => b.matches.map((m) => m.id)), ["d", "e"]);
  assert.deepEqual(tabCounts(state), { all: 4, live: 2, finished: 2, upcoming: 1 });
});
