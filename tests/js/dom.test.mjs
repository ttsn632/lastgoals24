// The keyed list behind the match list: which nodes stay, move, come and go.
import assert from "node:assert/strict";
import { test } from "node:test";

import { KeyedList, longestIncreasing } from "../../frontend/js/dom.js";

class Parent {
  constructor() {
    this.nodes = [];
    this.moves = 0;
  }
  contains() {
    return false;
  }
  insertBefore(node, following) {
    this.moves += 1;
    this.nodes = this.nodes.filter((n) => n !== node);
    this.nodes.splice(following ? this.nodes.indexOf(following) : this.nodes.length, 0, node);
  }
}
globalThis.document = { activeElement: null };

function makeList() {
  const parent = new Parent();
  const create = (key) => {
    const node = { key, remove: () => (parent.nodes = parent.nodes.filter((n) => n !== node)) };
    return { node, update() {} };
  };
  const list = new KeyedList(parent, { key: (item) => item, create });
  const render = (keys) => {
    parent.moves = 0;
    list.render([...keys]);
    assert.equal(parent.nodes.map((n) => n.key).join(""), keys);
    return parent.moves;
  };
  return { parent, render };
}

test("only the nodes that must move are moved", () => {
  const { parent, render } = makeList();
  assert.equal(render("abcdef"), 6);
  const nodes = new Map(parent.nodes.map((n) => [n.key, n]));
  assert.equal(render("abcdef"), 0);
  assert.equal(render("bcdefa"), 1); // full time: the first match goes to the bottom
  assert.equal(render("abcdef"), 1);
  assert.equal(render("acdef"), 0); // gone
  assert.equal(render("acxdef"), 1); // new
  assert.ok(parent.nodes.every((n) => n.key === "x" || nodes.get(n.key) === n));
});

test("any order is reached, with random additions and removals", () => {
  const { render } = makeList();
  let seed = 1;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let round = 0; round < 300; round += 1) {
    const keys = [..."abcdefghij"].filter(() => random() > 0.3).map((key) => [random(), key]);
    render(keys.sort((a, b) => a[0] - b[0]).map(([, key]) => key).join(""));
  }
});

test("longest increasing run ignores new items", () => {
  assert.deepEqual([...longestIncreasing([3, 0, -1, 1, 2])].sort(), [1, 3, 4]);
  assert.equal(longestIncreasing([]).size, 0);
  assert.equal(longestIncreasing([-1, -1]).size, 0);
});
