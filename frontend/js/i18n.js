// The texts of the page in its language. They come from i18n/<code>.json; the backend
// puts the parts needed here into the page (backend/pages/start.py), already filled up
// with the German texts where a translation is missing.
//
// Nothing here may be used before `loadTexts` is done, so no module calls it while loading.

let texts = null;
let intl = {}; // Intl objects of the language, made when first needed

/** Use the texts of a language file. */
export function useTexts(data) {
  texts = data;
  intl = {};
}

/**
 * Get the texts: from the page, or the German file on a plain web server without the
 * backend. Returns a promise only if something has to be loaded.
 */
export function loadTexts() {
  const embedded = document.getElementById("lg24-texts")?.textContent;
  if (embedded) return useTexts(JSON.parse(embedded));
  return fetch("/i18n/de.json").then((response) => response.json()).then(useTexts);
}

/** A text by its path, with its values: t("ui.kickoff", { time: "18:30" }). */
export function t(key, values = {}) {
  const text = find(key);
  if (typeof text !== "string") throw new Error(`no text "${key}"`);
  return text.replace(/\{(\w+)\}/g, (placeholder, name) => values[name] ?? placeholder);
}

/** Like `t`, but undefined if there is no such text. */
export function optionalText(key) {
  const text = find(key);
  return typeof text === "string" ? text : undefined;
}

function find(key) {
  let found = texts;
  for (const part of key.split(".")) found = Object.hasOwn(found ?? {}, part) ? found[part] : undefined;
  return found;
}

/** Code of the language: "de", "en", ... */
export const language = () => texts.language.code;

/** For `toLocaleString` and the like: "de-DE", "pt-BR", ... */
export const locale = () => texts.language.locale;

/** Path of a match page; the same as `Language.match_prefix` in the backend. */
export function matchPath(id) {
  const folder = language() === "de" ? "" : `/${language()}`;
  return `${folder}/${texts.language.match_path}/${encodeURIComponent(id)}`;
}

/** "2:1" or "2-1". */
export const scoreText = ({ home, away }) => t("format.score", { home, away });

/** What stands between the two numbers of a score. */
export const scoreSeparator = () => t("format.score", { home: "", away: "" });

/** The name of a league: the data provider's, unless the language has its own. */
export const leagueName = (league) => texts.leagues[league.api_football_id] ?? league.name;

/** Name of a country by its ISO code, undefined if it is not known. */
export function countryName(code) {
  if (typeof Intl.DisplayNames !== "function" || !/^[a-z]{2}$/i.test(code)) return undefined;
  intl.countries ??= new Intl.DisplayNames([locale()], { type: "region" });
  try {
    const name = intl.countries.of(code.toUpperCase());
    return name === code.toUpperCase() ? undefined : name;
  } catch {
    return undefined; // not a country
  }
}

/** Weekday of "YYYY-MM-DD", `width` "long" or "short", with a capital letter: "Freitag", "Fr". */
export function weekday(day, width) {
  const format = (intl[width] ??= new Intl.DateTimeFormat(locale(), { weekday: width, timeZone: "UTC" }));
  const name = format.format(new Date(`${day}T00:00:00Z`)).replace(/\.$/, "");
  return name.charAt(0).toLocaleUpperCase(locale()) + name.slice(1);
}
