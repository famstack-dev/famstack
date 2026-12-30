"""What a stacklet runs with: its environment, its addresses, its health checks.

    from stack import render

    render.env(stack, "photos")["URL"]        # "http://192.168.1.20:42010"
    render.home_url(stack)                    # "http://192.168.1.20:42000"
    variables = render.template_vars(stack)
    render.health_checks(stack, manifest, variables)

A manifest names variables in braces, such as `{data_dir}`. They fill its
`[env.defaults]`, its health checks and its proxy snippet. `variables.py`
collects them, with those of the AI from `ai_variables.py`. `addresses.py`
has the URLs and `health.py` the checks. `sign_in.py` has the variables of
single sign-on, and the clients that a provider registers.

Every function takes the `Stack` and reads its files at that moment. Nothing
is kept between two calls, because the admin can edit stack.toml at any time.
Two functions change something. `env` creates the secrets that a manifest
declares, and `store_oidc_client` stores what a provider issued.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from ..stacklet_code import render_env
from ..updater import Checkout
from .addresses import browser_url, home_url, own_template_vars, public_url, remote_pages
from .health import fill, health_checks
from .sign_in import oidc_clients, oidc_template_vars, store_oidc_client
from .variables import template_vars

__all__ = ["browser_url", "env", "fill", "health_checks", "home_url", "oidc_clients",
           "own_template_vars", "public_url", "remote_pages", "store_oidc_client", "template_vars"]


def env(stack, stacklet_id: str) -> dict:
    """The complete environment of a stacklet. `Stack.refresh_env` writes it
    for docker compose. Raises ValueError for an unknown stacklet.

    Creates the secrets of `[env] generate` that do not exist yet. They have
    to exist before the container starts, and every `stack up` comes here.
    """
    s = stack._find_stacklet(stacklet_id)
    if s is None:
        raise ValueError(f"Stacklet '{stacklet_id}' not found")
    manifest = s.get("manifest", {})
    declared = manifest.get("env", {})

    # Before the templates, which may name them ({docs__DB_PASSWORD}).
    generated = declared.get("generate", [])
    for key in generated:
        stack.secrets.ensure(stacklet_id, key)

    rendered = _filled_defaults(stack, s, declared.get("defaults", {}))

    # Compose needs the generated secrets as variables too, for example
    # ${DB_PASSWORD} in a health check.
    rendered.update({key: value for key in generated
                     if (value := stack.secrets.get(stacklet_id, key))})

    channel = manifest.get("upstream", {}).get("channel", "patch")
    rendered["WATCHTOWER_ENABLE"] = "true" if channel == "patch" else "false"
    # Every container keeps it as the label `stack.commit`. The commit that a
    # container was started from can then be compared with the one on disk.
    rendered["STACK_COMMIT"] = Checkout(stack.root).short_commit()
    # The LAN reaches the ports in port mode, only Caddy in domain mode.
    rendered["PORT_BIND_IP"] = "127.0.0.1" if stack._cfg("core", "domain") else "0.0.0.0"

    # A stacklet's env.py derives variables that a template cannot, such as
    # several service settings from one stack.toml list.
    env_module = Path(s["path"]) / "env.py"
    if env_module.exists():
        rendered = render_env(Path(s["path"]), env_module, stack.config, rendered)
    return rendered


def _filled_defaults(stack, stacklet: dict, defaults: dict) -> dict:
    """`[env.defaults]` with its templates filled. A variable that does not
    exist becomes empty, and a debug line names it, because a typo would
    otherwise fail silently."""
    sid = stacklet["id"]
    variables = defaultdict(str, template_vars(stack), stacklet_id=sid)
    variables.update(own_template_vars(stack, sid, stacklet.get("port", 0)))
    variables.update(oidc_template_vars(stack, stacklet))
    rendered = {}
    for key, template in defaults.items():
        if not isinstance(template, str):
            continue
        missing = [name for name in re.findall(r"\{(\w+)\}", template) if name not in variables]
        if missing:
            stack.output.debug(f"{sid}: unresolved template var(s) in {key}: {{{', '.join(missing)}}}")
        # A copy, because filling adds the missing names to a defaultdict.
        rendered[key] = template.format_map(variables.copy())
    return rendered
