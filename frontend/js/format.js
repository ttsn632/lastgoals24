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

const NAME_NOISE = new Set(["FC", "SC", "AC", "AS", "SV", "VfB", "VfL", "RC", "SSC", "OGC", "AFC", "AJ", "TSG", "FSV", "SpVgg", "LOSC", "CP"]);

/** Up to three letters for the crest fallback: "Borussia Dortmund" -> "BD", "Arsenal" -> "ARS". */
export function initials(name) {
  const words = name
    .replace(/[^\p{L}\p{N} ]/gu, " ")
    .split(/\s+/)
    .filter((w) => w && !/^\d+$/.test(w) && !NAME_NOISE.has(w));
  if (words.length === 0) return name.replace(/[^\p{L}]/gu, "").slice(0, 3).toUpperCase();
  if (words.length === 1) return words[0].slice(0, 3).toUpperCase();
  return words.slice(0, 3).map((w) => w[0]).join("").toUpperCase();
}

/** Club colour as hex: the provider's colour, or a stable colour derived from the name. */
export function teamColor(team) {
  if (team.color && /^#[0-9a-f]{6}$/i.test(team.color)) return team.color.toLowerCase();
  return hslToHex(teamHue(team.name), 55, 42);
}

/** Black or white, whichever reads better on `hex` (WCAG relative luminance). */
export function readableTextColor(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return luminance > 0.4 ? "#111827" : "#ffffff";
}

function hslToHex(h, s, l) {
  const sat = s / 100;
  const light = l / 100;
  const k = (n) => (n + h / 30) % 12;
  const a = sat * Math.min(light, 1 - light);
  const f = (n) => light - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return `#${[0, 8, 4].map((n) => Math.round(f(n) * 255).toString(16).padStart(2, "0")).join("")}`;
}

const REGION_NAMES = typeof Intl.DisplayNames === "function" ? new Intl.DisplayNames(["de"], { type: "region" }) : null;
const COUNTRY_DE = { World: "International", Europe: "Europa", Asia: "Asien", Africa: "Afrika", "South-America": "Südamerika", "North-America": "Nordamerika", Oceania: "Ozeanien", England: "England", Scotland: "Schottland", Wales: "Wales", "Northern-Ireland": "Nordirland" };

/**
 * Country name to show for a league, in German. Top leagues carry a German name
 * already; other leagues have the provider's English name and a country code.
 */
export function countryLabel(league) {
  const country = league.country ?? "";
  if (league.top) return country;
  if (COUNTRY_DE[country]) return COUNTRY_DE[country];
  const code = (league.flag ?? "").toUpperCase();
  if (REGION_NAMES && /^[A-Z]{2}$/.test(code)) {
    try {
      const name = REGION_NAMES.of(code);
      if (name && name !== code) return name;
    } catch {
      // unknown code: fall through
    }
  }
  return country.replace(/-/g, " ") || "International";
}

/** Is the timeline empty although the match must have, or may have had, events? Mirrors Match.events_missing in the backend. */
export function eventsMissing(match) {
  if (match.timeline?.length) return false;
  const phase = phaseOf(match);
  return phase === "finished" || (phase === "live" && match.score.home + match.score.away > 0);
}

/** Text shown instead of an empty timeline. */
export function emptyTimelineText(match) {
  return eventsMissing(match) ? "Keine Ereignisdaten verfügbar" : "Noch keine Ereignisse.";
}

const VAR_DETAIL = {
  "goal cancelled": "Tor aberkannt",
  "goal disallowed": "Tor aberkannt",
  "goal confirmed": "Tor bestätigt",
  "penalty confirmed": "Elfmeter bestätigt",
  "penalty cancelled": "Elfmeter zurückgenommen",
  "card upgrade": "Karte geändert",
  "card reviewed": "Karte überprüft",
};

/** German text for a VAR decision as the provider words it ("Goal cancelled", "Goal Disallowed - offside"). */
export function varDecision(detail) {
  const text = (detail ?? "").trim();
  const lower = text.toLowerCase();
  for (const [key, label] of Object.entries(VAR_DETAIL)) {
    if (lower.startsWith(key)) {
      const reason = text.slice(key.length).replace(/^[\s\-–:]+/, "");
      const reasons = { offside: "Abseits", foul: "Foul", handball: "Handspiel" };
      const extra = reasons[reason.toLowerCase()] ?? reason;
      return extra ? `${label} (${extra})` : label;
    }
  }
  return text ? `VAR: ${text}` : "VAR-Überprüfung";
}

const TIMELINE_LABEL = {
  goal: "Tor",
  penalty_goal: "Tor (Elfmeter)",
  own_goal: "Eigentor",
  missed_penalty: "Elfmeter verschossen",
  shootout_scored: "Elfmeter verwandelt",
  shootout_missed: "Elfmeter verschossen",
  yellow_card: "Gelbe Karte",
  second_yellow: "Gelb-Rote Karte",
  red_card: "Rote Karte",
  substitution: "Wechsel",
  var: "VAR",
};

/**
 * Split a timeline into the match events and the rounds of a penalty shootout:
 * { events, shootout: [{ home, away }] }. A kick not taken (yet) is undefined.
 */
export function splitShootout(timeline) {
  const isKick = (event) => event.kind === "shootout_scored" || event.kind === "shootout_missed";
  const kicks = timeline.filter(isKick);
  const home = kicks.filter((kick) => kick.side === "home");
  const away = kicks.filter((kick) => kick.side === "away");
  return {
    events: timeline.filter((event) => !isKick(event)),
    shootout: Array.from({ length: Math.max(home.length, away.length) }, (_, i) => ({ home: home[i], away: away[i] })),
  };
}

/**
 * What the match detail shows for one timeline entry:
 * { icon, title, lines } where `title` is the main line (usually the player)
 * and `lines` are extra lines (assist, player coming off). Missing names are left out.
 */
export function describeTimelineEvent(event) {
  const kind = event.kind;
  const label = TIMELINE_LABEL[kind] ?? kind;
  const lines = [];
  let title = event.player ?? "";
  if (kind === "goal" && event.assist) lines.push(`Vorlage: ${event.assist}`);
  if (kind === "penalty_goal") lines.push("Elfmeter");
  if (kind === "own_goal") lines.push("Eigentor");
  if (kind === "substitution") {
    title = event.player ? `▲ ${event.player}` : "";
    if (event.player_off) lines.push(`▼ ${event.player_off}`);
  }
  if (kind === "var") {
    title = varDecision(event.detail);
    if (event.player) lines.push(event.player);
  }
  if (event.cancelled) lines.push("vom VAR aberkannt");
  if (!title) {
    // No name: the kind itself becomes the main line ("Eigentor", "Gelbe Karte").
    title = kind === "penalty_goal" || kind === "own_goal" ? lines.shift() : label;
  }
  return { icon: kind, label, title, lines };
}
