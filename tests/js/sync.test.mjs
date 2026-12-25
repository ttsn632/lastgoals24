// When the page reconnects and reloads: watchdog, coming back, failed requests.
import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

import { LiveSync, WATCHDOG_MS } from "../../frontend/js/sync.js";

const flush = async () => {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
};

function eventTarget(extra = {}) {
  const listeners = {};
  return {
    ...extra,
    addEventListener: (type, listener) => (listeners[type] = listener),
    fire: (type, event = {}) => listeners[type](event),
  };
}

class FakeEventSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static all = [];
  constructor() {
    this.readyState = 0;
    this.listeners = {};
    FakeEventSource.all.push(this);
  }
  addEventListener(type, listener) {
    this.listeners[type] = listener;
  }
  close() {
    this.readyState = 2;
  }
  open() {
    this.readyState = 1;
    this.listeners.open({});
  }
  message(type, data = {}) {
    this.listeners[type]({ data: JSON.stringify(data) });
  }
}

let page;

/** A page whose server is at `page.version`; requests hang while `page.answer` is "hang". */
beforeEach(async () => {
  mock.timers.reset();
  mock.timers.enable({ apis: ["Date", "setTimeout", "setInterval"], now: 1_000_000 });
  FakeEventSource.all = [];
  globalThis.EventSource = FakeEventSource;
  globalThis.document = eventTarget({ hidden: false });
  globalThis.window = eventTarget();
  page = { version: 1, shown: 0, requests: 0, answer: "ok", conn: null, applied: [], snapshots: 0 };
  const sync = new LiveSync({
    streamUrl: "/api/stream",
    fetchSnapshot(signal) {
      page.requests += 1;
      if (page.answer === "fail") return Promise.reject(new Error("offline"));
      if (page.answer === "ok") return Promise.resolve({ stream: "s", version: page.version });
      return new Promise((resolve, reject) => {
        page.release = () => resolve({ stream: "s", version: page.version });
        signal.addEventListener("abort", () => reject(signal.reason));
      });
    },
    classify: (batch) => (batch.stream !== "s" || batch.version > page.shown + 1 ? "reload" : batch.version <= page.shown ? "ignore" : "apply"),
    isBehind: (hello) => hello.stream !== "s" || hello.version > page.shown,
    onSnapshot(snapshot) {
      page.snapshots += 1;
      page.shown = Math.max(page.shown, snapshot.version);
    },
    onBatch(batch) {
      page.applied.push(batch.version);
      page.shown = batch.version;
    },
    onConn: (conn) => (page.conn = conn),
  });
  sync.start();
  stream().open();
  await flush();
  assert.deepEqual([page.requests, page.shown, page.conn], [1, 1, "live"]);
});

const stream = () => FakeEventSource.all.at(-1);
const streams = () => FakeEventSource.all.length;

/** Let time pass; with `pings` the server gives a sign of life every 20 s. */
async function wait(ms, { pings = false } = {}) {
  for (let passed = 0; passed < ms; passed += 1000) {
    mock.timers.tick(1000);
    if (pings && passed % 20_000 === 0) stream().message("ping");
    await flush();
  }
}

test("a quiet stream with pings stays, a silent one is replaced after 45 s", async () => {
  await wait(300_000, { pings: true });
  assert.equal(streams(), 1);
  const old = stream();
  await wait(WATCHDOG_MS + 5_000);
  assert.equal(streams(), 2);
  assert.equal(old.readyState, 2);
  // The greeting tells whether anything was missed.
  stream().open();
  stream().message("hello", { stream: "s", version: 1 });
  await flush();
  assert.equal(page.requests, 1);
  page.version = 4;
  stream().message("hello", { stream: "s", version: 4 });
  await flush();
  assert.deepEqual([page.requests, page.shown], [2, 4]);
});

test("a stream the browser gave up on is opened again", async () => {
  stream().readyState = 2;
  stream().listeners.error({});
  assert.equal(page.conn, "error");
  await wait(20_000);
  assert.equal(streams(), 2);
});

test("back in the tab: the current state is fetched once, a short absence keeps the stream", async () => {
  await wait(5_000);
  page.version = 3;
  document.hidden = true;
  document.fire("visibilitychange");
  await wait(4_000);
  assert.equal(page.requests, 1);
  document.hidden = false;
  document.fire("visibilitychange");
  window.fire("focus");
  await flush();
  window.fire("focus");
  await flush();
  assert.deepEqual([page.requests, page.shown, streams()], [2, 3, 1]);
});

test("after a longer absence, standby, the back/forward cache or an outage the stream is renewed", async () => {
  document.hidden = true;
  document.fire("visibilitychange");
  await wait(12_000);
  document.hidden = false;
  document.fire("visibilitychange");
  await flush();
  assert.deepEqual([page.requests, streams()], [2, 2]);

  stream().open();
  window.fire("pageshow", { persisted: true });
  await flush();
  assert.deepEqual([page.requests, streams()], [3, 3]);

  stream().open();
  window.fire("online");
  await flush();
  assert.deepEqual([page.requests, streams()], [4, 4]);
});

test("the pageshow of the first load changes nothing", async () => {
  window.fire("pageshow", { persisted: false });
  await flush();
  assert.deepEqual([page.requests, streams()], [1, 1]);
});

test("a failed request is retried, at once when the network is back", async () => {
  await wait(3_000);
  page.answer = "fail";
  window.fire("focus");
  await wait(60_000, { pings: true });
  const failed = page.requests;
  assert.equal(page.conn, "error");
  assert.ok(failed > 3 && failed < 10);
  page.answer = "ok";
  page.version = 9;
  window.fire("online");
  stream().open();
  await flush();
  assert.deepEqual([page.requests, page.shown, page.conn], [failed + 1, 9, "live"]);
});

test("a request that died in standby is replaced on return, or times out", async () => {
  await wait(3_000);
  page.answer = "hang";
  window.fire("focus");
  await wait(4_000);
  page.answer = "ok";
  page.version = 5;
  window.fire("focus");
  await flush();
  assert.deepEqual([page.requests, page.shown], [3, 5]);

  await wait(3_000);
  page.answer = "hang";
  window.fire("focus");
  await flush();
  page.answer = "ok";
  page.version = 6;
  await wait(12_000);
  assert.equal(page.shown, 6);
});

test("live changes keep flowing while the state is fetched", async () => {
  await wait(3_000);
  page.answer = "hang";
  window.fire("focus");
  await flush();
  stream().message("changes", { stream: "s", version: 2 });
  assert.deepEqual(page.applied, [2]);
  // A gap waits for the full state, then goes on from there.
  stream().message("changes", { stream: "s", version: 4 });
  assert.deepEqual(page.applied, [2]);
  page.version = 3;
  page.release();
  await flush();
  assert.deepEqual([page.applied, page.shown, page.requests], [[2, 4], 4, 2]);
});

test("changes of an old server are dropped, not reloaded for ever", async () => {
  stream().message("changes", { stream: "old", version: 8 });
  await flush();
  assert.equal(page.requests, 2);
});

test("a greeting during a reload is checked afterwards", async () => {
  await wait(3_000);
  page.answer = "hang";
  window.fire("focus");
  await flush();
  stream().message("hello", { stream: "s", version: 2 });
  page.release(); // answered before version 2 existed
  page.answer = "ok";
  await Promise.resolve();
  page.version = 2;
  await flush();
  assert.equal(page.shown, 2);
});
