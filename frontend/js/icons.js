// Small icons: self-drawn SVG flags and the speaker icon, plus club crests and
// league logos (hotlinked from the data provider, never stored by us) with an
// initials badge or the flag as fallback.

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(viewBox, className, children, attrs = {}) {
  const el = document.createElementNS(SVG_NS, "svg");
  el.setAttribute("viewBox", viewBox);
  el.setAttribute("class", className);
  el.setAttribute("aria-hidden", "true");
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  for (const [tag, attrs] of children) {
    const child = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) child.setAttribute(key, value);
    el.append(child);
  }
  return el;
}

const rect = (x, y, w, h, fill) => ["rect", { x, y, width: w, height: h, fill }];

function euStars() {
  const stars = [];
  for (let i = 0; i < 12; i += 1) {
    const a = (i / 12) * Math.PI * 2;
    stars.push(["circle", { cx: (12 + Math.cos(a) * 4.6).toFixed(2), cy: (8 + Math.sin(a) * 4.6).toFixed(2), r: 0.75, fill: "#ffcc00" }]);
  }
  return stars;
}

const FLAGS = {
  de: [rect(0, 0, 24, 5.34, "#000"), rect(0, 5.33, 24, 5.34, "#dd0000"), rect(0, 10.66, 24, 5.34, "#ffce00")],
  en: [rect(0, 0, 24, 16, "#fff"), rect(10, 0, 4, 16, "#ce1124"), rect(0, 6, 24, 4, "#ce1124")],
  es: [rect(0, 0, 24, 16, "#c60b1e"), rect(0, 4, 24, 8, "#ffc400")],
  it: [rect(0, 0, 8, 16, "#009246"), rect(8, 0, 8, 16, "#fff"), rect(16, 0, 8, 16, "#ce2b37")],
  fr: [rect(0, 0, 8, 16, "#0055a4"), rect(8, 0, 8, 16, "#fff"), rect(16, 0, 8, 16, "#ef4135")],
  eu: [rect(0, 0, 24, 16, "#003399"), ...euStars()],
};

// Neutral flag for countries without a self-drawn one and for international
// competitions: a plain grey field with a thin globe outline.
const NEUTRAL_FLAG = [
  rect(0, 0, 24, 16, "#9aa3ae"),
  ["circle", { cx: 12, cy: 8, r: 5, fill: "none", stroke: "#ffffff", "stroke-width": 1.1 }],
  ["path", { d: "M7 8h10M12 3c-2.6 3-2.6 7 0 10M12 3c2.6 3 2.6 7 0 10", fill: "none", stroke: "#ffffff", "stroke-width": 0.9 }],
];

/** Flag for a league's `flag` id (de, en, es, it, fr, eu); neutral for anything else. */
export function flagIcon(id) {
  return svg("0 0 24 16", "flag", FLAGS[id] ?? NEUTRAL_FLAG);
}

/** Flag of a country by its code ("DE"), from the sprite `flags.svg`. */
export function countryFlag(code) {
  return svg("0 0 24 16", "flag", [["use", { href: `/flags.svg#${code.toLowerCase()}` }]]);
}

const LINE_ICON = { fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round" };
const LINE_ICONS = {
  previous: [["path", { d: "M14.5 5.5 8 12l6.5 6.5" }]],
  next: [["path", { d: "M9.5 5.5 16 12l-6.5 6.5" }]],
  calendar: [["rect", { x: 4, y: 5.5, width: 16, height: 14.5, rx: 2.5 }], ["path", { d: "M4 10h16M8.5 3v4M15.5 3v4" }]],
};

/** Icons of the date bar: "previous", "next" or "calendar". */
export function lineIcon(name) {
  return svg("0 0 24 24", "icon", LINE_ICONS[name], LINE_ICON);
}

const SPEAKER = ["path", { d: "M4 9.5h3.5L12 5.5v13l-4.5-4H4z" }];
const SPEAKER_ON = [SPEAKER, ["path", { d: "M15.5 9.2a4 4 0 0 1 0 5.6" }], ["path", { d: "M18.2 6.6a7.6 7.6 0 0 1 0 10.8" }]];
const SPEAKER_OFF = [SPEAKER, ["path", { d: "M15.5 9.5l5 5M20.5 9.5l-5 5" }]];

/** Flat 2D speaker: with sound waves when `on`, with an X when muted. */
export function speakerIcon(on) {
  return svg("0 0 24 24", "icon", on ? SPEAKER_ON : SPEAKER_OFF, LINE_ICON);
}

const failedLogos = new Set();

/**
 * A provider image (hotlinked, lazy, no referrer) or, without a URL or when it
 * fails to load, `fallback()`. URLs that failed once go straight to the fallback
 * on later renders, so they are not requested again.
 */
function hotlinkedImage(url, alt, size, className, fallback) {
  if (!url || failedLogos.has(url)) return fallback();
  const img = document.createElement("img");
  img.className = className;
  img.src = url;
  img.alt = alt;
  img.width = size;
  img.height = size;
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.addEventListener(
    "error",
    () => {
      failedLogos.add(url);
      img.replaceWith(fallback());
    },
    { once: true },
  );
  return img;
}

/**
 * Club crest for a team: the provider's image or, without a logo or when it
 * fails to load, the initials in a circle in the club colour (`fallback`).
 */
export function crestIcon(team, fallback) {
  return hotlinkedImage(team.logo, team.name, 18, "crest", fallback);
}

/** League logo (16 px) for the match detail; the flag when there is none. */
export function leagueLogoIcon(league) {
  return hotlinkedImage(league.logo, league.name, 16, "league-logo", () => flagIcon(league.flag));
}
