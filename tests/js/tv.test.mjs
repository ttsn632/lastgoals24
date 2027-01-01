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

test("a fixed kickoff slot decides, in the local time of the league", () => {
  const slot = (weekday, time, text, timezone = "Europe/Berlin") => ({ weekday, time, timezone, text });
  const slots = [slot("Sat", "15:30", "Sky · Konferenz: DAZN"), slot("Sun", null, "DAZN"), slot("Fri", "15:00", "", "Europe/London")];
  const guide = { leagues: { 78: { text: "Sky · DAZN", only_team: null, slots } } };
  const at = (kickoff, known = true) => tvLine(guide, { api_football_id: 78 }, { ...match("A", "B"), kickoff, kickoff_known: known });
  assert.equal(at("2026-12-19T14:30:00Z"), "📺 Sky · Konferenz: DAZN");
  assert.equal(at("2026-08-29T13:30:00Z"), "📺 Sky · Konferenz: DAZN"); // summer time
  assert.equal(at("2026-12-19T17:30:00Z"), "📺 Sky · DAZN"); // no rule for this time
  assert.equal(at("2026-12-20T18:30:00Z"), "📺 DAZN");
  assert.equal(at("2026-12-19T23:30:00Z"), "📺 DAZN"); // already Sunday in Berlin
  assert.equal(at("2026-12-18T15:00:00Z"), ""); // nobody may show it
  assert.equal(at("2026-12-19T14:30:00Z", false), "📺 Sky · DAZN"); // only a placeholder
});
