// Layout of the match rows in a real browser: headless Chrome renders rows.js with the
// real style sheets in frames of phone and desktop width. Skipped without Chrome;
// set CHROME_PATH if it is installed somewhere else.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { extname, join, normalize } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const FRONTEND = fileURLToPath(new URL("../../frontend", import.meta.url));
const CHROME = [
  process.env.CHROME_PATH,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].find((path) => path && existsSync(path));
const TYPES = { ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2" };
const PHONES = [360, 390, 600];
const DESKTOP = 1280;

/** Runs in each frame: renders the rows and measures them. */
async function measure() {
  const { MatchRow, fitTeamNames } = await import("/js/rows.js");
  const league = { key: "l", name: "Senior Shield", country: "Hongkong", flag: "", color: "#3b5f8f", top: false, logo: null };
  const base = {
    status: "second_half", minute: 66, added_time: null, kickoff: "2026-12-25T14:30:00Z", score: { home: 0, away: 1 },
    halftime_score: { home: 0, away: 0 }, red_cards: { home: 0, away: 0 }, home: { name: "Warriors" }, away: { name: "Kowloon City" },
  };
  const matches = {
    live: {},
    "added time": { minute: 90, added_time: 12 },
    "half time": { status: "half_time" },
    interrupted: { status: "interrupted" },
    finished: { status: "finished" },
    scheduled: { status: "scheduled", minute: null, halftime_score: null },
    "wide score": { score: { home: 10, away: 12 } },
    "long home name": { home: { name: "Central Coast Mariners" }, away: { name: "Ajax" } },
    "long away name": { home: { name: "Ajax" }, away: { name: "New England Revolution" } },
    "red cards": { red_cards: { home: 2, away: 0 } },
  };
  const views = Object.entries(matches).map(([id, change]) => {
    const view = new MatchRow();
    view.update({ match: { ...base, id, ...change }, league });
    document.getElementById("ticker").append(view.node);
    return view;
  });
  await Promise.all(["400", "500", "600", "700"].map((weight) => document.fonts.load(`${weight} 13px Inter`)));
  fitTeamNames(views, { all: true });

  const box = (node) => {
    const { left, right, top, bottom, width, height } = node.getBoundingClientRect();
    return { left, right, top, bottom, width, height, center: (left + right) / 2 };
  };
  const boxes = (view) => ({
    card: box(view.node), score: box(view.score), home: box(view.teams.home.cell), away: box(view.teams.away.cell),
    time: box(view.timeCell), minute: box(view.time), league: box(view.block), hint: box(view.hint),
  });
  const empty = views.map((view) => ({ id: view.node.dataset.id, ...boxes(view) }));
  views[0].hint.textContent = "⚡ Großchance Warriors";
  const hinted = boxes(views[0]);

  // Both pulses: colour at the start and in the middle of a cycle, or the still tint without motion.
  const pulse = (node) => {
    const color = () => getComputedStyle(node).backgroundColor;
    const [animation] = node.getAnimations().filter((a) => a.animationName?.endsWith("-pulse"));
    if (!animation) return { peak: color() };
    const { duration, iterations } = animation.effect.getTiming();
    animation.pause();
    animation.currentTime = 0;
    const start = color();
    animation.currentTime = duration / 2;
    return { start, peak: color(), duration, cycles: String(iterations) };
  };
  const { node, hint } = views[0];
  const plain = getComputedStyle(node).backgroundColor;
  hint.classList.add("match__hint--danger");
  const danger = { ...pulse(hint), card: getComputedStyle(node).backgroundColor };
  const before = { ...base, id: "live" };
  views[0].update({ match: { ...before, score: { home: 1, away: 1 } }, league, goal: { home: true } });
  const goal = pulse(node);

  // The line with the TV channels, also one too long for a phone, and the chance that replaces it.
  const live = { ...base, id: "live" };
  const showTv = (change) => {
    views[0].update({ match: live, league, ...change });
    return boxes(views[0]);
  };
  const tv = {
    short: showTv({ tv: "📺 Sky · DAZN" }),
    long: showTv({ tv: "📺 Sky Sports · Prime Video · teils Free-TV: BBC iPlayer, That's Football (YouTube), The Overlap (YouTube)" }),
    chance: showTv({ tv: "📺 Sky · DAZN", chance: "home" }),
    upcoming: showTv({ tv: "📺 Sky · DAZN", match: { ...live, status: "scheduled", minute: null, halftime_score: null } }),
  };
  return { rows: empty, hinted, tv, plain, danger, goal };
}

const FRAME = `<!DOCTYPE html><html lang="de"><meta charset="utf-8">
<link rel="stylesheet" href="/css/theme.css"><link rel="stylesheet" href="/css/style.css">
<div class="wrap"><div class="ticker" id="ticker"></div></div>
<script type="module">parent.report(innerWidth, await (${measure})().catch((error) => ({ error: String(error) })));</script></html>`;
const widths = [...PHONES, DESKTOP];
const PAGE = `<!DOCTYPE html><meta charset="utf-8"><pre id="result"></pre>
<script>
  const results = {};
  window.report = (width, result) => {
    results[width] = result;
    if (Object.keys(results).length === ${widths.length}) document.getElementById("result").textContent = JSON.stringify(results);
  };
</script>
${widths.map((width) => `<iframe src="/frame" style="border:0;width:${width}px;height:900px"></iframe>`).join("\n")}`;

let results;
let reduced; // the same with prefers-reduced-motion
let server;
let profile;

async function runChrome(...flags) {
  const { stdout } = await promisify(execFile)(
    CHROME,
    ["--headless", "--disable-gpu", "--no-first-run", `--user-data-dir=${profile}`, "--virtual-time-budget=10000", ...flags, "--dump-dom", `http://127.0.0.1:${server.address().port}/`],
    { timeout: 60_000, maxBuffer: 1e7 },
  );
  const json = /<pre id="result">(.+?)<\/pre>/s.exec(stdout)?.[1];
  assert.ok(json, `no measurement in the page:\n${stdout}`);
  const measured = JSON.parse(json);
  for (const { error } of Object.values(measured)) assert.equal(error, undefined);
  return measured;
}

before(async () => {
  if (!CHROME) return;
  server = createServer(async (request, response) => {
    const path = new URL(request.url, "http://localhost").pathname;
    const page = { "/": PAGE, "/frame": FRAME }[path];
    try {
      const body = page ?? (await readFile(join(FRONTEND, normalize(path))));
      response.writeHead(200, { "Content-Type": page ? "text/html" : (TYPES[extname(path)] ?? "application/octet-stream") }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  profile = await mkdtemp(join(tmpdir(), "lg24-layout-"));
  results = await runChrome();
  reduced = await runChrome("--force-prefers-reduced-motion");
});

after(async () => {
  server?.close();
  if (profile) await rm(profile, { recursive: true, force: true, maxRetries: 5 });
});

const options = { skip: CHROME ? false : "Chrome not found" };
const near = (actual, expected, tolerance, message) => assert.ok(Math.abs(actual - expected) <= tolerance, `${message}: ${actual} instead of ${expected}`);

for (const width of PHONES) {
  test(`at ${width} px every score is in the middle of its card, between equal team columns`, options, () => {
    for (const { id, card, score, home, away } of results[width].rows) {
      near(score.center, card.center, 2, `score of "${id}"`);
      near(home.width, away.width, 1, `team columns of "${id}"`);
    }
  });

  test(`at ${width} px the time stays inside the card and clear of the teams`, options, () => {
    for (const { id, card, minute, home, away } of results[width].rows) {
      assert.ok(minute.left >= card.left && minute.right <= card.right, `time of "${id}" leaves the card`);
      assert.ok(minute.left >= away.right || minute.right <= home.left, `time of "${id}" covers a team`);
    }
  });

  test(`at ${width} px the hint line takes no space until it has text`, options, () => {
    const { rows, hinted } = results[width];
    assert.equal(rows[0].hint.height, 0);
    assert.equal(rows[0].card.height, 48);
    assert.ok(hinted.hint.height > 0);
    assert.ok(hinted.hint.top >= hinted.score.bottom && hinted.hint.bottom <= hinted.card.bottom);
    near(hinted.hint.center, hinted.card.center, 2, "hint");
    near(hinted.score.center, hinted.card.center, 2, "score above a hint");
  });
}

test("the channels are one line in the card, and neither kickoff, half time nor a big chance change its height", options, () => {
  for (const width of widths) {
    const { short, long, chance, upcoming } = results[width].tv;
    assert.ok(short.hint.height > 0);
    assert.ok(short.card.height <= 60, `card of ${short.card.height} px at ${width} px`);
    for (const { card, hint, score } of [short, long, chance, upcoming]) {
      assert.equal(card.height, short.card.height);
      assert.ok(hint.top >= score.bottom && hint.left >= card.left && hint.right <= card.right);
    }
  }
});

test("on the desktop the time stays between league and home team, the hint line below the teams", options, () => {
  const { rows, hinted } = results[DESKTOP];
  for (const { card, league, time, home, score, away } of rows) {
    assert.equal(card.height, 48);
    assert.deepEqual([league.width, time.width], [50, 62]);
    assert.deepEqual([time.left, home.left, away.right], [league.right, time.right, card.right - 12]);
    near(score.center - card.center, 50, 0.5, "desktop score offset");
  }
  assert.equal(rows[0].hint.height, 0);
  assert.ok(hinted.hint.height > 0);
  assert.ok(hinted.hint.top >= hinted.score.bottom && hinted.hint.bottom <= hinted.card.bottom);
  near(hinted.hint.center, hinted.score.center, 0.5, "desktop hint");
  assert.deepEqual([hinted.league.height, hinted.league.width], [hinted.card.height, 50]);
});

test("a big chance pulses only the hint line, or tints it with reduced motion", options, () => {
  for (const width of widths) {
    const { danger, plain } = results[width];
    assert.deepEqual([danger.duration, danger.cycles, danger.start], [1200, "Infinity", "rgba(0, 0, 0, 0)"]);
    assert.notEqual(danger.peak, danger.start);
    assert.equal(danger.card, plain);
    assert.deepEqual(reduced[width].danger, { peak: danger.peak, card: plain });
  }
});

test("a goal pulses the whole card three times, or tints it with reduced motion", options, () => {
  for (const width of widths) {
    const { goal, plain } = results[width];
    assert.deepEqual([goal.duration, goal.cycles, goal.start], [600, "3", plain]);
    assert.notEqual(goal.peak, plain);
    assert.deepEqual(reduced[width].goal, { peak: goal.peak });
  }
});
