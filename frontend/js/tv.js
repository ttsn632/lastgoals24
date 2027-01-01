// TV channels of a match. The server sends one line per league for the visitor's
// country (see backend/tv_rights.py): `{ country, note, leagues: { <API-Football id>: { text, only_team } } }`.

const NOT_PLAYED = ["postponed", "cancelled"];

/** The channels of a match, "" when unknown. Same rules as `TvRights.line` in the backend. */
export function tvLine(tv, league, match) {
  const line = tv?.leagues?.[league.api_football_id];
  if (!line || NOT_PLAYED.includes(match.status)) return "";
  if (line.only_team && line.only_team !== match.home.name && line.only_team !== match.away.name) return "";
  return `📺 ${line.text}`;
}
