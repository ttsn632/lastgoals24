// TV channels of a match. The server sends one line per league for the visitor's country
// (see backend/tv_rights.py): `{ country, note, leagues: { <API-Football id>: { text, only_team, slots } } }`.
// A match in one of the `slots` (`{ weekday, time, timezone, text }`) shows the text of the slot instead,
// unless its date is still open (`kickoff` is only a placeholder then).

const NOT_PLAYED = ["postponed", "cancelled"];

/** The channels of a match, "" when unknown. Same rules as `TvRights.line` in the backend. */
export function tvLine(tv, league, match) {
  const line = tv?.leagues?.[league.api_football_id];
  if (!line || NOT_PLAYED.includes(match.status)) return "";
  if (line.only_team && line.only_team !== match.home.name && line.only_team !== match.away.name) return "";
  const slot = match.kickoff_known !== false && line.slots?.find(({ weekday, time, timezone }) => {
    const kickoff = localKickoff(match.kickoff, timezone);
    return weekday === kickoff.weekday && (!time || time === kickoff.time);
  });
  const { text } = slot || line;
  return text && `📺 ${text}`;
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
