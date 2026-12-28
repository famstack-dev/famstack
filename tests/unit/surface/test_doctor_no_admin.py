"""`stack doctor` names an instance whose people include no admin.

Without an admin the Server room only reads: nobody can start, stop or
restart a stacklet from the chat. That state comes from a `users.toml`
edited by hand. Doctor names it with the line that ends it. An instance
with no people yet is a fresh install and gets no finding.

Driven through `./stack doctor --json` in this process, with Docker
answering that nothing runs.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")


def _about_admins(stack_cli) -> list[dict]:
    findings = stack_cli("doctor", "--json").answer["findings"]
    return [f for f in findings if "admin" in f["title"]]


def test_people_without_an_admin_are_one_warning_with_the_fix(stack_cli):
    users = stack_cli.instance / "users.toml"
    users.write_text(users.read_text().replace('"admin"', '"member"'))

    [found] = _about_admins(stack_cli)

    assert found["level"] == "warn"
    assert 'role = "admin"' in found["fix"] and "stack up core" in found["fix"]


def test_an_instance_with_an_admin_is_not_reported(stack_cli):
    assert _about_admins(stack_cli) == []


def test_an_instance_with_no_people_yet_is_not_reported(stack_cli):
    (stack_cli.instance / "users.toml").unlink()

    assert _about_admins(stack_cli) == []
