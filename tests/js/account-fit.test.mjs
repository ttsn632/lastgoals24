// Team names on phones that change while "Meine Scheine" hides the match list. Text widths are simulated.
import assert from "node:assert/strict";
import { test } from "node:test";

import { FakeElement, settle, startApp } from "./fake-dom.mjs";

const laidOut = (el) => {
  for (let node = el; node; node = node.parent) if (node.hidden) return false;
  return true;
};
Object.defineProperty(FakeElement.prototype, "clientWidth", { get() { return laidOut(this) ? 90 : 0; } });
Object.defineProperty(FakeElement.prototype, "scrollWidth", {
  get() {
    if (!laidOut(this)) return 0;
    const width = { small: 6, wrap: 0 }[this.getAttribute("data-fit")] ?? 6.6;
    return Math.max(90, this.querySelector(".m-short").textContent.length * width);
  },
});

const match = (home, away) => ({
  id: "m", league: "l", status: "first_half", score: { home: 0, away: 0 }, kickoff: "2026-12-25T14:30:00Z", minute: 12, added_time: null,
  home: { name: home }, away: { name: away }, halftime_score: null, red_cards: { home: 0, away: 0 }, goals: [], timeline: [],
});
const snapshot = {
  stream: "s", version: 1, provider: "mock", generated_at: new Date().toISOString(), accounts: true,
  leagues: [{ key: "l", name: "l", country: "X", flag: "", color: "#c8102e", top: true, logo: null }],
  matches: [match("Arsenal", "Everton")],
  layout: { active: [{ league: "l", matches: ["m"] }], finished: [], archived: [] },
  recent_goals: [], recent_red_cards: [], recent_goals_limit: 10, goal_buffer_size: 200,
};
const page = await startApp((path) => (path.startsWith("/api/account") ? { email: null } : snapshot), { phone: true });
await import("../../frontend/js/account.js");
await settle();
page.$("layout").append(page.$("ticker"), page.$("goals-list"));

const open = (hash) => {
  location.hash = hash;
  window.fire("hashchange");
};
const fits = (list, name) => page.$(list).querySelectorAll(name).map((el) => el.getAttribute("data-fit"));

test("names that changed behind 'Meine Scheine' are fitted when the match list is back", () => {
  open("#scheine");
  assert.equal(page.$("layout").hidden, true);
  const names = ["Real Valladolid", "New England Revolution"];
  const goal = { id: "g", type: "goal", match_id: "m", league: "l", side: "home", home: names[0], away: names[1], minute: 13, score: { home: 1, away: 0 }, detected_at: new Date().toISOString() };
  page.send({ stream: "s", version: 2, matches: [match(...names)], removed: [], events: [goal] });
  open("#spiele");
  assert.equal(page.$("layout").hidden, false);
  assert.deepEqual(fits("ticker", ".m-name"), ["small", "wrap"]);
  assert.deepEqual(fits("goals-list", ".g-name"), ["small", "wrap"]);
});
