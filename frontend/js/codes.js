// Short codes for the league block at the left of each match row, e.g. "GER / BL1".
// Pure functions, no DOM.

// FIFA country codes by ISO 3166 code, for the flags the data provider sends.
const FIFA = Object.fromEntries(
  `ad AND ae UAE af AFG ag ATG ai AIA al ALB am ARM ao ANG ar ARG as ASA at AUT au AUS aw ARU az AZE
  ba BIH bb BRB bd BAN be BEL bf BFA bg BUL bh BHR bi BDI bj BEN bm BER bn BRU bo BOL br BRA bs BAH bt BHU bw BOT by BLR bz BLZ
  ca CAN cd COD cf CTA cg CGO ch SUI ci CIV ck COK cl CHI cm CMR cn CHN co COL cr CRC cu CUB cv CPV cw CUW cy CYP cz CZE
  de GER dj DJI dk DEN dm DMA do DOM dz ALG ec ECU ee EST eg EGY en ENG er ERI es ESP et ETH eu EUR
  fi FIN fj FIJ fo FRO fr FRA ga GAB gb GBR gd GRN ge GEO gf GYF gh GHA gi GIB gl GRL gm GAM gn GUI gp GLP gq EQG gr GRE gt GUA gu GUM gw GNB gy GUY
  hk HKG hn HON hr CRO ht HAI hu HUN id IDN ie IRL il ISR in IND iq IRQ ir IRN is ISL it ITA jm JAM jo JOR jp JPN
  ke KEN kg KGZ kh CAM km COM kn SKN kp PRK kr KOR kw KUW ky CAY kz KAZ la LAO lb LBN lc LCA li LIE lk SRI lr LBR ls LES lt LTU lu LUX lv LVA ly LBY
  ma MAR mc MON md MDA me MNE mg MAD mk MKD ml MLI mm MYA mn MNG mo MAC mq MTQ mr MTN ms MSR mt MLT mu MRI mv MDV mw MWI mx MEX my MAS mz MOZ
  na NAM nc NCL ne NIG ng NGA ni NCA nl NED no NOR np NEP nz NZL om OMA pa PAN pe PER pf TAH pg PNG ph PHI pk PAK pl POL pr PUR ps PLE pt POR py PAR
  qa QAT re REU ro ROU rs SRB ru RUS rw RWA sa KSA sb SOL sc SEY sd SDN se SWE sg SGP si SVN sk SVK sl SLE sm SMR sn SEN so SOM sr SUR ss SSD st STP sv SLV sy SYR sz SWZ
  tc TCA td CHA tg TOG th THA tj TJK tl TLS tm TKM tn TUN to TGA tr TUR tt TRI tw TPE tz TAN ua UKR ug UGA us USA uy URU uz UZB
  va VAT vc VIN ve VEN vg VGB vi VIR vn VIE vu VAN ws SAM xk KOS ye YEM za RSA zm ZAM zw ZIM
  gb-eng ENG gb-sct SCO gb-wls WAL gb-nir NIR`
    .trim()
    .split(/\s+/)
    .reduce((pairs, word, i) => (i % 2 ? pairs[pairs.length - 1].push(word) : pairs.push([word]), pairs), []),
);

/** Three letters for a league's country: "GER", "ENG", "KSA"; "INT" for international competitions. */
export function countryCode(league) {
  const known = FIFA[(league.flag ?? "").toLowerCase()];
  if (known) return known;
  const country = (league.country ?? "").normalize("NFD").replace(/[^A-Za-z]/g, "");
  return !country || country === "World" ? "INT" : country.slice(0, 3).toUpperCase();
}

const FRIENDLY = /friendl/i;
const SUPER_CUP = /super\s?(cup|copa|coppa|coupe|ta[cç]a|pokal|kupa)/i;
const CUP = /\b(cup|copa|coppa|coupe|ta[cç]a|pokal|beker|kupa|cupa|puchar)\b|(pokal|cup|beker)\b/i;
const FILLER = new Set(["de", "do", "da", "du", "del", "della", "di", "des", "of", "the", "la", "le", "y", "e"]);
const ROMAN = { II: "2", III: "3", IV: "4" };

/**
 * Up to four characters for a league: the fixed code of a top league ("BL1"),
 * otherwise made from the name: "Persian Gulf Pro League" -> "PGPL",
 * "2. Liga" -> "L2", "Egypt Cup" -> "CUP", "Eredivisie" -> "ERE".
 *
 * It is only an abbreviation of the name. The provider does not say which tier a
 * league is, so nothing here claims one.
 */
export function leagueCode(league) {
  if (league.top && league.short) return league.short;
  const name = (league.name ?? "").split(/\s+[-–]\s+/)[0]; // "Serie C - Girone A" -> "Serie C"
  if (FRIENDLY.test(name)) return "TEST";
  const age = /\bU-?(\d{2})\b/i.exec(name);
  if (age) return `U${age[1]}`;
  if (SUPER_CUP.test(name)) return "SC";
  if (league.flag && CUP.test(name)) return "CUP"; // international cups keep their initials

  const words = name
    .replace(/[^\p{L}\p{N} ]/gu, " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => ROMAN[word] ?? word.replace(/^(\d+)(st|nd|rd|th)$/i, "$1"));
  const main = words.filter((word) => !FILLER.has(word.toLowerCase()));
  const parts = main.length ? main : words;
  if (parts.length > 1 && /^\d+$/.test(parts[0])) parts.push(parts.shift()); // "2 Liga" -> "Liga 2"
  if (parts.length === 0) return "LIGA";
  if (parts.length === 1) return /^\p{Lu}{2,4}$/u.test(parts[0]) ? parts[0] : parts[0].slice(0, 3).toUpperCase();
  const initials = parts.map((word) => (/^(\d+|\p{Lu}\d)$/u.test(word) ? word : word[0].toUpperCase()));
  const number = /^\d$/.test(initials.at(-1)) ? initials.pop() : "";
  return initials.join("").slice(0, 4 - number.length) + number;
}
