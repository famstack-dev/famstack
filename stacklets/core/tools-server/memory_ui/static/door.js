// The card door's client: the one place a card's page sends a change.
//
// edit.js (a card's fields) and list.js (a list's items) import it. It
// keeps the version the page read (`data-etag`) and sends each change on
// the newest version it knows (`If-Match`). The changes go one after the
// other, because each answer carries the version the next one is made on
// (`ETag`). The door and the memory decide who may change what
// (memory_ui/editing/routes.py).
//
//     const door = openDoor(root);   // root carries data-card and data-etag
//     const { status, reason } = await door.send("PATCH", "", { fields: { tags: ["paint"] } });
//
// `status` is the answer's status, or 0 when nothing answered. `reason` is
// the refusal's sentence, "" for a change that was taken or for a 412.

/** A door for the card `root` names. Its `send(method, path, body)` queues one change. */
export function openDoor(root) {
  const session = { etag: root.dataset.etag, queue: Promise.resolve() };

  async function post(method, path, body) {
    try {
      const r = await fetch(`/card/${encodeURIComponent(root.dataset.card)}${path}`, {
        method,
        headers: { "content-type": "application/json", "if-match": session.etag },
        body: JSON.stringify(body),
      });
      if (r.ok) session.etag = r.headers.get("etag") || session.etag;
      const refused = !r.ok && r.status !== 412;
      return { status: r.status, reason: refused ? reason(await r.json().catch(() => ({}))) : "" };
    } catch {
      return { status: 0, reason: "" };
    }
  }

  return {
    send(method, path, body) {
      const run = () => post(method, path, body);
      session.queue = session.queue.then(run, run);
      return session.queue;
    },
  };
}

/** Why the memory or the door refused a change, in its own words; "" when it said nothing. */
function reason(problem) {
  const first = (problem.errors || [])[0];
  return problem.detail || (first && first.message) || problem.error || "";
}
