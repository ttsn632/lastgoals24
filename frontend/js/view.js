// What the page shows: a day and a tab. Pure helpers, no DOM. Tested with `node --test`.
//
// A view is `{ day, tab }`. `day` is "YYYY-MM-DD" or null for today, `tab` one of
// TABS or null for "not chosen": then today opens with the running matches, or with
// all matches if none is running, and any other day with all its matches.
//
// It is kept in the address, so that links and the back button work:
//   /                          today, nothing chosen
//   /?live=1                   the running matches (becomes /?tab=all if none is running)
//   /?tab=finished             a tab of today (all, finished, upcoming)
//   /?date=2026-12-26          another day, also with `tab`

import { t, weekday } from "./i18n.js";

export const TABS = ["live", "all", "finished", "upcoming"];

/** Calendar day "YYYY-MM-DD" of a moment (in ms) in a time zone. */
export function dayIn(timezone, now) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(now);
  const part = (type) => parts.find((p) => p.type === type).value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** The day `n` days later (or earlier, if negative). */
export function addDays(day, n) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + n);
  return date.toISOString().slice(0, 10);
}

/** A real date; the year 2000 or later, as a typed year passes through 0002 and 0020. */
export function isDay(text) {
  if (!/^2\d{3}-\d{2}-\d{2}$/.test(text ?? "")) return false;
  const date = new Date(`${text}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(text);
}

/** The view an address (`location.search`) stands for. Anything unusable is ignored. */
export function parseView(search, today) {
  const params = new URLSearchParams(search);
  if (params.get("live") === "1") return { day: null, tab: "live" }; // running matches are always today's
  const date = params.get("date");
  const tab = params.get("tab");
  return {
    day: isDay(date) && date !== today ? date : null,
    tab: tab !== "live" && TABS.includes(tab) ? tab : null,
  };
}

/** `location.search` for a view; other parameters in `current` stay. */
export function viewSearch({ day, tab }, current = "") {
  const params = new URLSearchParams(current);
  for (const name of ["date", "live", "tab"]) params.delete(name);
  if (tab === "live") params.set("live", "1");
  else {
    if (day) params.set("date", day);
    if (tab && !(day && tab === "all")) params.set("tab", tab); // "all" is what another day opens with
  }
  const search = params.toString();
  return search ? `?${search}` : "";
}

/** First and last day that can be shown. */
export function dayRange(today, { back, ahead }) {
  return { first: addDays(today, -back), last: addDays(today, ahead) };
}

/** The day an arrow leads to (`step` -1 or 1), null at the end of the range. */
export function neighbourDay(day, step, { first, last }) {
  const next = addDays(day, step);
  if (step < 0) return next < first ? null : next > last ? last : next;
  return next > last ? null : next < first ? first : next;
}

/** Text of the date bar: `{ name: "Heute", date: "Do 01.01." }`. */
export function dayLabel(day, today) {
  const near = { [today]: "ui.today", [addDays(today, -1)]: "ui.yesterday", [addDays(today, 1)]: "ui.tomorrow" }[day];
  return {
    name: near ? t(near) : weekday(day, "long"),
    date: t("ui.day_short", { weekday: weekday(day, "short"), ...parts(day) }),
  };
}

/** "26.12.2026" */
export function formatDay(day) {
  return t("ui.day_full", parts(day));
}

function parts(day) {
  const [year, mm, dd] = day.split("-");
  return { year, mm, dd };
}
