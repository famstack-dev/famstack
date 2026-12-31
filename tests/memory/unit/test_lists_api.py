"""The curator's lists API, asked over HTTP: who may read and tick what, and what the answer says.

Each test sends the requests of a real client to the curator of memory's test
instance. It reads back the list as Forgejo holds it. The agent
asks with its own token and the people in the room. The admin's command
asks with the write token.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from stack.links import go_page
from stack.lists import read_list
from stacklets.memory.cards import CardStore
from stacklets.memory.serving import serve_memory
from tests.memory.unit.dsl import commit
from tests.memory.unit.instance import AGENT_TOKEN, TOKEN, curator_serving, running_memory, stop

GROCERIES, PHARMACY, GIFTS = ("family/lists/groceries.md", "family/lists/pharmacy.md", "marge/lists/gifts.md")


def _page(slug: str, title: str, body: str) -> str:
    return f"---\ntype: list\ncard_id: list-{slug}\ntitle: {title}\n---\n\n{body}"


SEED = {
    GROCERIES: _page("groceries", "Groceries",
                     "- [ ] Reis\n- [ ] Eis am Stiel\n- [x] Brot ✅ 2026-12-01\n\n"
                     "## Kühlregal\n\n- [ ] Pizza Käse\n- [ ] Pizza Teig\n"),
    PHARMACY: _page("pharmacy", "Pharmacy", "- [ ] Pflaster\n"),
    GIFTS: _page("gifts", "Gifts", "- [ ] Bowling ball\n"),
}


@pytest.fixture
def memory(tmp_path):
    with running_memory(tmp_path, SEED) as running:
        yield running


def _ask(url: str, path: str, *, token: str = AGENT_TOKEN, actor: str = "homer", audience: str | None = "homer",
         body: object = None) -> tuple[int, dict]:
    """The status and the JSON answer. A `body` makes it a POST."""
    headers = {"Authorization": f"Bearer {token}", "Famstack-Actor": actor,
               **({} if audience is None else {"Famstack-Audience": audience})}
    request = urllib.request.Request(f"{url}{path}", headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(request) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as refused:
        with refused:
            return refused.code, json.loads(refused.read() or b"{}")


def _tick(memory, *items: str, name: str = "groceries", **who) -> tuple[int, dict]:
    return _ask(memory.curator, "/lists/changes",
                body={"action": "tick", "items": list(items), **({"list": name} if name else {})}, **who)


def _every(memory, *items: str, name: str = "groceries") -> tuple[int, dict]:
    """A tick with `all`."""
    return _ask(memory.curator, "/lists/changes",
                body={"action": "tick", "items": list(items), "list": name, "all": True})


def _open(memory, path: str = GROCERIES) -> list[str]:
    return [item.text for item in read_list(memory.page(path), path=path).open_items]


# ── What a name means ─────────────────────────────────────────────────────

def test_a_name_inside_a_word_is_not_that_item(memory):
    """Given "Reis" and "Eis am Stiel" are open. When Homer ticks "Eis", only the ice cream is ticked."""
    status, answer = _tick(memory, "Eis")

    assert status == 200 and _open(memory) == ["Reis", "Pizza Käse", "Pizza Teig"]
    [change] = answer["changes"]
    assert change == {"item": "Eis am Stiel", "list": "groceries", "section": "", "was": "open",
                      "now": "ticked", "named": "Eis"}
    assert memory.new_commits() == [
        commit(by="homer", saying="chore(lists): homer ticked off Eis am Stiel on Groceries")]
    assert memory.committers() == ["memory-bot <memory-bot@local>"]


def test_word_ends_and_near_spellings_are_ticked_and_answered_with_the_spoken_name(memory):
    """Each name reaches its item at another level of the name rule."""
    items = "- [ ] Vollmilch\n- [ ] Eier (10er)\n- [ ] Bananen\n- [ ] Käse\n"
    memory.edited_in_forgejo({GROCERIES: _page("groceries", "Groceries", items)})

    _, answer = _tick(memory, "Milch", "Eier", "Bananne")

    assert _open(memory) == ["Käse"]
    assert [(c["named"], c["item"]) for c in answer["changes"]] == [
        ("Milch", "Vollmilch"), ("Eier", "Eier (10er)"), ("Bananne", "Bananen")]


@pytest.mark.parametrize("item, name", [("Käse", "Kasse"), ("Reis", "Eis")])
def test_a_name_that_only_looks_alike_changes_nothing(memory, item, name):
    memory.edited_in_forgejo({GROCERIES: _page("groceries", "Groceries", f"- [ ] {item}\n")})

    _, answer = _tick(memory, name)

    assert answer["not_found"] == [name] and _open(memory) == [item]


def test_a_name_that_fits_two_items_changes_nothing_and_names_both(memory):
    status, answer = _tick(memory, "Pizza")

    assert status == 200 and memory.new_commits() == [] and "changes" not in answer
    choices = answer["ambiguous"]["Pizza"]
    assert [(c["name"], c["section"]) for c in choices] == [("Pizza Käse", "Kühlregal"), ("Pizza Teig", "Kühlregal")]
    assert len({c["id"] for c in choices}) == 2


def test_the_clear_names_are_ticked_next_to_an_unclear_one(memory):
    _, answer = _tick(memory, "Pizza", "Reis")

    assert _open(memory) == ["Eis am Stiel", "Pizza Käse", "Pizza Teig"]
    assert [c["item"] for c in answer["changes"]] == ["Reis"] and list(answer["ambiguous"]) == ["Pizza"]


def test_with_all_a_name_means_every_item_it_fits(memory):
    """"Reis" has "Eis" inside a word. It stays open, as in the answer without `all`."""
    memory.edited_in_forgejo({GROCERIES: SEED[GROCERIES].replace("- [ ] Reis\n", "- [ ] Reis\n- [ ] Eis Vanille\n")})

    _, answer = _every(memory, "Eis", "Pizza")

    assert _open(memory) == ["Reis"] and "ambiguous" not in answer
    assert [(c["named"], c["item"]) for c in answer["changes"]] == [
        ("Eis", "Eis Vanille"), ("Eis", "Eis am Stiel"), ("Pizza", "Pizza Käse"), ("Pizza", "Pizza Teig")]
    assert len(memory.new_commits()) == 2, "the edit in Forgejo and the tick"


def test_with_all_a_name_on_two_lists_stays_unclear(memory):
    """Without a list, "every one" says nothing about which list is meant."""
    memory.edited_in_forgejo({PHARMACY: SEED[PHARMACY] + "- [ ] Reis\n"})

    _, answer = _every(memory, "Reis", name="")

    assert {c["list"] for c in answer["ambiguous"]["Reis"]} == {"groceries", "pharmacy"}
    assert "Reis" in _open(memory) and "Reis" in _open(memory, PHARMACY)


def test_a_name_that_fits_nothing_holds_the_whole_tick_back(memory):
    """The answer names the open items, because the caller says it again in the list's words."""
    status, answer = _tick(memory, "Reis", "Kaffee")

    assert status == 200 and memory.new_commits() == []
    assert answer["not_found"] == ["Kaffee"] and "changes" not in answer
    assert "Eis am Stiel" in answer["said"] and "Brot" not in answer["said"]


def test_a_ticked_item_answers_so_and_makes_no_commit(memory):
    _, answer = _tick(memory, "Brot")

    assert memory.new_commits() == []
    assert [(c["was"], c["now"], c["reason"]) for c in answer["changes"]] == [("ticked", "ticked", "already")]


def test_without_a_list_each_item_is_ticked_where_it_is(memory):
    _, answer = _tick(memory, "Pflaster", "Reis", name="")

    assert [c["list"] for c in answer["changes"]] == ["pharmacy", "groceries"]
    assert _open(memory, PHARMACY) == [] and "Reis" not in _open(memory)
    assert len(memory.new_commits()) == 2, "one commit for each list"


def test_the_answer_shows_the_changed_list_as_it_is_now(memory):
    _, answer = _tick(memory, "Pizza Teig")

    [after] = answer["after"]
    cooled = next(s for s in after["sections"] if s["section"] == "Kühlregal")
    assert after["list"] == "groceries" and [i["name"] for i in cooled["open"]] == ["Pizza Käse"]
    assert [i["name"] for i in cooled["ticked"]] == ["Pizza Teig"] and cooled["ticked"][0]["on"]


def test_each_list_has_its_own_entry_with_its_words_and_whether_it_was_written(memory):
    """Marge reads two lists with the same name. Their paths tell them apart."""
    own = "marge/lists/groceries.md"
    memory.edited_in_forgejo({own: _page("groceries", "Marges Einkauf", "- [x] Kerzen ✅ 2026-12-01\n")})

    _, answer = _tick(memory, "Reis", "Kerzen", name="", actor="marge", audience="marge")

    assert "lists" not in answer and "pending" not in answer
    assert [{field: value for field, value in after.items() if field != "sections"} for after in answer["after"]] == [
        {"list": "groceries", "title": "Groceries", "kind": "todo", "path": GROCERIES, "page": go_page(GROCERIES),
         "said": "ticked off Reis on Groceries", "changed": True, "pending": False},
        {"list": "groceries", "title": "Marges Einkauf", "kind": "todo", "path": own, "page": go_page(own),
         "said": "'Kerzen' is already ticked", "changed": False, "pending": False}]


def test_a_tick_that_forgejo_does_not_have_yet_is_pending_on_its_list(memory):
    with memory.forgejo_down():
        _, answer = _tick(memory, "Reis", "Brot")

    [after] = answer["after"]
    assert answer["pending"] and after["pending"] and after["changed"]


def test_an_item_that_someone_just_wrote_in_forgejo_is_found(memory):
    """The curator has not heard of the edit yet, and pulls before it reads."""
    memory.edited_in_forgejo({GROCERIES: SEED[GROCERIES].replace("- [ ] Reis\n", "- [ ] Reis\n- [ ] Butter\n")},
                             pulled=False)

    _tick(memory, "Butter")

    assert "Butter" not in _open(memory) and "Reis" in _open(memory)


# ── Reading a list ────────────────────────────────────────────────────────

def test_a_list_is_read_by_its_name_or_its_title(memory):
    for name in ("groceries", "Groceries"):
        status, shown = _ask(memory.curator, f"/lists/{name}")
        assert status == 200 and shown["list"] == "groceries"
        assert [s["section"] for s in shown["sections"]] == ["", "Kühlregal"]
        assert [i["name"] for i in shown["sections"][0]["open"]] == ["Reis", "Eis am Stiel"]


# ── Whose list ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("body", [{"action": "tick", "list": "gifts", "items": ["Bowling ball"]}, None])
def test_another_persons_list_is_not_there_and_not_named(memory, body):
    """Given Marge's own list. When Bart's turn asks for it, the answer is that no such list exists."""
    path = "/lists/changes" if body else "/lists/gifts"
    status, answer = _ask(memory.curator, path, actor="bart", audience="bart", body=body)

    assert (status, answer["code"]) == (404, "no_list")
    assert answer["lists"] == ["groceries", "pharmacy"] and "Bowling" not in json.dumps(answer)
    assert memory.new_commits() == []


def test_an_item_on_another_persons_list_is_found_on_no_list(memory):
    _, answer = _tick(memory, "Bowling ball", name="", actor="bart", audience="bart")

    assert answer["not_found"] == ["Bowling ball"] and memory.new_commits() == []


def test_marge_alone_ticks_on_her_own_list_and_not_in_a_room_with_bart(memory):
    status, _ = _tick(memory, "Bowling ball", name="gifts", actor="marge", audience="marge,bart")
    assert status == 404 and memory.new_commits() == []

    _tick(memory, "Bowling ball", name="gifts", actor="marge", audience="marge")
    assert _open(memory, GIFTS) == []


# ── Who may ask ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("audience", [None, "", " , "])
@pytest.mark.parametrize("path, body", [("/lists/groceries", None),
                                        ("/lists/changes", {"action": "tick", "items": ["Reis"]})])
def test_the_agents_token_without_an_audience_reads_and_changes_nothing(memory, path, body, audience):
    status, answer = _ask(memory.curator, path, audience=audience, body=body)

    assert (status, answer["code"]) == (401, "unauthorised")
    assert "Reis" not in json.dumps(answer) and memory.new_commits() == []


@pytest.mark.parametrize("token", ["", "wrong"])
def test_without_a_token_nothing_is_read(memory, token):
    assert _ask(memory.curator, "/lists/groceries", token=token)[0] == 401


def test_the_agents_token_opens_no_other_write(memory):
    write = {"kind": "chore(lists)", "title": "homer changed Groceries", "by": "homer",
              "changes": [{"path": GROCERIES, "text": "", "base": ""}]}

    assert _ask(memory.curator, "/commits", body=write)[0] == 401
    assert _ask(memory.curator, "/sync", body={})[0] == 401
    assert _ask(memory.curator, "/cards/list-groceries/items", body={"op": "add", "text": "Bier"})[0] == 401
    assert memory.new_commits() == []


def test_a_refusal_for_the_token_has_the_lists_own_shape(memory):
    status, answer = _ask(memory.curator, "/lists/groceries", token="wrong")

    assert (status, answer["status"], answer["code"]) == (401, 401, "unauthorised") and answer["detail"]


def test_a_person_who_is_not_in_the_room_changes_nothing(memory):
    status, answer = _tick(memory, "Reis", actor="marge", audience="homer,bart")

    assert (status, answer["code"]) == (403, "not_in_room") and memory.new_commits() == []


def test_the_shared_folder_as_the_audience_hides_every_persons_own_list(memory):
    assert _ask(memory.curator, "/lists/gifts", token=TOKEN, actor="", audience="family")[0] == 404
    assert _ask(memory.curator, "/lists/groceries", token=TOKEN, actor="", audience="family")[0] == 200
    assert _ask(memory.curator, "/lists/gifts", token=TOKEN, actor="", audience=None)[0] == 200


def test_the_agent_waits_while_the_memory_has_a_migration_to_run(memory):
    server = serve_memory(memory.store, write_token=TOKEN, agent_token=AGENT_TOKEN,
                          unmigrated=lambda: ["memory/0012"], host="127.0.0.1", port=0)
    waiting = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, answer = _ask(waiting, "/lists/changes", body={"action": "tick", "items": ["Reis"]})
        assert (status, answer["code"]) == (503, "migrating") and memory.new_commits() == []
        assert _ask(waiting, "/lists/groceries", token=TOKEN)[0] == 200
    finally:
        stop(server)


# ── A request that does not fit ───────────────────────────────────────────

@pytest.mark.parametrize("body, named", [
    ({"action": "remove", "items": ["Reis"]}, "action"),
    ({"action": "tick", "items": ["Reis"], "private": True}, "private"),
    ({"action": "tick", "items": ["Reis"], "as": "marge"}, "as"),
    ({"action": "tick", "items": "Reis"}, "items"),
    ({"action": "tick", "items": [{"id": "3fa2c1d0"}]}, "items"),
    ({"action": "tick", "items": ["Reis"], "words": ["Reis"]}, "words"),
    ({"action": "tick", "items": [" "]}, "item"),
    ({"action": "tick", "items": ["Reis"], "all": "yes"}, "all"),
    ({"action": "tick", "list": "groceries", "all": True}, "item"),
    (["tick"], "action"),
])
def test_a_field_that_does_not_fit_is_named_and_changes_nothing(memory, body, named):
    status, answer = _ask(memory.curator, "/lists/changes", body=body)

    assert (status, answer["code"]) == (422, "bad_request") and named in answer["detail"]
    assert memory.new_commits() == []


# ── Two changes at once ───────────────────────────────────────────────────

class _Overtaken:
    """The real card store, with a write by Marge right before each of the first `times` commits.

    She adds an item, and ticks the rice too (`ticks`), or she deletes the list (`deletes`)."""

    def __init__(self, memory, times: int, *, deletes: bool = False, ticks: bool = False):
        self._memory, self._store, self.left, self._deletes = memory, memory.store, times, deletes
        self._ticks = ticks

    def __getattr__(self, name):
        return getattr(self._store, name)

    def commit(self, changes, **how):
        if self.left:
            self.left -= 1
            if self._deletes:
                self._memory.edited_in_forgejo({}, removed=(GROCERIES,))
                return self._store.commit(changes, **how)
            text = self._memory.store.read(GROCERIES).text
            if self._ticks:
                text = text.replace("- [ ] Reis\n", "- [x] Reis ✅ 2026-12-30\n")
            self._memory.edited_in_forgejo({GROCERIES: text + f"- [ ] Extra {self.left}\n"})
        return self._store.commit(changes, **how)


@pytest.mark.parametrize("times, status", [(1, 200), (2, 412)])
def test_a_list_that_changed_in_between_is_read_again_once(memory, times, status):
    """Marge's write stays in both cases. After the second one, Homer is told that nothing was written."""
    with curator_serving(_Overtaken(memory, times), TOKEN) as url:
        answered, answer = _ask(url, "/lists/changes",
                                body={"action": "tick", "list": "groceries", "items": ["Reis"]})

    assert answered == status and "Extra 0" in _open(memory)
    assert ("Reis" in _open(memory)) == (status == 412)
    assert status == 200 or answer["code"] == "changed"


@pytest.mark.parametrize("ticks", [False, True])
def test_after_a_change_in_between_the_answer_shows_the_newer_list(memory, ticks):
    """Marge added an item. With `ticks`, she also ticked the rice first. Homer's tick then writes nothing."""
    with curator_serving(_Overtaken(memory, 1, ticks=ticks), TOKEN) as url:
        _, answer = _ask(url, "/lists/changes", body={"action": "tick", "list": "groceries", "items": ["Reis"]})

    [after] = answer["after"]
    shown = [item["name"] for section in after["sections"] for item in section["open"]]
    assert "Extra 0" in shown and "Reis" not in shown
    assert (after["changed"], after["pending"]) == (not ticks, False)
    assert len(memory.new_commits()) == (1 if ticks else 2), "Marge's edit, and Homer's tick if there was one"


def test_every_one_still_means_every_one_after_a_change_in_between(memory):
    with curator_serving(_Overtaken(memory, 1), TOKEN) as url:
        _, answer = _ask(url, "/lists/changes",
                         body={"action": "tick", "list": "groceries", "items": ["Pizza"], "all": True})

    assert "ambiguous" not in answer and _open(memory) == ["Reis", "Eis am Stiel", "Extra 0"]


def test_a_list_that_was_deleted_in_between_is_not_there(memory):
    """Marge's delete stays. The tick does not bring the list back."""
    with curator_serving(_Overtaken(memory, 1, deletes=True), TOKEN) as url:
        status, answer = _ask(url, "/lists/changes",
                              body={"action": "tick", "list": "groceries", "items": ["Reis"]})

    assert (status, answer["code"]) == (404, "no_list") and "Groceries" in answer["detail"]
    assert memory.forgejo.file(GROCERIES) is None and len(memory.new_commits()) == 1


# ── A memory that cannot write ────────────────────────────────────────────

@pytest.mark.parametrize("path, body", [("/lists/groceries", None),
                                        ("/lists/changes", {"action": "tick", "items": ["Reis"]})])
def test_before_the_clone_exists_the_answer_says_how_to_make_it(tmp_path, path, body):
    with curator_serving(CardStore(tmp_path / "nowhere", remote="origin", server_name="simpson"), TOKEN) as url:
        status, answer = _ask(url, path, body=body)

    assert (status, answer["code"]) == (503, "no_clone") and "stack up memory" in answer["detail"]


def test_a_write_the_store_refuses_says_why(tmp_path):
    """A person's commit address needs the Matrix server's name. This instance has none."""
    with running_memory(tmp_path, SEED, server_name=None) as memory:
        status, answer = _tick(memory, "Reis")

        assert (status, answer["code"]) == (422, "refused") and answer["detail"]
        assert "Reis" in _open(memory) and memory.new_commits() == []


def test_a_write_that_git_cannot_make_is_a_failure(memory):
    """Another git process holds the clone's index."""
    lock = memory.store.repo / ".git" / "index.lock"
    lock.touch()
    try:
        status, answer = _tick(memory, "Reis")
    finally:
        lock.unlink()

    assert (status, answer["code"]) == (500, "failed") and "index.lock" in answer["detail"]
    assert "Reis" in _open(memory) and memory.new_commits() == []


def test_without_a_request_nothing_is_written(memory):
    memory.store.sync()

    assert memory.new_commits() == []
