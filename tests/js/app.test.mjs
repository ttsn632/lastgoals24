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

let server = {}; // what a later GET /api/matches answers differently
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
    recent_goals: [], recent_red_cards: [], recent_goals_limit: 10, goal_buffer_size: 200,
    ...server,
  };
}, { search: "?tab=all" });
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

const row = (id) => $("ticker").querySelector(`[data-id="${id}"]`);
const rowIds = () => $("ticker").children.map((node) => node.getAttribute("data-id"));
const text = (node, name) => node.querySelector(`.${name}`).textContent;

test("the list is one run of match rows, the league stands in each row", () => {
  assert.deepEqual(rowIds(), ["live", "iran", "done", "bare", "cup"]);
  assert.ok($("ticker").children.every((node) => node.classList.contains("match")));
  assert.equal(text(row("live"), "m-country"), "X");
  assert.equal(text(row("done"), "m-minute"), "Ende");
  assert.equal($("ticker-empty").hidden, true);
});

test("an update keeps every row and writes only what changed", () => {
  const nodes = [...$("ticker").children];
  const crest = row("live").querySelector(".crest");
  const inserted = $("ticker").insertions;
  scoreButton("live").focus();
  send();
  assert.deepEqual($("ticker").children, nodes);
  assert.equal($("ticker").insertions, inserted);
  assert.equal(row("live").querySelector(".crest"), crest);
  assert.equal(text(row("live"), "m-minute"), `${12 + version}'`);
  assert.equal(document.activeElement, scoreButton("live"));
});

test("a new order moves rows and keeps the focus, matches come and go", () => {
  const [live, iran] = [row("live"), row("iran")];
  const layout = (active) => ({ active: [{ league: "bl1", matches: active }], finished: [{ league: "bl1", matches: ["done", "bare", "cup"] }], archived: [] });
  scoreButton("live").focus();
  const change = (extra) => page.send({ stream: "s", version: (version += 1), matches: [], removed: [], events: [], ...extra });
  change({ matches: [match("new", "bl1", "scheduled")], layout: layout(["iran", "new", "live"]) });
  assert.deepEqual(rowIds(), ["iran", "new", "live", "done", "bare", "cup"]);
  assert.equal(row("live"), live);
  assert.equal(row("iran"), iran);
  assert.equal(document.activeElement, scoreButton("live"));
  change({ removed: ["new"], layout: layout(["live", "iran"]) });
  assert.deepEqual(rowIds(), ["live", "iran", "done", "bare", "cup"]);
  assert.equal(row("live"), live);
});

test("a row holds the short name for phones and the full name, also as tooltip", () => {
  const update = { ...match("live", "bl1", "first_half"), home: { name: "FC Bayern München" }, away: { name: "Manchester United" } };
  page.send({ stream: "s", version: (version += 1), matches: [update], removed: [], events: [] });
  const names = row("live").querySelectorAll(".m-name");
  assert.deepEqual(names.map((n) => n.querySelector(".m-short").textContent), ["Bayern", "Man Utd"]);
  assert.deepEqual(names.map((n) => n.querySelector(".m-full").textContent), ["FC Bayern München", "Manchester United"]);
  assert.deepEqual(names.map((n) => n.getAttribute("title")), ["FC Bayern München", "Manchester United"]);
});

test("only the team names lead to the match page, the score opens the detail", async () => {
  const links = row("live").querySelectorAll("a");
  assert.deepEqual(links.map((link) => link.getAttribute("href")), ["/spiel/live", "/spiel/live"]);
  let opened = 0;
  links[0].click = () => (opened += 1);
  await row("live").querySelector(".m-minute").fire("click");
  assert.equal($("match-detail").open, false);
  await scoreButton("live").fire("click");
  assert.equal(opened, 0);
  assert.equal($("match-detail").open, true);
  await $("md-close").fire("click");
});

test("a goal rolls in, marks score and scorer for a minute, then the mark goes", () => {
  const node = row("live");
  const scored = (home, events) => page.send({ stream: "s", version: (version += 1), matches: [{ ...match("live", "bl1", "first_half"), score: { home, away: 0 } }], removed: [], events });
  scored(1, [goal("roll")]);
  assert.equal(row("live"), node);
  assert.ok(node.classList.contains("goal-fresh"));
  assert.ok(node.querySelector(".score").classList.contains("pop"));
  assert.ok(node.classList.contains("match--goal"));
  assert.deepEqual(node.querySelectorAll(".digit").map((d) => [d.textContent, d.classList.contains("roll"), d.getAttribute("data-old")]), [["1", true, "0"], ["0", false, null]]);
  assert.deepEqual(node.querySelectorAll(".scorer").map((n) => n.querySelector(".m-full").textContent), ["live Heim"]);

  // The motion happens once; the colour stays with the next update.
  for (const listener of node.querySelector(".score").listeners.animationend) listener({ animationName: "score-pop" });
  scored(1, []);
  assert.equal(node.querySelector(".roll"), null);
  assert.ok(node.classList.contains("match--goal")); // an update does not cut the pulse of the card short
  for (const listener of node.listeners.animationend) listener({ animationName: "goal-pulse" });
  assert.ok(!node.classList.contains("match--goal"));
  assert.ok(node.classList.contains("goal-fresh"));

  const end = page.timers.filter((t) => t.delay > 50_000 && t.delay < 70_000).at(-1);
  const { now } = Date;
  Date.now = () => now() + 61_000;
  try {
    end.callback();
  } finally {
    Date.now = now;
  }
  assert.ok(!node.classList.contains("goal-fresh"));
  assert.equal(node.querySelector(".scorer"), null);
});

test("a big chance is announced below the match, then the goal takes its place", () => {
  const node = row("live");
  const hint = node.querySelector(".m-hint");
  const batch = (extra) => page.send({ stream: "s", version: (version += 1), matches: [], removed: [], events: [], ...extra });
  const score = () => node.querySelectorAll(".digit").map((d) => d.textContent).join(":");
  batch({ matches: [match("live", "bl1", "first_half")] });
  const [tones, toasts, goals] = [page.tonesPlayed(), $("toasts").children.length, $("goals-list").children.length];
  const unchanged = () => assert.deepEqual([score(), page.tonesPlayed(), $("toasts").children.length, $("goals-list").children.length], ["0:0", tones, toasts, goals]);

  batch({ chances: [{ match_id: "live", side: "away" }, { match_id: "iran", side: "home" }] });
  assert.equal(hint.textContent, "⚡ Großchance live Gast");
  assert.ok(hint.classList.contains("match__hint--danger"));
  assert.equal(row("iran").querySelector(".m-hint").textContent, "⚡ Großchance iran Heim");
  assert.ok(!node.classList.contains("match--goal"));
  unchanged();
  batch({ chances: null }); // no news about teasers: they stay
  assert.equal(hint.textContent, "⚡ Großchance live Gast");

  // Taken back: the hint goes silently. The other match keeps its own.
  batch({ chances: [{ match_id: "iran", side: "home" }] });
  assert.equal(hint.textContent, "");
  assert.ok(!hint.classList.contains("match__hint--danger"));
  unchanged();

  batch({ chances: [{ match_id: "live", side: "away" }] });
  batch({
    chances: [],
    matches: [{ ...match("live", "bl1", "first_half"), score: { home: 0, away: 1 } }],
    events: [{ ...goal("teased"), side: "away", score: { home: 0, away: 1 } }],
  });
  assert.equal(hint.textContent, "");
  assert.equal(score(), "0:1");
  assert.ok(node.classList.contains("match--goal"));
  assert.ok(page.tonesPlayed() > tones);
  assert.equal($("goals-list").children.length, goals + 1);
});

test("a red card joins 'Letzte Tore' without a sound; known lines stay", () => {
  const before = [...$("goals-list").children];
  const tones = page.tonesPlayed();
  send([{ ...goal("red"), type: "red_card", side: "away" }]);
  const lines = $("goals-list").children;
  assert.equal(page.tonesPlayed(), tones);
  assert.equal(lines.length, before.length + 1);
  const line = lines.find((node) => node.querySelector(".tl-red_card"));
  assert.equal(line.querySelector(".g-by").querySelector(".m-full").textContent, "B");
  assert.ok(before.every((node) => lines.includes(node)));
});

test("a red card without a known minute has no minute badge", () => {
  const [tones, toasts] = [page.tonesPlayed(), $("toasts").children.length];
  const lineOf = (id, extra) => {
    const before = [...$("goals-list").children];
    send([{ ...goal(id), type: "red_card", ...extra }]);
    return $("goals-list").children.find((node) => !before.includes(node));
  };
  const known = lineOf("red-known", { minute: 67, player: "Rot" });
  assert.equal(text(known, "g-minute"), "67'");
  assert.equal(text(known, "g-scorer"), "Rot");
  const unknown = lineOf("red-unknown", { minute: null });
  assert.equal(unknown.querySelector(".g-minute"), null);
  assert.equal(text(unknown, "g-score"), "1:0");
  assert.equal(page.tonesPlayed(), tones);
  assert.equal($("toasts").children.length, toasts);
});

test("coming back to the tab merges the current state without a reload", async () => {
  const nodes = [...$("ticker").children];
  const { now } = Date;
  Date.now = () => now() + 20_000;
  server = { chances: [{ match_id: "live", side: "home" }], version: version + 5, generated_at: new Date(Date.now()).toISOString(), recent_goals: [{ ...goal("missed"), match_id: "iran", side: "away", detected_at: new Date(Date.now()).toISOString() }] };
  version += 5;
  const [requests, tones] = [page.requests.length, page.tonesPlayed()];
  try {
    document.hidden = true;
    document.fire("visibilitychange");
    document.hidden = false;
    document.fire("visibilitychange");
    window.fire("focus");
    await settle();
  } finally {
    Date.now = now;
  }
  assert.equal(page.requests.length, requests + 1);
  assert.deepEqual($("ticker").children, nodes);
  assert.equal(text(row("live"), "m-minute"), "12'");
  assert.ok(row("iran").classList.contains("goal-fresh"));
  assert.equal(text(row("live"), "m-hint"), "⚡ Großchance live Heim"); // a teaser that was already running
  assert.ok(page.tonesPlayed() > tones);
  page.requests.length = 1;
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

test("the channels stand in the match detail, not in the list, and follow the kickoff", async () => {
  const texts = { title: "Wo läuft das Spiel?", all_countries: "Alle Länder", no_channel: "Kein Sender bekannt", note: "Ohne Gewähr." };
  const leagues = [{ ...league("bl1", true), api_football_id: 78 }, { ...league("af290", false), api_football_id: 290 }];
  const slots = [{ weekday: "Sun", time: null, timezone: "Europe/Berlin", text: "DAZN" }];
  server = { version: (version += 1), leagues, tv: { texts, countries: [
    { code: "DE", name: "Deutschland", leagues: { 78: { text: "Sky · DAZN", only_team: null, slots } } },
    { code: "PL", name: "Polen", leagues: { 78: { text: "Eleven Sports", only_team: null, slots: [] } } },
  ] } };
  page.sources.at(-1).listeners.resync({ data: "{}" });
  await settle();
  assert.ok(!$("ticker").textContent.includes("📺"));
  assert.equal(text(row("live"), "m-hint"), "");

  await scoreButton("live").fire("click");
  const shown = () => $("md-body").querySelectorAll(".tv-row").map((line) => line.textContent);
  assert.deepEqual(shown(), ["DeutschlandSky · DAZN", "PolenEleven Sports"]);
  const moved = { ...match("live", "bl1", "first_half"), kickoff: "2026-12-27T14:30:00Z" }; // a Sunday
  page.send({ stream: "s", version: (version += 1), matches: [moved], removed: [], events: [] });
  assert.deepEqual(shown(), ["DeutschlandDAZN", "PolenEleven Sports"]);
  page.send({ stream: "s", version: (version += 1), matches: [{ ...moved, kickoff_known: false }], removed: [], events: [] });
  assert.deepEqual(shown(), ["DeutschlandSky · DAZN", "PolenEleven Sports"]); // the Sunday is only a placeholder now
  await $("md-close").fire("click");
});
