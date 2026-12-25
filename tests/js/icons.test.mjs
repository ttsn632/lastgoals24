// Tests for the crest icon fallback. Run with: node --test tests/js
import assert from "node:assert/strict";
import { test } from "node:test";

class FakeImg {
  constructor() {
    this.listeners = {};
    this.replacedWith = null;
  }
  addEventListener(type, fn) {
    this.listeners[type] = fn;
  }
  replaceWith(node) {
    this.replacedWith = node;
  }
}

const created = [];
globalThis.document = {
  createElement(tag) {
    assert.equal(tag, "img");
    const img = new FakeImg();
    created.push(img);
    return img;
  },
};

const { crestIcon } = await import("../../frontend/js/icons.js");

test("a crest that failed to load renders the badge directly next time", () => {
  const team = { name: "Borussia Dortmund", logo: "https://media.api-sports.io/football/teams/165.png" };
  const badge = () => ({ badge: true });

  const first = crestIcon(team, badge);
  assert.ok(first instanceof FakeImg);
  assert.equal(first.alt, "Borussia Dortmund");
  first.listeners.error();
  assert.deepEqual(first.replacedWith, { badge: true });

  const before = created.length;
  assert.deepEqual(crestIcon(team, badge), { badge: true });
  assert.equal(created.length, before);

  const other = crestIcon({ name: "FC Bayern", logo: "https://media.api-sports.io/football/teams/157.png" }, badge);
  assert.ok(other instanceof FakeImg);
});
