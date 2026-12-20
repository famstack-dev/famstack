// A card's page changes the card's title, people and tags in place, behind the pencil.
//
// The page (memory_ui/editing/controls.py) draws this only for a person whose
// device may change the card. The card carries its id (`data-card`), the
// version the page read (`data-etag`) and the words this script shows. Each
// row of people or tags carries its field (`data-field`) and its values as
// the card stores them (`data-values`).
//
//     <article class="sheet card cardedit" data-card="note-5a1b2c3d4e" data-etag="...">
//
// - The pencil turns the editing on: the title can be typed, and each chip
//   shows a "×" and each row a "+".
// - Each change saves at once. It goes to the card door
//   (`PATCH /card/<card id>`, memory_ui/editing/routes.py) as the field's
//   new value. "Saved · Undo" then shows under the change.
// - Undo sends the field's value from before as a new change.
// - A 412 means the card changed since the page read it. Nothing is written,
//   and "Someone changed this card meanwhile." shows with "Reload".
// - Any other refusal shows the memory's sentence in place of "Saved".
//
// door.js sends the changes, one after the other.

import { openDoor } from "./door.js";

const card = document.querySelector(".cardedit");
const door = card ? openDoor(card) : null;
const session = { undo: null };

/** The line under a change: "Saved · Undo", the conflict with "Reload", or a refusal. */
function note(after, text, action) {
  document.querySelector(".edit-note")?.remove();
  const line = document.createElement("p");
  line.className = "edit-note";
  line.setAttribute("role", "status");
  line.textContent = text;
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "inlinebtn";
    button.textContent = action.label;
    button.addEventListener("click", action.run);
    line.append(action.apart ?? " · ", button);
  }
  after.after(line);
}

/** Send one change of `fields`. The answer's status; a refusal shows under `where`. */
async function send(fields, where) {
  const { status, reason } = await door.send("PATCH", "", { fields });
  if (status === 412) {
    note(where, card.dataset.conflict, { label: card.dataset.reload, run: () => location.reload(), apart: " " });
  } else if (status !== 200) {
    note(where, reason || card.dataset.itemFailed);
  }
  return status;
}

/**
 * Save one field. `show` puts a value on the page, `before` and `after` are
 * the field's values. On success "Saved · Undo" shows. On a refusal the page
 * goes back to `before`.
 */
async function save(field, before, after, show, where) {
  document.querySelector(".edit-note")?.remove();
  show(after);
  if ((await send({ [field]: after }, where)) !== 200) {
    show(before);
    return;
  }
  session.undo = { field, before, after, show, where };
  note(where, card.dataset.saved, { label: card.dataset.undo, run: undo });
}

/** Put back the last change, as a new change. Only the last one goes back. */
async function undo() {
  const step = session.undo;
  if (!step) return;
  session.undo = null;
  document.querySelector(".edit-note")?.remove();
  step.show(step.before);
  if ((await send({ [step.field]: step.before }, step.where)) !== 200) step.show(step.after);
}

// ── The title ───────────────────────────────────────────────────────────────

const title = card ? card.querySelector(".title") : null;
let titleBefore = title ? title.textContent : "";

function showTitle(text) {
  title.textContent = text;
  titleBefore = text;
}

function onTitleKey(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    title.blur();
  } else if (e.key === "Escape") {
    title.textContent = titleBefore;
    title.blur();
  }
}

function onTitleLeft() {
  const text = title.textContent.replace(/\s+/g, " ").trim();
  if (!text) title.textContent = titleBefore;
  if (!text || text === titleBefore) return;
  save("title", titleBefore, text, showTitle, title);
}

// ── People and tags ─────────────────────────────────────────────────────────

const values = (row) => JSON.parse(row.dataset.values || "[]");

/** The label of a value: a person's name, or a tag with its "#". */
function labelOf(row, value) {
  const names = JSON.parse(row.dataset.choices || "{}");
  const name = Object.keys(names).find((n) => names[n] === value);
  return row.dataset.field === "persons" ? name || value : `#${value}`;
}

/** A chip the page adds: its label and its "×". */
function newChip(row, value, old) {
  const kept = old.find((chip) => chip.dataset.value === value);
  if (kept) return kept;
  const chip = document.createElement("span");
  chip.className = "editchip";
  chip.dataset.value = value;
  const label = document.createElement("span");
  label.className = "chip";
  label.textContent = labelOf(row, value);
  const x = document.createElement("button");
  x.type = "button";
  x.className = "x";
  x.setAttribute("aria-label", card.dataset.remove.replace("{name}", label.textContent));
  x.textContent = "×";
  chip.append(label, x);
  return chip;
}

/** A value the row keeps but draws no chip for: an older `Person:` tag, which repeats the card's people. */
const hidden = (row, value) => row.dataset.field === "tags" && /^person:/i.test(value);

/** The function that draws `row` with a list of values, keeping the chips it has. */
function rowShows(row) {
  return (list) => {
    const chips = row.querySelector(".chiprow");
    const old = [...chips.querySelectorAll(".editchip")];
    old.forEach((chip) => chip.remove());
    const plus = chips.querySelector(".plus, .addinput");
    const shown = list.filter((value) => !hidden(row, value));
    shown.forEach((value) => chips.insertBefore(newChip(row, value, old), plus));
    row.dataset.values = JSON.stringify(list);
  };
}

function remove(row, value) {
  const before = values(row);
  save(row.dataset.field, before, before.filter((v) => v !== value), rowShows(row), row);
}

/** What the "+" adds for typed text: a person by name or id, a tag as typed without its "#". */
function valueOf(row, text) {
  const typed = text.trim().replace(/^#/, "");
  if (row.dataset.field !== "persons") return typed;
  const names = JSON.parse(row.dataset.choices || "{}");
  const name = Object.keys(names).find((n) => n.toLowerCase() === typed.toLowerCase());
  return name ? names[name] : typed.toLowerCase();
}

/** The "+" becomes a short field. Enter adds what was typed, Escape or leaving it closes it. */
function openAdd(row, plus) {
  const input = document.createElement("input");
  input.type = "text";
  input.className = "addinput";
  input.setAttribute("aria-label", plus.getAttribute("aria-label"));
  const names = Object.keys(JSON.parse(row.dataset.choices || "{}"));
  if (names.length) {
    const list = document.createElement("datalist");
    list.id = `choices-${row.dataset.field}`;
    names.forEach((n) => list.append(new Option(n)));
    row.append(list);
    input.setAttribute("list", list.id);
  }
  // Replacing the field blurs it, and the blur closes it again: only the first close counts.
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    input.replaceWith(plus);
    row.querySelector("datalist")?.remove();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") return close();
    if (e.key !== "Enter") return;
    e.preventDefault();
    const value = valueOf(row, input.value);
    const before = values(row);
    close();
    plus.focus();
    if (value && !before.includes(value)) save(row.dataset.field, before, [...before, value], rowShows(row), row);
  });
  input.addEventListener("blur", close);
  plus.replaceWith(input);
  input.focus();
}

// ── The pencil ──────────────────────────────────────────────────────────────

function toggle(pencil) {
  const on = !card.classList.contains("editing");
  card.classList.toggle("editing", on);
  pencil.setAttribute("aria-pressed", String(on));
  pencil.setAttribute("aria-label", on ? card.dataset.done : card.dataset.editCard);
  pencil.textContent = on ? `✓ ${card.dataset.done}` : "✎";
  if (on) title.setAttribute("contenteditable", "plaintext-only");
  else title.removeAttribute("contenteditable");
}

function onClick(e) {
  const pencil = e.target.closest(".pencil");
  if (pencil) return toggle(pencil);
  const row = e.target.closest(".editrow");
  if (!row || !card.classList.contains("editing")) return;
  if (e.target.closest(".x")) remove(row, e.target.closest(".editchip").dataset.value);
  else if (e.target.closest(".plus")) openAdd(row, e.target.closest(".plus"));
}

if (card) {
  card.addEventListener("click", onClick);
  title.addEventListener("keydown", onTitleKey);
  title.addEventListener("blur", () => card.classList.contains("editing") && onTitleLeft());
}
