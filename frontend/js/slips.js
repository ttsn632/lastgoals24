// "Meine Scheine": list, one slip live, and adding a slip by photo or by hand.

import { backHead, busy, dangerButton, errorLine, fill } from "./account-ui.js";
import { h } from "./dom.js";
import { formatMinute, phaseOf } from "./format.js";
import { cameraIcon, chatIcon } from "./icons.js";
import { BETS, betLabel, emptySlip, emptyTip, euros, formatWhen, fromLocalInput, isSettled, latestGoal, lineChoices, missingIn, numberText, parseNumber, slipBody, STATUS, tipClock, tipStateText, tipWhen, toLocalInput } from "./slip-format.js";

const DECIDED_SHOWN = 20; // decided slips before "Mehr anzeigen"
const MAX_PHOTO_BYTES = 8 * 1024 * 1024; // same as in the backend
const MAX_PHOTO_EDGE = 2600;

const bars = (tips) => h("span", { class: "sl-bars" }, tips.map((tip) => h("span", { class: `st-${tip.status}` })));

/** "Möglicher Gewinn" while it is open, afterwards what it was. */
function payoutText(slip) {
  return slip.status === "lost" ? euros(0) : euros(slip.payout_cents);
}

/** A slip as a small card that leads to it; also used in the chat. */
export function slipCard(slip) {
  const next = slip.status === "open" ? slip.tips.map((tip) => tip.kickoff).filter(Boolean).sort()[0] : null;
  const info = [slip.summary, next && `ab ${formatWhen(next)}`, `Einsatz ${euros(slip.stake_cents)}`].filter(Boolean).join(" · ");
  return h(
    "a",
    { class: `sl-card st-${slip.status}`, href: `#schein/${slip.id}` },
    h("span", { class: "sl-line" }, h("b", { class: "sl-name", text: slip.name }), h("b", { text: payoutText(slip) })),
    bars(slip.tips),
    h("span", { class: "sl-info", text: info }),
  );
}

/** Add a slip or ask the assistant; stays at the bottom of the screen. */
function actions(app) {
  return h(
    "div",
    { class: "sl-actions" },
    h("a", { class: "ac-btn ac-primary", href: "#schein-neu" }, cameraIcon(), "Schein fotografieren"),
    app.account.chat.available && h("a", { class: "ac-btn ac-dark", href: "#assistent", "aria-label": "Assistent fragen", title: "Assistent fragen" }, chatIcon()),
  );
}

// --- List -------------------------------------------------------------------------------

export function slipListView(app) {
  const list = h("div", { class: "sl-list" });
  let shown = DECIDED_SHOWN;

  function render() {
    const slips = app.slips ?? [];
    const open = slips.filter((slip) => !isSettled(slip.status));
    const decided = slips.filter((slip) => isSettled(slip.status));
    if (slips.length === 0) {
      list.replaceChildren(
        h(
          "section",
          { class: "ac-card ac-login" },
          h("h2", { text: "Noch keine Scheine" }),
          h("p", { text: "Fotografiere deinen Papierschein oder nimm einen Screenshot aus der Wett-App. Danach siehst du hier live, wie deine Tipps stehen." }),
        ),
      );
      return;
    }
    const more = h("button", { type: "button", class: "ac-btn", text: "Mehr anzeigen" });
    more.addEventListener("click", () => {
      shown += DECIDED_SHOWN;
      render();
    });
    fill(
      list,
      open.length > 0 && h("h2", { text: `Offen (${open.length})` }),
      open.map(slipCard),
      decided.length > 0 && h("h2", { text: `Entschieden (${decided.length})` }),
      decided.slice(0, shown).map(slipCard),
      decided.length > shown && more,
    );
  }

  render();
  const head = h("header", { class: "ac-head" }, h("h1", { text: "Meine Scheine" }), h("a", { class: "ac-btn ac-slim", href: "#konto", text: "Konto" }));
  return { node: h("div", {}, head, list, actions(app)), onSlips: render };
}

// --- One slip, live -----------------------------------------------------------------------

export function slipView(app, id) {
  const body = h("div");
  const error = errorLine();
  const remove = dangerButton("Schein löschen", "Wirklich löschen?", error, async () => {
    await app.request("DELETE", `/api/slips/${id}`);
    await app.refresh({ quiet: true });
    app.go("#scheine", { replace: true });
  });

  async function change(tip, values) {
    await app.request("PATCH", `/api/tips/${tip.id}`, values);
    await app.refresh({ quiet: true });
  }

  function render() {
    const slip = app.slips?.find((s) => String(s.id) === id);
    remove.hidden = !slip;
    if (!slip) {
      body.replaceChildren(h("p", { class: "ac-note", text: "Diesen Schein gibt es nicht (mehr)." }));
      return;
    }
    const focused = body.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const news = latestGoal(slip, app.recentGoals());
    fill(
      body,
      h(
        "section",
        { class: "sl-head" },
        h("div", { class: "sl-line" }, h("h2", { class: "sl-name", text: slip.name }), h("span", { class: `sl-badge st-${slip.status}`, text: STATUS[slip.status].slip })),
        h(
          "div",
          { class: "sl-money" },
          h("span", {}, h("small", { text: "Einsatz" }), h("b", { text: euros(slip.stake_cents) })),
          h("span", {}, h("small", { text: isSettled(slip.status) ? "Auszahlung" : "Möglicher Gewinn" }), h("b", { text: payoutText(slip) })),
        ),
        bars(slip.tips),
        h("div", { class: "sl-info", text: [slip.summary, slip.bookmaker].filter(Boolean).join(" · ") }),
      ),
      ...slip.tips.map((tip) => tipCard(tip, () => editTip(app, tip, (values) => change(tip, values)))),
      news &&
        h(
          "p",
          { class: "sl-news" },
          h("b", { text: `⚽ ${formatMinute(news.goal.minute, news.goal.added_time)}` }),
          h("span", { text: `Tor für ${news.goal[news.goal.side]}: Dein Tipp „${news.tip.label}“ · ${tipStateText(news.tip)}` }),
        ),
    );
    if (focused) body.querySelector(`[data-key="${focused}"]`)?.focus({ preventScroll: true });
  }

  render();
  const node = h("div", {}, backHead("Mein Schein", "#scheine"), body, h("div", { class: "sl-end" }, remove, error.node), actions(app));
  return { node, onSlips: render };
}

function tipCard(tip, onEdit) {
  const { fixture } = tip;
  const started = fixture && phaseOf(fixture) !== "upcoming";
  const live = fixture && phaseOf(fixture) === "live";
  const edit = h("button", { type: "button", class: "sl-edit", "data-key": `tip-${tip.id}`, "aria-label": `Tipp ${tip.home} – ${tip.away} bearbeiten`, text: fixture || tip.manual ? "Ändern" : "Spiel zuordnen" });
  edit.addEventListener("click", onEdit);
  return h(
    "article",
    { class: `sl-tip st-${tip.status}` },
    h(
      "div",
      { class: "sl-tip-main" },
      h("div", { class: "sl-line" }, h("span", { class: `sl-clock${live ? " live" : ""}`, text: tipClock(tip) }), h("b", { class: "sl-name", text: `${tip.home} – ${tip.away}` })),
      h("div", { class: "sl-bet" }, h("b", { text: `Tipp: ${tip.label}` }), tip.odds != null && h("span", { text: `Quote ${numberText(tip.odds)}` }), edit),
      h("div", { class: "sl-state", text: tipStateText(tip) }),
    ),
    h("b", { class: "sl-score", text: started ? `${fixture.score.home}:${fixture.score.away}` : "-:-" }),
  );
}

// --- Dialogs --------------------------------------------------------------------------------

function openDialog(title, ...content) {
  const close = h("button", { type: "button", class: "tool-btn", "aria-label": "Schließen", text: "✕" });
  const dialog = h("dialog", { class: "modal ac-dialog", "aria-label": title }, h("header", { class: "ac-dialog-head" }, h("h2", { text: title }), close), ...content);
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close(); // click on the backdrop
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

const RESULTS = [
  ["won", "Gewonnen"],
  ["lost", "Verloren"],
  ["void", "Storniert"],
  ["auto", "Automatisch"],
];

/** Change a stored tip: its match, or its result by hand. */
function editTip(app, tip, change) {
  const error = errorLine();
  const save = (button, values) =>
    busy(button, error, async () => {
      await change(values);
      dialog.close();
    });
  const results = RESULTS.filter(([value]) => value !== "auto" || tip.manual).map(([value, text]) => {
    const button = h("button", { type: "button", class: "ac-btn", text });
    button.addEventListener("click", () => save(button, { result: value }));
    return button;
  });
  const dialog = openDialog(
    `${tip.home} – ${tip.away}`,
    h("h3", { text: "Ergebnis selbst eintragen" }),
    h("div", { class: "ac-row" }, results),
    h("h3", { text: tip.fixture ? "Anderes Spiel wählen" : "Spiel wählen" }),
    fixturePicker(app, tip, (fixture, button) => save(button, { fixture_id: fixture.id, kickoff: fixture.kickoff })),
    error.node,
  );
}

/** Search the matches of a day; `onPick(fixture, button)`. */
function fixturePicker(app, tip, onPick) {
  const day = h("input", { type: "date", class: "ac-input", "aria-label": "Tag", value: (tip.kickoff || !tip.kickoff_date ? toLocalInput(tip.kickoff ?? new Date().toISOString()) : tip.kickoff_date).slice(0, 10) });
  const search = h("input", { type: "search", class: "ac-input", placeholder: "Team suchen…", "aria-label": "Team suchen", autocomplete: "off" });
  const list = h("div", { class: "ac-picker" });
  let run = 0;
  let timer = null;

  async function load() {
    const current = (run += 1);
    const note = (text) => list.replaceChildren(h("p", { class: "ac-small", text }));
    if (!day.value) return note("Wähl einen Tag.");
    try {
      const fixtures = await app.request("GET", `/api/fixtures?${new URLSearchParams({ day: day.value, q: search.value.slice(0, 80) })}`);
      if (current !== run) return undefined;
      if (fixtures.length === 0) return note("Kein Spiel gefunden. Möglich sind Spiele von vor 7 Tagen bis in 30 Tagen.");
      list.replaceChildren(
        ...fixtures.map((fixture) => {
          const button = h("button", { type: "button" }, h("span", { text: formatWhen(fixture.kickoff) }), h("b", { text: `${fixture.home} – ${fixture.away}` }));
          button.addEventListener("click", () => onPick(fixture, button));
          return button;
        }),
      );
    } catch (error) {
      if (current === run) note(error.message);
    }
    return undefined;
  }

  day.addEventListener("change", load);
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(load, 250);
  });
  load();
  return h("div", {}, h("div", { class: "ac-row" }, day, search), list);
}

// --- Add a slip -------------------------------------------------------------------------------

export function slipFormView(app) {
  const content = h("div");
  /** The chosen photo, only here in the browser, to compare it with what was read. Hidden while empty. */
  const photo = h("div");
  const node = h("div", {}, backHead("Wettschein hinzufügen", "#scheine"), content);

  /** Step 1: a photo, or typing it in. */
  function choose(message = "") {
    const { scan } = app.account;
    const error = errorLine();
    error.show(message);
    photo.replaceChildren();
    const file = h("input", { type: "file", accept: "image/*,.heic,.heif", class: "ac-file" });
    file.addEventListener("change", () => file.files[0] && read(file.files[0]));
    const manual = h("button", { type: "button", class: "ac-btn", text: "Von Hand eintragen" });
    manual.addEventListener("click", () => edit(emptySlip()));
    content.replaceChildren(
      h(
        "section",
        { class: "ac-card" },
        scan.available
          ? [
              h("p", { text: "Fotografiere deinen Papierschein oder wähl einen Screenshot aus der Wett-App. Achte darauf, dass alle Tipps, Quoten und der Einsatz gut lesbar sind." }),
              h("label", { class: "ac-btn ac-primary ac-wide" }, cameraIcon(), "Foto oder Screenshot wählen", file),
              h("p", { class: "ac-small", text: "Das Bild wird zum Auslesen an den KI-Dienst Claude (Anthropic) geschickt und bei uns danach sofort gelöscht. Verdecke Namen und Kundennummern." }),
            ]
          : h("p", { class: "ac-note", text: "Das Auslesen von Fotos ist auf diesem Server gerade nicht eingerichtet. Du kannst deinen Schein aber von Hand eintragen." }),
        manual,
        error.node,
      ),
    );
  }

  /** Step 2: the photo is being read. */
  async function read(file) {
    const image = h("img", { alt: "Dein Foto" });
    image.addEventListener("error", () => image.remove()); // e.g. HEIC in Chrome
    const reader = new FileReader();
    reader.addEventListener("load", () => image.setAttribute("src", reader.result));
    reader.readAsDataURL(file);
    const progress = [h("span", { class: "sl-scan-line" }), h("span", { class: "sl-scan-text", role: "status", text: "Schein wird gelesen …" })];
    photo.className = "sl-scan";
    photo.replaceChildren(image, ...progress);
    content.replaceChildren(photo);
    try {
      const draft = await app.request("POST", "/api/slips/scan", await fitPhoto(file));
      app.account.scan.left_today = Math.max(0, app.account.scan.left_today - 1);
      if (!draft.supported) {
        choose("Systemwetten und mehrere Einzelwetten auf einem Schein kann Lastgoals24 noch nicht auswerten.");
        return;
      }
      for (const part of progress) part.remove();
      photo.className = "sl-scan sl-photo";
      check({ ...draft, name: "" });
    } catch (error) {
      if (app.account.email) choose(error.message);
    }
  }

  /** Step 3: what was read, short. Goes straight to the form if something is missing. */
  function check(draft) {
    if (missingIn(draft).length > 0) {
      edit(draft, true);
      return;
    }
    const error = errorLine();
    const save = h("button", { type: "button", class: "ac-btn ac-primary", text: "Schein speichern" });
    const correct = h("button", { type: "button", class: "ac-btn", text: "Korrigieren" });
    save.addEventListener("click", () => busy(save, error, () => store(draft)));
    correct.addEventListener("click", () => edit(draft, true));
    content.replaceChildren(
      photo,
      h(
        "section",
        { class: "ac-card sl-check" },
        h("header", { class: "sl-line" }, h("span", { class: "sl-dot" }), h("b", { text: "Erkannt · bitte prüfen" }), h("span", { class: "sl-count", text: draft.tips.length === 1 ? "1 Tipp" : `${draft.tips.length} Tipps` })),
        ...draft.tips.map((tip) =>
          h(
            "div",
            { class: "sl-check-tip" },
            h(
              "span",
              { class: "sl-check-match" },
              h("b", { text: tip.fixture ? `${tip.fixture.home} – ${tip.fixture.away}` : `${tip.home} – ${tip.away}` }),
              tipWhen(tip) && h("small", { text: tipWhen(tip) }),
              !tip.fixture && h("small", { class: "warn", text: "Spiel nicht gefunden – Korrigieren" }),
            ),
            h("span", { class: "sl-pick", text: betLabel(tip) }),
            h("span", { text: numberText(tip.odds) }),
          ),
        ),
        h("footer", { class: "sl-line" }, h("span", {}, "Einsatz ", h("b", { text: euros(draft.stake_cents) })), h("span", {}, "Möglicher Gewinn ", h("b", { text: euros(draft.payout_cents) }))),
      ),
      h("div", { class: "ac-row" }, correct, save),
      error.node,
    );
  }

  /** The form: correct what was read, or type a slip in. */
  function edit(draft, scanned = false) {
    const error = errorLine();
    const save = h("button", { class: "ac-btn ac-primary", text: "Schein speichern" });
    const tips = h("div");
    const renderTips = () => tips.replaceChildren(...draft.tips.map((tip, index) => tipFields(app, tip, index, draft.tips.length > 1 && (() => {
      draft.tips.splice(index, 1);
      renderTips();
    }))));
    const add = h("button", { type: "button", class: "ac-btn", text: "+ Tipp" });
    add.addEventListener("click", () => {
      draft.tips.push({ ...emptyTip(), kickoff: draft.tips.at(-1)?.kickoff ?? null });
      renderTips();
      tips.lastElementChild.querySelector("input").focus();
    });
    const money = (key) => (value) => {
      const amount = parseNumber(value);
      draft[key] = amount === null ? null : Math.round(amount * 100);
    };
    const cents = (value) => (value === null ? "" : numberText(value / 100));
    const form = h(
      "form",
      { class: "sl-form", novalidate: true },
      scanned && h("p", { class: "ac-note", text: "Prüf bitte alle Angaben. Leere Felder waren auf dem Bild nicht lesbar." }),
      tips,
      add,
      h(
        "section",
        { class: "ac-card sl-fields" },
        field("Einsatz in €", { value: cents(draft.stake_cents), inputmode: "decimal", placeholder: "10,00" }, money("stake_cents")),
        field("Möglicher Gewinn in €", { value: cents(draft.payout_cents), inputmode: "decimal", placeholder: "50,90" }, money("payout_cents")),
        field("Name (optional)", { value: draft.name, maxlength: 80, placeholder: "z. B. Kombi Boxing Day" }, (value) => (draft.name = value)),
        field("Wettanbieter (optional)", { value: draft.bookmaker, maxlength: 80 }, (value) => (draft.bookmaker = value)),
      ),
      save,
      error.node,
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const missing = missingIn(draft);
      if (missing.length > 0) error.show(`Es fehlt noch: ${missing.join(", ")}.`);
      else busy(save, error, () => store(draft));
    });
    renderTips();
    content.replaceChildren(photo, form);
  }

  async function store(draft) {
    const slip = await app.request("POST", "/api/slips", slipBody(draft));
    await app.refresh({ quiet: true });
    app.go(`#schein/${slip.id}`, { replace: true });
  }

  choose();
  return { node };
}

/** A labelled input that reports every change. */
function field(label, attributes, onInput) {
  const input = h("input", { type: "text", class: "ac-input", autocomplete: "off", ...attributes });
  input.addEventListener("input", () => onInput(input.value));
  return h("label", { class: "ac-field" }, h("span", { text: label }), input);
}

function select(label, options, value, onChange) {
  const el = h("select", { class: "ac-input" }, options.map(([key, text]) => h("option", { value: key, text, selected: String(key) === String(value) })));
  el.addEventListener("change", () => onChange(el.value));
  return h("label", { class: "ac-field" }, h("span", { text: label }), el);
}

/** The fields of one tip in the form; writes into `tip`. */
function tipFields(app, tip, index, onRemove) {
  const node = h("section", { class: "ac-card sl-fields" });

  function render() {
    // Other names or another time may mean another match: the server looks for it when saving.
    const forget = () => {
      if (tip.kickoff_date && tip.kickoff && tip.kickoff === tip.fixture?.kickoff) {
        tip.kickoff = null; // it came from that match, the slip only has the day
        kickoff.querySelector("input").value = "";
      }
      tip.fixture = null;
      match.replaceChildren(...matchLine());
    };
    const pick = () => {
      const dialog = openDialog(
        "Spiel wählen",
        fixturePicker(app, tip, (fixture) => {
          Object.assign(tip, { fixture, home: fixture.home, away: fixture.away, kickoff: fixture.kickoff });
          dialog.close();
          render();
        }),
      );
    };
    const matchLine = () => {
      const button = h("button", { type: "button", class: "link-btn", text: tip.fixture ? "ändern" : "Spiel suchen" });
      button.addEventListener("click", pick);
      const day = !tip.kickoff && tipWhen(tip);
      const text = tip.fixture ? `✓ ${tip.fixture.home} – ${tip.fixture.away}, ${formatWhen(tip.fixture.kickoff)}` : `Noch keinem Spiel zugeordnet.${day ? ` Datum auf dem Schein: ${day}` : ""}`;
      return [h("span", { text }), button];
    };
    const kickoff = field("Anstoß", { type: "datetime-local", value: toLocalInput(tip.kickoff) }, (value) => {
      tip.kickoff = fromLocalInput(value);
      forget();
    });
    const match = h("p", { class: "sl-match-line ac-small" }, matchLine());
    const remove = onRemove && h("button", { type: "button", class: "link-btn", text: "entfernen" });
    if (remove) remove.addEventListener("click", onRemove);
    const bet = tip.market === "other" ? "other" : `${tip.market}:${tip.selection}`;
    fill(
      node,
      h("header", { class: "sl-line sl-wide" }, h("b", { text: `Tipp ${index + 1}` }), remove),
      field("Heim", { value: tip.home, maxlength: 80 }, (value) => {
        tip.home = value;
        forget();
      }),
      field("Auswärts", { value: tip.away, maxlength: 80 }, (value) => {
        tip.away = value;
        forget();
      }),
      kickoff,
      select("Tipp", BETS, bet, (value) => {
        const [market, selection = null] = value.split(":");
        Object.assign(tip, { market, selection, line: market === "over_under" ? (tip.line ?? 2.5) : null });
        render();
      }),
      field("Quote", { value: numberText(tip.odds), inputmode: "decimal", placeholder: "1,85" }, (value) => {
        tip.odds = value.trim() ? (parseNumber(value) ?? NaN) : null;
      }),
      tip.market === "over_under" && select("Tore", lineChoices(tip.line).map((line) => [line, String(line).replace(".", ",")]), tip.line, (value) => (tip.line = Number(value))),
      tip.market === "other" && field("Beschreibung (wird nicht ausgewertet)", { value: tip.text, maxlength: 80, placeholder: "z. B. Handicap 0:1, Tipp 1" }, (value) => (tip.text = value)),
      match,
    );
  }

  render();
  return node;
}

/** Phone photos can be larger than the server accepts: make those smaller first. */
async function fitPhoto(file) {
  if (file.size <= MAX_PHOTO_BYTES) return file;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_PHOTO_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = h("canvas", { width: Math.round(bitmap.width * scale), height: Math.round(bitmap.height * scale) });
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    return (await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9))) ?? file;
  } catch {
    return file; // the browser cannot read it; the server says what is wrong
  }
}
