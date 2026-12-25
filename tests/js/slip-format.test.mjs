// Pure helpers of "Meine Scheine" (frontend/js/slip-format.js).
import assert from "node:assert/strict";
import { test } from "node:test";

import { betLabel, changedTips, concerns, emptySlip, euros, formatWhen, fromLocalInput, latestGoal, missingIn, numberText, parseNumber, parseRoute, slipBody, tipClock, tipStateText, toLocalInput } from "../../frontend/js/slip-format.js";

const fixture = (id, status = "second_half") => ({ id, status, minute: 61, added_time: null, home: "Liverpool", away: "Everton", kickoff: "2026-12-26T15:00:00Z", score: { home: 1, away: 1 } });
const tip = (id, status, extra = {}) => ({ id, status, note: "", home: "A", away: "B", kickoff: null, label: "1", fixture: null, ...extra });
const slip = (id, ...tips) => ({ id, name: `S${id}`, tips });

test("amounts are read in German and English style", () => {
  const cases = { "10": 10, "10,5": 10.5, "10.50": 10.5, "1.234,50 €": 1234.5, "1.234": 1234, " 1,85 ": 1.85, "": null, abc: null, "-5": null, "1,2,3": null };
  for (const [text, value] of Object.entries(cases)) assert.equal(parseNumber(text), value, text);
  assert.equal(euros(5090), "50,90 €");
  assert.equal(euros(123450), "1.234,50 €");
  assert.equal(numberText(1.6), "1,60");
  assert.equal(numberText(null), "");
});

test("routes in the address", () => {
  assert.deepEqual(parseRoute("#schein/12"), { name: "schein", arg: "12" });
  assert.deepEqual(parseRoute("#schein-neu"), { name: "schein-neu", arg: "" });
  assert.deepEqual(parseRoute("#login=aB_-9"), { name: "login", arg: "aB_-9" });
  assert.deepEqual(parseRoute(""), { name: "", arg: "" });
  assert.deepEqual(parseRoute("#%x"), { name: "", arg: "" });
});

test("kickoff in inputs survives the round trip", () => {
  const iso = "2026-12-26T15:00:00.000Z";
  assert.equal(fromLocalInput(toLocalInput(iso)), iso);
  assert.equal(toLocalInput(null), "");
  assert.equal(fromLocalInput(""), null);
});

test("a tip shows minute, status or kickoff, and what is missing", () => {
  assert.equal(tipClock(tip(1, "shaky", { fixture: fixture("m") })), "61'");
  assert.equal(tipClock(tip(1, "won", { fixture: fixture("m", "finished") })), "Ende");
  assert.equal(tipClock(tip(1, "open")), "ohne Datum");
  assert.equal(tipClock(tip(1, "open", { kickoff_date: "2026-12-27" })), "So 27.12.");
  assert.equal(tipStateText(tip(1, "shaky", { note: "noch 1 Tor nötig" })), "◐ Wackelt · noch 1 Tor nötig");
  const now = new Date(2026, 11, 26, 9);
  assert.equal(formatWhen(new Date(2026, 11, 26, 18, 30).toISOString(), now), "18:30");
  assert.equal(formatWhen(new Date(2026, 11, 27, 18, 30).toISOString(), now), "So 27.12. 18:30");
});

test("only tips known before can change; new slips are no news", () => {
  const before = [slip(1, tip(1, "open"), tip(2, "good"))];
  const after = [slip(2, tip(3, "won")), slip(1, tip(1, "good"), tip(2, "good"))];
  assert.deepEqual(changedTips(before, after).map((change) => [change.slip.id, change.tip.id]), [[1, 1]]);
});

test("a batch concerns the slips only with an own match in it", () => {
  const slips = [slip(1, tip(1, "good", { fixture: fixture("m1") }), tip(2, "open"))];
  assert.equal(concerns(slips, ["x", "m1"]), true);
  assert.equal(concerns(slips, ["x"]), false);
});

test("the newest goal of an own running match", () => {
  const own = slip(1, tip(1, "won", { fixture: fixture("done", "finished") }), tip(2, "shaky", { fixture: fixture("m2") }));
  const goals = [{ id: "a", match_id: "x" }, { id: "b", match_id: "done" }, { id: "c", match_id: "m2", cancelled: true }, { id: "d", match_id: "m2" }];
  assert.equal(latestGoal(own, goals).goal.id, "d");
  assert.equal(latestGoal(own, goals.slice(0, 3)), null);
});

test("a draft says what is missing and becomes a request", () => {
  const draft = emptySlip();
  assert.deepEqual(missingIn(draft), ["die Namen beider Teams", "der Einsatz", "der mögliche Gewinn"]);
  Object.assign(draft.tips[0], { home: " A ", away: "B", odds: NaN });
  Object.assign(draft, { stake_cents: 0, payout_cents: 100 });
  assert.deepEqual(missingIn(draft), ["eine gültige Quote (oder keine)"]);
  draft.tips[0].odds = 1.5;
  draft.tips[0].fixture = fixture("m1");
  assert.deepEqual(missingIn(draft), []);
  assert.deepEqual(slipBody(draft).tips, [{ home: "A", away: "B", kickoff: "2026-12-26T15:00:00Z", kickoff_date: null, market: "1x2", selection: "1", line: null, text: "", odds: 1.5, fixture_id: "m1" }]);
});

test("bets have short names", () => {
  assert.equal(betLabel({ market: "over_under", selection: "over", line: 2.5 }), "Über 2,5");
  assert.equal(betLabel({ market: "btts", selection: "no" }), "Nicht beide treffen");
  assert.equal(betLabel({ market: "double_chance", selection: "1X" }), "1X");
  assert.equal(betLabel({ market: "other", selection: null, text: "HC 0:1" }), "HC 0:1");
});
