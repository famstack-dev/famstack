"""`stack list` names the address a person opens for each stacklet.

A client on another machine (the menu bar app over SSH, a script) cannot
use `localhost`, and should not rebuild the address rule itself: the
stack already knows it, because it hands the same URL to the stacklets as
`{url}`. In port mode that is this Mac's LAN address and the port; in
domain mode the stacklet's name under the domain.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stack import Stack

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")


REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def instance(tmp_path, monkeypatch):
    def make(core: str) -> Stack:
        (tmp_path / "stack.toml").write_text(
            f'[core]\ndata_dir = "{tmp_path / "data"}"\n{core}\n'
            '\n[messages]\nserver_name = "simpson"\n')
        (tmp_path / ".stack").mkdir(exist_ok=True)
        return Stack(REPO_ROOT, tmp_path / "data", instance_dir=tmp_path)
    # No Docker in the unit lane: every stacklet reads as not running.
    return make


def _rows(stck: Stack) -> dict:
    return {s["id"]: s for s in stck.list()["stacklets"]}


def test_port_mode_names_this_macs_address_and_the_port(instance):
    rows = _rows(instance('host = "server.lan"'))
    assert rows["photos"]["url"] == "http://server.lan:42010"
    assert rows["docs"]["url"] == "http://server.lan:42020"


def test_domain_mode_names_the_stacklet_under_the_domain(instance):
    rows = _rows(instance('domain = "home.example"'))
    assert rows["photos"]["url"] == "http://photos.home.example"


def test_a_stacklet_without_a_web_port_has_no_address(instance):
    rows = _rows(instance('host = "server.lan"'))
    assert "url" not in rows["core"]


def test_domain_mode_names_the_family_wiki_by_its_own_name(instance):
    """The memory stacklet serves the family wiki, and `memory.<domain>`
    belongs to the memory pages on core's home. Its address, and the one
    core's `/go` links lead to, is `wiki.<domain>`."""
    stck = instance('domain = "home.example"')
    assert _rows(stck)["memory"]["url"] == "http://wiki.home.example"
    assert stck.env("core")["MEMORY_PUBLIC_URL"] == "http://wiki.home.example"
    assert stck.env("memory")["WIKI_HOST"] == "wiki.home.example"


def test_port_mode_keeps_the_family_wiki_on_its_port(instance):
    stck = instance('host = "server.lan"')
    assert _rows(stck)["memory"]["url"] == "http://server.lan:42070"
    assert stck.env("core")["MEMORY_PUBLIC_URL"] == "http://server.lan:42070"
