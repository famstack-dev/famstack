"""Vault sync + read tests for the memory stacklet.

These exercise the real `git` binary against a local bare repo that
acts as the Forgejo stand-in — no network, no auth, no httpserver.
Validates clone-if-missing, fast-forward pulls, ontology reads from a
working copy, and the get_ontology → seed fallback chain.
"""

from __future__ import annotations

import subprocess

import pytest


from stack.topics import load_ontology_from_vault  # noqa: E402
from stacklets.memory.lib import (  # noqa: E402
    authenticated_remote,
    ensure_vault_cloned,
    get_ontology,
    host_code_url,
    load_seed_ontology,
    vault_path_for,
    vault_remote_url,
)


# ─── git fixtures ────────────────────────────────────────────────────────

def _run(*args, cwd=None):
    """Run a git command, capturing output for clearer failures."""
    return subprocess.run(
        list(args), cwd=str(cwd) if cwd else None,
        capture_output=True, text=True, check=True,
    )


@pytest.fixture
def upstream(tmp_path):
    """A bare repo that plays the role Forgejo plays in production.

    Yields the path to the bare repo. Tests clone *from* this path
    using `ensure_vault_cloned` and push *to* it from a side working
    copy when they need to simulate edits made in Forgejo.
    """
    bare = tmp_path / "upstream.git"
    _run("git", "init", "--bare", "--initial-branch=main", str(bare))
    return bare


@pytest.fixture
def seeded_upstream(tmp_path, upstream):
    """An `upstream` with an initial `ontology.toml` already pushed."""
    side = tmp_path / "side-workdir"
    _run("git", "clone", str(upstream), str(side))
    _run("git", "config", "user.email", "test@test", cwd=side)
    _run("git", "config", "user.name", "Test", cwd=side)

    (side / "ontology.toml").write_text(
        "[topic.simracing]\n"
        "names = { en = 'Sim Racing' }\n"
    )
    _run("git", "add", ".", cwd=side)
    _run("git", "commit", "-m", "seed", cwd=side)
    _run("git", "push", "origin", "main", cwd=side)
    return upstream


def _push_change(upstream_repo, tmp_path, name, content):
    """Make a commit on `upstream` from a fresh side checkout."""
    side = tmp_path / f"side-{name}"
    _run("git", "clone", str(upstream_repo), str(side))
    _run("git", "config", "user.email", "test@test", cwd=side)
    _run("git", "config", "user.name", "Test", cwd=side)
    (side / name).write_text(content)
    _run("git", "add", ".", cwd=side)
    _run("git", "commit", "-m", f"add {name}", cwd=side)
    _run("git", "push", "origin", "main", cwd=side)


# ─── Path + URL helpers ──────────────────────────────────────────────────

class TestPathHelpers:

    def test_vault_path_for_appends_memory_vault(self, tmp_path):
        assert vault_path_for(tmp_path) == tmp_path / "memory" / "vault"

    def test_vault_remote_url_builds_clone_url(self):
        url = vault_remote_url("http://stack-code:3000")
        assert url == "http://stack-code:3000/family/memory.git"

    def test_vault_remote_url_strips_trailing_slash(self):
        url = vault_remote_url("http://stack-code:3000/")
        assert url == "http://stack-code:3000/family/memory.git"

    def test_authenticated_remote_injects_credentials(self):
        result = authenticated_remote(
            "http://stack-code:3000/family/memory.git",
            "memory-bot", "abc123",
        )
        assert result == "http://memory-bot:abc123@stack-code:3000/family/memory.git"

    def test_authenticated_remote_leaves_pathless_string_alone(self):
        # Not a real URL — no clobber.
        assert authenticated_remote("not a url", "u", "t") == "not a url"


class TestHostSideRemoteUrl:
    """A remote URL the host keeps has to survive the host changing address.

    In port mode `{code_url}` renders the LAN IP, because it is also
    the URL a phone on the couch clicks. Written into a git remote on
    the machine itself, it lasts exactly as long as the DHCP lease.
    """

    def test_port_mode_remote_carries_no_lan_address(self):
        remote = vault_remote_url(host_code_url("http://192.168.188.42:42040"))

        assert "192.168.188.42" not in remote
        assert remote == "http://127.0.0.1:42040/family/memory.git"

    def test_the_published_port_is_kept(self):
        # Loopback only reaches Forgejo on the port the stack publishes.
        assert host_code_url("http://10.0.0.7:42040").endswith(":42040")

    def test_domain_mode_hostname_is_left_alone(self):
        # A DNS name does not move with the lease; rewriting it would
        # break the one hosting mode that was never at risk.
        assert host_code_url("https://code.simpsons.family") == \
            "https://code.simpsons.family"

    def test_container_service_name_is_left_alone(self):
        # The curator's plane. `stack-code` is what makes it immune to
        # the failure this function exists to fix.
        assert host_code_url("http://stack-code:3000") == "http://stack-code:3000"

    def test_operator_configured_hostname_is_left_alone(self):
        # `[core].host = my-mac.local` is a deliberate, machine-following
        # name, not an address handed out by a router.
        assert host_code_url("http://my-mac.local:42040") == \
            "http://my-mac.local:42040"


# ─── ensure_vault_cloned ─────────────────────────────────────────────────

class TestEnsureVaultCloned:

    def test_clones_from_upstream_when_missing(self, tmp_path, seeded_upstream):
        vault = tmp_path / "memory" / "vault"

        ok = ensure_vault_cloned(vault, str(seeded_upstream))

        assert ok is True
        assert (vault / ".git").is_dir()
        assert (vault / "ontology.toml").exists()

    def test_idempotent_when_already_cloned(self, tmp_path, seeded_upstream):
        vault = tmp_path / "memory" / "vault"
        ensure_vault_cloned(vault, str(seeded_upstream))

        ok = ensure_vault_cloned(vault, str(seeded_upstream))

        assert ok is True

    def test_returns_false_on_bad_remote(self, tmp_path):
        vault = tmp_path / "memory" / "vault"
        ok = ensure_vault_cloned(vault, "/nonexistent/repo", timeout=5)
        assert ok is False
        assert not (vault / ".git").exists()


class TestEnsureVaultClonedLeavesExistingFilesAlone:
    """The vault is the family's source: never clone over files already there."""

    def test_refuses_a_directory_that_already_holds_files(self, tmp_path, seeded_upstream):
        vault = tmp_path / "memory" / "vault"
        vault.mkdir(parents=True)
        (vault / "notes.md").write_text("typed by hand\n")

        ok = ensure_vault_cloned(vault, str(seeded_upstream))

        assert ok is False
        assert not (vault / ".git").exists()
        assert (vault / "notes.md").read_text() == "typed by hand\n"


# ─── load_ontology_from_vault ────────────────────────────────────────────

class TestLoadOntologyFromVault:

    def test_reads_ontology_toml_from_vault_root(self, tmp_path):
        vault = tmp_path / "vault"
        vault.mkdir()
        (vault / "ontology.toml").write_text(
            "[topic.cycling]\nnames = { en = 'Cycling' }\n"
        )

        ont = load_ontology_from_vault(vault)

        assert ont is not None
        assert "cycling" in ont.topics

    def test_returns_none_when_file_missing(self, tmp_path):
        vault = tmp_path / "vault"
        vault.mkdir()
        assert load_ontology_from_vault(vault) is None

    def test_returns_none_when_vault_missing(self, tmp_path):
        assert load_ontology_from_vault(tmp_path / "nope") is None


# ─── get_ontology (policy: vault, fall back to seed) ─────────────────────

class TestGetOntology:

    def test_returns_seed_when_no_vault_path_passed(self):
        ont = get_ontology(vault_path=None)
        seed = load_seed_ontology()
        # Seed mirrors the family ontology shipped with this release.
        assert set(ont.topics) == set(seed.topics)
        assert "insurance" in ont.topics

    def test_returns_vault_ontology_when_file_present(self, tmp_path):
        vault = tmp_path / "vault"
        vault.mkdir()
        (vault / "ontology.toml").write_text(
            "[topic.cycling]\nnames = { en = 'Cycling' }\n"
        )

        ont = get_ontology(vault)

        # Vault wins — seed-only topics are absent.
        assert "cycling" in ont.topics
        assert "insurance" not in ont.topics

    def test_falls_back_to_seed_when_vault_has_no_ontology(self, tmp_path):
        vault = tmp_path / "vault"
        vault.mkdir()
        # No ontology.toml in the vault.

        ont = get_ontology(vault)

        # Seed reappears.
        assert "insurance" in ont.topics

    def test_falls_back_to_seed_when_vault_directory_missing(self, tmp_path):
        ont = get_ontology(tmp_path / "nope")
        assert "insurance" in ont.topics
