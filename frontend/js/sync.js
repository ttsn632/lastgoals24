// Keeps the page in step with the server: SSE stream, full reloads, and catching
// up when the visitor comes back (tab, window, standby, network). No DOM access
// besides the events that signal a return.
//
// The full state (GET /api/matches) is only ever merged into the page, so a
// reload in the background is invisible unless something changed.

export const WATCHDOG_MS = 45_000; // no event for this long: the connection is dead (server pings every 20 s)
const CLOSED_RETRY_MS = 15_000; // the browser gave up on the stream: open a new one this often
const QUIET_MS = 25_000; // on return: one missed ping is enough to reconnect
const CONNECT_MS = 5_000; // on return: give a connection attempt this long
const AWAY_MS = 10_000; // hidden for this long: the phone may have slept, do not trust the stream
const RESUME_GAP_MS = 2_000; // a return fires several events at once, load only once
const LOAD_TIMEOUT_MS = 10_000;
const LOAD_STALE_MS = 3_000; // on return: a request older than this probably died in standby
const MAX_RETRY_MS = 30_000;

export class LiveSync {
  /**
   * @param {object} hooks
   * @param {string} hooks.streamUrl
   * @param {(signal: AbortSignal) => Promise<object>} hooks.fetchSnapshot
   * @param {(batch: object) => "apply" | "ignore" | "reload"} hooks.classify
   * @param {(hello: object) => boolean} hooks.isBehind does the server know more than the page?
   * @param {(snapshot: object) => void} hooks.onSnapshot
   * @param {(batch: object) => void} hooks.onBatch
   * @param {(conn: "live" | "connecting" | "error") => void} hooks.onConn
   */
  constructor(hooks) {
    this.hooks = hooks;
    this.source = null;
    this.lastSeen = 0; // last sign of life of the stream (or the start of the connection attempt)
    this.loading = null;
    this.loadedAt = 0;
    this.attempt = null; // the running request: { controller, startedAt }
    this.skipWait = null; // ends the pause before the next request
    this.retryMs = 1000;
    this.buffer = []; // batches that need a reload first
    this.hello = null; // greeting that arrived during a reload
    this.hiddenAt = null;
  }

  start() {
    this.connect();
    this.reload();
    setInterval(() => this.checkStream(), 5_000);

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        this.hiddenAt = Date.now();
        return;
      }
      const away = this.hiddenAt === null ? 0 : Date.now() - this.hiddenAt;
      this.hiddenAt = null;
      this.resume({ reconnect: away >= AWAY_MS });
    });
    window.addEventListener("focus", () => this.resume());
    window.addEventListener("pageshow", (e) => this.resume({ reconnect: e.persisted })); // persisted: from the back/forward cache
    window.addEventListener("online", () => this.resume({ reconnect: true }));
  }

  // --- Stream -------------------------------------------------------------------

  connect() {
    this.source?.close();
    const source = new EventSource(this.hooks.streamUrl);
    this.source = source;
    this.lastSeen = Date.now();
    const on = (type, handler) =>
      source.addEventListener(type, (e) => {
        if (source !== this.source) return; // replaced in the meantime
        if (type !== "error") this.lastSeen = Date.now();
        handler(e);
      });
    on("open", () => this.hooks.onConn("live"));
    on("error", () => this.hooks.onConn(source.readyState === EventSource.CLOSED ? "error" : "connecting"));
    on("ping", () => {});
    on("hello", (e) => this.greet(JSON.parse(e.data)));
    on("resync", () => this.reload());
    on("changes", (e) => this.receive(JSON.parse(e.data)));
  }

  /** Watchdog: browsers do not notice every dead connection, and stop retrying after some errors. */
  checkStream() {
    const limit = this.source.readyState === EventSource.CLOSED ? CLOSED_RETRY_MS : WATCHDOG_MS;
    if (Date.now() - this.lastSeen >= limit) this.connect(); // the greeting tells whether we missed something
  }

  greet(hello) {
    if (this.loading) this.hello = hello;
    else if (this.hooks.isBehind(hello)) this.reload();
  }

  receive(batch) {
    const verdict = this.hooks.classify(batch);
    if (verdict === "apply") this.hooks.onBatch(batch); // also while a reload is running
    else if (verdict === "reload") {
      this.buffer.push(batch);
      this.reload();
    }
  }

  // --- Coming back ----------------------------------------------------------------

  /** The visitor is back: make sure the stream is alive and fetch the current state. */
  resume({ reconnect = false } = {}) {
    const now = Date.now();
    const { readyState } = this.source;
    const patience = readyState === EventSource.OPEN ? QUIET_MS : CONNECT_MS;
    const renew = reconnect || readyState === EventSource.CLOSED || now - this.lastSeen > patience;
    if (renew) this.connect();
    if (this.loading) {
      this.retryMs = 1000;
      if (this.skipWait) this.skipWait();
      else if (this.attempt && now - this.attempt.startedAt > LOAD_STALE_MS) {
        this.attempt.replaced = true;
        this.attempt.controller.abort();
      }
    } else if (renew || now - this.loadedAt > RESUME_GAP_MS) {
      this.reload();
    }
  }

  // --- Full state -----------------------------------------------------------------

  /** Fetch the full state (retrying until it works) and merge it into the page. */
  reload() {
    this.loading ??= this.load().then((snapshot) => {
      this.loading = null;
      this.loadedAt = Date.now();
      this.hooks.onSnapshot(snapshot);
      if (this.source.readyState === EventSource.OPEN) this.hooks.onConn("live");
      const { hello } = this;
      const pending = this.buffer.filter((batch) => batch.stream === snapshot.stream).sort((a, b) => a.version - b.version);
      this.hello = null;
      this.buffer = [];
      for (const batch of pending) this.receive(batch);
      if (hello) this.greet(hello);
    });
    return this.loading;
  }

  async load() {
    for (;;) {
      const attempt = { controller: new AbortController(), startedAt: Date.now(), replaced: false };
      this.attempt = attempt;
      const timeout = setTimeout(() => attempt.controller.abort(), LOAD_TIMEOUT_MS);
      try {
        const snapshot = await this.hooks.fetchSnapshot(attempt.controller.signal);
        this.retryMs = 1000;
        return snapshot;
      } catch {
        if (attempt.replaced) continue; // aborted by `resume`: try again at once
        this.hooks.onConn("error");
      } finally {
        clearTimeout(timeout);
        this.attempt = null;
      }
      await new Promise((resolve) => {
        this.skipWait = resolve;
        setTimeout(resolve, this.retryMs);
      });
      this.skipWait = null;
      this.retryMs = Math.min(this.retryMs * 2, MAX_RETRY_MS);
    }
  }
}
