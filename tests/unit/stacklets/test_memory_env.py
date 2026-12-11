"""The memory stacklet's wiki settings, as its rendered environment carries them."""

import shutil
from pathlib import Path

from stack import Stack


REPO = Path(__file__).resolve().parents[3]


def _memory_env(tmp_path, memory_section=""):
    (tmp_path / "stacklets").mkdir()
    shutil.copytree(REPO / "stacklets" / "memory", tmp_path / "stacklets" / "memory")
    (tmp_path / ".stack").mkdir()
    (tmp_path / ".stack" / "secrets.toml").write_text("")
    (tmp_path / "users.toml").write_text("")
    (tmp_path / "stack.toml").write_text(f"""
[core]
data_dir = "{tmp_path / 'data'}"
timezone = "UTC"
language = "en"
{memory_section}
""")
    return Stack(root=tmp_path, data=tmp_path / "data").env("memory")


def test_unset_wiki_settings_render_their_defaults(tmp_path):
    env = _memory_env(tmp_path)

    assert env["WIKI_AUTO_REBUILD"] == "true"
    assert env["WIKI_REBUILD_QUIET_SECS"] == "180"
    assert env["WIKI_NIGHTLY"] == "03:30"


def test_configured_wiki_settings_render_as_strings(tmp_path):
    env = _memory_env(tmp_path, """
[memory]
wiki_auto_rebuild = false
wiki_rebuild_quiet_secs = 60
wiki_nightly = ""
""")

    assert env["WIKI_AUTO_REBUILD"] == "false"
    assert env["WIKI_REBUILD_QUIET_SECS"] == "60"
    assert env["WIKI_NIGHTLY"] == ""
