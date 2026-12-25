// Short team names for the match rows and "Letzte Tore" on phones, e.g. "FC Bayern München" -> "Bayern".
// Pure functions, no DOM. The live feed of API-Football has no short team names,
// so they are made here.

import { normalize } from "./format.js";

const SHORT = 13; // characters that fit a phone row; only longer names get their words abbreviated

// Names the rules below would leave too long, unclear or wrong. Looked up without
// accents and case, first with the full name, then with the club affixes removed.
const EXCEPTIONS = new Map(
  Object.entries({
    // Germany
    "Bayern München": "Bayern",
    "Bayern Munich": "Bayern",
    "Borussia Dortmund": "Dortmund",
    "Borussia Mönchengladbach": "M'gladbach",
    "Bayer Leverkusen": "Leverkusen",
    "Eintracht Frankfurt": "Frankfurt",
    "Eintracht Braunschweig": "Braunschweig",
    "Hamburger SV": "HSV",
    "Karlsruher SC": "Karlsruhe",
    "Fortuna Düsseldorf": "Düsseldorf",
    "Arminia Bielefeld": "Bielefeld",
    "Greuther Fürth": "Fürth",
    "Dynamo Dresden": "Dresden",
    "Preußen Münster": "Münster",
    "TSV 1860 München": "1860 München",
    "1860 München": "1860 München",
    // Two clubs of one town, told apart only by the affix.
    "VfB Oldenburg": "VfB Oldenburg",
    "VfL Oldenburg": "VfL Oldenburg",
    "VfB Lübeck": "VfB Lübeck",
    // England
    "Manchester United": "Man Utd",
    "Manchester City": "Man City",
    "Newcastle United": "Newcastle",
    "Nottingham Forest": "Nottingham",
    "Tottenham Hotspur": "Tottenham",
    "West Ham United": "West Ham",
    "Wolverhampton Wanderers": "Wolves",
    "Wolverhampton": "Wolves",
    "Brighton & Hove Albion": "Brighton",
    "West Bromwich Albion": "West Brom",
    "Queens Park Rangers": "QPR",
    "Bristol Rovers": "Bristol R.",
    "Preston North End": "Preston",
    "Sheffield Wednesday": "Sheff Wed",
    "Sheffield United": "Sheff Utd",
    // Spain
    "Atlético Madrid": "Atlético",
    "Athletic Bilbao": "Athletic",
    "Real Sociedad": "Sociedad",
    // Italy
    "Hellas Verona": "Verona",
    "Inter Milan": "Inter",
    // France
    "Paris Saint Germain": "PSG",
    "Olympique Marseille": "Marseille",
    "Olympique Lyon": "Lyon",
    "Olympique Lyonnais": "Lyon",
    "Stade Rennais": "Rennes",
    "Stade Brestois": "Brest",
    // Rest of Europe
    "Red Bull Salzburg": "Salzburg",
    "Union St. Gilloise": "Union SG",
    "Ferencvarosi TC": "Ferencváros",
    "Olympiakos Piraeus": "Olympiakos",
    "Istanbul Basaksehir": "Başakşehir",
    "PSV Eindhoven": "PSV",
    "Shakhtar Donetsk": "Shakhtar",
    "Jagiellonia Białystok": "Jagiellonia",
    "Legia Warszawa": "Legia",
    "Slavia Praha": "Slavia",
    "Sparta Praha": "Sparta",
    "Crvena Zvezda": "Zvezda",
    // Overseas
    "Maccabi Tel Aviv": "M. Tel Aviv",
    "Hapoel Tel Aviv": "H. Tel Aviv",
    "Vasco da Gama": "Vasco",
    "Atletico Paranaense": "Athletico-PR",
    "Estudiantes L.P.": "Estudiantes",
    "Gimnasia L.P.": "Gimnasia",
    "Defensa y Justicia": "Defensa",
    "Argentinos JRS": "Argentinos",
    "Racing Club de Montevideo": "Racing Montevideo",
    "Central Cordoba de Santiago": "C. Córdoba",
    "New York Red Bulls": "NY Red Bulls",
    "New York City": "NYCFC",
    "Philadelphia Union": "Philadelphia",
    "Sanfrecce Hiroshima": "Hiroshima",
    "Western Sydney Wanderers": "W. Sydney",
    "Melbourne Victory": "Melb. Victory",
    "Los Angeles FC": "LAFC",
    "Los Angeles Galaxy": "LA Galaxy",
    // National teams
    "Czech Republic": "Czechia",
    "Northern Ireland": "N. Ireland",
    "Bosnia & Herzegovina": "Bosnia",
    "United Arab Emirates": "UAE",
    "Dominican Republic": "Dominican Rep.",
    "Antigua and Barbuda": "Antigua",
    "Saint Vincent and the Grenadines": "St. Vincent",
    "St. Vincent and the Grenadines": "St. Vincent",
  }).map(([name, short]) => [lookupKey(name), short]),
);

// "II", "U19", "W" (women): another team of the same club, so this always stays.
const SQUAD = /(?:\s+(?:II|III|B|W|U-?\d{2}))+$/;
const AFFIX = new Set(["FC", "SC", "SV", "AC", "AS", "CF", "SSC", "VfB", "VfL", "AFC", "FSV", "TSG", "TSV", "SpVgg", "RC", "OGC", "LOSC", "AJ", "FK", "BSC", "Calcio", "Club", "e.V.", "1."]);
const YEAR = /^(?:1[89]\d\d|20\d\d|\d\d)$/;
const LINK_WORD = /^(?:de|del|do|da|di)$/i; // "12 de Octubre", "Club de Lyon": belongs to the name
const TOWN_ADJECTIVE = /^\p{Lu}\p{Ll}+er$/u; // "Wiener SC": "Wiener" alone is no name
// Nicknames after the town; dropped only while the name is long: "Blackburn Rovers" -> "Blackburn".
const NICKNAME = /\s+(?:Albion|Argyle|Athletic|County|Earthquakes|Frontale|(?:F\. )?Marinos|Motors|Rovers|Sounders|Sundowns|Timbers|Town|Wanderers|Whitecaps)$/;
const ABBREVIATIONS = new Map(
  Object.entries({
    Academy: "Acad.", Aluminium: "Alum.", Atletico: "Atl.", Atlético: "Atl.", Deportivo: "Dep.", Eintracht: "Eintr.",
    Independiente: "Indep.", International: "Int.", Sporting: "Sp.", Universidad: "Univ.",
  }),
);

function lookupKey(name) {
  return normalize(name).replace(/[-\s]+/g, " ");
}

/** Remove club affixes and founding years, unless too little of the name would be left. */
function withoutAffixes(name) {
  const words = name.replace(/\bFootball Club\b/g, "FC").replace(/^1\.(?=\S)/, "1. ").split(/\s+/);
  const kept = words.filter((word, i) => !(AFFIX.has(word) || YEAR.test(word)) || LINK_WORD.test(words[i + 1] ?? ""));
  const rest = kept.join(" ");
  if (!/\p{L}{3}/u.test(rest)) return name; // "FC 08"
  if (kept.length === 1 && words[0] === rest && words.length > 1 && TOWN_ADJECTIVE.test(rest)) return name;
  return rest;
}

/**
 * Short form of one team name: a known short name, otherwise the name without
 * club affixes and years. While that is still long, a nickname after the town goes
 * and long words are abbreviated.
 */
export function shortTeamName(name) {
  const full = name.trim();
  const squad = SQUAD.exec(full)?.[0] ?? "";
  const base = full.slice(0, full.length - squad.length);
  const rest = withoutAffixes(base);
  const known = EXCEPTIONS.get(lookupKey(base)) ?? EXCEPTIONS.get(lookupKey(rest));
  if (known) return known + squad;
  let short = rest.replace(/(\S\s)United\b/, "$1Utd");
  if (short.length > SHORT) short = short.replace(NICKNAME, "");
  if (short.length > SHORT) {
    short = short.split(" ").map((word) => ABBREVIATIONS.get(word) ?? word).join(" ");
  }
  return short + squad;
}

/** Short names of both teams of a match; the full ones if the short ones would be the same. */
export function shortTeamNames(home, away) {
  const short = { home: shortTeamName(home), away: shortTeamName(away) };
  return short.home === short.away ? { home, away } : short;
}
