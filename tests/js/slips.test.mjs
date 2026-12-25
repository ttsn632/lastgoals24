// Adding a slip (frontend/js/slips.js) in the fake DOM.
import assert from "node:assert/strict";
import { test } from "node:test";

import { RequestError } from "../../frontend/js/account-ui.js";
import { settle, startApp } from "./fake-dom.mjs";

await startApp(() => ({
  stream: "s", version: 1, provider: "mock", generated_at: new Date().toISOString(),
  leagues: [], matches: [], layout: { active: [], finished: [], archived: [] },
  recent_goals: [], recent_red_cards: [], recent_goals_limit: 10, goal_buffer_size: 200,
}));
globalThis.FileReader = class {
  addEventListener(_type, listener) {
    this.loaded = listener;
  }
  readAsDataURL(file) {
    this.result = `data:${file.name}`;
    this.loaded();
  }
};
const { slipCard, slipFormView, slipView } = await import("../../frontend/js/slips.js");
const { toLocalInput } = await import("../../frontend/js/slip-format.js");

const KICKOFF = "2026-12-27T17:30:00Z";
const tip = (extra = {}) => ({ home: "Foo", away: "Bar", kickoff: KICKOFF, kickoff_date: null, market: "over_under", selection: "over", line: 7.5, text: "", odds: 1.85, fixture: null, ...extra });
const draft = (extra = {}) => ({ bookmaker: "", supported: true, stake_cents: 1000, payout_cents: 1850, tips: [tip()], ...extra });

/** Open the form and choose a photo; `answer` is what the server read, `fixtures` what the picker finds. */
async function scan(answer, fixtures = []) {
  const requests = [];
  let reply;
  const app = {
    account: { email: "a@example.com", scan: { available: true, left_today: 5 } },
    request(method, path, body) {
      requests.push({ method, path, body });
      if (path.startsWith("/api/fixtures")) return Promise.resolve(fixtures);
      if (path !== "/api/slips/scan") return Promise.resolve({ id: 1 });
      return new Promise((resolve, reject) => {
        reply = () => (answer instanceof Error ? reject(answer) : resolve(answer));
      });
    },
    refresh: async () => {},
    go: () => {},
  };
  const { node } = slipFormView(app);
  const input = node.querySelector('[type="file"]');
  input.files = [{ name: "schein.jpg", size: 10 }];
  input.fire("change"); // done only when the server has answered
  await settle();
  const finish = async () => {
    reply();
    await settle();
  };
  return { node, requests, finish };
}
const button = (node, text) => node.querySelectorAll("button").find((el) => el.textContent === text);
const photoOf = (node) => node.querySelector("img")?.getAttribute("src");

test("the photo stays above the card and the form and is sent only once", async () => {
  const { node, requests, finish } = await scan(draft());
  assert.match(node.textContent, /Schein wird gelesen/);
  await finish();
  assert.equal(photoOf(node), "data:schein.jpg");
  assert.doesNotMatch(node.textContent, /Schein wird gelesen/);
  assert.match(node.textContent, /Erkannt · bitte prüfen/);

  await button(node, "Korrigieren").fire("click");
  assert.equal(photoOf(node), "data:schein.jpg");
  assert.ok(node.querySelector("form"));
  await node.querySelector("form").listeners.submit[0]({ preventDefault() {} });
  await settle();
  assert.deepEqual(requests.map(({ path }) => path), ["/api/slips/scan", "/api/slips"]);
  assert.ok(!JSON.stringify(requests[1].body).includes("schein.jpg"));
});

test("a draft with missing details opens the form below the photo", async () => {
  const { node, finish } = await scan(draft({ stake_cents: null }));
  await finish();
  assert.ok(node.querySelector("form"));
  assert.equal(photoOf(node), "data:schein.jpg");
});

test("a photo that was refused is dropped", async () => {
  const { node, finish } = await scan(new RequestError(422, "Auf dem Schein stehen 22 Tipps."));
  await finish();
  assert.equal(node.querySelector("img"), null);
  assert.match(node.textContent, /22 Tipps/);
  await button(node, "Von Hand eintragen").fire("click");
  assert.equal(node.querySelector("img"), null);
});

test("a photo the browser cannot show leaves no broken image", async () => {
  const { node, finish } = await scan(draft());
  await node.querySelector("img").fire("error");
  await finish();
  assert.equal(node.querySelector("img"), null);
  assert.deepEqual(node.querySelector(".sl-photo").children, []);
});

test("a tip without a match shows the kickoff that was read and a hint", async () => {
  const known = { id: "m1", home: "Liverpool", away: "Everton", kickoff: KICKOFF };
  const { node, finish } = await scan(draft({ tips: [tip(), tip({ kickoff: null }), tip({ fixture: known })] }));
  await finish();
  const lines = node.querySelectorAll(".sl-check-match").map((el) => el.querySelectorAll("small").map((small) => small.textContent));
  const hint = "Spiel nicht gefunden – Korrigieren";
  assert.equal(lines[0].length, 2);
  assert.match(lines[0][0], /27\.12\./);
  assert.equal(lines[0][1], hint);
  assert.deepEqual(lines[1], [hint]);
  assert.deepEqual(lines[2], [lines[0][0]]);
});

test("a date without a time is shown, starts the picker and is sent when saving", async () => {
  const { node, requests, finish } = await scan(draft({ tips: [tip({ kickoff: null, kickoff_date: "2026-12-27" })] }));
  await finish();
  const lines = node.querySelector(".sl-check-match").querySelectorAll("small").map((small) => small.textContent);
  assert.deepEqual(lines, ["So 27.12.", "Spiel nicht gefunden – Korrigieren"]);

  await button(node, "Korrigieren").fire("click");
  assert.equal(node.querySelector('[type="datetime-local"]').value, "");
  assert.match(node.textContent, /Datum auf dem Schein: So 27\.12\./);
  await button(node, "Spiel suchen").fire("click");
  assert.match(requests.at(-1).path, /^\/api\/fixtures\?day=2026-12-27&/);
  await node.querySelector("form").listeners.submit[0]({ preventDefault() {} });
  const [sent] = requests.at(-1).body.tips;
  assert.deepEqual([sent.kickoff, sent.kickoff_date], [null, "2026-12-27"]);
});

const MATCH = { id: "m1", home: "Liverpool", away: "Everton", kickoff: "2026-12-26T15:00:00Z" };
const whenField = (node) => node.querySelector('[type="datetime-local"]');
const type = async (input, value) => {
  input.value = value;
  await input.fire("input");
};
/** Save the form; returns [match, kickoff, date] of its only tip as sent. */
async function saved(node, requests) {
  await node.querySelector("form").listeners.submit[0]({ preventDefault() {} });
  const [sent] = requests.at(-1).body.tips;
  return [sent.fixture_id, sent.kickoff, sent.kickoff_date];
}

test("another name drops the match and its time, what the slip says stays", async () => {
  for (const [kickoff, kickoff_date] of [[null, null], [null, "2026-12-27"], [KICKOFF, null]]) {
    const { node, requests, finish } = await scan(draft({ tips: [tip({ fixture: MATCH, kickoff, kickoff_date })] }));
    await finish();
    assert.match(node.querySelector("small").textContent, /26\.12\./);
    await button(node, "Korrigieren").fire("click");
    assert.equal(whenField(node).value, toLocalInput(MATCH.kickoff));
    assert.deepEqual(await saved(node, requests), ["m1", MATCH.kickoff, kickoff_date]);

    await type(node.querySelector(".sl-fields").querySelector("input"), "Leeds");
    assert.equal(whenField(node).value, toLocalInput(kickoff));
    assert.deepEqual(await saved(node, requests), [null, kickoff, kickoff_date]);
  }
});

test("the time of a picked match goes with it, a typed one stays", async () => {
  const { node, requests, finish } = await scan(draft({ tips: [tip({ kickoff: null })] }), [MATCH]);
  await finish();
  await button(node, "Korrigieren").fire("click");
  const pick = async () => {
    await button(node, "Spiel suchen").fire("click");
    await settle();
    await document.body.querySelectorAll("dialog").at(-1).querySelector(".ac-picker").querySelector("button").fire("click");
  };
  await pick();
  assert.equal(whenField(node).value, toLocalInput(MATCH.kickoff));
  assert.deepEqual(await saved(node, requests), ["m1", MATCH.kickoff, null]);
  await type(node.querySelector(".sl-fields").querySelector("input"), "Leeds");
  assert.equal(whenField(node).value, "");
  assert.deepEqual(await saved(node, requests), [null, null, null]);

  await pick();
  await type(whenField(node), toLocalInput(KICKOFF));
  assert.deepEqual(await saved(node, requests), [null, new Date(KICKOFF).toISOString(), null]);
});

test("the form shows the goal line that was read, also a high one", async () => {
  const { node, finish } = await scan(draft());
  await finish();
  await button(node, "Korrigieren").fire("click");
  const chosen = node.querySelectorAll("option").filter((option) => option.getAttribute("selected") !== null);
  assert.deepEqual(chosen.map((option) => option.textContent), ["Über … Tore", "7,5"]);
});

test("the head card says running until the slip is decided", () => {
  const running = ["● LÄUFT", "good"];
  const cases = [
    ["open", ["open", "open"], running],
    ["good", ["won", "open"], running],
    ["shaky", ["won", "shaky", "open"], running],
    ["won", ["won", "won"], ["✓ GEWONNEN", "won"]],
    ["lost", ["lost", "open", "good"], ["✕ VERLOREN", "lost"]],
    ["void", ["void", "void"], ["⊘ STORNIERT", "void"]],
  ];
  for (const [status, tips, [text, colour]] of cases) {
    const slip = {
      id: 1, name: "Kombi", bookmaker: "", status, summary: "", stake_cents: 1000, payout_cents: 5090,
      tips: tips.map((tipStatus, id) => ({ id, status: tipStatus, note: "", home: "A", away: "B", kickoff: null, kickoff_date: null, label: "1", odds: null, manual: false, fixture: null })),
    };
    const { node } = slipView({ slips: [slip], recentGoals: () => [], account: { chat: { available: false } } }, "1");
    const badge = node.querySelector(".sl-badge");
    assert.equal(badge.textContent, text);
    assert.ok(badge.classList.contains(`st-${colour}`), `${status}: ${badge.className}`);
    const bars = node.querySelector(".sl-bars").children;
    assert.ok(tips.every((tipStatus, index) => bars[index].classList.contains(`st-${tipStatus}`)));
    assert.ok(slipCard(slip).classList.contains(`st-${status}`));
  }
});
