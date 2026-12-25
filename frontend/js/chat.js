// The assistant: questions about the own slips, answers with slip cards.

import { backHead, errorLine, fill, RequestError } from "./account-ui.js";
import { h } from "./dom.js";
import { cameraIcon, sendIcon } from "./icons.js";
import { slipCard } from "./slips.js";

const QUICK = {
  "Offene Scheine": "Welche Scheine sind offen?",
  "Gewinn diesen Monat": "Was habe ich diesen Monat gewonnen?",
  "Was fehlt noch?": "Was fehlt meinen offenen Scheinen noch?",
};

export function chatView(app) {
  const log = h("div", { class: "ch-log", role: "log", "aria-label": "Unterhaltung" });
  const error = errorLine();
  let messages = []; // { role, text, slips, note }
  let waiting = false;

  const input = h("input", { class: "ch-input", placeholder: "Frag nach deinen Scheinen …", "aria-label": "Frage stellen", maxlength: 500, autocomplete: "off", enterkeyhint: "send" });
  const submit = h("button", { class: "ch-round ch-send", "aria-label": "Senden" }, sendIcon());
  const quick = Object.entries(QUICK).map(([label, question]) => {
    const button = h("button", { type: "button", class: "ch-chip", text: label });
    button.addEventListener("click", () => ask(question));
    return button;
  });
  const clear = h("button", { type: "button", class: "ac-btn ac-slim", text: "Leeren", title: "Chatverlauf löschen", hidden: true });
  const form = h("form", { class: "ch-form" }, h("div", { class: "ch-chips" }, quick), h("div", { class: "ch-row" }, h("a", { class: "ch-round", href: "#schein-neu", "aria-label": "Schein fotografieren" }, cameraIcon()), input, submit));

  /** Cards show the slip as it stands now, not as it stood when the answer came. */
  function bubbles({ role, text, slips = [], note = "" }) {
    if (role === "user") return [h("p", { class: "ch-mine", text })];
    const current = (slip) => app.slips?.find((s) => s.id === slip.id) ?? slip;
    return [h("p", { class: "ch-answer", text }), ...slips.map((slip) => slipCard(current(slip))), note && h("p", { class: "ch-answer", text: note })];
  }

  function render() {
    const greeting = { role: "assistant", text: "Hallo! Frag mich, welche Scheine offen sind, wie es gerade steht oder wie dein Monat lief." };
    fill(
      log,
      [greeting, ...messages].flatMap(bubbles),
      waiting && h("p", { class: "ch-answer ch-typing", "aria-label": "Assistent schreibt" }, h("i"), h("i"), h("i")),
    );
    clear.hidden = messages.length === 0 || waiting;
    submit.disabled = waiting;
    for (const button of quick) button.disabled = waiting;
  }

  const toEnd = () => log.lastElementChild?.scrollIntoView({ block: "end" });

  async function run(action) {
    error.show("");
    try {
      await action();
    } catch (problem) {
      if (!(problem instanceof RequestError)) throw problem;
      error.show(problem.message);
    }
  }

  async function ask(text) {
    if (waiting || !text.trim()) return;
    const question = { role: "user", text: text.trim() };
    messages.push(question);
    waiting = true;
    input.value = "";
    render();
    toEnd();
    await run(async () => {
      try {
        messages.push(await app.request("POST", "/api/chat", { text: question.text }));
        app.account.chat.left_today = Math.max(0, app.account.chat.left_today - 1);
      } catch (problem) {
        messages = messages.filter((message) => message !== question); // not stored either
        if (!input.value) input.value = question.text;
        throw problem;
      } finally {
        waiting = false;
        render();
      }
    });
    toEnd();
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    ask(input.value);
  });
  clear.addEventListener("click", () =>
    run(async () => {
      await app.request("DELETE", "/api/chat");
      messages = [];
      render();
    }),
  );

  const head = backHead("Dein Assistent", "#scheine");
  head.append(clear);
  if (!app.account.chat.available) {
    return { node: h("div", {}, head, h("p", { class: "ac-note", text: "Der Assistent ist auf diesem Server gerade nicht eingerichtet." })) };
  }
  render();
  run(async () => {
    messages = [...(await app.request("GET", "/api/chat")), ...messages];
    render();
    toEnd();
  });
  return { node: h("div", { class: "ch" }, head, log, error.node, form), onSlips: render };
}
