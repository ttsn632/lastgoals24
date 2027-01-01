// The box "Wo läuft das Spiel?": TV channels of a match, country by country. The server sends the
// table and the wording once in the language of the page (see backend/tv_rights.py):
// `{ texts, countries: [{ code, name, leagues: { <API-Football id>: { text, only_team, slots } } }] }`,
// the visitor's country first. A match in one of the `slots` (`{ weekday, time, timezone, text }`)
// shows the text of the slot instead, unless its date is still open (`kickoff` is only a
// placeholder then). The match pages have the same box, see backend/pages/templates/match.html.

import { h } from "./dom.js";
import { countryFlag } from "./icons.js";

const NOT_PLAYED = ["postponed", "cancelled"];

/** The channels of a match in one country, "" when unknown. Same rules as `TvRights.line` in the backend. */
export function tvLine(country, league, match) {
  const line = country.leagues[league.api_football_id];
  if (!line || NOT_PLAYED.includes(match.status)) return "";
  if (line.only_team && line.only_team !== match.home.name && line.only_team !== match.away.name) return "";
  const slot = match.kickoff_known !== false && line.slots?.find(({ weekday, time, timezone }) => {
    const kickoff = localKickoff(match.kickoff, timezone);
    return weekday === kickoff.weekday && (!time || time === kickoff.time);
  });
  return (slot || line).text;
}

/**
 * Who shows a match: `{ own, others }` with one `{ code, name, text }` per country. `own` is the
 * visitor's country, even without a known channel. null if no country has one.
 */
export function tvChannels(tv, league, match) {
  if (!tv?.countries?.length) return null; // out of season, or an older backend
  const [own, ...others] = tv.countries.map((country) => ({ code: country.code, name: country.name, text: tvLine(country, league, match) }));
  const known = others.filter(({ text }) => text);
  return own.text || known.length ? { own, others: known } : null;
}

/** The box for the result of `tvChannels`. */
export function tvBox({ own, others }, texts) {
  return h(
    "section",
    { class: "tv-box" },
    h("h3", { class: "tv-title", text: `📺 ${texts.title}` }),
    h("ul", { class: "tv-list" }, tvRow(own, texts, true)),
    others.length > 0 &&
      h("details", { class: "tv-more" }, h("summary", { text: texts.all_countries }), h("ul", { class: "tv-list" }, others.map((country) => tvRow(country, texts)))),
    h("p", { class: "tv-note", text: texts.note }),
  );
}

function tvRow({ code, name, text }, texts, own = false) {
  return h(
    "li",
    { class: `tv-row${own ? " is-own" : ""}` },
    countryFlag(code),
    h("span", { class: "tv-country", text: name }),
    h("span", { class: `tv-channels${text ? "" : " is-unknown"}`, text: text || texts.no_channel }),
  );
}

const formats = new Map(); // making one is slow, and an open match asks on every update

/** Weekday ("Sat") and time ("15:30") of a kickoff in a time zone. */
function localKickoff(kickoff, timeZone) {
  if (!formats.has(timeZone)) {
    formats.set(timeZone, new Intl.DateTimeFormat("en-GB", { timeZone, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }));
  }
  const parts = Object.fromEntries(formats.get(timeZone).formatToParts(new Date(kickoff)).map(({ type, value }) => [type, value]));
  return { weekday: parts.weekday, time: `${parts.hour}:${parts.minute}` };
}
