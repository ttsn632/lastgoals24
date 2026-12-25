// A tiny DOM, just enough to run frontend/js/app.js in `node --test`.

class FakeNode {}

class FakeText extends FakeNode {
  constructor(text) {
    super();
    this.textContent = text;
  }
}

class FakeElement extends FakeNode {
  constructor(tag) {
    super();
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.parent = null;
    this.listeners = {};
    this.open = false;
    this.style = { setProperty() {} };
    this.classList = { add() {}, remove() {}, toggle() {} };
    this.dataset = new Proxy(this.attrs, {
      get: (attrs, key) => attrs[`data-${key}`],
      set: (attrs, key, value) => {
        attrs[`data-${key}`] = value;
        return true;
      },
    });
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
    for (const node of nodes) {
      node.parent = this;
      this.children.push(node);
    }
  }
  prepend(node) {
    node.parent = this;
    this.children.unshift(node);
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
    this.replaceChildren(new FakeText(String(text)));
  }
  *descendants() {
    for (const child of this.children) {
      if (!(child instanceof FakeElement)) continue;
      yield child;
      yield* child.descendants();
    }
  }
  matches(selector) {
    const [, tag, attr, value] = /^([a-z]*)(?:\[([a-z-]+)(?:="(.*)")?\])?$/.exec(selector);
    return (!tag || this.tag === tag) && (!attr || (value === undefined ? attr in this.attrs : this.attrs[attr] === value));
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

/** Let pending promise callbacks run. */
export const settle = () => new Promise((resolve) => setImmediate(resolve));

/**
 * Install the fake browser and start app.js in it. `respond(path)` gives the JSON
 * body for a request. Returns handles to drive the page.
 */
export async function startApp(respond) {
  const byId = new Map();
  const $ = (id) => {
    if (!byId.has(id)) {
      const el = new FakeElement("div");
      if (id === "live-count") el.append(new FakeElement("b"));
      byId.set(id, el);
    }
    return byId.get(id);
  };
  const storage = new Map();
  const requests = [];
  const sources = [];
  const oscillators = [];
  const param = () => ({ setValueAtTime() {}, exponentialRampToValueAtTime() {} });
  const audioNode = (extra) => ({ connect: (next) => next, start() {}, stop() {}, ...extra });
  const globals = {
    Node: FakeNode,
    CSS: { escape: (text) => text },
    document: {
      hidden: false,
      title: "",
      documentElement: new FakeElement("html"),
      body: new FakeElement("body"),
      activeElement: null,
      createElement: (tag) => new FakeElement(tag),
      createTextNode: (text) => new FakeText(text),
      createElementNS: (_ns, tag) => new FakeElement(tag),
      getElementById: $,
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener() {},
    },
    window: {
      matchMedia: () => ({ matches: false, addEventListener() {} }),
      addEventListener() {},
      removeEventListener() {},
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
    location: { hash: "" },
    localStorage: { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
    EventSource: class {
      constructor() {
        this.listeners = {};
        sources.push(this);
      }
      addEventListener(type, listener) {
        this.listeners[type] = listener;
      }
    },
    fetch: async (path) => {
      requests.push(path);
      return { ok: true, json: async () => structuredClone(await respond(path)) };
    },
    setInterval: () => 0,
    setTimeout: () => 0,
  };
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  }
  await import("../../frontend/js/app.js");
  await settle();
  return {
    $,
    storage,
    requests,
    tonesPlayed: () => oscillators.length,
    send: (batch) => sources[0].listeners.changes({ data: JSON.stringify(batch) }),
  };
}
