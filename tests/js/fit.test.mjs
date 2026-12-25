// Long team names on phones: smaller first, then two lines. Text widths are simulated.
import assert from "node:assert/strict";
import { test } from "node:test";

import { FakeElement, startApp } from "./fake-dom.mjs";

let cell = 90; // px for a name
let measured = 0;
const CHAR = { null: 6.6, small: 6 };
Object.defineProperty(FakeElement.prototype, "clientWidth", {
  get() {
    measured += 1;
    return cell;
  },
});
Object.defineProperty(FakeElement.prototype, "scrollWidth", {
  get() {
    const fit = this.getAttribute("data-fit");
    return fit === "wrap" ? cell : Math.max(cell, this.querySelector(".m-short").textContent.length * CHAR[fit]);
  },
});

const match = (home, away) => ({
  id: "m", league: "l", status: "first_half", score: { home: 0, away: 0 }, kickoff: "2026-12-25T14:30:00Z", minute: 12, added_time: null,
  home: { name: home }, away: { name: away }, halftime_score: null, red_cards: { home: 0, away: 0 }, goals: [], timeline: [],
});
const page = await startApp(
  () => ({
    stream: "s", version: 1, provider: "mock", generated_at: new Date().toISOString(),
    leagues: [{ key: "l", name: "l", country: "X", flag: "", color: "#c8102e", top: true, logo: null }],
    matches: [match("Bayern München", "Real Valladolid")],
    layout: { active: [{ league: "l", matches: ["m"] }], finished: [], archived: [] },
    recent_goals: [], recent_red_cards: [], recent_goals_limit: 10, goal_buffer_size: 200,
  }),
  { phone: true },
);

let version = 1;
const show = (home, away, score = { home: 0, away: 0 }) => page.send({ stream: "s", version: (version += 1), matches: [{ ...match(home, away), score }], removed: [], events: [] });
const fits = () => page.$("ticker").querySelectorAll(".m-name").map((name) => name.getAttribute("data-fit"));

test("a name that fits stays as it is, a longer one gets smaller, a very long one wraps", () => {
  assert.deepEqual(fits(), [null, "small"]);
  show("New England Revolution", "Bayern München");
  assert.deepEqual(fits(), ["wrap", null]);
});

test("the full names of two teams with the same short name are fitted as well", () => {
  show("Bayern München", "FC Bayern München");
  assert.deepEqual(fits(), ["small", "wrap"]);
});

test("another width or a loaded font fits all names again", () => {
  show("Central Coast Mariners", "Arsenal");
  assert.deepEqual(fits(), ["wrap", null]);
  cell = 200;
  window.innerWidth = 600;
  window.fire("resize");
  assert.deepEqual(fits(), [null, null]);
  cell = 90;
  document.fonts.fire("loadingdone");
  assert.deepEqual(fits(), ["wrap", null]);
});

test("a resize that keeps the width, like the address bar on a phone, measures nothing", () => {
  measured = 0;
  window.fire("resize");
  assert.equal(measured, 0);
});

test("a wider score leaves less space, so the names are fitted again", () => {
  show("Real Madrid", "Arsenal");
  assert.deepEqual(fits(), [null, null]);
  cell = 70;
  show("Real Madrid", "Arsenal", { home: 10, away: 0 });
  assert.deepEqual(fits(), ["small", null]);
});
