"""Who gets an account in the family's Forgejo, and where its webhooks go.

The admin makes the accounts, or a person's first login through single
sign-on does. A device on the home network cannot make one. A webhook
reaches the memory curator and no other container of the stack.

The tests start the shipped image with the environment the code stacklet
renders, because Forgejo decides all of this from it. The services
Forgejo talks to are `stack_network_stand_in.py`, on a network of this run.
The real services' names are only aliases there. The rig's containers and
its `stack` network are never touched.

    uv run --extra test pytest tests/integration/test_code_signup_closed.py

Each start of Forgejo takes about 5 seconds.
"""

from __future__ import annotations

import http.cookiejar
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from stack.forgejo import ForgejoClient
from stack.stacklet_code import import_stacklets
from tests.integration import stack_network_stand_in as stand_in
from tests.integration.forgejo_container import ADMIN, PASSWORD, needs_docker, running_forgejo

REPO_ROOT = Path(__file__).parent.parent.parent
import_stacklets([REPO_ROOT / "stacklets"])

from stacklets.code import oauth  # noqa: E402
from stacklets.memory.lib import REPO_NAME, REPO_OWNER, ensure_push_webhook  # noqa: E402

pytestmark = needs_docker

CONTAINER = "stack-test-code-signup-forgejo"
STAND_IN_IMAGE = "python:3.12-slim"
CURATOR = f"stack-memory-curator:{stand_in.CURATOR_PORT}"
TOOLS = f"stack-core-tools:{stand_in.TOOLS_PORT}"


# ── Accounts ─────────────────────────────────────────────────────────────

def test_a_device_cannot_sign_up_and_the_admin_exists(forgejo):
    """Given a new Forgejo. When a device posts the signup form, then it is
    refused and makes no account. The admin made through Forgejo's command
    line is there all the same."""
    status = sign_up(forgejo.url, "nelson")

    assert status == 403
    assert not has_account(forgejo, "nelson")
    assert has_account(forgejo, ADMIN)


def test_an_installed_forgejo_closes_at_its_next_start_and_keeps_its_accounts(tmp_path):
    """Given a Forgejo with signup open, where a device made an account.
    When it starts again on the same data with the shipped environment, then
    the next signup is refused. The account stays.

    The first signup is also the control: it shows that the form is a good
    one, and that a refusal is not about the form."""
    installed = f"{CONTAINER}-installed"
    with running_forgejo(installed, data=tmp_path,
                         env={"FORGEJO__service__DISABLE_REGISTRATION": "false"}) as url:
        sign_up(url, "milhouse")
        assert has_account(client(url), "milhouse")

    with running_forgejo(installed, data=tmp_path, new=False) as url:
        assert sign_up(url, "nelson") == 403
        assert not has_account(client(url), "nelson")
        assert has_account(client(url), "milhouse")


def test_a_first_login_through_single_sign_on_makes_the_account(forgejo):
    """Given the login source the code stacklet makes for a provider. When
    Lisa logs in through it for the first time, then she has an account.
    Closing signup leaves this way in open, as the manifest promises."""
    oauth.sync({"OIDC_ISSUER": stand_in.ISSUER, "OIDC_CLIENT_ID": stand_in.CLIENT_ID,
                "OIDC_CLIENT_SECRET": "s"}, forgejo_auth, lambda *_: None, print)

    log_in_through_the_provider(forgejo.url)

    assert has_account(forgejo, stand_in.PERSON["preferred_username"])


# ── Webhooks ─────────────────────────────────────────────────────────────

def test_a_push_reaches_the_curator_and_no_other_container(forgejo, network):
    """Given the memory's webhook and a second one to core's tools server.
    When a commit lands, then the curator hears of it. Forgejo refuses to
    call the tools server.

    Forgejo's log names the host it refused. Waiting for it tells a refusal
    from a delivery that is only late."""
    forgejo.create_org(REPO_OWNER)
    forgejo.create_repo(REPO_OWNER, REPO_NAME, owner_is_org=True)
    ensure_push_webhook(forgejo)
    forgejo.create_hook(REPO_OWNER, REPO_NAME, f"http://{TOOLS}/push")

    commit_a_file(forgejo)

    wait_until(lambda: f"POST {CURATOR} /push" in logs(network), "the curator heard of the push")
    wait_until(lambda: any("stack-core-tools" in line and "allowed" in line
                           for line in logs(CONTAINER).splitlines()),
               "Forgejo refused the tools server")
    assert TOOLS not in logs(network)


# ── What a device does ───────────────────────────────────────────────────

def sign_up(url: str, name: str) -> int:
    """Post the signup form as a browser does, and return the answer's status."""
    form = {"user_name": name, "email": f"{name}@springfield.example",
            "password": PASSWORD, "retype": PASSWORD}
    return _open(browser(), f"{url}/user/sign_up", urllib.parse.urlencode(form).encode()).status


def log_in_through_the_provider(url: str) -> None:
    """Follow the login button to the provider and come back with a code."""
    lisa = browser()
    button = f"{url}/user/oauth2/{urllib.parse.quote(oauth.SOURCE)}"
    to_provider = urllib.parse.urlparse(_open(lisa, button).headers["Location"])
    [state] = urllib.parse.parse_qs(to_provider.query)["state"]
    _open(lisa, f"{button}/callback?" + urllib.parse.urlencode({"code": "c", "state": state}))


def browser() -> urllib.request.OpenerDirector:
    """A browser with its own cookies. It follows no redirect, because
    Forgejo's go to addresses that only its own network knows."""
    return urllib.request.build_opener(
        _NoRedirect, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _open(opener, url: str, data: bytes | None = None):
    try:
        return opener.open(url, data, timeout=30)
    except urllib.error.HTTPError as answer:  # a redirect or a refusal is an answer too
        return answer


# ── What the admin sees ──────────────────────────────────────────────────

def client(url: str) -> ForgejoClient:
    return ForgejoClient(url=url, admin_user=ADMIN, admin_password=PASSWORD)


def has_account(forgejo: ForgejoClient, name: str) -> bool:
    return forgejo._req("GET", f"/api/v1/users/{name}", headers=forgejo._admin_header(),
                        allow_404=True) is not None


def commit_a_file(forgejo: ForgejoClient) -> None:
    forgejo._req("POST", f"/api/v1/repos/{REPO_OWNER}/{REPO_NAME}/contents/lisa.md",
                 headers=forgejo._admin_header(), body={"content": "TGlzYQ==", "message": "add"})


def forgejo_auth(args: list[str]) -> str:
    """`forgejo admin auth <args>` in the container, as the stacklet's hook runs it."""
    return subprocess.run(["docker", "exec", "-u", "git", CONTAINER, "forgejo", "admin", "auth", *args],
                          check=True, capture_output=True, text=True, timeout=60).stdout


# ── The containers ───────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def network() -> Iterator[str]:
    """A network of this run with the stand-in on it. Both have this name."""
    name = f"stack-test-code-signup-{uuid.uuid4().hex[:8]}"
    aliases = [CURATOR, TOOLS, urllib.parse.urlparse(stand_in.ISSUER).netloc]
    subprocess.run(["docker", "network", "create", name], check=True, capture_output=True, timeout=60)
    try:
        subprocess.run(
            ["docker", "run", "-d", "--name", name, "--network", name,
             *(part for a in aliases for part in ("--network-alias", a.split(":")[0])),
             "-v", f"{Path(stand_in.__file__).resolve()}:/stand_in.py:ro",
             STAND_IN_IMAGE, "python", "/stand_in.py"], check=True, capture_output=True, timeout=300)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", name], capture_output=True, timeout=60)


@pytest.fixture(scope="module")
def forgejo(network) -> Iterator[ForgejoClient]:
    """A new Forgejo as the code stacklet runs it, beside the stand-in."""
    with running_forgejo(CONTAINER, network=network) as url:
        yield client(url)


def logs(container: str) -> str:
    answer = subprocess.run(["docker", "logs", container], check=True, capture_output=True,
                            text=True, timeout=30)
    return answer.stdout + answer.stderr


def wait_until(true: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 30
    while not true():
        assert time.monotonic() < deadline, f"not within 30 seconds: {what}\n{logs(CONTAINER)[-3000:]}"
        time.sleep(0.2)
