import assert from "node:assert/strict";
import { test } from "node:test";

import { tvLine } from "../../frontend/js/tv.js";

const tv = { country: "DE", note: "", leagues: { 78: { text: "Sky · DAZN", only_team: null }, 5: { text: "RTL+", only_team: "Germany" } } };
const match = (home, away, status = "scheduled") => ({ status, home: { name: home }, away: { name: away } });

test("a match shows the channels of its league", () => {
  assert.equal(tvLine(tv, { api_football_id: 78 }, match("A", "B")), "📺 Sky · DAZN");
});

test("no line without reliable data, or when the match is not played", () => {
  assert.equal(tvLine(tv, { api_football_id: 290 }, match("A", "B")), "");
  assert.equal(tvLine(tv, { api_football_id: null }, match("A", "B")), "");
  assert.equal(tvLine(tv, {}, match("A", "B")), "");
  assert.equal(tvLine(null, { api_football_id: 78 }, match("A", "B")), ""); // older backend
  for (const status of ["postponed", "cancelled"]) assert.equal(tvLine(tv, { api_football_id: 78 }, match("A", "B", status)), "");
});

test("rights to a national team count only for its matches", () => {
  assert.equal(tvLine(tv, { api_football_id: 5 }, match("Italy", "Malta")), "");
  assert.equal(tvLine(tv, { api_football_id: 5 }, match("Italy", "Germany")), "📺 RTL+");
});
