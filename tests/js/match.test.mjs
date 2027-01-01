// The live part of a match page: when it loads itself again, and when it stops.
import assert from "node:assert/strict";
import { mock, test } from "node:test";

mock.timers.enable({ apis: ["Date", "setInterval"], now: 1_000_000 });
const flush = async () => {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
};

class FakeEventSource {
  static all = [];
  constructor(url) {
    Object.assign(this, { url, listeners: {}, closed: false });
    FakeEventSource.all.push(this);
  }
  addEventListener(type, listener) {
    this.listeners[type] = listener;
  }
  close() {
    this.closed = true;
  }
  message(type, data = {}) {
    this.listeners[type]({ data: JSON.stringify(data) });
  }
}

/** The parts of a page the script uses. */
function pageOf(html, follow = true) {
  const content = { innerHTML: html, dataset: { matchId: "af-1", ...(follow && { follow: "" }) } };
  const more = { open: false, setAttribute: () => (more.open = true) }; // "Alle Länder"
  content.querySelector = () => more;
  const page = { title: html, content, getElementById: () => page.content };
  content.replaceWith = (next) => {
    next.replaceWith = content.replaceWith;
    page.content = next;
  };
  return page;
}

const requests = [];
let served = pageOf("0:0");
const listeners = {};
const page = Object.assign(pageOf("0:0"), {
  hidden: false,
  adoptNode: (node) => node,
  addEventListener: (type, listener) => (listeners[type] = listener),
  removeEventListener: (type) => delete listeners[type],
});
Object.assign(globalThis, {
  document: page,
  location: { pathname: "/spiel/a-b-2026-12-26" },
  EventSource: FakeEventSource,
  DOMParser: class {
    parseFromString = (html) => html;
  },
  fetch: async (url, options) => {
    requests.push([url, options.headers]);
    if (served === null) throw new Error("offline");
    return { ok: true, text: async () => served };
  },
});
await import("../../frontend/js/match.js");
const stream = () => FakeEventSource.all.at(-1);

test("a change of this match loads the page again, one of another match does not", async () => {
  served = pageOf("1:0");
  stream().message("changes", { matches: [{ id: "af-2" }], removed: [] });
  await flush();
  assert.equal(requests.length, 0);
  stream().message("changes", { matches: [{ id: "af-1" }], removed: [] });
  await flush();
  assert.deepEqual(requests, [["/spiel/a-b-2026-12-26", { "X-LG24-Refresh": "1" }]]);
  assert.equal(page.content.innerHTML, "1:0");
  assert.equal(page.title, "1:0");
});

test("the list of all countries stays open when the page is loaded again", async () => {
  const change = async (html) => {
    served = pageOf(html);
    stream().message("changes", { matches: [{ id: "af-1" }], removed: [] });
    await flush();
    return page.content.querySelector(".tv-more").open;
  };
  assert.equal(await change("1:0 a"), false);
  page.content.querySelector(".tv-more").open = true;
  assert.equal(await change("1:0"), true);
  page.content.querySelector(".tv-more").open = false;
  assert.equal(await change("1:0 b"), false);
  await change("1:0");
});

test("changes while loading lead to one more request, not to one each", async () => {
  const before = requests.length;
  for (let i = 0; i < 5; i += 1) stream().message("changes", { matches: [{ id: "af-1" }], removed: [] });
  await flush();
  assert.equal(requests.length, before + 2);
});

test("offline keeps the page, the next greeting brings it up to date", async () => {
  served = null;
  stream().message("resync");
  await flush();
  assert.equal(page.content.innerHTML, "1:0");
  served = pageOf("2:0");
  stream().message("hello");
  await flush();
  assert.equal(page.content.innerHTML, "2:0");
});

test("a silent stream is replaced", () => {
  const before = stream();
  mock.timers.tick(30_000);
  before.message("ping");
  mock.timers.tick(40_000);
  assert.equal(stream(), before);
  mock.timers.tick(10_000);
  assert.notEqual(stream(), before);
  assert.equal(before.closed, true);
});

test("after the final whistle the stream is closed for good", async () => {
  served = pageOf("2:0 Ende", false);
  stream().message("changes", { matches: [{ id: "af-1" }], removed: [] });
  await flush();
  assert.equal(page.content.innerHTML, "2:0 Ende");
  assert.equal(stream().closed, true);
  const streams = FakeEventSource.all.length;
  mock.timers.tick(120_000);
  assert.equal(FakeEventSource.all.length, streams);
  assert.deepEqual(listeners, {});
});
