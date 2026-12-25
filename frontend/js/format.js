// Pure formatting and filtering helpers (no DOM). Tested with `node --test`.

const PHASE = {
  scheduled: "upcoming",
  postponed: "upcoming",
  finished: "finished",
  cancelled: "finished",
};

/** "upcoming", "live" or "finished"; mirrors MatchStatus.phase in the backend. */
export function phaseOf(match) {
  return PHASE[match.status] ?? "live";
}

const STATUS_LABEL = {
  half_time: "HZ",
  extra_time_break: "Pause",
  penalties: "Elfm.",
  interrupted: "Unterbr.",
  finished: "Ende",
  postponed: "Verl.",
  cancelled: "Abg.",
};

/** Minute like 67' or 45+2'. */
export function formatMinute(minute, addedTime) {
  if (minute == null) return "";
  return addedTime ? `${minute}+${addedTime}'` : `${minute}'`;
}

/** Text for the minute/status column: running minute or a status label ("" before kickoff). */
export function statusLabel(match) {
  if (match.status === "scheduled") return "";
  if (STATUS_LABEL[match.status]) return STATUS_LABEL[match.status];
  return formatMinute(match.minute, match.added_time) || "live";
}

/** Kickoff as "18:30" in the browser's time zone. */
export function formatKickoff(iso) {
  return new Date(iso).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
}

/** Kickoff with date, e.g. "Fr., 25.12., 18:30" (for tooltips). */
export function formatKickoffLong(iso) {
  return new Date(iso).toLocaleString("de-DE", {
    weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

/** Lower-case, accents removed: "Atlético München" -> "atletico munchen". */
export function normalize(text) {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
}

/** Does a match pass the current tab, search text and league selection? */
export function matchesFilter(match, { tab = "all", query = "", leagues = null } = {}) {
  if (leagues && !leagues.has(match.league)) return false;
  if (tab !== "all" && phaseOf(match) !== tab) return false;
  const q = normalize(query);
  if (!q) return true;
  return normalize(match.home.name).includes(q) || normalize(match.away.name).includes(q);
}

/** Stable hue (0-359) per team, used to tint the neutral shirt icon. */
export function teamHue(name) {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.codePointAt(0)) >>> 0;
  return hash % 360;
}

const GOAL_KIND = { penalty: "Elfmeter", own_goal: "Eigentor" };

/** Small suffix for a goal, e.g. "(Elfmeter)". */
export function goalKindLabel(kind) {
  return GOAL_KIND[kind] ? `(${GOAL_KIND[kind]})` : "";
}
