// Pure helpers for bet slips (no DOM). Tested with `node --test`.

import { formatKickoff, formatMinute, phaseOf } from "./format.js";

/** Symbol and wording per tip status; the colours are in account.css (`.st-<status>`). */
const STATUS = {
  open: { icon: "⏳", word: "Offen" },
  good: { icon: "●", word: "Läuft gut" },
  shaky: { icon: "◐", word: "Wackelt" },
  won: { icon: "✓", word: "Gewonnen" },
  lost: { icon: "✕", word: "Verloren" },
  void: { icon: "⊘", word: "Storniert" },
};

export const isSettled = (status) => status === "won" || status === "lost" || status === "void";

/** The badge on the head card of a slip: running until it is decided, however its tips stand. */
export function slipBadge({ status }) {
  if (!isSettled(status)) return { status: "good", text: "● LÄUFT" };
  const { icon, word } = STATUS[status];
  return { status, text: `${icon} ${word.toUpperCase()}` };
}

/** "◐ Wackelt · noch 1 Tor nötig" */
export function tipStateText(tip) {
  const { icon, word } = STATUS[tip.status];
  return `${icon} ${word}${tip.note ? ` · ${tip.note}` : ""}`;
}

/** What stands in front of a tip's match: minute, "HZ", "Ende" or the kickoff. */
export function tipClock(tip) {
  const { fixture } = tip;
  if (!fixture || phaseOf(fixture) === "upcoming") return tipWhen(tip) || "ohne Datum";
  const label = { finished: "Ende", cancelled: "Abg.", half_time: "HZ", extra_time_break: "Pause", penalties: "Elfm.", interrupted: "Unterbr." }[fixture.status];
  return label ?? (formatMinute(fixture.minute, fixture.added_time) || "live");
}

/** When a tip's match starts: the time of the assigned match, else what was read or typed; null if unknown. */
export const tipKickoff = ({ fixture, kickoff }) => fixture?.kickoff ?? kickoff;

/** Kickoff of a tip, or only the day if the slip has no time; "" if neither is known. */
export function tipWhen(tip) {
  const kickoff = tipKickoff(tip);
  if (kickoff) return formatWhen(kickoff);
  return tip.kickoff_date ? formatDay(new Date(`${tip.kickoff_date}T12:00`)) : "";
}

/** "Sa 26.12." */
function formatDay(date) {
  const weekday = date.toLocaleDateString("de-DE", { weekday: "short" }).replace(".", "");
  return `${weekday} ${date.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })}`;
}

/** Kickoff as "18:30" today, else "Sa 26.12. 18:30". */
export function formatWhen(iso, now = new Date()) {
  const date = new Date(iso);
  if (date.toDateString() === now.toDateString()) return formatKickoff(iso);
  return `${formatDay(date)} ${formatKickoff(iso)}`;
}

/** 5090 -> "50,90 €" */
export function euros(cents) {
  return `${(cents / 100).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

/** Typed numbers in German or English style: "1.234,50 €" -> 1234.5; null if it is no number. */
export function parseNumber(text) {
  let value = String(text).replace(/[€\s]/g, "");
  if (value.includes(",")) value = value.replace(/\./g, "").replace(",", ".");
  else if (/^\d{1,3}(\.\d{3})+$/.test(value)) value = value.replace(/\./g, "");
  return /^\d+(\.\d+)?$/.test(value) ? Number(value) : null;
}

/** 50.9 -> "50,90", for input fields. */
export function numberText(value) {
  return value == null ? "" : value.toFixed(2).replace(".", ",");
}

/** ISO time -> value of an <input type="datetime-local"> in the browser's time zone. */
export function toLocalInput(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export const fromLocalInput = (value) => (value ? new Date(value).toISOString() : null);

/** The bets that can be evaluated, as the choices of one select: value = "market:selection". */
export const BETS = [
  ["1x2:1", "1 · Heimsieg"],
  ["1x2:X", "X · Unentschieden"],
  ["1x2:2", "2 · Auswärtssieg"],
  ["double_chance:1X", "1X · Heim oder Unentschieden"],
  ["double_chance:X2", "X2 · Auswärts oder Unentschieden"],
  ["double_chance:12", "12 · kein Unentschieden"],
  ["over_under:over", "Über … Tore"],
  ["over_under:under", "Unter … Tore"],
  ["btts:yes", "Beide treffen: Ja"],
  ["btts:no", "Beide treffen: Nein"],
  ["other", "Anderer Tipp"],
];

const LINES = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5];

/** The lines to choose from; a slip may carry a higher one, up to 19.5. */
export const lineChoices = (line) => (LINES.includes(line) ? LINES : [...LINES, line].sort((a, b) => a - b));

/** Short name of a bet, like `bet_label` in the backend. */
export function betLabel({ market, selection, line, text }) {
  if (market === "over_under") return `${selection === "over" ? "Über" : "Unter"} ${String(line).replace(".", ",")}`;
  if (market === "btts") return selection === "yes" ? "Beide treffen" : "Nicht beide treffen";
  return selection || text || "";
}

export const emptyTip = () => ({ home: "", away: "", kickoff: null, kickoff_date: null, market: "1x2", selection: "1", line: null, text: "", odds: null, fixture: null });
export const emptySlip = () => ({ name: "", bookmaker: "", stake_cents: null, payout_cents: null, tips: [emptyTip()] });

/** What still keeps a draft from being saved, in words; [] when it is complete. */
export function missingIn(draft) {
  const missing = [];
  if (draft.tips.length === 0) missing.push("mindestens ein Tipp");
  if (draft.tips.some((tip) => !tip.home.trim() || !tip.away.trim())) missing.push("die Namen beider Teams");
  if (draft.tips.some((tip) => tip.market === "other" && !tip.text.trim())) missing.push("die Beschreibung des anderen Tipps");
  if (draft.tips.some((tip) => Number.isNaN(tip.odds) || (tip.odds !== null && tip.odds < 1))) missing.push("eine gültige Quote (oder keine)");
  if (draft.stake_cents === null) missing.push("der Einsatz");
  if (draft.payout_cents === null) missing.push("der mögliche Gewinn");
  return missing;
}

/** The body of POST /api/slips for a complete draft. */
export function slipBody(draft) {
  return {
    name: draft.name.trim(),
    bookmaker: draft.bookmaker.trim(),
    stake_cents: draft.stake_cents,
    payout_cents: draft.payout_cents,
    tips: draft.tips.map((tip) => ({
      home: tip.home.trim(),
      away: tip.away.trim(),
      kickoff: tipKickoff(tip),
      kickoff_date: tip.kickoff_date,
      market: tip.market,
      selection: tip.selection,
      line: tip.line,
      text: tip.text.trim(),
      odds: tip.odds,
      fixture_id: tip.fixture?.id ?? null,
    })),
  };
}

/** Tips whose status differs between two versions of the slip list, with their slip. New slips do not count. */
export function changedTips(before, after) {
  const known = new Map(before.flatMap((slip) => slip.tips.map((tip) => [tip.id, tip.status])));
  return after.flatMap((slip) => slip.tips.filter((tip) => known.has(tip.id) && known.get(tip.id) !== tip.status).map((tip) => ({ slip, tip })));
}

/** Does one of these slips have a tip on one of these matches? */
export function concerns(slips, matchIds) {
  const ids = new Set(matchIds);
  return slips.some((slip) => slip.tips.some((tip) => tip.fixture && ids.has(tip.fixture.id)));
}

/** The newest goal (not taken back) in a match of this slip that is still running, with its tip; null if there is none. */
export function latestGoal(slip, recentGoals) {
  for (const goal of recentGoals) {
    const tip = goal.cancelled ? null : slip.tips.find(({ fixture }) => fixture?.id === goal.match_id && phaseOf(fixture) === "live");
    if (tip) return { goal, tip };
  }
  return null;
}

/** Split "#schein/12" into { name: "schein", arg: "12" }, "#login=x" into { name: "login", arg: "x" }. */
export function parseRoute(hash) {
  const [, name, arg] = /^#?([a-z-]*)(?:[/=](.*))?$/.exec(hash) ?? [null, "", ""];
  return { name, arg: arg ?? "" };
}
