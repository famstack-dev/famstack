"""Render the memory curator's settings from `[memory]` in stack.toml.

Core does not carry these two values because only the memory curator
reads them. The stacklet derives them here instead.
Values reach the container as strings, which is why a TOML boolean or
integer goes through `str`.
"""

from __future__ import annotations


DEFAULTS = {
    "WIKI_REBUILD_QUIET_SECS": ("wiki_rebuild_quiet_secs", "180"),
    "WIKI_NIGHTLY": ("wiki_nightly", "03:30"),
}


def render(config: dict, env: dict) -> dict:
    section = config.get("memory", {})
    rendered = dict(env)
    for name, (key, default) in DEFAULTS.items():
        value = section.get(key)
        rendered[name] = default if value is None else str(value)
    return rendered
