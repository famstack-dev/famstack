"""Secret storage with stacklet-scoped namespacing.

v1 implementation: TOML file at .stack/secrets.toml.
The interface does not depend on the file. Another store can
replace it without a change to the callers, for example the macOS Keychain.

Namespacing: secrets are prefixed with {stacklet_id}__ (e.g. photos__DB_PASSWORD).
Reading falls back from stacklet-specific to global (global__ADMIN_PASSWORD).
Writing always targets the stacklet namespace.

    store = TomlSecretStore(instance / ".stack" / "secrets.toml")
    store.ensure("photos", "DB_PASSWORD")   # generated once, kept after
    store.get("photos", "ADMIN_PASSWORD")   # finds global__ADMIN_PASSWORD

A file that cannot be read is never "no secrets". Every write reads the
whole file, changes one key and writes the whole file back. A broken file
read as empty would lose every other password, token and key of the
instance. Every read and write of such a file raises `SecretsUnreadable`
and leaves the file as it is. `./stack` prints its message, which names
the file and the parse error (`stack.cli.main`). A file that does not exist yet is the normal start
and reads as empty.

What people see of a secret is decided here too. `hide_secrets` replaces
the secrets of a rendered env, for `stack env` and the host API.
`hide_credentials` does it for the config files, for `stack config`.

A write never leaves a half-written file (`write_private`). The new
content goes to a temporary file in the same folder, with mode 0600. It
replaces the old file in one rename. A write stopped before the rename leaves the
old file as it was.
"""
from __future__ import annotations

import os
import re
import tempfile
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path

__all__ = ["HIDDEN", "SecretsUnreadable", "TomlSecretStore", "hide_credentials",
           "hide_secrets", "write_private"]

HIDDEN = "(hidden)"
"""What is shown in place of a secret."""

# A setting named like a secret, in any case: the code stacklet has
# `admin_password`. The mail accounts are one JSON value with their passwords.
_SECRET_SETTING = re.compile(r"PASSWORD|SECRET|TOKEN|KEY|^MAIL_ACCOUNTS_JSON$", re.IGNORECASE)


def hide_secrets(env: Mapping[str, str], stored: Iterable[str]) -> dict[str, str]:
    """`env` for people to read, with `HIDDEN` in place of each secret.

    A value is a secret when its setting is named like one, or when it is
    equal to one of the `stored` secrets. An empty value stays empty,
    because it tells the reader that the secret is not set.

        hide_secrets({"DB_PASSWORD": "x7", "LOGIN": "k9", "TZ": "UTC"}, ["k9"])
        # {"DB_PASSWORD": "(hidden)", "LOGIN": "(hidden)", "TZ": "UTC"}
    """
    secrets = set(stored)
    return {name: HIDDEN if value and (_SECRET_SETTING.search(name) or value in secrets) else value
            for name, value in env.items()}


# A secret of a stacklet in a template: `{memory__MEMORY_AGENT_TOKEN}`.
_OF_A_STACKLET = re.compile(r"\{([a-z0-9]+)__(\w+)\}")

# A key of `stack.toml` or `users.toml` named like a credential. Matched on
# the name, because a secret added there later is then hidden too.
_CREDENTIAL_KEY = re.compile(r"(key|password|passwd|secret|token)$", re.IGNORECASE)


def hide_credentials(value):
    """A parsed config file or a part of it, with `HIDDEN` in place of each
    credential. An empty one stays empty, as in `hide_secrets`."""
    if isinstance(value, dict):
        return {k: (HIDDEN if _CREDENTIAL_KEY.search(k) and v not in ("", None)
                    else hide_credentials(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [hide_credentials(v) for v in value]
    return value


def write_private(path: Path, text: str) -> None:
    """Replace the file at `path` with `text`, in one rename. Only its owner
    can read it afterwards, whatever mode the old file had.

    No other user can read a secret at any moment, because mkstemp creates
    the temporary file with mode 0600. It is in the same folder, because a rename
    must not cross a file system. A failure before the rename removes the
    temporary file and leaves the old one.
    """
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class SecretsUnreadable(Exception):
    """The secrets file exists and cannot be read; nothing was changed.

    Raised by every read and write of `TomlSecretStore` over such a
    file. Its message is the one people see:

        The stack's secrets file `/Users/homer/famstack/.stack/secrets.toml`
        cannot be read: Expected '=' after a key in a key/value pair (at
        line 4, column 1). Nothing was changed. Fix or restore the file,
        then run the command again.
    """

    def __init__(self, path: Path, error: Exception):
        self.path = path
        super().__init__(
            f"The stack's secrets file `{path}` cannot be read: {error}. "
            "Nothing was changed. Fix or restore the file, then run the command again.")


class TomlSecretStore:
    """File-based secret storage using .stack/secrets.toml.

    The file format is flat TOML: key = "value", one per line.
    No sections, no nesting — keeps it simple and diffable.
    """

    def __init__(self, path: Path):
        self._path = Path(path)

    @property
    def path(self) -> Path:
        """The secrets file this store reads and writes."""
        return self._path

    def _load(self) -> dict:
        """Every secret in the file; `{}` only when there is no file yet.

        Raises `SecretsUnreadable` when the file exists and does not open
        or parse. Never answer `{}` then: the caller's next `_save` would
        write only its own key over everything else.
        """
        if not self._path.exists():
            return {}
        try:
            with open(self._path, "rb") as f:
                return tomllib.load(f)
        except (tomllib.TOMLDecodeError, OSError) as error:
            raise SecretsUnreadable(self._path, error) from error

    def _save(self, secrets: dict) -> None:
        """Replace the file with `secrets` (`write_private`)."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# stack secrets — auto-generated, do not commit", ""]
        for k, v in sorted(secrets.items()):
            escaped = str(v).replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'{k} = "{escaped}"')
        write_private(self._path, "\n".join(lines) + "\n")

    def get(self, stacklet_id: str, name: str) -> str | None:
        """Read a secret. Checks stacklet-specific first, global fallback.

        This fallback means get("photos", "ADMIN_PASSWORD") finds
        global__ADMIN_PASSWORD without every stacklet needing its own copy.
        """
        secrets = self._load()
        return (secrets.get(f"{stacklet_id}__{name}")
                or secrets.get(f"global__{name}"))

    def set(self, stacklet_id: str, name: str, value: str) -> None:
        """Write a secret to the stacklet namespace."""
        secrets = self._load()
        secrets[f"{stacklet_id}__{name}"] = value
        self._save(secrets)

    def ensure(self, stacklet_id: str, name: str) -> str:
        """Generate a secret if missing. Idempotent — never overwrites.

        Uses cryptographically random tokens. Existing secrets survive
        across stack up runs — that's why passwords don't change.
        """
        existing = self.get(stacklet_id, name)
        if existing:
            return existing
        import secrets as _secrets
        value = _secrets.token_urlsafe(24)
        self.set(stacklet_id, name, value)
        return value

    def ensure_declared(self, stacklet_id: str, manifests: Mapping[str, Mapping]) -> None:
        """Make the secrets that the settings of `stacklet_id` need, those that are missing.

        They are its own (`[env] generate`), and each one that its templates
        name and another stacklet declares there:

            store.ensure_declared("agent", manifests)
            # agent__STACK_API_TOKEN, and memory__MEMORY_AGENT_TOKEN for "{memory__MEMORY_AGENT_TOKEN}"

        The two stacklets can start in any order. A container that starts
        before the secret exists would keep an empty value until its own next
        `up`. The other stacklet finds the secret and keeps it.
        """
        def declared(owner: str) -> list[str]:
            return manifests.get(owner, {}).get("env", {}).get("generate", [])

        for name in declared(stacklet_id):
            self.ensure(stacklet_id, name)
        for template in manifests[stacklet_id].get("env", {}).get("defaults", {}).values():
            for owner, name in _OF_A_STACKLET.findall(str(template)):
                if name in declared(owner):
                    self.ensure(owner, name)

    def clear(self, stacklet_id: str) -> None:
        """Remove all secrets for a stacklet. Global secrets are preserved.

        Called by destroy — a fresh 'stack up' generates new credentials
        that match the new database.
        """
        secrets = self._load()
        prefix = f"{stacklet_id}__"
        purged = {k: v for k, v in secrets.items() if not k.startswith(prefix)}
        if len(purged) < len(secrets):
            self._save(purged)

    def all(self) -> dict:
        """Return all secrets as a flat dict. Used for template rendering."""
        return self._load()
