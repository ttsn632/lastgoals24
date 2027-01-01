// One match row: a card with the league block at the left, the time, home team,
// score and away team. A row is created once per match and then patched in place.

import { countryCode, leagueCode } from "./codes.js";
import { h, setAttr, setClass, setText } from "./dom.js";
import { countryLabel, formatKickoff, formatKickoffLong, initials, phaseOf, readableTextColor, statusLabel, teamColor } from "./format.js";
import { crestIcon } from "./icons.js";
import { shortTeamNames } from "./names.js";

const SIDES = ["home", "away"];

/** Club crest, or the team's initials in a circle in the club colour. */
export function teamCrest(team) {
  return crestIcon(team, () => {
    const color = teamColor(team);
    return h("span", {
      class: "crest crest-badge",
      "aria-hidden": "true",
      "--club": color,
      "--club-text": readableTextColor(color),
      text: initials(team.name),
    });
  });
}

/** View of one match for `KeyedList`; see `update`. */
export class MatchRow {
  /** `pageUrl(matchId)` is the address of the match page, which the team names link to. */
  constructor({ pageUrl = (id) => `/spiel/${encodeURIComponent(id)}` } = {}) {
    this.pageUrl = pageUrl;
    this.country = h("b", { class: "m-country" });
    this.league = h("span", { class: "m-code" });
    this.block = h("span", { class: "m-league", role: "cell" }, this.country, this.league);
    this.time = h("span", { class: "m-minute" });
    this.kickoff = h("span", { class: "m-kickoff" });
    this.timeCell = h("span", { class: "m-time", role: "cell" }, this.time, this.kickoff);
    this.teams = { home: teamCell("home"), away: teamCell("away") };
    this.digits = { home: h("span", { class: "digit" }, h("span")), away: h("span", { class: "digit" }, h("span")) };
    this.score = h("span", { class: "score" }, this.digits.home, h("span", { class: "sep", text: ":" }), this.digits.away);
    this.halftime = h("span", { class: "m-ht" });
    // The middle opens the match detail ("Spielstatistik").
    this.button = h("button", { type: "button", class: "m-score" }, this.score, this.halftime);
    // Line for the TV channels; a short live note ("Großchance") takes their place,
    // so the card keeps its height. Takes no space while empty.
    this.hint = h("span", { class: "m-hint", role: "cell" });
    this.node = h(
      "div",
      { class: "match", role: "row" },
      this.block,
      this.timeCell,
      this.teams.home.cell,
      h("span", { class: "m-middle", role: "cell" }, this.button),
      this.teams.away.cell,
      this.hint,
    );
    this.score.addEventListener("animationend", (e) => {
      if (e.animationName === "score-pop") this.stopGoalMotion(); // the longest of the animations in the score
    });
    this.node.addEventListener("animationend", (e) => {
      if (e.animationName === "goal-pulse") this.setPulse(false);
    });
    this.pulsing = false;
    this.shown = null;
  }

  /**
   * Show `match`. `goal` tells which sides scored within the last minute
   * (`{ home, away }`, see `goalHighlights`), `chance` the side with a big chance,
   * `tv` the line with the channels. Only what changed is written.
   */
  update({ match, league, goal = null, chance = null, tv = "" }) {
    const shown = this.shown;
    const scored = { home: Boolean(goal?.home), away: Boolean(goal?.away) };
    if (shown && shown.match === match && shown.league === league && shown.chance === chance && shown.tv === tv && shown.scored.home === scored.home && shown.scored.away === scored.away) return;
    this.shown = { match, league, scored, chance, tv };

    const phase = phaseOf(match);
    const fresh = scored.home || scored.away;
    this.pulsing &&= fresh; // without motion there is no animationend: the tint goes with the highlight
    setClass(this.node, `match is-${phase}${fresh ? " goal-fresh" : ""}${this.pulsing ? " match--goal" : ""}${tv ? " has-tv" : ""}`);
    if (shown?.match.id !== match.id) {
      setAttr(this.node, "data-id", match.id);
      setAttr(this.button, "data-detail", match.id);
      for (const side of SIDES) setAttr(this.teams[side].name, "href", this.pageUrl(match.id));
    }
    if (shown?.league !== league) this.showLeague(league);

    const status = statusLabel(match);
    const kickoff = formatKickoff(match.kickoff);
    const time = status || kickoff;
    setText(this.time, time);
    setClass(this.time, `m-minute${time.length > 5 ? " long" : ""}`); // "90+12'", "Unterbr.": smaller on phones
    setText(this.kickoff, status ? kickoff : "");
    setAttr(this.timeCell, "title", `Anstoß: ${formatKickoffLong(match.kickoff)}`);

    const short = shortTeamNames(match.home.name, match.away.name);
    let moving = false;
    for (const side of SIDES) {
      this.showTeam(side, match[side], short[side], match.red_cards[side], scored[side]);
      const from = shown?.match.score[side];
      const roll = scored[side] && from !== undefined && match.score[side] > from;
      const digit = this.digits[side];
      if (roll) {
        if (!moving) {
          this.setPulse(false);
          this.stopGoalMotion();
        }
        moving = true;
        setAttr(digit, "data-old", digit.textContent);
      }
      setText(digit.children[0], phase === "upcoming" ? "-" : match.score[side]);
      if (roll) digit.classList.add("roll");
    }
    if (moving) {
      this.score.classList.add("pop");
      this.setPulse(true);
    }

    setText(this.hint, chance ? `⚡ Großchance ${match[chance].name}` : tv);
    setAttr(this.hint, "title", !chance && tv ? tv : null); // long lines are cut off
    setClass(this.hint, `m-hint${chance ? " match__hint--danger" : ""}`);

    const ht = match.halftime_score;
    setText(this.halftime, ht ? `HZ ${ht.home}:${ht.away}` : "");
    const result = phase === "upcoming" ? "" : `, ${match.score.home}:${match.score.away}`;
    setAttr(this.button, "aria-label", `Spielstatistik: ${match.home.name} gegen ${match.away.name}${result}`);
  }

  showLeague(league) {
    this.block.style.setProperty("--league", league.color);
    setText(this.country, countryCode(league));
    setText(this.league, leagueCode(league));
    const name = `${league.name} (${countryLabel(league)})`;
    setAttr(this.block, "title", name);
    setAttr(this.block, "aria-label", name);
  }

  showTeam(side, team, shortName, redCards, scored) {
    const view = this.teams[side];
    const crest = `${team.name}|${team.logo ?? ""}|${team.color ?? ""}`;
    if (view.crestKey !== crest) {
      view.crestKey = crest;
      view.crest.replaceChildren(teamCrest(team));
      setAttr(view.name, "title", team.name);
    }
    setText(view.full, team.name);
    setText(view.short, shortName);
    const { score } = this.shown.match;
    const label = `${shortName}|${redCards}|${score.home}:${score.away}`;
    if (view.label !== label) {
      view.label = label;
      view.fitted = false;
    }
    setClass(view.name, `m-name${scored ? " scorer" : ""}`);
    if (view.redCards !== redCards) {
      view.redCards = redCards;
      view.cards.replaceChildren(
        ...(redCards > 0 ? [h("span", { class: "rc", title: `${redCards}× Rote Karte` })] : []),
        ...(redCards > 1 ? [h("span", { class: "rc-n", text: `×${redCards}` })] : []),
      );
    }
  }

  /** The whole card pulses when a goal falls. */
  setPulse(on) {
    this.pulsing = on;
    this.node.classList.toggle("match--goal", on);
  }

  /** Remove the animation classes; reading the layout lets the next goal start them again. */
  stopGoalMotion() {
    this.score.classList.remove("pop");
    for (const side of SIDES) this.digits[side].classList.remove("roll");
    void this.score.offsetWidth;
  }
}

const overflows = ({ name }) => name.scrollWidth > name.clientWidth;

/**
 * On phones, make the names that do not fit smaller, and let those that still do
 * not fit wrap (`data-fit`, see style.css). Only names whose text or space changed
 * are measured, or all of them with `all` (new width or font). Each view has
 * `teams`: `{ home, away }` with names made by `teamName`.
 */
export function fitTeamNames(views, { all = false } = {}) {
  if (!window.matchMedia("(max-width: 600px)").matches) return; // same as in style.css
  const teams = [...views].flatMap((view) => Object.values(view.teams)).filter((team) => all || !team.fitted);
  for (const team of teams) {
    team.fitted = true;
    setAttr(team.name, "data-fit", null);
  }
  const long = teams.filter(overflows);
  for (const { name } of long) setAttr(name, "data-fit", "small");
  for (const { name } of long.filter(overflows)) setAttr(name, "data-fit", "wrap");
}

/** A team name for `fitTeamNames`. Both forms are in the page; style.css shows the short one on phones. */
export function teamName(className, tag = "span", props = {}) {
  const full = h("span", { class: "m-full" });
  const short = h("span", { class: "m-short" });
  return { name: h(tag, { class: className, ...props }, full, short), full, short, fitted: false };
}

function teamCell(side) {
  const crest = h("span", { class: "m-crest" });
  // Both names link to the match page; one stop for the Tab key is enough.
  const team = teamName("m-name", "a", side === "away" ? { tabindex: "-1" } : {});
  const cards = h("span", { class: "m-cards" });
  return { ...team, crest, cards, crestKey: null, redCards: 0, label: null, cell: h("span", { class: `m-team m-${side}`, role: "cell" }, crest, team.name, cards) };
}
