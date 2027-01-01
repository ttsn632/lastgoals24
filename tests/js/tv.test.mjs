import assert from "node:assert/strict";
import { test } from "node:test";

import { FakeElement } from "./fake-dom.mjs";
import { tvBox, tvChannels, tvLine } from "../../frontend/js/tv.js";

const tv = { code: "DE", name: "Deutschland", leagues: { 78: { text: "Sky · DAZN", only_team: null }, 5: { text: "RTL+", only_team: "Germany" } } };
const match = (home, away, status = "scheduled") => ({ status, home: { name: home }, away: { name: away } });

test("a match shows the channels of its league", () => {
  assert.equal(tvLine(tv, { api_football_id: 78 }, match("A", "B")), "Sky · DAZN");
});

test("no line without reliable data, or when the match is not played", () => {
  assert.equal(tvLine(tv, { api_football_id: 290 }, match("A", "B")), "");
  assert.equal(tvLine(tv, { api_football_id: null }, match("A", "B")), "");
  assert.equal(tvLine(tv, {}, match("A", "B")), "");
  for (const status of ["postponed", "cancelled"]) assert.equal(tvLine(tv, { api_football_id: 78 }, match("A", "B", status)), "");
});

test("rights to a national team count only for its matches", () => {
  assert.equal(tvLine(tv, { api_football_id: 5 }, match("Italy", "Malta")), "");
  assert.equal(tvLine(tv, { api_football_id: 5 }, match("Italy", "Germany")), "RTL+");
});

test("a fixed kickoff slot decides, in the local time of the league", () => {
  const slot = (weekday, time, text, timezone = "Europe/Berlin") => ({ weekday, time, timezone, text });
  const slots = [slot("Sat", "15:30", "Sky · Konferenz: DAZN"), slot("Sun", null, "DAZN"), slot("Fri", "15:00", "", "Europe/London")];
  const guide = { leagues: { 78: { text: "Sky · DAZN", only_team: null, slots } } };
  const at = (kickoff, known = true) => tvLine(guide, { api_football_id: 78 }, { ...match("A", "B"), kickoff, kickoff_known: known });
  assert.equal(at("2026-12-19T14:30:00Z"), "Sky · Konferenz: DAZN");
  assert.equal(at("2026-08-29T13:30:00Z"), "Sky · Konferenz: DAZN"); // summer time
  assert.equal(at("2026-12-19T17:30:00Z"), "Sky · DAZN"); // no rule for this time
  assert.equal(at("2026-12-20T18:30:00Z"), "DAZN");
  assert.equal(at("2026-12-19T23:30:00Z"), "DAZN"); // already Sunday in Berlin
  assert.equal(at("2026-12-18T15:00:00Z"), ""); // nobody may show it
  assert.equal(at("2026-12-19T14:30:00Z", false), "Sky · DAZN"); // only a placeholder
});

const country = (code, name, text) => ({ code, name, leagues: text ? { 78: { text, only_team: null, slots: [] } } : {} });
const countries = [country("TR", "Türkei", ""), country("DE", "Deutschland", "DAZN"), country("ES", "Spanien", ""), country("PL", "Polen", "Eleven Sports")];

test("the visitor's country comes first, others only with a channel", () => {
  const { own, others } = tvChannels({ countries }, { api_football_id: 78 }, match("A", "B"));
  assert.deepEqual(own, { code: "TR", name: "Türkei", text: "" });
  assert.deepEqual(others.map(({ code }) => code), ["DE", "PL"]);
});

test("no box when nobody is known to show the match", () => {
  assert.equal(tvChannels({ countries }, { api_football_id: 290 }, match("A", "B")), null);
  assert.equal(tvChannels({ countries }, { api_football_id: 78 }, match("A", "B", "cancelled")), null);
  assert.equal(tvChannels({ countries: [] }, { api_football_id: 78 }, match("A", "B")), null); // out of season
  assert.equal(tvChannels(null, { api_football_id: 78 }, match("A", "B")), null);
  assert.equal(tvChannels({ country: "DE", leagues: {} }, { api_football_id: 78 }, match("A", "B")), null); // older backend
});

test("the box has a flag per country and hides the others behind 'Alle Länder'", () => {
  class Node {}
  Object.setPrototypeOf(Object.getPrototypeOf(FakeElement.prototype), Node.prototype);
  Object.assign(globalThis, {
    Node,
    document: { createElement: (tag) => new FakeElement(tag), createElementNS: (_ns, tag) => new FakeElement(tag), createTextNode: (text) => ({ textContent: text }) },
  });
  const texts = { title: "Wo läuft das Spiel?", all_countries: "Alle Länder", no_channel: "Kein Sender bekannt", note: "Ohne Gewähr." };
  const box = tvBox(tvChannels({ countries }, { api_football_id: 78 }, match("A", "B")), texts);
  const rows = box.querySelectorAll(".tv-row");
  assert.deepEqual(rows.map((row) => row.textContent), ["TürkeiKein Sender bekannt", "DeutschlandDAZN", "PolenEleven Sports"]);
  assert.deepEqual(rows.map((row) => row.querySelector("use").getAttribute("href")), ["/flags.svg#tr", "/flags.svg#de", "/flags.svg#pl"]);
  assert.deepEqual(rows.map((row) => row.classList.contains("is-own")), [true, false, false]);
  const more = box.querySelector("details");
  assert.equal(more.querySelector("summary").textContent, "Alle Länder");
  assert.equal(more.querySelectorAll(".tv-row").length, 2);

  const alone = tvBox({ own: { code: "DE", name: "Deutschland", text: "DAZN" }, others: [] }, texts);
  assert.equal(alone.querySelector("details"), null);
});
