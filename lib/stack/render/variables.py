"""The variables that a template of any stacklet can name, and their values."""

from __future__ import annotations

import json

from .. import manifests, users
from ..bot_declarations import runner_env
from .addresses import home_url, public_url
from .ai_variables import ai_vars


def template_vars(stack) -> dict:
    """Every variable a template can name, but those of `addresses.own_template_vars`.

    Every secret is one too, because a stacklet may need another's token
    (`{docs__API_TOKEN}`). A secret wins over a core, AI or messages value of
    its name. The addresses, people, mail and the bot runner's values win
    over a secret.
    """
    return {**_core_vars(stack), **ai_vars(stack),
            "messages_server_name": stack._cfg("messages", "server_name"),
            **stack.secrets.all(),
            **_stacklet_urls(stack), **_people_vars(stack), **_mail_vars(stack),
            **_runner_vars(stack)}


def _core_vars(stack) -> dict:
    """`[core]`: folders, language, time zone."""
    return {
        "data_dir":        str(stack.data),
        "extension_mount": str(manifests.extension_mount_source(stack)),
        "domain":          stack._cfg("core", "domain"),
        "language":        stack._cfg("core", "language", stack._cfg("ai", "language", "en")),
        "timezone":        stack._cfg("core", "timezone", "UTC"),
        # The shared bucket's folder in the memory vault, beside one folder
        # for each person. An instance can name it "office" or a surname.
        "shared_bucket":   stack._cfg("core", "shared_bucket", "family"),
    }


def _stacklet_urls(stack) -> dict:
    """`{<id>_url}` of each stacklet with a port, and `{<id>_<name>_url}` of
    each named port."""
    urls = {}
    for s in stack.discover():
        ports = {f"{s['id']}_{name}_url": port
                 for name, port in s.get("manifest", {}).get("ports", {}).items()}
        if s.get("port"):
            ports = {f"{s['id']}_url": s["port"], **ports}
        urls.update({name: public_url(stack, s["id"], port, s["subdomain"])
                     for name, port in ports.items()})
    return urls


def _people_vars(stack) -> dict:
    """The household's name, the stack's own admin account and the people."""
    everyone = users.load_users(stack.instance_dir)
    return {
        # For what the household reads ("The Simpsons"). What uses it needs a
        # fallback, because it is empty without a `stack_owner`.
        "family_display_name": users.family_display_name(stack._cfg("core", "stack_owner", "")),
        "admin_username":      users.TECH_ADMIN_USERNAME,
        "admin_email":         users.TECH_ADMIN_EMAIL,
        "admin_password":      users.get_admin_password(stack.secrets) or "",
        "home_url":            home_url(stack),
        "admin_user_ids":      users.user_ids_with_role(everyone, "admin"),
        # The bot runner joins them to a room for the parents.
        "parent_user_ids":     users.parent_user_ids(everyone),
        # Account or not: the bots have to recognise a person before any
        # filing names them.
        "family_names":        ",".join(u["name"] for u in everyone if u.get("name")),
    }


def _mail_vars(stack) -> dict:
    """`[mail]` for the mail bot. The accounts' passwords are in the secrets
    (`mail__<NAME>_IMAP_PASSWORD`), never in stack.toml."""
    mail = stack.config.get("mail", {})
    return {
        "mail_accounts_json": _mail_accounts_env(
            mail, lambda name: stack.secrets.get("mail", f"{name.upper()}_IMAP_PASSWORD")),
        "mail_poll_interval": str(mail.get("poll_interval", 120)),
        # Drops automated mail and marketing before it reaches the memory.
        "mail_filter_noise":  str(mail.get("filter_noise", True)).lower(),
    }


def _mail_accounts_env(mail_cfg: dict, secret_lookup) -> str:
    """`[[mail.accounts]]` as the JSON the mail bot polls from, or "" when
    there is none. `secret_lookup(name)` returns an account's password. An
    account without a `name` is skipped."""
    accounts = []
    for acc in mail_cfg.get("accounts", []) or []:
        name = str(acc.get("name", "")).strip()
        if not name:
            continue
        # Existing mail is read from this day on (YYYY-MM-DD). Without it,
        # the first poll reads the whole folder.
        since = str(acc.get("since", "")).strip()
        accounts.append({
            "name": name,
            "imap_host": acc.get("imap_host", ""),
            "imap_port": int(acc.get("imap_port", 993)),
            "imap_user": acc.get("imap_user", ""),
            "imap_password": secret_lookup(name) or "",
            "folder": acc.get("folder", "INBOX"),
            "room": acc.get("room", ""),
            "ssl": bool(acc.get("ssl", True)),
            **({"since": since} if since else {}),
        })
    return json.dumps(accounts) if accounts else ""


def agent_name(config: dict) -> str:
    """The agent's display name, `[agent] name` in stack.toml."""
    name = config.get("agent", {}).get("name")
    return "Stacky" if name is None else str(name)


def agent_handle(config: dict) -> str:
    """The agent's Matrix login, derived from its name: "Stacky" is `stacky-bot`.

    The bot runner makes the account under this name and the agent logs in
    with it. Everything that addresses the account takes it from here.
    """
    return agent_name(config).strip().lower().replace(" ", "-") + "-bot"


def _runner_vars(stack) -> dict:
    """The agent's name, login and home room, all from `[agent] name`, and
    what the bot runner needs of the instance (`runner_env.template_vars`)."""
    return runner_env.template_vars(
        stack.instance_dir, [stack.root / "stacklets", manifests.mounted_extension_dir(stack)],
        agent_name(stack.config), agent_handle(stack.config), stack.secrets.all())
