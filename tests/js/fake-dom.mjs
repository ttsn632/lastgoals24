// A tiny DOM, just enough to run frontend/js/app.js in `node --test`.
import { textsOf } from "./texts.mjs";

class FakeNode {}

class FakeText extends FakeNode {
  constructor(text) {
    super();
    this.textContent = text;
  }
}

class FakeClassList {
  constructor(el) {
    this.el = el;
  }
  get names() {
    return (this.el.attrs.class ?? "").split(" ").filter(Boolean);
  }
  contains(name) {
    return this.names.includes(name);
  }
  toggle(name, on = !this.contains(name)) {
    this.el.attrs.class = [...this.names.filter((n) => n !== name), ...(on ? [name] : [])].join(" ");
  }
  add(name) {
    this.toggle(name, true);
  }
  remove(name) {
    this.toggle(name, false);
  }
}

export class FakeElement extends FakeNode {
  constructor(tag) {
    super();
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.parent = null;
    this.listeners = {};
    this.open = false;
    this.style = { setProperty() {} };
    this.classList = new FakeClassList(this);
    this.dataset = new Proxy(this.attrs, {
      get: (attrs, key) => attrs[`data-${key}`],
      set: (attrs, key, value) => {
        attrs[`data-${key}`] = value;
        return true;
      },
    });
  }
  get className() {
    return this.attrs.class ?? "";
  }
  set className(value) {
    this.attrs.class = value;
  }
  setAttribute(key, value) {
    this.attrs[key] = String(value);
    if (key === "value") this.value = String(value);
    if (key === "checked") this.checked = true;
  }
  getAttribute(key) {
    return this.attrs[key] ?? null;
  }
  removeAttribute(key) {
    delete this.attrs[key];
  }
  append(...nodes) {
    for (const node of nodes) this.insertBefore(node, null);
  }
  prepend(node) {
    this.insertBefore(node, this.children[0] ?? null);
  }
  /** Like a browser, moving or removing a node takes the focus away from it. */
  insertBefore(node, following) {
    node.parent?.removeChild(node);
    node.parent = this;
    this.children.splice(following ? this.children.indexOf(following) : this.children.length, 0, node);
    this.insertions = (this.insertions ?? 0) + 1;
  }
  removeChild(node) {
    if (node.contains?.(document.activeElement)) document.activeElement = document.body;
    this.children.splice(this.children.indexOf(node), 1);
    node.parent = null;
  }
  remove() {
    this.parent?.removeChild(this);
  }
  get lastElementChild() {
    return this.children.at(-1) ?? null;
  }
  replaceChildren(...nodes) {
    if (this.contains(document.activeElement)) document.activeElement = document.body;
    for (const child of this.children) child.parent = null;
    this.children = [];
    this.append(...nodes);
  }
  get textContent() {
    return this.children.map((child) => child.textContent).join("");
  }
  set textContent(text) {
    this.replaceChildren(...(String(text) ? [new FakeText(String(text))] : []));
  }
  *descendants() {
    for (const child of this.children) {
      if (!(child instanceof FakeElement)) continue;
      yield child;
      yield* child.descendants();
    }
  }
  matches(selector) {
    const [, tag, name, attr, value] = /^([a-z]*)(?:\.([a-z_-]+))?(?:\[([a-z-]+)(?:="(.*)")?\])?$/.exec(selector);
    return (!tag || this.tag === tag) && (!name || this.classList.contains(name)) && (!attr || (value === undefined ? attr in this.attrs : this.attrs[attr] === value));
  }
  querySelectorAll(selector) {
    return [...this.descendants()].filter((el) => el.matches(selector));
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] ?? null;
  }
  closest(selector) {
    for (let el = this; el; el = el.parent) if (el.matches(selector)) return el;
    return null;
  }
  contains(other) {
    for (let el = other; el; el = el.parent) if (el === this) return true;
    return false;
  }
  addEventListener(type, listener) {
    (this.listeners[type] ??= []).push(listener);
  }
  /** Fire an event that bubbles; resolves when async listeners are done. */
  async fire(type) {
    const results = [];
    for (let el = this; el; el = el.parent) {
      for (const listener of el.listeners[type] ?? []) results.push(listener({ target: this }));
    }
    await Promise.all(results);
  }
  focus() {
    document.activeElement = this;
  }
  showModal() {
    this.open = true;
  }
  close() {
    this.open = false;
    this.fire("close");
  }
}

/** `addEventListener` for window and document, plus `fire(type, event)` for the test. */
function eventTarget() {
  const listeners = {};
  return {
    addEventListener: (type, listener) => (listeners[type] ??= []).push(listener),
    removeEventListener() {},
    fire(type, event = {}) {
      for (const listener of listeners[type] ?? []) listener({ target: null, ...event });
    },
  };
}

let starts = 0;

/** Let pending promise callbacks run. */
export const settle = () => new Promise((resolve) => setImmediate(resolve));

/**
 * Install the fake browser and start app.js in it. `respond(path)` gives the JSON
 * body for a request (null: the server answers with an error); `phone` makes every
 * max-width media query match, `language` is the language of the page, `search` is the query of the address, `hash` its fragment. Every call starts
 * the page anew. Returns handles to drive the page.
 */
export async function startApp(respond, { phone = false, language = "de", search = "", hash = "" } = {}) {
  const byId = new Map();
  const $ = (id) => {
    if (!byId.has(id)) {
      const el = new FakeElement("div");
      if (id === "live-count") el.append(new FakeElement("b"));
      if (id === "lg24-texts" && language) el.textContent = JSON.stringify(textsOf(language)); // like backend/pages/start.py
      byId.set(id, el);
    }
    return byId.get(id);
  };
  const tabs = ["live", "all", "finished", "upcoming"].map((filter) => {
    const tab = new FakeElement("button");
    tab.dataset.filter = filter;
    const count = new FakeElement("span");
    count.className = "tab-n";
    tab.append(count);
    return tab;
  });
  const location = { hash, pathname: "/", search };
  const visited = [{ search, hash }];
  const goTo = (url) => Object.assign(location, { search: url.search, hash: url.hash });
  const resolve = (url) => new URL(url, `http://test${location.pathname}${location.search}${location.hash}`);
  const storage = new Map();
  const requests = [];
  const sources = [];
  const oscillators = [];
  const timers = [];
  const intervals = [];
  const param = () => ({ setValueAtTime() {}, exponentialRampToValueAtTime() {} });
  const audioNode = (extra) => ({ connect: (next) => next, start() {}, stop() {}, ...extra });
  const fonts = eventTarget();
  const globals = {
    Node: FakeNode,
    CSS: { escape: (text) => text },
    document: {
      hidden: false,
      title: "",
      fonts,
      documentElement: new FakeElement("html"),
      body: new FakeElement("body"),
      activeElement: null,
      createElement: (tag) => new FakeElement(tag),
      createTextNode: (text) => new FakeText(text),
      createElementNS: (_ns, tag) => new FakeElement(tag),
      getElementById: $,
      querySelector: () => null,
      querySelectorAll: (selector) => (selector === ".tab" ? tabs : []),
      ...eventTarget(),
    },
    window: {
      matchMedia: () => ({ matches: phone, addEventListener() {} }),
      ...eventTarget(),
      AudioContext: class {
        state = "running";
        currentTime = 0;
        createOscillator() {
          oscillators.push(1);
          return audioNode({ frequency: {} });
        }
        createGain() {
          return audioNode({ gain: param() });
        }
      },
    },
    location,
    history: {
      pushState(_state, _title, url) {
        goTo(resolve(url));
        visited.push({ ...location });
      },
      replaceState(_state, _title, url) {
        goTo(resolve(url));
        visited[visited.length - 1] = { ...location };
      },
    },
    localStorage: { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
    EventSource: class {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSED = 2;
      constructor() {
        this.listeners = {};
        this.readyState = 1;
        sources.push(this);
      }
      close() {
        this.readyState = 2;
      }
      addEventListener(type, listener) {
        this.listeners[type] = listener;
      }
    },
    fetch: async (path) => {
      requests.push(path);
      const body = await respond(path);
      return { ok: body !== null, status: body === null ? 503 : 200, json: async () => structuredClone(body) };
    },
    setInterval: (callback, delay) => intervals.push({ callback, delay }),
    setTimeout: (callback, delay) => timers.push({ callback, delay }),
    clearTimeout: (id) => id && timers.splice(id - 1, 1, { callback() {}, delay: Infinity }),
  };
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  }
  await import(`../../frontend/js/app.js?start=${(starts += 1)}`);
  await settle();
  return {
    $,
    storage,
    requests,
    tonesPlayed: () => oscillators.length,
    sources,
    timers,
    intervals,
    location,
    tabs: Object.fromEntries(tabs.map((tab) => [tab.dataset.filter, tab])),
    /** The browser's back button. */
    async back() {
      visited.pop();
      goTo(visited.at(-1));
      window.fire("popstate");
      await settle();
    },
    /** A click on a link like "#impressum". */
    async followHash(hash) {
      location.hash = hash;
      visited.push({ ...location });
      window.fire("popstate");
      window.fire("hashchange");
      await settle();
    },
    historyLength: () => visited.length,
    send: (batch) => sources.at(-1).listeners.changes({ data: JSON.stringify(batch) }),
  };
}
