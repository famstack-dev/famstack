"""Sync Forgejo REST client: the one client the stack sets Forgejo up with.

Orgs, teams, repositories and webhooks, for the CLI plugins and the
stacklets' hooks. It writes no file: the family memory is written through
its curator (ADR-019).

It uses the standard library only (urllib). It therefore lives at framework
level and has no runtime dependencies beyond Python itself. Async callers
(the bot runner) wrap individual calls in `asyncio.to_thread(...)`. Blocking
HTTP inside a thread executor is simpler than a second aiohttp client with
the same methods.

Two auth modes:
- **admin basic**: `admin_user` + `admin_password` (stackadmin + global
  admin password). Needed for org creation, team membership
  and any `/api/v1/admin/*` endpoint.
- **token**: a personal access token for the acting user. Needed for
  per-user operations.

`ForgejoError` carries the HTTP status and a truncated body so
failures surface a useful message without dumping a giant response.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class ForgejoError(RuntimeError):
    """HTTP error from Forgejo. Message carries status + response body."""


@dataclass
class ForgejoClient:
    url: str
    admin_user: str | None = None
    admin_password: str | None = None
    token: str | None = None
    timeout: int = 15

    # ── Auth ────────────────────────────────────────────────────────────

    def _admin_header(self) -> dict[str, str]:
        if not (self.admin_user and self.admin_password):
            raise ForgejoError("admin credentials not configured")
        creds = f"{self.admin_user}:{self.admin_password}".encode()
        return {"Authorization": "Basic " + base64.b64encode(creds).decode()}

    def _token_header(self) -> dict[str, str]:
        if not self.token:
            raise ForgejoError("token not configured")
        return {"Authorization": f"token {self.token}"}

    def _content_header(self) -> dict[str, str]:
        """Auth to read a repository: the token when there is one, else the
        admin account."""
        return self._token_header() if self.token else self._admin_header()

    # ── Low-level request ──────────────────────────────────────────────

    def _req(self, method: str, path: str, *,
             params: dict | None = None, body: dict | None = None,
             headers: dict | None = None,
             allow_404: bool = False) -> Any:
        full = f"{self.url.rstrip('/')}{path}"
        if params:
            full += "?" + urllib.parse.urlencode(params)
        hdr = dict(headers or {})
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode()
            hdr["Content-Type"] = "application/json"
        req = urllib.request.Request(full, data=data, headers=hdr, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if not raw:
                    return None
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    return raw.decode(errors="replace")
        except urllib.error.HTTPError as e:
            body_text = e.read().decode(errors="replace")
            if e.code == 404 and allow_404:
                return None
            raise ForgejoError(f"{method} {path} → {e.code}: {body_text[:300]}") from e

    # ── Reachability ────────────────────────────────────────────────────

    def ping(self) -> bool:
        """True if the Forgejo API responds. No auth required."""
        try:
            # Use a short-timeout variant so callers can gate on this.
            full = f"{self.url.rstrip('/')}/api/v1/version"
            with urllib.request.urlopen(full, timeout=3) as resp:
                return resp.status == 200
        except Exception:
            return False

    # ── Orgs + teams (admin) ────────────────────────────────────────────

    def list_orgs(self) -> list[dict]:
        return self._req("GET", "/api/v1/admin/orgs",
                         headers=self._admin_header(),
                         params={"limit": "50"}) or []

    def get_org(self, org: str) -> dict | None:
        return self._req("GET", f"/api/v1/orgs/{org}",
                         headers=self._admin_header(), allow_404=True)

    def create_org(self, org: str, description: str = "",
                   visibility: str = "private") -> None:
        """Create an organisation. Idempotent on 'already exists'."""
        try:
            self._req("POST", "/api/v1/orgs",
                      headers=self._admin_header(),
                      body={
                          "username": org,
                          "full_name": org,
                          "description": description,
                          "visibility": visibility,
                          "repo_admin_change_team_access": True,
                      })
        except ForgejoError as e:
            if "already exists" in str(e).lower():
                return
            raise

    def list_org_members(self, org: str) -> list[str]:
        data = self._req("GET", f"/api/v1/orgs/{org}/members",
                         headers=self._admin_header(),
                         params={"limit": "50"}) or []
        return [m.get("login") for m in data if m.get("login")]

    def get_owners_team_id(self, org: str) -> int:
        teams = self._req("GET", f"/api/v1/orgs/{org}/teams",
                          headers=self._admin_header()) or []
        for t in teams:
            if t.get("name", "").lower() == "owners":
                return int(t["id"])
        raise ForgejoError(f"org {org!r} has no 'Owners' team")

    def add_team_member(self, team_id: int, username: str) -> None:
        """Idempotent — 'already-a-member' is treated as success."""
        try:
            self._req("PUT", f"/api/v1/teams/{team_id}/members/{username}",
                      headers=self._admin_header())
        except ForgejoError as e:
            if "already" in str(e).lower():
                return
            raise

    # ── Repos ───────────────────────────────────────────────────────────

    def list_repos(self, owner: str | None = None) -> list[dict]:
        if owner:
            return self._req("GET", f"/api/v1/users/{owner}/repos",
                             headers=self._admin_header(),
                             params={"limit": "50"}) or []
        # The search endpoint wraps its results: {"ok": ..., "data": [...]}.
        found = self._req("GET", "/api/v1/repos/search",
                          headers=self._admin_header(),
                          params={"limit": "50"}) or {}
        return found.get("data") or []

    def get_repo(self, owner: str, repo: str) -> dict | None:
        return self._req("GET", f"/api/v1/repos/{owner}/{repo}",
                         headers=self._admin_header(), allow_404=True)

    def create_repo(self, owner: str, repo: str, *,
                    description: str = "", private: bool = True,
                    owner_is_org: bool = False,
                    default_branch: str = "main",
                    auto_init: bool = True) -> None:
        """Create a repo under `owner`. Idempotent on 'already exists'.

        For orgs, uses `/orgs/{owner}/repos` (admin is a member of any
        org it created). For users, uses `/admin/users/{owner}/repos`
        which creates on behalf of the target user.

        `auto_init` lets Forgejo make a first commit with a README. With
        False the repo starts with no commit, for a writer that makes the
        first commit itself.
        """
        path = (f"/api/v1/orgs/{owner}/repos" if owner_is_org
                else f"/api/v1/admin/users/{owner}/repos")
        try:
            self._req("POST", path,
                      headers=self._admin_header(),
                      body={
                          "name": repo,
                          "description": description,
                          "private": private,
                          "auto_init": auto_init,
                          "default_branch": default_branch,
                      })
        except ForgejoError as e:
            msg = str(e).lower()
            if " 409" in msg or "already exists" in msg:
                return
            raise

    # ── Commits ─────────────────────────────────────────────────────────

    def get_commit(self, owner: str, repo: str, sha: str, *,
                   files: bool = False) -> dict | None:
        """One commit, with its message under `commit.message` and its
        `parents`; None when the repo has no such commit. With `files`,
        also every file it added, removed or modified, under `files`, each
        with its `status`."""
        return self._req(
            "GET", f"/api/v1/repos/{owner}/{repo}/git/commits/{sha}",
            headers=self._content_header(),
            params={"stat": "false", "files": "true" if files else "false"},
            allow_404=True,
        )

    # ── Webhooks ────────────────────────────────────────────────────────

    def list_hooks(self, owner: str, repo: str) -> list[dict]:
        """The webhooks of `owner/repo`, as Forgejo describes them (`config.url`, `events`)."""
        return self._req("GET", f"/api/v1/repos/{owner}/{repo}/hooks",
                         headers=self._admin_header(), params={"limit": "50"}) or []

    def create_hook(self, owner: str, repo: str, url: str, *,
                    events: tuple[str, ...] = ("push",)) -> None:
        """Have Forgejo POST each of `events` in `owner/repo` to `url`, as JSON.

        Forgejo delivers only to hosts its `[webhook] ALLOWED_HOST_LIST`
        names. The code stacklet sets it to the hosts that need one.
        """
        self._req("POST", f"/api/v1/repos/{owner}/{repo}/hooks", headers=self._admin_header(),
                  body={"type": "forgejo", "active": True, "events": list(events),
                        "config": {"url": url, "content_type": "json"}})
