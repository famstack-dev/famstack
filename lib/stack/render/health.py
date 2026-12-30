"""The health checks of a manifest, with their templates filled."""

from __future__ import annotations

import os
from collections import defaultdict


def fill(template: str, variables: dict) -> str:
    """`template` with `variables` filled in and unknown ones empty. A text
    that is no valid template comes back as it is."""
    try:
        return template.format_map(defaultdict(str, variables))
    except Exception:
        return template


def health_checks(stack, manifest: dict, variables: dict) -> list[dict]:
    """The health checks of a manifest, each with url, name, hint and headers.

    A manifest has one of three forms:

        [health]
        url = "..."                          # one, or urls = ["...", "..."]
        timeout = 60                         # seconds, optional

        [[health.checks]]
        url = "..."
        name = "..."
        hint = "..."
        skip_when_env = "STACK_AI_NO_VOICE"  # drop when that var is "1"
        skip_when_off = "speech"             # drop when [<id>] speech = false
        skip_when_set = "whisper_model"      # drop when [<id>] whisper_model is set
        remote = true                        # also runs when served remotely
        [health.checks.headers]
        Authorization = "Bearer {api_key}"

    A check whose URL cannot be filled keeps its hint and has no URL. The
    three `skip_when_*` keys drop a check of a part that was left out on
    purpose. Waiting for that part would take the check's whole timeout and
    then report as broken what was never meant to run.
    """
    health = manifest.get("health", {})
    if health.get("checks"):
        own = stack.config.get(manifest.get("id", ""), {})
        checks = [_check(c, variables) for c in health["checks"] if not _skipped(c, own)]
        return [c for c in checks if c["url"] or c["hint"]]

    urls = health.get("urls") or [health.get("url", "")]
    timeout = {"timeout": health["timeout"]} if health.get("timeout") else {}
    return [{"url": url, "name": "", "hint": "", "headers": {}, **timeout}
            for u in urls if (url := _filled_url(u, variables))]


def _skipped(check: dict, own: dict) -> bool:
    """Whether a `skip_when_*` key drops the check. `own` is the stacklet's
    section of stack.toml. Only the boolean `false` is off there, and only a
    key that holds a value is set."""
    var, off, is_set = (check.get(f"skip_when_{when}") for when in ("env", "off", "set"))
    return bool((var and os.environ.get(var) == "1")
                or (off and own.get(off, True) is False)
                or (is_set and own.get(is_set)))


def _check(check: dict, variables: dict) -> dict:
    """One `[[health.checks]]` entry, filled. A header that could not be
    filled is left out, and so are all of them without a URL."""
    url = _filled_url(check.get("url", ""), variables)
    headers = {k: fill(v, variables) for k, v in check.get("headers", {}).items()} if url else {}
    return {"url": url, "name": check.get("name", ""), "hint": fill(check.get("hint", ""), variables),
            "headers": {k: v for k, v in headers.items() if v and not v.startswith("Bearer {")},
            "remote": bool(check.get("remote"))}


def _filled_url(template: str, variables: dict) -> str:
    """The URL, or "" when it could not be filled."""
    url = fill(template, variables)
    return "" if url.startswith("{") else url
