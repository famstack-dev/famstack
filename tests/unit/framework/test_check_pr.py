"""The pull request check as CI calls it, and the commit-msg hook.

A squash merge lands the PR title, so CI checks the title and the body and
only reports the commit subjects of the branch. The hook checks a local
commit with commit-lint and the shared title standard. These tests run both
as processes, the way CI and git do.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
GOOD_TITLE = "fix(core): answer the first message"
# Kept apart from the trailer, because a scan of a change for AI credit
# cannot tell a test case from a real credit line.
AI_CO_AUTHOR = "Claude <noreply@anthropic.com>"


def check_pr(*args, cwd=REPO_ROOT):
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "check-pr"), *args],
        capture_output=True, text=True, cwd=cwd,
    )


def commit_msg_hook(message: str, tmp_path: Path):
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text(message)
    return subprocess.run(
        ["sh", str(REPO_ROOT / "hooks" / "commit-msg"), str(path)],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )


@pytest.fixture
def branch_of(tmp_path):
    """A repository whose branch holds the given commit subjects."""
    def make(*subjects):
        repo = tmp_path / "repo"
        repo.mkdir()
        git = ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=T"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (repo / "base").write_text("base")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "chore: start"], check=True)
        subprocess.run([*git, "checkout", "-qb", "topic"], check=True)
        for i, subject in enumerate(subjects):
            (repo / f"f{i}").write_text(str(i))
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", subject], check=True)
        return repo
    return make


class TestAC1CommitsAreReportedNotEnforced:

    def test_wip_commits_under_a_good_title_pass_and_are_named(self, branch_of):
        repo = branch_of("wip", "fix typo")
        r = check_pr("--title", GOOD_TITLE, "--range", "main..HEAD", cwd=repo)
        assert r.returncode == 0, r.stderr
        assert "wip" in r.stdout + r.stderr
        assert "fix typo" in r.stdout + r.stderr

    def test_edge_one_commit_is_reported_and_the_title_is_checked(self, branch_of):
        repo = branch_of("wip")
        assert check_pr("--title", GOOD_TITLE, "--range", "main..HEAD", cwd=repo).returncode == 0
        bad = check_pr("--title", "wip", "--range", "main..HEAD", cwd=repo)
        assert bad.returncode == 1

    def test_edge_merge_fixup_and_revert_subjects_are_skipped(self, branch_of):
        repo = branch_of("fixup! fix(core): x", 'Revert "feat(core): y"')
        r = check_pr("--title", GOOD_TITLE, "--range", "main..HEAD", cwd=repo)
        assert r.returncode == 0
        assert "fixup!" not in r.stdout + r.stderr


class TestAC2BadTitlesFail:

    @pytest.mark.parametrize("title, why", [
        ("answer the first message", "type"),
        ("fix(core): the first message gets an answer", "verb"),
        ("fix(core): " + "answer the first message " * 4, "72"),
        ("fix(core): make famstack answer the first message", "famstack"),
    ])
    def test_the_step_fails_and_says_why(self, title, why):
        r = check_pr("--title", title)
        assert r.returncode == 1
        assert why in r.stdout + r.stderr

    def test_edge_an_empty_title_fails_with_a_clear_error(self):
        r = check_pr("--title", "")
        assert r.returncode == 1
        assert "Traceback" not in r.stderr
        assert "empty" in (r.stdout + r.stderr).lower()

    def test_edge_commit_lint_refuses_an_empty_title_too(self):
        r = subprocess.run([sys.executable, str(REPO_ROOT / "tools" / "commit-lint"), "--title", ""],
                           capture_output=True, text=True, cwd=REPO_ROOT)
        assert r.returncode == 1
        assert "Traceback" not in r.stderr


class TestAC3LongTitlesGetANote:

    def test_a_title_of_51_to_72_characters_passes_with_a_note(self):
        title = "fix(memory): show a file sent with an entry in the diary"
        assert 50 < len(title) <= 72
        r = check_pr("--title", title)
        assert r.returncode == 0, r.stderr
        assert "aim for 50" in r.stdout + r.stderr

    def test_edge_the_forge_suffix_is_not_counted(self):
        title = "fix(core): answer the first message of a new topic room (#123)"
        assert check_pr("--title", title).returncode == 0

    def test_edge_a_title_of_72_passes_and_73_fails(self):
        stem = GOOD_TITLE + " "
        assert check_pr("--title", stem + "x" * (72 - len(stem))).returncode == 0
        assert check_pr("--title", stem + "x" * (73 - len(stem))).returncode == 1


class TestAC4BodyRulesStillFail:

    def test_an_em_dash_in_the_body_fails(self):
        assert check_pr("--title", GOOD_TITLE, "--body", "one — two").returncode == 1

    def test_an_ai_credit_line_in_the_body_fails(self):
        body = f"Summary\n\nCo-Authored-By: {AI_CO_AUTHOR}"
        assert check_pr("--title", GOOD_TITLE, "--body", body).returncode == 1

    def test_a_person_as_co_author_in_the_body_passes(self):
        body = "Summary\n\nCo-authored-by: Marge <marge@example.com>"
        assert check_pr("--title", GOOD_TITLE, "--body", body).returncode == 0

    def test_a_clean_or_empty_body_passes(self):
        assert check_pr("--title", GOOD_TITLE, "--body", "## Summary\n- one").returncode == 0
        assert check_pr("--title", GOOD_TITLE, "--body", "").returncode == 0

    def test_edge_a_body_that_starts_with_a_dash_is_read_as_the_body(self):
        # CI passes the PR body as it is; a horizontal rule or a list can open it.
        for body in ("---\nnotes", "- one\n- two"):
            r = check_pr("--title", GOOD_TITLE, f"--body={body}")
            assert r.returncode == 0, r.stderr


class TestAC5TheHookRunsBothChecks:

    def test_a_good_message_passes(self, tmp_path):
        assert commit_msg_hook(GOOD_TITLE + "\n", tmp_path).returncode == 0

    def test_commit_lint_errors_fail(self, tmp_path):
        assert commit_msg_hook("fix(nowhere): answer the message\n", tmp_path).returncode == 1
        assert commit_msg_hook("fix(core): answer — the message\n", tmp_path).returncode == 1

    def test_a_shared_standard_error_fails(self, tmp_path):
        r = commit_msg_hook("fix(core): the message gets answered\n", tmp_path)
        assert r.returncode == 1

    def test_a_note_alone_does_not_fail(self, tmp_path):
        r = commit_msg_hook("fix(memory): show a file sent with an entry in the diary\n", tmp_path)
        assert r.returncode == 0
        assert "aim for 50" in r.stdout + r.stderr


class TestAC6To8TheStandardIsWrittenDown:

    def test_ac6_the_skill_copy_carries_the_checker(self):
        skill = REPO_ROOT / ".claude" / "skills" / "commit-messages"
        assert (skill / "SKILL.md").is_file()
        r = subprocess.run([sys.executable, str(skill / "commit_messages.py"), "selftest"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    @pytest.mark.parametrize("doc", ["docs/agent/dev.md", "AGENTS.md"])
    def test_ac7_the_docs_name_the_skill_as_the_title_standard(self, doc):
        text = (REPO_ROOT / doc).read_text()
        assert "commit-messages" in text
        assert "aim for 50" in text

    def test_ac7_dev_md_shows_the_three_title_pairs_and_keeps_its_own_parts(self):
        text = (REPO_ROOT / "docs/agent/dev.md").read_text()
        assert "fix(memory): show an entry's file as a diary row" in text
        assert "fix(archivist): start topic rooms in single mode" in text
        assert "fix(memory): name card sources by person and day" in text
        assert "`security`" in text and "Upgrade:" in text

    def test_ac8_contributing_has_a_section_for_outside_contributors(self):
        text = (REPO_ROOT / "CONTRIBUTING.md").read_text()
        assert "## Contributing from outside" in text
        assert "squash-merges" in text and "fork" in text.lower()
