"""`./stack` names the old settings and extensions that a release retired.

An update keeps `stack.toml` and the extension folders as they are, because
both belong to the admin. A setting that nothing reads and an extension that
a stacklet replaced then look as if they still work. `stack doctor` names
both, `stack list` names the extension, and neither deletes anything.

Driven through `./stack` in this process, with Docker answering that
nothing runs.
"""

from __future__ import annotations

import pytest

from .conftest import StackCLI, write_instance
from .test_extensions import manifest

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")


@pytest.fixture
def instance_with(tmp_path, monkeypatch, as_stack_runs_it):
    """`./stack` on an instance with these lines in `stack.toml` and these
    extensions, given as `<extension dir>/<folder>`."""
    def build(toml: str = "", extensions: tuple[str, ...] = ()) -> StackCLI:
        folders = [tmp_path / name for name in extensions]
        for folder in folders:
            folder.mkdir(parents=True)
            (folder / "stacklet.toml").write_text(manifest(folder.name, folder.name.title()))
        dirs = list(dict.fromkeys(f.parent for f in folders)) or None
        return StackCLI(write_instance(tmp_path, extra=toml, extension_dirs=dirs), monkeypatch)
    return build


def _naming(findings: list[dict], word: str) -> list[dict]:
    return [f for f in findings if word in f["title"]]


@pytest.mark.parametrize("section, key, line", [
    ("agent", "runtime", 'runtime = "familiar"'),
    ("memory", "wiki_auto_rebuild", "wiki_auto_rebuild = false"),
])
def test_doctor_names_a_setting_that_nothing_reads(instance_with, section, key, line):
    """Given a retired setting in stack.toml, doctor warns, also when its value is false.
    It names the release and the line to remove."""
    stack = instance_with(f"[{section}]\n{line}\n")
    before = stack.toml()

    ran = stack("doctor", "--json")

    [found] = _naming(ran.answer["findings"], key)
    assert found["level"] == "warn"
    assert "0.6" in found["detail"]
    assert f"[{section}]" in found["fix"] and key in found["fix"] and "stack.toml" in found["fix"]
    assert stack.toml() == before


def test_doctor_names_a_replaced_extension_and_keeps_its_folder(instance_with, tmp_path):
    """Given the extension `familiar`, doctor names the agent stacklet and
    the folder. The folder stays."""
    stack = instance_with(extensions=("extensions/familiar",))

    [found] = _naming(stack("doctor", "--json").answer["findings"], "familiar")

    folder = tmp_path / "extensions" / "familiar"
    assert found["level"] == "warn"
    assert "agent" in found["title"]
    assert str(folder) in found["fix"]
    assert (folder / "stacklet.toml").exists()


def test_doctor_names_each_copy_of_a_replaced_extension(instance_with, tmp_path):
    """Given a copy in two extension dirs, doctor names both folders.
    Discovery lists only the first."""
    stack = instance_with(extensions=("one/familiar", "two/familiar"))

    found = _naming(stack("doctor", "--json").answer["findings"], "familiar")

    assert [str(tmp_path / d / "familiar") in f["fix"] for d, f in zip(("one", "two"), found, strict=True)] \
        == [True, True]


@pytest.mark.parametrize("command", ["list", "status"])
def test_the_listing_says_what_replaces_the_extension(instance_with, tmp_path, command):
    """Given the extension `familiar` next to another one, the listing
    names the agent stacklet and the folder of `familiar` alone."""
    stack = instance_with(extensions=("extensions/familiar", "extensions/kettle"))

    assert stack(command, "--json").answer["replaced_extensions"] == [
        {"id": "familiar", "path": str(tmp_path / "extensions" / "familiar"), "by": "agent", "since": "0.6"}]
    [line] = [text for text in stack(command, "--pretty").out.splitlines() if "replaces" in text]
    assert "agent" in line and "familiar" in line


def test_an_instance_without_them_gets_no_new_line(instance_with):
    """Given `[agent]` with settings that are read and another extension,
    neither command says anything new."""
    stack = instance_with('[agent]\nname = "Stacky"\n', extensions=("extensions/kettle",))

    findings = stack("doctor", "--json").answer["findings"]
    assert _naming(findings, "runtime") == _naming(findings, "kettle") == []
    assert stack("list", "--json").answer["replaced_extensions"] == []
    assert "replaces" not in stack("list", "--pretty").out
