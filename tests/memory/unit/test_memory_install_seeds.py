"""Install-side tests for the memory stacklet.

Covers the two install primitives in `stacklets/memory/lib.py`:

  - `ensure_memory_repo(client)` — creates the `family` org and
    `memory` repo if they don't exist. Idempotent.
  - `seed_files(seed_dir)` — what a new memory starts with, which the
    curator gives it as its first commit.

Forgejo is stubbed with `pytest-httpserver` so the HTTP shape, JSON
parsing, and `ForgejoClient` are exercised for real.
"""

from __future__ import annotations

import pytest


from werkzeug.wrappers import Response  # noqa: E402

from stacklets.memory.lib import (  # noqa: E402
    add_admins_to_the_family,
    REPO_NAME,
    REPO_OWNER,
    ensure_memory_repo,
    seed_files,
)
from stack.forgejo import ForgejoClient  # noqa: E402


# ─── Helpers ─────────────────────────────────────────────────────────────

def _admin_client(httpserver) -> ForgejoClient:
    return ForgejoClient(
        url=httpserver.url_for(""),
        admin_user="stackadmin",
        admin_password="secret",
        token="installtoken",
    )


# ─── ensure_memory_repo ──────────────────────────────────────────────────

class TestEnsureMemoryRepo:

    def test_creates_both_when_neither_exists(self, httpserver):
        # GET org → 404 (not found). create_org → 201.
        httpserver.expect_request(
            f"/api/v1/orgs/{REPO_OWNER}", method="GET",
        ).respond_with_data("not found", status=404)
        httpserver.expect_request(
            "/api/v1/orgs", method="POST",
        ).respond_with_json({"id": 1, "name": REPO_OWNER}, status=201)

        # GET repo → 404, create_repo (on org path) → 201.
        httpserver.expect_request(
            f"/api/v1/repos/{REPO_OWNER}/{REPO_NAME}", method="GET",
        ).respond_with_data("not found", status=404)
        httpserver.expect_request(
            f"/api/v1/orgs/{REPO_OWNER}/repos", method="POST",
        ).respond_with_json({"id": 2, "name": REPO_NAME}, status=201)

        result = ensure_memory_repo(_admin_client(httpserver))

        assert result == {"created_org": True, "created_repo": True}

    def test_creates_nothing_when_both_exist(self, httpserver):
        httpserver.expect_request(
            f"/api/v1/orgs/{REPO_OWNER}", method="GET",
        ).respond_with_json({"id": 1, "name": REPO_OWNER})
        httpserver.expect_request(
            f"/api/v1/repos/{REPO_OWNER}/{REPO_NAME}", method="GET",
        ).respond_with_json({"id": 2, "name": REPO_NAME})

        result = ensure_memory_repo(_admin_client(httpserver))

        assert result == {"created_org": False, "created_repo": False}

    def test_creates_only_repo_when_org_already_present(self, httpserver):
        httpserver.expect_request(
            f"/api/v1/orgs/{REPO_OWNER}", method="GET",
        ).respond_with_json({"id": 1, "name": REPO_OWNER})

        httpserver.expect_request(
            f"/api/v1/repos/{REPO_OWNER}/{REPO_NAME}", method="GET",
        ).respond_with_data("not found", status=404)
        httpserver.expect_request(
            f"/api/v1/orgs/{REPO_OWNER}/repos", method="POST",
        ).respond_with_json({"id": 2, "name": REPO_NAME}, status=201)

        result = ensure_memory_repo(_admin_client(httpserver))

        assert result == {"created_org": False, "created_repo": True}


# ─── install_seeds ───────────────────────────────────────────────────────

class TestSeedFiles:
    """What a new memory starts with: the shipped seed files, which the
    curator gives it as its first commit (`test_memory_curator_sync.py`)."""

    @pytest.fixture
    def seed_dir(self, tmp_path):
        """A tiny, predictable seed layout, shaped like `stacklets/memory/seeds/`:
        top-level files, a subdirectory, and the household's shared bucket."""
        (tmp_path / "ontology.toml").write_text("[topic.x]\nnames = {en = 'X'}\n")
        (tmp_path / "help").mkdir()
        (tmp_path / "help" / "README.md").write_text("# Help\n")
        (tmp_path / "_shared" / "correspondents").mkdir(parents=True)
        (tmp_path / "_shared" / "correspondents" / "README.md").write_text("# Correspondents\n")
        return tmp_path

    def test_every_shipped_file_at_its_path_and_the_shared_ones_in_the_households_bucket(
            self, seed_dir):
        assert seed_files(seed_dir, shared_bucket="simpsons") == {
            "ontology.toml": "[topic.x]\nnames = {en = 'X'}\n",
            "simpsons/correspondents/README.md": "# Correspondents\n",
            "help/README.md": "# Help\n",
        }

    def test_the_shipped_seed_is_what_a_new_memory_gets(self):
        """The release's own seed: its ontology, and no `_shared/` path left
        unplaced in a bucket."""
        files = seed_files(shared_bucket="family")

        assert "ontology.toml" in files
        assert not [path for path in files if path.startswith("_shared/")]


class TestTheAdminsSeeTheMemory:
    """The household's admins are members of the family org's Owners team,
    so its repositories show among their own in Forgejo."""

    def test_each_admin_joins_the_owners_team_once_asked(self, httpserver):
        joined: list[str] = []
        httpserver.expect_request(f"/api/v1/orgs/{REPO_OWNER}/teams", method="GET") \
            .respond_with_json([{"id": 7, "name": "Owners"}])
        for name in ("homer", "marge"):
            httpserver.expect_request(f"/api/v1/teams/7/members/{name}", method="PUT") \
                .respond_with_handler(lambda request, name=name: joined.append(name)
                                      or Response("", status=204))

        add_admins_to_the_family(_admin_client(httpserver), ["homer", "marge"])

        assert joined == ["homer", "marge"]

    def test_without_admins_forgejo_is_not_asked(self, httpserver):
        add_admins_to_the_family(_admin_client(httpserver), [])

        assert httpserver.log == []
