// Tests for the short team names on phones. Run with: node --test tests/js/*.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { shortTeamName, shortTeamNames } from "../../frontend/js/names.js";

const check = (cases) => {
  for (const [name, short] of Object.entries(cases)) assert.equal(shortTeamName(name), short, name);
};

test("well-known clubs get their usual short name", () => {
  check({
    "Bayern München": "Bayern", "FC Bayern München": "Bayern", "Borussia Mönchengladbach": "M'gladbach",
    "Borussia Dortmund": "Dortmund", "Paris Saint Germain": "PSG", "Paris Saint-Germain": "PSG",
    "Manchester United": "Man Utd", "Manchester City": "Man City", "Wolverhampton Wanderers": "Wolves",
    "Tottenham Hotspur": "Tottenham", "Real Madrid": "Real Madrid", "Atletico Madrid": "Atlético", "Atlético Madrid": "Atlético",
    "Bayer 04 Leverkusen": "Leverkusen",
  });
});

test("club affixes and founding years are removed", () => {
  check({
    "1. FC Köln": "Köln", "1.FC Köln": "Köln", "1899 Hoffenheim": "Hoffenheim", "FC Schalke 04": "Schalke",
    "SSC Napoli": "Napoli", "AC Milan": "Milan", "VfB Stuttgart": "Stuttgart", "1. FSV Mainz 05": "Mainz",
    "Club Brugge": "Brugge", "Calcio Padova": "Padova", "Arsenal Football Club": "Arsenal", "SV Meppen e.V.": "Meppen",
    "Leeds United": "Leeds Utd", "Leicester City": "Leicester City",
  });
});

test("nothing is removed that the name needs", () => {
  check({
    "Hamburger SV": "HSV", "Wiener SC": "Wiener SC", "TSV 1860 München": "1860 München", "1860 München": "1860 München",
    "VfB Oldenburg": "VfB Oldenburg", "VfL Oldenburg": "VfL Oldenburg", "12 de Octubre": "12 de Octubre",
    "FC 08": "FC 08", "AFC": "AFC", "Inter": "Inter",
  });
});

test("reserve, youth and women's teams stay recognisable", () => {
  check({ "Bayern München II": "Bayern II", "Borussia Dortmund U19": "Dortmund U19", "Manchester United W": "Man Utd W", "FC Porto B": "Porto B" });
  check({ "Czech Republic U19 W": "Czechia U19 W", "Northern Ireland U17 W": "N. Ireland U17 W", "Blackburn Rovers U21 W": "Blackburn U21 W" });
});

test("United is abbreviated only after the town", () => {
  check({ "Leeds United": "Leeds Utd", "United Arab Emirates": "UAE", "United Arab Emirates U19 W": "UAE U19 W", "United States": "United States" });
});

test("long words are abbreviated only in names that are still long", () => {
  check({ "Universidad Catolica": "Univ. Catolica", "Deportivo Cali": "Dep. Cali", "Sporting CP": "Sporting CP" });
});

test("a nickname after the town goes only when the name is long", () => {
  check({ "Blackburn Rovers": "Blackburn", "Yokohama F. Marinos": "Yokohama", "Bristol Rovers": "Bristol R.", "Derby County": "Derby County" });
});

test("two teams of one match never get the same short name", () => {
  assert.deepEqual(shortTeamNames("FC Zürich", "SC Zürich"), { home: "FC Zürich", away: "SC Zürich" });
  assert.deepEqual(shortTeamNames("FC Bayern München", "SC Freiburg"), { home: "Bayern", away: "Freiburg" });
});
