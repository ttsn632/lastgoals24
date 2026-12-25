// Building blocks shared by the views of the account area.

import { h } from "./dom.js";

/** An answer of the server that is not OK; `message` is meant for the user. */
export class RequestError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

/** Replace the children of an element; null, false and "" are left out. */
export function fill(el, ...children) {
  el.replaceChildren(...children.flat().filter(Boolean));
}

/** A line for errors; empty = hidden. Read out when it changes. */
export function errorLine() {
  const node = h("p", { class: "ac-error", role: "alert", hidden: true });
  return {
    node,
    show(message) {
      node.textContent = message;
      node.hidden = !message;
    },
  };
}

/** Run an async action of a button: no double clicks, errors go to `error`. */
export async function busy(button, error, action) {
  button.disabled = true;
  error.show("");
  try {
    await action();
  } catch (problem) {
    if (!(problem instanceof RequestError)) throw problem;
    error.show(problem.message);
  } finally {
    button.disabled = false;
  }
}

/** A button that asks once more before it does something that cannot be undone. */
export function dangerButton(text, question, error, action) {
  const button = h("button", { type: "button", class: "ac-btn ac-danger", text });
  let armed = false;
  button.addEventListener("click", () => {
    if (armed) {
      busy(button, error, action);
      return;
    }
    armed = true;
    button.textContent = question;
    button.classList.add("armed");
  });
  button.addEventListener("blur", () => {
    armed = false;
    button.textContent = text;
    button.classList.remove("armed");
  });
  return button;
}

export function backHead(title, href) {
  return h("header", { class: "ac-head" }, h("a", { class: "ac-back", href, "aria-label": "Zurück", text: "‹" }), h("h1", { text: title }));
}
