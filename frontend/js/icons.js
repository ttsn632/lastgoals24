// Small icons: self-drawn SVG flags, and club crests (hotlinked from the data
// provider, never stored by us) with an initials badge as fallback.

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(viewBox, className, children) {
  const el = document.createElementNS(SVG_NS, "svg");
  el.setAttribute("viewBox", viewBox);
  el.setAttribute("class", className);
  el.setAttribute("aria-hidden", "true");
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

/** Flag for a league's `flag` id (de, en, es, it, fr, eu). */
export function flagIcon(id) {
  return svg("0 0 24 16", "flag", FLAGS[id] ?? [rect(0, 0, 24, 16, "#888")]);
}

const failedLogos = new Set();

/**
 * Club crest for a team: the provider's image (hotlinked, lazy, no referrer) or,
 * without a logo or when it fails to load, the initials in a circle in the club
 * colour. `fallback` builds that badge. Logos that failed once go straight to the
 * badge on later renders, so they are not requested again.
 */
export function crestIcon(team, fallback) {
  if (!team.logo || failedLogos.has(team.logo)) return fallback();
  const img = document.createElement("img");
  img.className = "crest";
  img.src = team.logo;
  img.alt = team.name;
  img.width = 18;
  img.height = 18;
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.addEventListener(
    "error",
    () => {
      failedLogos.add(team.logo);
      img.replaceWith(fallback());
    },
    { once: true },
  );
  return img;
}
