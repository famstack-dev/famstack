// A list's page changes its items by a tap: tick, change the words, add one.
//
// The page (memory_ui/lists.py) draws this only for a person whose device
// may change the list. It wraps the list in `.listedit` with the list's
// version (`data-etag`), its id (`data-card`) and the name of the person
// who changes it (`data-by`). door.js sends each change to the card door
// (`POST /card/<card id>/items`). This script only shows the answer in place.
//
//     <div class="listedit" data-card="list-groceries" data-etag="..." data-by="Lisa">
//
// - A tap on an item's box ticks it ("ticked by Lisa"). A second tap opens it.
// - A tap on the words changes them: Enter or leaving the field saves,
//   Escape keeps the old words.
// - "Add an item" under a section adds an open item to it.
// - A change names its item by its place in the list (`data-index`) and its
//   words. When the list changed so that the place no longer holds them,
//   the memory answers 412 and the page loads again.
// - An added item moves the places of the items after it, so the page loads
//   again after an add. An item that is on the list already is not added
//   twice: the refusal shows in the status line.

import { openDoor } from "./door.js";

const root = document.querySelector(".listedit");
const door = root ? openDoor(root) : null;
const session = { note: null };

/** Show `text` in the status line, or clear it. */
function say(text) {
  session.note.textContent = text;
}

/** Send one change of an item. True when it was taken; a 412 loads the list again. */
async function send(change) {
  say("");
  const { status, reason } = await door.send("POST", "/items", change);
  if (status === 412) location.reload();
  else if (status !== 200) say(reason || root.dataset.failed);
  return status === 200;
}

/** The "ticked by" label of a tick, or nothing for an open item. */
function showTick(li, done) {
  li.classList.toggle("done", done);
  const box = li.querySelector(".box");
  box.setAttribute("aria-pressed", String(done));
  box.textContent = done ? "✓" : "";
  li.querySelector(".by")?.remove();
  if (!done) return;
  const by = document.createElement("span");
  by.className = "by";
  by.textContent = root.dataset.tickedBy.replace("{name}", root.dataset.by);
  li.append(by);
}

/** How a change names the item `li`: its place in the list and its words. */
function named(li) {
  return { index: Number(li.dataset.index), text: li.dataset.text };
}

async function tick(li) {
  const done = !li.classList.contains("done");
  if (await send({ op: done ? "tick" : "untick", ...named(li) })) showTick(li, done);
}

/** Save the words of an item, or keep the old ones. */
async function saveWords(li, span, input, save) {
  const words = input.value.replace(/\s+/g, " ").trim();
  input.replaceWith(span);
  if (!save || !words || words === li.dataset.text) return;
  if (await send({ op: "rename", ...named(li), to: words })) {
    li.dataset.text = words;
    span.textContent = words;
  }
}

/** Swap the words of an item for a field: Enter or leaving it saves, Escape keeps the old words. */
function rename(span) {
  const li = span.closest("li");
  const input = document.createElement("input");
  input.type = "text";
  input.className = "item-edit";
  input.value = li.dataset.text;
  let finished = false;
  const finish = (save) => {
    if (finished) return;
    finished = true;
    saveWords(li, span, input, save);
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") finish(true);
    if (e.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
  span.replaceWith(input);
  input.focus();
}

async function add(input) {
  const text = input.value.replace(/\s+/g, " ").trim();
  if (!text) return;
  if (await send({ op: "add", text, section: input.dataset.section })) location.reload();
}

function onClick(e) {
  const target = e.target.closest("[data-act]");
  if (!target) return;
  if (target.dataset.act === "tick") tick(target.closest("li"));
  else if (target.dataset.act === "rename") rename(target);
}

function onKey(e) {
  if (e.target.matches(".item-text") && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    rename(e.target);
  } else if (e.target.matches(".add-item") && e.key === "Enter") {
    add(e.target);
  }
}

if (root) {
  session.note = document.createElement("p");
  session.note.className = "list-note";
  session.note.setAttribute("role", "status");
  root.prepend(session.note);
  root.addEventListener("click", onClick);
  root.addEventListener("keydown", onKey);
}
