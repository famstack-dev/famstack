"""Nobody on the home network can sign up to ChatAI (Open WebUI).

Open WebUI keeps its signup setting in its database, where it wins over the
environment. An install whose database has signup open is therefore closed
by the stacklet at each start, through the admin API. Only a real Open WebUI
shows which of the two wins and what a signup gets.

    uv run --extra test pytest tests/integration/test_chatai_signup_closed.py

Each start of Open WebUI takes one to two minutes, and the image is several
GB. The containers have their own name and a port Docker picks. The rig's
`stack-chatai` is never touched.
"""

from __future__ import annotations

import pytest

from stack.http_json import JsonClient
from stack.stacklet_code import import_stacklets
from stack.users import TECH_ADMIN_EMAIL
from tests.integration.chatai_container import running_chatai
from tests.integration.forgejo_container import needs_docker
from tests.springfield import REPO

import_stacklets([REPO / "stacklets"])

from stacklets.chatai import signup  # noqa: E402

pytestmark = needs_docker

CONTAINER = "stack-test-chatai-signup"
# The admin password of the Simpsons' instance (tests/springfield.py).
PASSWORD = "donuts"


def test_a_device_cannot_sign_up_to_a_new_chatai_and_the_admin_exists(tmp_path):
    """Given a fresh install, when a device posts a signup, then it is
    refused. The admin exists, because Open WebUI would make the first
    account to sign up its admin."""
    with running_chatai(CONTAINER, data=tmp_path) as url:
        assert sign_up(url, "nelson") == 403
        assert sign_in(url).get("/api/v1/auths/").body["role"] == "admin"


def test_an_installed_chatai_with_signup_open_is_closed_at_its_start(tmp_path):
    """Given an install whose database has signup open. When it starts again
    and the stacklet's step runs, then a signup is refused. Every other
    setting stays, and so does the account that a device made.

    The signup after the restart is the control: the environment alone does
    not close it. A second run finds it closed and says nothing."""
    with running_chatai(CONTAINER, data=tmp_path) as url:
        admin = sign_in(url)
        settings = admin.get("/api/v1/auths/admin/config").body
        opened = {**settings, "ENABLE_SIGNUP": True, "RESPONSE_WATERMARK": "Springfield"}
        assert admin.post("/api/v1/auths/admin/config", opened).ok

    said: list[str] = []
    with running_chatai(CONTAINER, data=tmp_path) as url:
        assert sign_up(url, "milhouse") == 200
        before = every_setting(url)

        signup.close(url, TECH_ADMIN_EMAIL, PASSWORD, step=said.append, warn=pytest.fail)

        assert sign_up(url, "nelson") == 403
        assert every_setting(url) == {**before, "ui.enable_signup": False}
        assert sign_in(url, "milhouse@springfield.example").token
        assert len(said) == 1

        signup.close(url, TECH_ADMIN_EMAIL, PASSWORD, step=said.append, warn=pytest.fail)
        assert len(said) == 1


# ── What a device and the admin do ───────────────────────────────────────

def sign_up(url: str, name: str) -> int:
    """Post a signup as the page does, and return the answer's status."""
    return JsonClient(url).post("/api/v1/auths/signup", {
        "name": name, "email": f"{name}@springfield.example", "password": PASSWORD}).status


def sign_in(url: str, email: str = TECH_ADMIN_EMAIL) -> JsonClient:
    """A client signed in as the person with `email`."""
    answer = JsonClient(url).post("/api/v1/auths/signin", {"email": email, "password": PASSWORD})
    assert answer.ok, answer.detail
    return JsonClient(url, token=answer.body["token"])


def every_setting(url: str) -> dict:
    """All settings in Open WebUI's database, by their stored names."""
    return sign_in(url).get("/api/v1/configs/export").body
