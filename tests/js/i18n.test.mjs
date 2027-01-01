// The page in other languages: texts (frontend/js/i18n.js) and the running list.
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { afterEach, test } from "node:test";

import { countryLabel, describeTimelineEvent, formatKickoff, matchesFilter, statusLabel, varDecision } from "../../frontend/js/format.js";
import { leagueName, matchPath, scoreText, t, useTexts } from "../../frontend/js/i18n.js";
import { dayLabel, formatDay } from "../../frontend/js/view.js";
import { startApp } from "./fake-dom.mjs";
import { textsOf } from "./texts.mjs";

const CODES = readdirSync(new URL("../../frontend/i18n", import.meta.url)).map((name) => name.replace(".json", ""));
afterEach(() => useTexts(textsOf("de")));

const cup = { key: "ucl", name: "Champions League", country: "Europa", flag: "eu", color: "#123456", top: true, logo: null, api_football_id: 2 };
const match = (status, extra = {}) => ({
  id: "af-1", league: "ucl", status, kickoff: "2026-12-25T14:30:00Z", minute: null, added_time: null,
  home: { name: "Kasımpaşa" }, away: { name: "Lyon" }, score: { home: 2, away: 1 },
  halftime_score: { home: 1, away: 0 }, red_cards: { home: 0, away: 0 }, goals: [], timeline: [], ...extra,
});
const snapshot = (matches) => ({
  stream: "s1", version: 1, timezone: "Europe/Berlin", generated_at: new Date().toISOString(), day_range: { back: 7, ahead: 14 },
  leagues: [cup], matches, layout: { active: [{ matches: matches.map(({ id }) => id) }], finished: [], archived: [] }, recent_goals: [], recent_red_cards: [], chances: [], tv: null,
});

test("dates, scores, addresses and names follow the language", () => {
  useTexts(textsOf("tr"));
  assert.deepEqual(dayLabel("2026-12-25", "2027-01-01"), { name: "Cuma", date: "25.12 Cum" });
  assert.equal(dayLabel("2026-12-31", "2027-01-01").name, "Dün");
  assert.equal(matchPath("af-1"), "/tr/mac/af-1");
  assert.equal(scoreText({ home: 2, away: 1 }), "2-1");
  assert.equal(leagueName(cup), "Şampiyonlar Ligi");
  assert.equal(countryLabel(cup), "Avrupa");
  assert.equal(countryLabel({ country: "Turkey", flag: "tr" }), "Türkiye");
  assert.equal(statusLabel(match("half_time")), "Devre");

  useTexts(textsOf("fr"));
  assert.equal(dayLabel("2026-12-25", "2027-01-01").name, "Vendredi");
  assert.equal(formatDay("2026-12-25"), "25/12/2026");
  assert.equal(countryLabel({ country: "Spanien", flag: "es", top: true }), "Espagne");
  assert.equal(varDecision("Goal Disallowed - offside"), "But refusé (hors-jeu)");
  assert.deepEqual(describeTimelineEvent({ kind: "goal", player: "A", assist: "B" }).lines, ["Passe décisive : B"]);

  useTexts(textsOf("de"));
  assert.equal(dayLabel("2026-12-25", "2027-01-01").name, "Freitag"); // nothing stays from before
  assert.equal(matchPath("af-1"), "/spiel/af-1");
});

test("a Turkish name is found with and without its own letters", () => {
  for (const query of ["kasımpaşa", "kasimpasa", "KASIMPAŞA"]) assert.ok(matchesFilter(match("scheduled"), { query }), query);
});

test("a value stands as it is in a text, an unknown text is an error", () => {
  assert.equal(t("ui.empty.no_team", { query: "$& {x}" }), "Kein Team gefunden für „$& {x}“.");
  assert.throws(() => t("ui.nope"), /ui\.nope/);
  assert.throws(() => t("ui.toString"), /toString/);
});

test("status labels are short enough for their column", () => {
  for (const code of CODES) {
    for (const label of Object.values(textsOf(code).ui.status)) assert.ok(label.length <= 8, `${code}: ${label}`);
  }
});

test("every language has times and an Intl locale", () => {
  for (const code of CODES) {
    useTexts(textsOf(code));
    assert.match(formatKickoff("2026-12-25T14:30:00Z"), /^\d\d:\d\d$/, code);
    assert.deepEqual(Intl.DateTimeFormat.supportedLocalesOf([textsOf(code).language.locale]).length, 1, code);
  }
});

test("the list in Spanish: texts, links, scores and the channels of that language", async () => {
  const page = await startApp(() => snapshot([match("second_half", { minute: 60 })]), { language: "es" });
  assert.deepEqual(page.requests, ["/api/matches?lang=es"]);
  const row = page.$("ticker").children[0];
  assert.equal(row.querySelector(".m-name").getAttribute("href"), "/es/partido/af-1");
  assert.equal(row.querySelector(".score").textContent, "2-1");
  assert.equal(row.querySelector(".m-ht").textContent, "Desc. 1-0");
  assert.equal(page.$("day-name").textContent, "Hoy");
  assert.equal(page.$("sound-toggle").getAttribute("aria-label"), "Sonido activado");

  page.$("search").value = "xyz";
  await page.$("search").fire("input");
  assert.equal(page.$("ticker-empty").textContent, "No se ha encontrado ningún equipo para «xyz».");
});

test("on a plain web server, without texts in the page, the German file is loaded", async () => {
  const page = await startApp((path) => (path === "/i18n/de.json" ? textsOf("de") : snapshot([match("scheduled")])), { language: null });
  assert.deepEqual(page.requests, ["/i18n/de.json", "/api/matches"]);
  assert.equal(page.$("day-name").textContent, "Heute");
});
