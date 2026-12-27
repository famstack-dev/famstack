"""What the curator's sync does when the remote has stopped cooperating.

The curator's sync is driven against real git repositories in the states that
stop it (see `tests/conftest.py`). A stand-in for a remote does not fail as a
real one does. The memory is the family's data, and its clone is never reset.
`test_memory_card_store.py` pins how the store does that. Here only the
curator's wiring of it is tested.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from stacklets.memory.lib import is_auth_failure


# ── Reading the repositories back ────────────────────────────────────────

def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def _head(repo: Path, rev: str = "HEAD") -> str:
    return _git(repo, "rev-parse", rev)


def _log_subjects(repo: Path, rev: str = "HEAD") -> list[str]:
    return _git(repo, "log", "--format=%s", rev).splitlines()


# ── A remote that stopped answering ──────────────────────────────────────

class TestRemoteFailures:

    def test_rejected_credentials_read_differently_from_a_dead_host(self):
        """An expired token and an unplugged network both fail the fetch,
        and only one of them is fixed by re-deriving the URL."""
        assert is_auth_failure(
            "remote: Forgejo: Credentials are incorrect or have expired"
        )
        assert is_auth_failure("fatal: Authentication failed for 'http://host/x.git'")
        assert is_auth_failure(
            "fatal: unable to access 'http://host/x.git': "
            "The requested URL returned error: 403"
        )
        assert not is_auth_failure("fatal: unable to access: Could not resolve host")
        assert not is_auth_failure("")


# ── The curator's own wiring ─────────────────────────────────────────────

@pytest.fixture
def auth_failing_transport(tmp_path, monkeypatch) -> str:
    """A git transport that always answers "your credentials are wrong".

    A real `git-remote-<scheme>` helper on PATH, so git produces the
    failure itself: the code under test sees the same stderr Forgejo
    would produce with an expired token, through the same code path.
    Returns the URL to point a remote at.
    """
    bindir = tmp_path / "fake-git-transports"
    bindir.mkdir()
    helper = bindir / "git-remote-authfail"
    helper.write_text(
        "#!/bin/sh\n"
        "echo \"fatal: Authentication failed for 'authfail://memory.git'\" >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    helper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return "authfail://memory.git"


@pytest.fixture
def warnings_logged():
    """Collect anything the curator says at WARNING or above.

    Loguru sinks are the one collaborator these tests stub, because the
    assertion *is* about the logging: an outage that only shows up at
    DEBUG is how this went unnoticed for weeks.
    """
    from loguru import logger

    lines: list[str] = []
    sink_id = logger.add(lines.append, level="WARNING")
    yield lines
    logger.remove(sink_id)


class TestVaultSync:
    """The curator's vault sync: through the store, one auth retry, loud."""

    async def test_a_vault_that_cannot_be_joined_to_forgejo_says_so(
        self, git_unrelated_history_clone, warnings_logged,
    ):
        """The memory repository created again in Forgejo leaves the clone
        as the family's only full copy: the cycle keeps it, pushes nothing
        and says so where an operator looks, every cycle until a person
        decides."""
        from stacklets.memory.bot.curator import CURATOR_REMOTE, Vault

        local = git_unrelated_history_clone.local
        _git(local, "remote", "add", CURATOR_REMOTE,
             str(git_unrelated_history_clone.remote))
        before = _head(local)

        result = await Vault(local).sync()

        assert result.state == "diverged"
        assert _head(local) == before
        assert any("diverged" in line for line in warnings_logged)

    async def test_a_stale_credential_is_re_derived_and_retried_once(
        self, git_healthy_clone, auth_failing_transport, monkeypatch, tmp_path,
    ):
        """The token baked into the remote URL expires on its own
        schedule. Re-reading the environment is the whole fix, and it
        only counts if the sync then actually completes."""
        from stacklets.memory.bot.curator import CURATOR_REMOTE, Vault

        # Where `vault_remote_url` will look: <CODE_URL>/family/memory.git
        forgejo = tmp_path / "forgejo"
        (forgejo / "family").mkdir(parents=True)
        (forgejo / "family" / "memory.git").symlink_to(git_healthy_clone.remote)
        monkeypatch.setenv("CODE_URL", str(forgejo))
        monkeypatch.setenv("MATRIX_ADMIN_USER", "stackadmin")
        monkeypatch.setenv("MATRIX_ADMIN_PASSWORD", "hunter2")

        local = git_healthy_clone.local
        _git(local, "remote", "add", CURATOR_REMOTE, auth_failing_transport)

        result = await Vault(local).sync()

        assert result.state == "ok"

    async def test_a_credential_that_cannot_be_re_derived_is_an_error(
        self, git_healthy_clone, auth_failing_transport, monkeypatch,
        warnings_logged,
    ):
        from stacklets.memory.bot.curator import CURATOR_REMOTE, Vault

        for key in ("CODE_URL", "MATRIX_ADMIN_USER", "MATRIX_ADMIN_PASSWORD"):
            monkeypatch.delenv(key, raising=False)
        local = git_healthy_clone.local
        _git(local, "remote", "add", CURATOR_REMOTE, auth_failing_transport)

        result = await Vault(local).sync()

        assert result.state == "unreachable"
        assert any("rejected the credentials" in line for line in warnings_logged)


class TestANewMemory:
    """The curator makes its clone of the memory, and gives a new memory its
    seed. The install creates the repository in Forgejo and asks the curator
    to sync; from then on the clone and every write to it are the curator's
    (ADR-019)."""

    @pytest.fixture
    def forgejo(self, tmp_path, monkeypatch) -> Path:
        """Where `CODE_URL` names Forgejo; `family/memory.git` is made by a test."""
        code = tmp_path / "forgejo"
        (code / "family").mkdir(parents=True)
        monkeypatch.setenv("CODE_URL", str(code))
        monkeypatch.setenv("MATRIX_ADMIN_USER", "stackadmin")
        monkeypatch.setenv("MATRIX_ADMIN_PASSWORD", "hunter2")
        return code / "family" / "memory.git"

    @pytest.fixture
    def seeds(self, tmp_path) -> Path:
        """What a release ships as a new memory's first files."""
        seeds = tmp_path / "seeds"
        (seeds / "_shared" / "correspondents").mkdir(parents=True)
        (seeds / "_shared" / "correspondents" / "README.md").write_text("# Correspondents\n")
        (seeds / "ontology.toml").write_text('[topic.medical]\nnames = { en = "Medical" }\n')
        return seeds

    async def test_a_new_memory_is_cloned_and_given_its_seed_in_one_commit(
            self, forgejo, seeds, tmp_path):
        """Given the memory repository Forgejo has just created, with no
        commit, when the curator syncs, then it has a clone of it, and the
        memory has the shipped seed in one commit by the memory bot, its
        shared files in the household's bucket."""
        from stacklets.memory.bot.curator import Vault

        _git(forgejo.parent, "init", "-q", "--bare", "-b", "main", forgejo.name)
        vault = Vault(tmp_path / "vault", server_name="simpson", shared_bucket="simpsons",
                      seeds=seeds)

        result = await vault.sync()

        assert result.state == "ok"
        assert (tmp_path / "vault" / "simpsons" / "correspondents" / "README.md").is_file()
        assert _git(forgejo, "log", "--format=%an <%ae> | %cn | %s", "main") == \
            "memory-bot <memory-bot@local> | memory-bot | seed: initial memory from famstack"
        assert sorted(_git(forgejo, "ls-tree", "-r", "--name-only", "main").splitlines()) == \
            ["ontology.toml", "simpsons/correspondents/README.md"]

    def test_asked_through_its_api_the_curator_clones_and_seeds_at_once(
            self, forgejo, seeds, tmp_path):
        """What the install does once it has made the repository: it asks
        the curator to sync, and when the answer comes the memory is there,
        seeded, before the hooks and migrations that follow write to it."""
        from stacklets.memory.bot.curator import Vault
        from stack.memory import MemoryAPI
        from tests.memory.unit.instance import TOKEN, curator_serving

        _git(forgejo.parent, "init", "-q", "--bare", "-b", "main", forgejo.name)
        vault = Vault(tmp_path / "vault", seeds=seeds)

        with curator_serving(vault.store, TOKEN, sync=vault.sync_now) as curator:
            synced = MemoryAPI(curator, token=TOKEN, where="the curator").sync()

        assert synced.state == "ok"
        assert _log_subjects(forgejo, "main") == ["seed: initial memory from famstack"]

    async def test_a_memory_that_has_commits_is_never_seeded_again(
            self, forgejo, seeds, tmp_path, git_healthy_clone):
        """The seed is a new memory's first commit, and nothing else's: a
        family that deleted a seed file keeps it deleted."""
        from stacklets.memory.bot.curator import Vault

        forgejo.symlink_to(git_healthy_clone.remote)
        before = _head(git_healthy_clone.remote, "main")

        result = await Vault(tmp_path / "vault", seeds=seeds).sync()

        assert result.state == "ok"
        assert _head(git_healthy_clone.remote, "main") == before
        assert not (tmp_path / "vault" / "ontology.toml").exists()

    async def test_without_the_repository_in_forgejo_the_sync_says_what_makes_it(
            self, forgejo, seeds, tmp_path):
        from stacklets.memory.bot.curator import Vault

        result = await Vault(tmp_path / "vault", seeds=seeds).sync()

        assert result.state == "missing"
        assert "stack up memory" in result.detail
        assert not (tmp_path / "vault").exists()
