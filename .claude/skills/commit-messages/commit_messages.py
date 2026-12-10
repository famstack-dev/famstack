# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
commit_messages.py: check an issue, PR or commit title, or a whole commit message, against the title standard.

    uv run commit_messages.py title "feat(forge): resolve forge and account from a repo's remote" [--project NAME]
    uv run commit_messages.py message .git/COMMIT_EDITMSG [--project NAME]   # also works as a commit-msg hook
    uv run commit_messages.py selftest

The standard is `type(scope): <verb> <what> [<where/when>]`: imperative, lowercase, no period, about 50 characters,
72 at most, and never the project's name. ERROR lines break the standard (exit 1); NOTE lines are hints (exit 0).
Without --project the names come from the git checkout: its folder name and the remote's repository name.
Merge, revert, fixup! and squash! subjects are skipped: git writes them.
"""

import re
import subprocess
import sys
from pathlib import Path

# `security` is a changelog section of its own in projects that publish release notes.
TYPES = "feat|fix|security|refactor|perf|docs|test|build|ci|chore|revert|style"
# The forge appends " (#N)" when it squashes a PR; the author cannot shorten it, so it does not count.
PR_SUFFIX_RE = re.compile(r" \(#\d+\)$")
TITLE_RE = re.compile(rf"^(?P<type>{TYPES})(?:\((?P<scope>[a-z0-9][a-z0-9/_.-]*)\))?!?: (?P<summary>.+)$")
NOT_A_VERB = {"a", "an", "the", "this", "it", "we", "now", "new", "all", "each", "every", "when", "if"}
# Imperatives that end in "s" and are not a third-person form.
S_VERBS = {"access", "address", "bypass", "discuss", "express", "pass", "process", "press", "guess", "focus",
           "bless", "dismiss", "compress", "redress", "progress", "harness", "canvas", "alias", "bias"}
# Imperatives that end in "ing" or "ed" and are not a past or -ing form.
ING_VERBS = {"bring", "string", "ping", "embed", "feed", "seed", "speed", "proceed", "succeed", "exceed", "shred"}
SKIP_RE = re.compile(r"^(Merge |Revert \"|fixup! |squash! |amend! )")
TRAILER_RE = re.compile(r"^[A-Za-z-]+: \S")


def project_names(cwd: Path = Path(".")) -> list[str]:
    """The checkout's folder name and its origin's repository name, lowercased; empty outside git."""
    def git(*args: str) -> str:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    names = set()
    if top := git("rev-parse", "--show-toplevel"):
        names.add(Path(top).name.lower())
    if url := git("remote", "get-url", "origin"):
        names.add(re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1].split(":")[-1]).lower())
    return sorted(n for n in names if n)


def check_title(title: str, projects: list[str]) -> list[str]:
    """Findings for one title line: 'ERROR …' breaks the standard, 'NOTE …' is a hint. Empty means it is fine."""
    if SKIP_RE.match(title):
        return []
    m = TITLE_RE.match(title)
    if not m:
        return [f"ERROR not 'type(scope): summary' with type {TYPES.replace('|', ', ')}: {title!r}"]
    out, summary, scope = [], m["summary"], m["scope"] or ""
    words = summary.split()
    first = words[0].lower().strip(",:")
    length = len(PR_SUFFIX_RE.sub("", title))
    if length > 72:
        out.append(f"ERROR {length} characters, 72 at most")
    elif length > 50:
        out.append(f"NOTE {length} characters; aim for 50")
    if summary[0].isupper() and not words[0].isupper():
        out.append("ERROR the summary starts lowercase")
    if summary.rstrip().endswith("."):
        out.append("ERROR no period at the end")
    if first in NOT_A_VERB:
        out.append(f"ERROR starts with {words[0]!r}: start with a verb (\"If applied, this commit will …\")")
    elif re.search(r"(ed|ing)$", first) and len(first) > 4 and first not in ING_VERBS:
        out.append(f"NOTE {words[0]!r} looks like a past or -ing form; use the imperative (add, not added/adding)")
    elif first.endswith("s") and not first.endswith("ss") and first not in S_VERBS:
        out.append(f"NOTE {words[0]!r} looks like a third-person form; use the imperative (add, not adds)")
    if scope and first == scope:
        out.append(f"NOTE the summary starts with the scope {scope!r}; say the verb instead")
    low = f" {summary.lower()} "
    for name in projects:
        if re.search(rf"\b{re.escape(name)}\b", low):
            out.append(f"ERROR names the project {name!r}: it is implied")
    return out


def check_message(text: str, projects: list[str]) -> list[str]:
    """Findings for a whole commit message: its title, the blank second line, body lines of 72 at most."""
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["ERROR empty message"]
    out = check_title(lines[0], projects)
    if SKIP_RE.match(lines[0]):
        return out
    if len(lines) > 1 and lines[1].strip():
        out.append("ERROR the second line must be blank")
    for n, ln in enumerate(lines[2:], start=3):
        if len(ln) > 72 and not (TRAILER_RE.match(ln) or "://" in ln or ln.startswith(("    ", "\t", "|"))):
            out.append(f"NOTE line {n} has {len(ln)} characters; wrap the body at 72")
    return out


def report(findings: list[str]) -> int:
    for f in findings:
        print(f)
    return 1 if any(f.startswith("ERROR") for f in findings) else 0


def selftest() -> None:
    """Prove the title and message checks on good and bad examples (no git, no network)."""
    p = ["demo"]
    ok = ["feat(results): add M4 Max results for Llama 3.1 8B",
          "fix(bench): count streamed output tokens",
          "test(bench): expect an empty reply to count zero tokens (red)",
          "feat(results): print the README bar charts from results",
          "feat(api)!: drop the v1 routes",
          "security(core): refuse a login without a second factor",
          "fix(bench): name the model in each result file" + f" (#{46})",
          "Merge branch 'main' into results"]
    for t in ok:
        assert not [f for f in check_title(t, p) if f.startswith("ERROR")], (t, check_title(t, p))
    bad = {"feat(results): demo prints the bar charts": "names the project",
           "feat(config): the config view shows each model": "start with a verb",
           "Feat: add a thing": "not 'type(scope)",
           "results: my hardware": "not 'type(scope)",
           "feat(x): add a thing.": "no period",
           "feat(x): Add a thing": "starts lowercase",
           "feat(results): a long title that adds the results of one more machine to the table": "72"}
    for t, want in bad.items():
        assert any(want in f and f.startswith("ERROR") for f in check_title(t, p)), (t, check_title(t, p))
    assert any("third-person" in f for f in check_title("feat(x): adds a thing", p))
    assert any("past" in f for f in check_title("feat(x): added a thing", p))
    assert not any("third-person" in f for f in check_title("feat(x): process a thing", p))
    assert not any("past" in f for f in check_title("docs(x): bring a table up to date", p))
    assert any("starts with the scope" in f for f in check_title("feat(config): config the view", p))
    msg = "fix(x): retry a merge\nbody\n"
    assert any("second line" in f for f in check_message(msg, p))
    long_body = "fix(x): retry a merge\n\n" + "word " * 20 + "\n\nCo-Authored-By: " + "x" * 80 + "\n"
    found = check_message(long_body, p)
    assert any("line 3" in f for f in found) and not any("line 5" in f for f in found), found
    assert check_message("# only a comment\n", p) == ["ERROR empty message"]
    print("selftest passed")


def main(argv: list[str]) -> int:
    if argv == ["selftest"]:
        selftest()
        return 0
    projects = None
    if "--project" in argv:
        i = argv.index("--project")
        projects = [n.lower() for n in argv[i + 1].split(",")]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) != 2 or argv[0] not in ("title", "message"):
        print(__doc__)
        return 2
    projects = projects if projects is not None else project_names()
    if argv[0] == "title":
        return report(check_title(argv[1], projects))
    return report(check_message(Path(argv[1]).read_text(encoding="utf-8"), projects))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
