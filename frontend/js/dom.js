// Small DOM helpers: create elements, write only what changed, keep lists in sync.
//
// Live updates never rebuild a list. Existing nodes stay in the document, so
// crests do not reload, animations keep running and scroll position, focus and
// open dialogs are untouched.

/** h("div", { class: "x", text: "hi" }, child1, child2) */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key.startsWith("--")) el.style.setProperty(key, value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/** Set the text of an element, but only touch the DOM when it differs. */
export function setText(el, text) {
  const next = String(text);
  if (el.textContent !== next) el.textContent = next;
}

/** Set the class of an element, but only touch the DOM when it differs. */
export function setClass(el, className) {
  if (el.className !== className) el.className = className;
}

/** Set an attribute (null removes it), but only touch the DOM when it differs. */
export function setAttr(el, name, value) {
  if (el.getAttribute(name) === value) return;
  if (value === null) el.removeAttribute(name);
  else el.setAttribute(name, value);
}

/**
 * A list whose nodes are kept by key. `create(item)` returns a view
 * `{ node, update(item) }`; `render(items)` updates known views in place, adds
 * new ones, removes the ones that are gone and moves as few nodes as possible.
 * The parent element must hold nothing but this list.
 */
export class KeyedList {
  constructor(parent, { key, create }) {
    this.parent = parent;
    this.key = key;
    this.create = create;
    this.views = new Map(); // key -> view, in display order
  }

  render(items) {
    const { parent } = this;
    const focused = parent.contains(document.activeElement) ? document.activeElement : null;
    const position = new Map([...this.views.keys()].map((key, index) => [key, index]));
    const next = new Map();
    for (const item of items) {
      const key = this.key(item);
      const view = this.views.get(key) ?? this.create(item);
      view.update(item);
      next.set(key, view);
    }
    for (const [key, view] of this.views) if (!next.has(key)) view.node.remove();

    const keys = [...next.keys()];
    const inPlace = longestIncreasing(keys.map((key) => position.get(key) ?? -1));
    let following = null;
    for (let i = keys.length - 1; i >= 0; i -= 1) {
      const { node } = next.get(keys[i]);
      if (!inPlace.has(i)) {
        // moveBefore keeps focus and running animations, where the browser has it.
        if (position.has(keys[i]) && parent.moveBefore) parent.moveBefore(node, following);
        else parent.insertBefore(node, following);
      }
      following = node;
    }
    this.views = next;
    if (focused && document.activeElement !== focused && parent.contains(focused)) focused.focus({ preventScroll: true });
  }
}

/**
 * Indexes of a longest strictly increasing subsequence of `values`; negative
 * values are left out. These are the list nodes that can stay where they are.
 */
export function longestIncreasing(values) {
  const tails = []; // tails[n] = index of the smallest end of a sequence of length n + 1
  const previous = new Array(values.length).fill(-1);
  values.forEach((value, index) => {
    if (value < 0) return;
    let low = 0;
    let high = tails.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (values[tails[middle]] < value) low = middle + 1;
      else high = middle;
    }
    if (low > 0) previous[index] = tails[low - 1];
    tails[low] = index;
  });
  const result = new Set();
  for (let index = tails.at(-1) ?? -1; index >= 0; index = previous[index]) result.add(index);
  return result;
}
