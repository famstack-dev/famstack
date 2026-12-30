"""The admin is told when ChatAI's signup could not be closed.

`stack up chatai` goes on when a step after the start fails. Signup that
stays open must therefore be said, with how to close it by hand. What a real
Open WebUI does is in `tests/integration/test_chatai_signup_closed.py`.
"""

from __future__ import annotations

import pytest

from stack.hooks import HookResolver, build_hook_ctx
from stacklets.chatai import signup
from tests.loopback import a_closed_port
from tests.springfield import REPO, make_stack, write_instance

SIGN_IN = "/api/v1/auths/signin"
SETTINGS = "/api/v1/auths/admin/config"


def close(url: str) -> list[str]:
    """The warnings of the step against `url`. It fails when the step claims a success."""
    warned: list[str] = []
    signup.close(url, "stackadmin@home.local", "donuts", step=pytest.fail, warn=warned.append)
    return warned


def test_a_changed_admin_password_is_said_with_the_way_to_close_it(httpserver):
    """Given an admin who changed stackadmin's password in Open WebUI, then
    the warning names the account and the setting to turn off."""
    httpserver.expect_request(SIGN_IN).respond_with_json({"detail": "wrong password"}, status=400)

    [warning] = close(httpserver.url_for(""))

    assert "stackadmin@home.local" in warning
    assert "New Sign Ups" in warning


def test_settings_that_open_webui_refuses_are_said(httpserver):
    """Given an Open WebUI that refuses the write, then the step warns and
    does not claim that signup is closed. A later version does that when its
    settings have a new required field."""
    httpserver.expect_request(SIGN_IN).respond_with_json({"token": "t"})
    httpserver.expect_request(SETTINGS, method="GET").respond_with_json({"ENABLE_SIGNUP": True})
    httpserver.expect_request(SETTINGS, method="POST").respond_with_json({"detail": []}, status=422)

    assert len(close(httpserver.url_for(""))) == 1


def test_a_chatai_that_does_not_answer_is_said():
    """Given an Open WebUI that did not come up, then the start still warns."""
    assert len(close(f"http://127.0.0.1:{a_closed_port()}")) == 1


def test_the_start_runs_the_step(tmp_path):
    """Given an instance with no admin password. When the hook that runs on
    every `stack up chatai` runs, then it warns. This case asks no service."""
    stack = make_stack(write_instance(tmp_path, secrets={"global__ADMIN_PASSWORD": ""}))
    ctx = build_hook_ctx("chatai", env=stack.env("chatai"), stack=stack)

    assert HookResolver(REPO / "stacklets" / "chatai").run("on_start_ready", ctx)

    [warning] = stack.output.warnings
    assert "New Sign Ups" in warning
