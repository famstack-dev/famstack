"""The instance's shared bucket, as the memory's commands read it.

    shared_bucket(config)        # "home" for `[core] shared_bucket = "home"`, else "family"

The shared bucket is the vault's folder everyone reads (`family/` by
default). Its setting is `[core] shared_bucket` in `stack.toml`, because
the archivist and the pages read it too. A command must not read it from
another section. It would get the default there, also on an instance that
has its own name for the bucket.
"""

from __future__ import annotations

__all__ = ["shared_bucket"]

# The framework's default (`stack.vault.DEFAULT_SHARED_BUCKET`), written again
# because a host command imports no domain module.
DEFAULT_SHARED_BUCKET = "family"


def shared_bucket(config) -> str:
    """The shared bucket `config` (the stack's config as a command gets it)
    names in `[core]`, else the default.

        shared_bucket({"stack": {"core": {"shared_bucket": "home"}}})   # 'home'
        shared_bucket(None)                                             # 'family'
    """
    core = ((config or {}).get("stack") or {}).get("core") or {}
    return core.get("shared_bucket") or DEFAULT_SHARED_BUCKET
