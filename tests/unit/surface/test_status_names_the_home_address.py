"""`stack status` names the address the other devices of the house open.

A phone or another computer opens famstack at the home address: this
Mac's LAN address with port 42000 in port mode, the family's domain in
domain mode. The stack works it out on each start (`[core] host`, else
the LAN address), so the admin reads it from `stack status` instead of
looking it up in the Mac's network settings.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")


def test_port_mode_names_the_macs_address_and_the_home_port(stack_cli):
    ran = stack_cli("status", "--pretty")

    assert ran.code == 0, ran.err
    assert "Home address  http://127.0.0.1:42000" in ran.out


def test_domain_mode_names_the_domain(stack_cli):
    toml = stack_cli.instance / "stack.toml"
    toml.write_text(toml.read_text().replace('domain = ""', 'domain = "home.example"', 1))

    ran = stack_cli("status", "--json")

    assert ran.answer["home_url"].endswith("://home.example")
