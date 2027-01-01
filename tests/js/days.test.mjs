// Date bar and tabs of the running page (frontend/js/app.js) in a tiny fake DOM.
import assert from "node:assert/strict";
import { test } from "node:test";

import { addDays, dayIn } from "../../frontend/js/view.js";
import { settle, startApp } from "./fake-dom.mjs";

const TODAY = dayIn("Europe/Berlin", Date.now());
const day = (offset) => addDays(TODAY, offset);
const match = (id, status, league = "bl1") => ({
  id, league, status, score: { home: 0, away: 0 }, kickoff: "2026-12-25T14:30:00Z", minute: 12, added_time: null,
  home: { name: `${id} Heim` }, away: { name: `${id} Gast` },
  halftime_score: null, red_cards: { home: 0, away: 0 }, goals: [], timeline: [],
});
const league = (key, top) => ({ key, name: key, country: "X", flag: "", color: "#c8102e", top, logo: null });

const snapshot = (matches) => {
  const block = (phase) => [{ league: "bl1", matches: matches.filter((m) => (m.status === "finished") === phase).map((m) => m.id) }];
  return {
    stream: "s", version: 1, provider: "mock", generated_at: new Date().toISOString(),
    leagues: [league("bl1", true)], matches, layout: { active: block(false), finished: [], archived: block(true) },
    recent_goals: [], recent_red_cards: [], recent_goals_limit: 10, goal_buffer_size: 200,
    timezone: "Europe/Berlin", days_back: 7, days_ahead: 14,
  };
};
const RUNNING = [match("live", "first_half"), match("soon", "scheduled"), match("done", "finished")];
const QUIET = RUNNING.slice(1);

async function open(matches, { search = "", dayMatches = null, snapshotExtra = {}, ...options } = {}) {
  const page = await startApp((path) => {
    if (path === "/api/matches") return { ...snapshot(matches), ...snapshotExtra };
    const date = path.replace("/api/days/", "");
    if (path.endsWith("/timeline")) return [{ kind: "yellow_card", side: "home", minute: 20, player: "Gelb" }];
    return dayMatches ? dayMatches(date) : { day: date, leagues: [league("bl1", true), league("af9", false)], matches: [match(`${date}-a`, "finished"), match(`${date}-b`, "scheduled", "af9")], pages: [`${date}-a`] };
  }, { search, ...options });
  const click = async (node) => {
    await node.fire("click");
    await settle();
  };
  return {
    ...page, click,
    rows: () => (page.$("ticker").hidden ? [] : page.$("ticker").children.map((node) => node.getAttribute("data-id"))),
    tab: () => Object.entries(page.tabs).filter(([, node]) => node.getAttribute("aria-selected") === "true").map(([name]) => name).join(),
    counts: () => Object.fromEntries(Object.entries(page.tabs).map(([name, node]) => [name, node.textContent])),
    dayRequests: () => page.requests.filter((path) => path.startsWith("/api/days/")).map((path) => path.slice(10)),
  };
}

test("the page opens with the running matches of today", async () => {
  const page = await open(RUNNING);
  assert.equal(page.tab(), "live");
  assert.deepEqual(page.rows(), ["live"]);
  assert.equal(page.$("day-name").textContent, "Heute");
  assert.deepEqual(page.counts(), { live: "(1)", all: "(2)", finished: "(1)", upcoming: "(1)" });
  assert.deepEqual(page.dayRequests(), []);
});

test("without running matches it opens with all matches of today, also from a link to Live", async () => {
  for (const search of ["", "?live=1"]) {
    const page = await open(QUIET, { search });
    assert.equal(page.tab(), "all");
    assert.deepEqual(page.rows(), ["soon"]);
  }
});

test("when the last match ends, the list changes to all; a kickoff later does not pull the visitor away", async () => {
  const page = await open(RUNNING);
  const layout = (active) => ({ active: [{ league: "bl1", matches: active }], finished: [{ league: "bl1", matches: ["live"] }], archived: [] });
  page.send({ stream: "s", version: 2, matches: [match("live", "finished")], removed: [], events: [], layout: layout(["soon"]) });
  assert.equal(page.tab(), "all");
  assert.deepEqual(page.rows(), ["soon", "live"]);
  page.send({ stream: "s", version: 3, matches: [match("soon", "first_half")], removed: [], events: [] });
  assert.equal(page.tab(), "all");
});

test("Live can still be chosen when nothing runs and says so", async () => {
  const page = await open(QUIET);
  await page.click(page.tabs.live);
  assert.equal(page.tab(), "live");
  assert.equal(page.location.search, "?live=1");
  assert.equal(page.$("ticker-empty").textContent, "Gerade läuft kein Spiel.");
});

test("a link to Live with nothing running shows all matches and says so in the address", async () => {
  const page = await open(QUIET, { search: "?ref=a&live=1", hash: "#datenschutz" });
  const shown = () => [page.$("day-name").textContent, page.tab(), page.rows(), page.location.search];
  const all = ["Heute", "all", ["soon"], "?ref=a&tab=all"];
  assert.deepEqual(shown(), all);
  assert.equal(page.location.hash, "#datenschutz");
  assert.equal(page.historyLength(), 1);

  await page.followHash("#impressum");
  assert.deepEqual(shown(), all);
  assert.equal(page.location.hash, "#impressum");
  await page.back();
  await page.click(page.$("day-prev"));
  assert.equal(page.$("day-name").textContent, "Gestern");
  await page.back();
  assert.deepEqual(shown(), all);
});

test("going back to Live when nothing runs shows all matches, a hash link does not leave a chosen Live", async () => {
  const page = await open(QUIET);
  await page.click(page.tabs.live);
  await page.followHash("#impressum");
  assert.deepEqual([page.tab(), page.location.search], ["live", "?live=1"]);
  await page.back();
  assert.equal(page.$("ticker-empty").textContent, "Gerade läuft kein Spiel.");
  await page.click(page.$("day-prev"));
  const entries = page.historyLength();
  await page.back();
  assert.deepEqual([page.tab(), page.rows(), page.location.search], ["all", ["soon"], "?tab=all"]);
  assert.equal(page.historyLength(), entries - 1);
});

test("a link to Live stays Live while a match is running and follows the list when it ends", async () => {
  const page = await open(RUNNING, { search: "?live=1" });
  const shown = () => [page.$("day-name").textContent, page.tab(), page.rows(), page.location.search];
  const live = ["Heute", "live", ["live"], "?live=1"];
  assert.deepEqual(shown(), live);
  await page.followHash("#impressum");
  assert.deepEqual(shown(), live);
  await page.back();
  await page.click(page.$("day-next"));
  await page.back();
  assert.deepEqual(shown(), live);

  const layout = { active: [{ league: "bl1", matches: ["soon"] }], finished: [{ league: "bl1", matches: ["live"] }], archived: [] };
  page.send({ stream: "s", version: 2, matches: [match("live", "finished")], removed: [], events: [], layout });
  assert.deepEqual(shown(), ["Heute", "all", ["soon", "live"], "?tab=all"]);
});

test("the arrows change the day, the address follows and the back button returns", async () => {
  const page = await open(RUNNING);
  await page.click(page.$("day-prev"));
  assert.equal(page.$("day-name").textContent, "Gestern");
  assert.equal(page.location.search, `?date=${day(-1)}`);
  assert.equal(page.tab(), "all");
  assert.deepEqual(page.rows(), [`${day(-1)}-a`, `${day(-1)}-b`]);
  assert.deepEqual(page.counts(), { live: "(1)", all: "(2)", finished: "(1)", upcoming: "(1)" });

  await page.click(page.tabs.finished);
  assert.deepEqual(page.rows(), [`${day(-1)}-a`]);
  assert.equal(page.location.search, `?date=${day(-1)}&tab=finished`);
  await page.click(page.$("day-next"));
  await page.click(page.$("day-next"));
  assert.equal(page.$("day-name").textContent, "Morgen");
  assert.equal(page.tab(), "all"); // tomorrow has no finished matches

  await page.back();
  assert.deepEqual([page.$("day-name").textContent, page.tab()], ["Heute", "finished"]);
  await page.back();
  assert.deepEqual([page.$("day-name").textContent, page.tab()], ["Gestern", "finished"]);
  await page.back();
  await page.back();
  assert.deepEqual([page.$("day-name").textContent, page.tab()], ["Heute", "live"]);
  assert.deepEqual(page.dayRequests(), [day(-1), day(1)]); // a day seen before is not loaded again
});

test("Live leads from any day back to the running matches of today", async () => {
  const page = await open(RUNNING, { search: `?date=${day(3)}` });
  assert.deepEqual([page.tab(), page.rows().length], ["all", 2]);
  await page.click(page.tabs.live);
  assert.deepEqual([page.$("day-name").textContent, page.tab(), page.rows()], ["Heute", "live", ["live"]]);
  assert.equal(page.location.search, "?live=1");
});

test("the calendar picks a day within its limits, an unusable value changes nothing", async () => {
  const page = await open(RUNNING);
  const input = page.$("day-input");
  assert.deepEqual([input.value, input.getAttribute("min"), input.getAttribute("max")], [TODAY, day(-7), day(14)]);
  input.value = day(5);
  await input.fire("change");
  await settle();
  assert.equal(page.location.search, `?date=${day(5)}`);
  input.value = "";
  await input.fire("change");
  assert.equal(page.location.search, `?date=${day(5)}`);
  input.value = TODAY;
  await input.fire("change");
  assert.equal(page.$("day-name").textContent, "Heute");
});

test("the arrows end with the range, a day beyond it is explained and not requested", async () => {
  const last = await open(RUNNING, { search: `?date=${day(14)}` });
  assert.deepEqual([last.$("day-prev").disabled, last.$("day-next").disabled], [false, true]);
  const beyond = await open(RUNNING, { search: `?date=${day(-30)}` });
  assert.match(beyond.$("ticker-empty").textContent, /Wählbar ist/);
  assert.deepEqual(beyond.dayRequests(), []);
  await beyond.click(beyond.$("day-next"));
  assert.equal(beyond.location.search, `?date=${day(-7)}`);
});

test("a day that fails to load is tried again", async () => {
  let down = true;
  const page = await open(RUNNING, { search: `?date=${day(1)}`, dayMatches: (date) => (down ? null : { day: date, leagues: [], matches: [match("back", "scheduled")], pages: [] }) });
  assert.match(page.$("ticker-empty").textContent, /nicht laden/);
  down = false;
  for (const { callback, delay } of page.intervals) if (delay === 60_000) callback();
  await settle();
  assert.deepEqual(page.rows(), ["back"]);
});

test("a match still running after midnight stays live in yesterday's list and keeps its last state", async () => {
  const page = await open(RUNNING, { search: `?date=${day(-1)}`, dayMatches: (date) => ({ day: date, leagues: [], matches: [match("live", "first_half")], pages: [] }) });
  const minute = () => page.$("ticker").querySelector(".m-minute").textContent;
  page.send({ stream: "s", version: 2, matches: [{ ...match("live", "second_half"), minute: 88 }], removed: [], events: [] });
  assert.equal(minute(), "88'");
  page.send({ stream: "s", version: 3, matches: [match("live", "finished")], removed: [], events: [] });
  page.send({ stream: "s", version: 4, matches: [], removed: ["live"], events: [] });
  assert.equal(minute(), "Ende");
});

test("goals of today still ring and appear in 'Letzte Tore' on another day", async () => {
  const page = await open(RUNNING, { search: `?date=${day(1)}` });
  window.fire("click"); // browsers allow sound after a gesture only
  await settle();
  page.send({ stream: "s", version: 2, matches: [], removed: [], events: [{ id: "g", type: "goal", match_id: "live", league: "bl1", side: "home", home: "A", away: "B", minute: 5, score: { home: 1, away: 0 }, detected_at: new Date().toISOString() }] });
  assert.ok(page.tonesPlayed() > 0);
  assert.equal(page.$("goals-list").children.length, 1);
  assert.equal(page.$("toasts").children.length, 1);
});

test("team names link only to match pages that exist, the detail loads the events", async () => {
  const page = await open(RUNNING, { search: `?date=${day(-1)}` });
  const links = (id) => page.$("ticker").querySelector(`[data-id="${id}"]`).querySelectorAll("a").map((a) => a.getAttribute("href"));
  assert.deepEqual(links(`${day(-1)}-a`), [`/spiel/${day(-1)}-a`, `/spiel/${day(-1)}-a`]);
  assert.deepEqual(links(`${day(-1)}-b`), [null, null]);
  await page.click(page.$("ticker").querySelector(`[data-detail="${day(-1)}-a"]`));
  assert.match(page.$("md-body").textContent, /Gelb/);
});

test("the channels of a match on another day stand in its detail, not in the list", async () => {
  const texts = { title: "Wo läuft das Spiel?", all_countries: "Alle Länder", no_channel: "Kein Sender bekannt", note: "Ohne Gewähr." };
  const bl1 = { ...league("bl1", true), api_football_id: 78 };
  const page = await open(RUNNING, {
    search: `?date=${day(1)}`,
    snapshotExtra: { leagues: [bl1], tv: { texts, countries: [{ code: "DE", name: "Deutschland", leagues: { 78: { text: "Sky · DAZN", only_team: null, slots: [] } } }] } },
    dayMatches: (date) => ({ day: date, leagues: [bl1], matches: [match("next", "scheduled")], pages: [] }),
  });
  assert.deepEqual(page.rows(), ["next"]);
  assert.ok(!page.$("ticker").textContent.includes("📺"));
  await page.click(page.$("ticker").querySelector('[data-detail="next"]'));
  assert.equal(page.$("md-body").querySelector(".tv-box").textContent, "📺 Wo läuft das Spiel?DeutschlandSky · DAZNOhne Gewähr.");
});

test("an open match detail keeps its events when the day is loaded again", async () => {
  const page = await open(RUNNING, { search: `?date=${day(-1)}` });
  await page.click(page.$("ticker").querySelector(`[data-detail="${day(-1)}-a"]`));
  assert.match(page.$("md-body").textContent, /Gelb/);

  const { now } = Date;
  Date.now = () => now() + 11 * 60_000;
  try {
    for (const { callback, delay } of page.intervals) if (delay === 60_000) callback();
    await settle();
  } finally {
    Date.now = now;
  }
  assert.deepEqual(page.dayRequests(), [day(-1), day(-1)]);
  assert.match(page.$("md-body").textContent, /Gelb/);
});

test("'Nur Top-Ligen' also filters leagues that only another day has", async () => {
  const page = await open(RUNNING, { search: `?date=${day(1)}` });
  const topOnly = page.$("league-checks").querySelector('[data-kind="top-only"]');
  topOnly.checked = true;
  await topOnly.fire("change");
  assert.deepEqual(page.rows(), [`${day(1)}-a`]);
});
