"""The memory stacklet and the family's person files.

Every person the family knows has a file, `family/people/<id>.md`
(`stack.people`). This file pins how the memory stacklet treats them:

- On every start, `stack up memory` adds a file for every account that has
  none. It never rewrites one. The restart of an existing install is
  therefore the upgrade, and the family's edits survive every restart.
- The classifier and `stack memory prompt` list the people those files declare.

The start runs against the real memory: the curator's API over its card
store, pushing to a bare repository as Forgejo (memory's test instance).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

from tests.memory.unit.instance import TOKEN, running_memory  # noqa: E402
from stack.people import Person, read_person  # noqa: E402


SIMPSONS = [
    {"name": "Homer Simpson", "role": "admin"},
    {"name": "Marge Simpson"},
    {"name": "Bart Simpson"},
    {"name": "Lisa Simpson"},
]

HOMER = "---\ntype: person\ntitle: Homer Simpson\naccount: homer\n---\n"
MARGE = "---\ntype: person\ntitle: Marge Simpson\naccount: marge\n---\n"
MAGGIE = "---\ntype: person\ntitle: Maggie Simpson\naliases:\n  - Margaret\n---\n"


# ── Writing the files on start ───────────────────────────────────────────

class _Start:
    """`stack up memory`'s start hook, for the Simpsons' accounts, writing
    through the curator's API to the real memory (`running_memory`)."""

    def __init__(self, memory, users):
        self.memory = memory
        self.stack = SimpleNamespace(data=Path(memory.config["data_dir"]),
                                     config=memory.config["stack"])
        self.env = {"SHARED_BUCKET": "family"}
        self.users = users
        self.steps: list[str] = []

    def secret(self, name, value=None):
        return TOKEN if name == "CARDS_WRITE_TOKEN" else None

    def step(self, message):
        self.steps.append(message)

    warn = step


def _start(memory) -> _Start:
    from stacklets.memory.hooks import on_start_ready
    ctx = _Start(memory, SIMPSONS)
    on_start_ready.run(ctx)
    return ctx


@pytest.fixture
def memory(tmp_path, request):
    """The memory, with the person files a test names (`indirect`)."""
    files = getattr(request, "param", None) or {"README.md": "# Memory\n"}
    with running_memory(tmp_path / "data", files) as memory:
        yield memory


class TestTheStartAddsAFilePerAccount:
    def test_an_install_without_files_gets_one_per_account_in_one_commit(self, memory):
        ctx = _start(memory)

        assert memory.forgejo.new_commits() == [
            "memory-bot <memory-bot@local> | memory-bot <memory-bot@local> | "
            "people: add a file for each chat account"]
        assert memory.forgejo.changed() == [f"family/people/{i}.md" for i in ("bart", "homer", "lisa", "marge")]
        homer = read_person("homer", memory.text("family/people/homer.md"))
        assert homer == Person("homer", "Homer Simpson", account="homer")
        assert homer.member
        assert "Memory: added homer, marge, bart, lisa to family/people/" in ctx.steps

    @pytest.mark.parametrize("memory", [{"family/people/homer.md": HOMER + "aliases: [Homie]\n",
                                         "family/people/marge.md": MARGE,
                                         "family/people/bart.md": "---\ntype: person\n---\n",
                                         "family/people/maggie.md": MAGGIE}], indirect=True)
    def test_an_existing_file_is_never_rewritten(self, memory):
        """The family gave Homer an alias; a restart adds only who is missing."""
        _start(memory)

        assert memory.forgejo.changed() == ["family/people/lisa.md"]

    @pytest.mark.parametrize("memory", [{f"family/people/{i}.md": "---\ntype: person\n---\n"
                                         for i in ("homer", "marge", "bart", "lisa")}], indirect=True)
    def test_nothing_missing_commits_nothing(self, memory):
        _start(memory)

        assert memory.forgejo.new_commits() == []


# ── What the archivist is told ───────────────────────────────────────────

def _declare(root: Path, **files: str) -> None:
    folder = root / "family" / "people"
    folder.mkdir(parents=True, exist_ok=True)
    for person_id, text in files.items():
        (folder / f"{person_id}.md").write_text(text)


class TestTheClassifierIsToldThePeople:
    """The document classifier's persons block comes from the files once they exist."""

    @staticmethod
    def _vault_context(tmp_path, monkeypatch):
        from stacklets.docs.bot.vault_context import VaultContext
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(tmp_path))
        (tmp_path / "family").mkdir(exist_ok=True)
        return VaultContext(language="en", shared_bucket="family")

    def test_every_person_with_every_name(self, tmp_path, monkeypatch):
        """Maggie has no account and is listed like anyone else."""
        vault = self._vault_context(tmp_path, monkeypatch)
        _declare(tmp_path, homer=HOMER, maggie=MAGGIE)
        assert vault.persons_section() == (
            "Family members (canonical first name; synonyms in parens):\n"
            "  - Homer (Homer Simpson)\n"
            "  - Maggie (Maggie Simpson, Margaret)")

    def test_without_the_files_the_old_block(self, tmp_path, monkeypatch):
        """No files, no person pages in the vault: empty, and the prompt
        falls back to the Person tags as before."""
        vault = self._vault_context(tmp_path, monkeypatch)
        assert vault.people() is None
        assert vault.persons_section() == ""


class TestThePromptCommandShowsThePeople:
    """`stack memory prompt` is where an admin looks when a name is not recognised."""

    @staticmethod
    def _prompt(tmp_path, capsys) -> str:
        from stack.stacklet_code import load
        prompt = load(_REPO_ROOT / "stacklets" / "memory",
                      _REPO_ROOT / "stacklets" / "memory" / "cli" / "prompt.py")
        prompt.run([], None, {"data_dir": str(tmp_path)})
        return capsys.readouterr().out

    def test_the_block_the_classifier_receives(self, tmp_path, capsys):
        _declare(tmp_path / "memory" / "vault", homer=HOMER, maggie=MAGGIE)
        out = self._prompt(tmp_path, capsys)
        assert "  - Maggie (Maggie Simpson, Margaret)" in out
        assert "Used by: document classifier" in out

    def test_a_skipped_file_is_named_with_the_reason(self, tmp_path, capsys):
        _declare(tmp_path / "memory" / "vault", homer=HOMER,
                 maggie="---\ntype: person\ntitle: Maggie Simpson\naliases: Margaret\n---\n")
        out = self._prompt(tmp_path, capsys)
        assert "Skipped, fix these files:" in out
        assert "family/people/maggie.md: field `aliases` must be a list" in out
