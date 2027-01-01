// Day and tab in the address, labels of the date bar (frontend/js/view.js).
import assert from "node:assert/strict";
import { test } from "node:test";

import "./texts.mjs";
import { addDays, dayIn, dayLabel, dayRange, formatDay, isDay, neighbourDay, parseView, viewSearch } from "../../frontend/js/view.js";

const TODAY = "2027-01-01";

test("the day begins at midnight in the site's time zone", () => {
  assert.equal(dayIn("Europe/Berlin", Date.parse("2026-12-31T22:59:59Z")), "2026-12-31");
  assert.equal(dayIn("Europe/Berlin", Date.parse("2026-12-31T23:00:00Z")), "2027-01-01");
  assert.equal(dayIn("Europe/Berlin", Date.parse("2026-07-01T22:00:00Z")), "2026-07-02");
});

test("days are added across months, years and clock changes", () => {
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(addDays("2027-03-01", -1), "2027-02-28");
  assert.equal(addDays("2027-03-27", 2), "2027-03-29");
});

test("only real dates count as a day", () => {
  assert.ok(isDay("2028-02-29"));
  for (const text of ["2027-02-29", "2027-13-01", "0002-01-01", "1.1.2027", "", null]) assert.ok(!isDay(text), String(text));
});

test("the address names a day and a tab, anything else is ignored", () => {
  assert.deepEqual(parseView("", TODAY), { day: null, tab: null });
  assert.deepEqual(parseView("?live=1&date=2026-12-26", TODAY), { day: null, tab: "live" });
  assert.deepEqual(parseView("?date=2026-12-26", TODAY), { day: "2026-12-26", tab: null });
  assert.deepEqual(parseView("?date=2026-12-26&tab=finished", TODAY), { day: "2026-12-26", tab: "finished" });
  assert.deepEqual(parseView(`?date=${TODAY}&tab=live`, TODAY), { day: null, tab: null });
  assert.deepEqual(parseView("?date=morgen&tab=x&live=0", TODAY), { day: null, tab: null });
});

test("a view survives the way through the address, other parameters stay", () => {
  for (const view of [{ day: null, tab: null }, { day: null, tab: "live" }, { day: null, tab: "all" }, { day: "2026-12-26", tab: null }, { day: "2026-12-26", tab: "upcoming" }]) {
    assert.deepEqual(parseView(viewSearch(view), TODAY), view);
  }
  assert.equal(viewSearch({ day: "2026-12-26", tab: "all" }), "?date=2026-12-26");
  assert.equal(viewSearch({ day: null, tab: null }, "?live=1"), "");
  assert.equal(viewSearch({ day: null, tab: "live" }, "?ref=a&date=2026-12-26&tab=all"), "?ref=a&live=1");
});

test("the arrows stop at the ends of the range and lead back into it", () => {
  const range = dayRange(TODAY, { back: 7, ahead: 14 });
  assert.deepEqual(range, { first: "2026-12-25", last: "2027-01-15" });
  assert.equal(neighbourDay(TODAY, 1, range), "2027-01-02");
  assert.equal(neighbourDay(range.first, -1, range), null);
  assert.equal(neighbourDay(range.last, 1, range), null);
  assert.equal(neighbourDay("2026-11-01", 1, range), range.first);
  assert.equal(neighbourDay("2027-05-01", -1, range), range.last);
});

test("the label says Gestern, Heute, Morgen or the weekday", () => {
  assert.deepEqual(dayLabel(TODAY, TODAY), { name: "Heute", date: "Fr 01.01." });
  assert.equal(dayLabel("2026-12-31", TODAY).name, "Gestern");
  assert.equal(dayLabel("2027-01-02", TODAY).name, "Morgen");
  assert.deepEqual(dayLabel("2027-01-03", TODAY), { name: "Sonntag", date: "So 03.01." });
  assert.equal(formatDay("2026-12-26"), "26.12.2026");
});
