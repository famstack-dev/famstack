"""Foreign-repository warning and consent prompt for `stack extensions`.

Used by `stack.cli.extensions` (`add`) and `stack.extensions.update_cli`
(`update`). Kept separate from `update_cli` so `add` does not depend on update
orchestration, and separate from `repo.py` so git/archive code stays free of terminal output.
"""

from __future__ import annotations

import sys

from ..prompt import BOLD, ORANGE, RESET, confirm

NEEDS_YES = "Pass --yes to confirm (non-interactive)"


def print_foreign_warning(product: str, repo, offer) -> None:
    """Print origin, commit and runnable components for an unreviewed repo."""
    brings = repo.brings(offer)
    commands = f"stack {offer.id} {', '.join(brings.commands)}" if brings.commands else ""
    runs_list = [
        (label, value)
        for label, value in (
            ("containers", ", ".join(brings.containers)),
            ("host hooks", ", ".join(brings.hooks)),
            ("migrations", ", ".join(brings.migrations)),
            ("CLI plugin", commands),
            ("bot", ", ".join(brings.bots)),
        )
        if value
    ] or [("only files", "no containers, hooks, commands or bot")]

    print(
        f"\n  {ORANGE}!{RESET} {BOLD}{offer.id} is not from the {product} catalog.{RESET} "
        f"Nobody at {product}\n    has reviewed this code.\n"
    )
    print(f"    {'Source':<9}{repo.url}")
    print(f"    {'Commit':<9}{repo.short}  {repo.date}  \"{repo.subject}\"")
    for number, (label, value) in enumerate(runs_list):
        print(f"    {'Brings' if number == 0 else '':<9}{label:<13}{value}")
    print(
        "\n    Its hooks and CLI plugin run on this Mac as you, with access to\n"
        "    the stack's secrets. Install only code you trust.\n"
    )


def foreign_consent(stck, repo, offer, question: str, yes: bool) -> bool | None:
    """Show the foreign warning and ask `question` (default no).

    Returns True to proceed, False when declined, or None when non-interactive
    without `--yes`. `--yes` skips only the question, never the warning.
    """
    print_foreign_warning(stck.product_name(), repo, offer)
    if yes:
        return True
    if not sys.stdin.isatty():
        return None
    return confirm(question, default=False)
