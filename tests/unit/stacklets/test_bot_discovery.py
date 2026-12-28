"""Discovery picks up multiple bots per stacklet via *.bot.toml siblings.

Core ships stacker-bot (`bot.toml`) and mail-bot (`mail.bot.toml`) from one
`bot/` dir. `declaration_files` finds both.
"""

from __future__ import annotations

from stack.bot_declarations import declaration_files


def test_primary_and_extra_declarations(tmp_path):
    d = tmp_path / "bot"
    d.mkdir()
    (d / "bot.toml").write_text("id = 'stacker-bot'")
    (d / "mail.bot.toml").write_text("id = 'mail-bot'")
    names = [f.name for f in declaration_files(d)]
    assert names == ["bot.toml", "mail.bot.toml"]  # primary first


def test_primary_not_double_counted(tmp_path):
    d = tmp_path / "bot"
    d.mkdir()
    (d / "bot.toml").write_text("id = 'a-bot'")
    # bot.toml must not also match the *.bot.toml glob.
    assert [f.name for f in declaration_files(d)] == ["bot.toml"]


def test_extra_only(tmp_path):
    d = tmp_path / "bot"
    d.mkdir()
    (d / "mail.bot.toml").write_text("id = 'mail-bot'")
    assert [f.name for f in declaration_files(d)] == ["mail.bot.toml"]


def test_missing_dir_is_empty(tmp_path):
    assert declaration_files(tmp_path / "nope") == []
