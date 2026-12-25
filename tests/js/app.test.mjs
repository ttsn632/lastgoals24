// Behaviour of the running page (frontend/js/app.js) in a tiny fake DOM.
import assert from "node:assert/strict";
import { test } from "node:test";

import { settle, startApp } from "./fake-dom.mjs";

const match = (id, league, status, score = { home: 0, away: 0 }) => ({
  id, league, status, score, kickoff: "2026-12-25T14:30:00Z", minute: 12, added_time: null,
  home: { name: `${id} Heim` }, away: { name: `${id} Gast` },
  halftime_score: null, red_cards: { home: 0, away: 0 }, goals: [], timeline: [],
});
const league = (key, top) => ({ key, name: key, country: "X", flag: "", color: "#c8102e", top, logo: null });

let releaseTimeline;
const timeline = new Promise((resolve) => {
  releaseTimeline = () => resolve([{ kind: "yellow_card", side: "home", minute: 20, player: "Gelb" }]);
});

const page = await startApp((path) => {
  if (path === "/api/matches/done/timeline") return timeline;
  if (path === "/api/matches/bare/timeline") return [];
  if (path === "/api/matches/cup/timeline") {
    return [
      { kind: "goal", side: "home", minute: 50, player: "Tor" },
      { kind: "shootout_scored", side: "home", minute: 120, added_time: 1, player: "Heim1" },
      { kind: "shootout_missed", side: "away", minute: 120, added_time: 2, player: "Gast1" },
      { kind: "shootout_scored", side: "home", minute: 120, added_time: 3, player: "Heim2" },
    ];
  }
  assert.equal(path, "/api/matches");
  return {
    stream: "s", version: 1, provider: "mock", generated_at: new Date().toISOString(),
    leagues: [league("bl1", true), league("af290", false)],
    matches: [match("live", "bl1", "first_half"), match("iran", "af290", "first_half"), match("done", "bl1", "finished", { home: 1, away: 0 }), match("bare", "bl1", "finished"), match("cup", "bl1", "finished", { home: 1, away: 1 })],
    layout: {
      active: [{ league: "bl1", matches: ["live"] }, { league: "af290", matches: ["iran"] }],
      finished: [{ league: "bl1", matches: ["done", "bare", "cup"] }],
      archived: [],
    },
    recent_goals: [], recent_goals_limit: 10, goal_buffer_size: 200,
  };
});
const { $ } = page;

let version = 1;
const send = (events = [], timeline = undefined) => {
  version += 1;
  page.send({ stream: "s", version, matches: [{ ...match("live", "bl1", "first_half"), minute: 12 + version, timeline }], removed: [], events });
};
const goal = (id) => ({
  id, type: "goal", match_id: "live", league: "bl1", side: "home", home: "A", away: "B", minute: 5,
  score: { home: 1, away: 0 }, detected_at: new Date().toISOString(),
});
const scoreButton = (id) => $("ticker").querySelector(`[data-detail="${id}"]`);

test("the speaker button mutes goal sounds, shows it and remembers it", async () => {
  const button = $("sound-toggle");
  assert.equal(button.getAttribute("aria-pressed"), "true");
  await button.fire("click");
  assert.equal(button.getAttribute("aria-pressed"), "false");
  assert.equal(page.storage.get("lg24.soundOn"), "false");
  send([goal("g1")]);
  assert.equal(page.tonesPlayed(), 0);

  await button.fire("click");
  assert.equal(button.getAttribute("aria-pressed"), "true");
  assert.equal(page.storage.get("lg24.soundOn"), "true");
  const preview = page.tonesPlayed();
  assert.ok(preview > 0);
  send([goal("g2")]);
  assert.ok(page.tonesPlayed() > preview);
});

test("a focused score keeps the focus when the list is rebuilt", () => {
  const before = scoreButton("live");
  before.focus();
  send();
  assert.notEqual(scoreButton("live"), before);
  assert.equal(document.activeElement, scoreButton("live"));
});

test("closing the match detail returns the focus to its score", async () => {
  await scoreButton("live").fire("click");
  assert.equal(document.activeElement, $("md-close"));
  assert.match($("md-body").textContent, /Noch keine Ereignisse\./);
  send();
  await $("md-close").fire("click");
  assert.equal(document.activeElement, scoreButton("live"));
  assert.deepEqual(page.requests, ["/api/matches"]);
});

test("the open match detail follows new minutes and new events", async () => {
  await scoreButton("live").fire("click");
  send([], [{ kind: "yellow_card", side: "away", minute: 14, player: "Neu" }]);
  assert.match($("md-body").textContent, /Neu/);
  send();
  assert.match($("md-body").textContent, new RegExp(`${12 + version}'`));
  assert.match($("md-body").textContent, /Neu/);
  await $("md-close").fire("click");
});

test("the footer shows the current year", () => {
  assert.equal($("footer-year").textContent, String(new Date().getFullYear()));
});

test("opening a finished match without events loads them", async () => {
  await scoreButton("done").fire("click");
  assert.match($("md-body").textContent, /Lade Ereignisse/);
  releaseTimeline();
  await settle();
  assert.match($("md-body").textContent, /Gelb/);
  await $("md-close").fire("click");
  await scoreButton("bare").fire("click");
  await settle();
  assert.match($("md-body").textContent, /Keine Ereignisdaten verfügbar/);
  await $("md-close").fire("click");
});

test("a penalty shootout has its own section, home left and away right", async () => {
  await scoreButton("cup").fire("click");
  await settle();
  const rows = $("md-body").querySelectorAll("li").map((row) => (row.children.length === 3 ? row.children.map((cell) => cell.textContent) : row.textContent));
  assert.deepEqual(rows, ["2. Halbzeit", ["Tor", "50'", ""], "Elfmeterschießen", ["Heim1", "1.", "Gast1"], ["Heim2", "2.", ""]]);
  const icons = $("md-body").querySelectorAll('[role="img"]').map((icon) => icon.getAttribute("aria-label"));
  assert.deepEqual(icons, ["Tor", "Elfmeter verwandelt", "Elfmeter verschossen", "Elfmeter verwandelt"]);
  await $("md-close").fire("click");
});

test("'Nur Top-Ligen' hides other leagues and is remembered", async () => {
  assert.ok(scoreButton("iran"));
  const topOnly = $("league-checks").querySelector('[data-kind="top-only"]');
  topOnly.checked = true;
  await topOnly.fire("change");
  assert.equal(scoreButton("iran"), null);
  assert.ok(scoreButton("live"));
  assert.equal(page.storage.get("lg24.topOnly"), "true");
});
