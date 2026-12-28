"""What `stack doctor` says about the settings an admin wrote.

It reads `stack.toml` and `users.toml` through the Stack and hands the facts
to the rules in the package's `__init__.py`, which read no file themselves.
The checks of containers, code and releases are not here.

    settings_findings(stck)    # [Finding(level="warn", title="no admin is configured", ...)]
"""

from __future__ import annotations

import contextlib
import io

from . import ERROR, Finding, check_admins, check_ai_key, check_language, check_speech
from ..profile import SPEECH_KEY, profile_of
from ..users import load_users


def settings_findings(stck) -> list:
    """Doctor's findings on the language, the admins, speech and the AI's key."""
    return (_language_findings(stck) + _admin_findings(stck)
            + _speech_findings(stck) + _ai_key_findings(stck))


def _language_findings(stck) -> list:
    """Doctor's word on the stack's language and the AI's, as findings."""
    found = check_language(stck._cfg("core", "language", ""),
                           stck._cfg("ai", "language", ""))
    return [found] if found else []


def _admin_findings(stck) -> list:
    """Doctor's word on whether anyone in users.toml is an admin, as findings."""
    found = check_admins(load_users(stck.instance_dir))
    return [found] if found else []


def _speech_findings(stck) -> list:
    """Doctor's word on speech for this Mac's memory profile, as findings.

    A `[core] profile` that names no profile is an error here too, because
    the AI's start refuses it."""
    config = stck.config
    try:
        profile = profile_of(config)
    except ValueError as e:
        return [Finding(level=ERROR, title="unknown memory profile",
                        detail=str(e), fix='set profile = "small", "medium" or '
                        '"large" under [core] in stack.toml, or remove the line')]
    found = check_speech(profile.speech_at_install, stck._is_set_up("ai"),
                         config.get("ai", {}).get(SPEECH_KEY))
    return [found] if found else []


def _ai_key_findings(stck) -> list:
    """Doctor's word on the key of famstack's oMLX, as findings.

    The AI stacklet owns the key's file, so doctor asks it through its
    command, `stack ai key show`, which answers without the key. What that
    command prints for a person is not doctor's output."""
    if stck._cfg("ai", "provider", "") != "managed":
        return []
    with contextlib.redirect_stdout(io.StringIO()):
        shown = stck.run_cli_command("ai", "key", ["show"]) or {}
    return check_ai_key(shown)
