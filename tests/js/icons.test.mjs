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

class FakeSvgNode {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.children = [];
  }
  setAttribute(key, value) {
    this.attrs[key] = String(value);
  }
  append(child) {
    this.children.push(child);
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
  createElementNS(_ns, tag) {
    return new FakeSvgNode(tag);
  },
};

const { crestIcon, flagIcon, leagueLogoIcon, speakerIcon } = await import("../../frontend/js/icons.js");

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

test("league logo is a small lazy hotlink with the flag as fallback", () => {
  const league = { name: "Persian Gulf Pro League", flag: "ir", logo: "https://media.api-sports.io/football/leagues/290.png" };
  const img = leagueLogoIcon(league);
  assert.ok(img instanceof FakeImg);
  assert.equal(img.alt, "Persian Gulf Pro League");
  assert.equal(img.width, 16);
  assert.equal(img.loading, "lazy");
  img.listeners.error();
  assert.equal(img.replacedWith.attrs.class, "flag");
  const without = leagueLogoIcon({ name: "Bundesliga", flag: "de", logo: null });
  assert.equal(without.attrs.class, "flag");
});

test("unknown countries get the neutral flag", () => {
  const flag = flagIcon("ir");
  assert.equal(flag.attrs.class, "flag");
  assert.equal(flag.children[0].attrs.fill, "#9aa3ae");
});

test("speaker icon: waves when on, an X when off, stroke only", () => {
  const on = speakerIcon(true);
  const off = speakerIcon(false);
  assert.equal(on.attrs.fill, "none");
  assert.equal(on.attrs.stroke, "currentColor");
  assert.equal(on.children.length, 3);
  assert.equal(off.children.length, 2);
  assert.match(off.children[1].attrs.d, /l5 5/);
});
