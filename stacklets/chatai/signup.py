"""Keep Open WebUI's signup closed: only an admin adds people.

ChatAI's port faces the whole home network in port mode, and with signup
open any device there can make its own account. The environment cannot close
an installed ChatAI, because Open WebUI's database wins over it. Open WebUI
reads `ENABLE_SIGNUP` only into a database that has no value yet. The setting
is therefore closed through the admin API, at each start.

    close("http://127.0.0.1:42050", email, password, step=ctx.step, warn=ctx.warn)

Only this one setting changes. No account is touched, also none that a
device made while signup was open.
"""

from __future__ import annotations

from collections.abc import Callable

from stack.http_json import JsonClient, Unreachable

SETTINGS = "/api/v1/auths/admin/config"

BY_HAND = ("Sign in to ChatAI as an admin and turn off "
           "Admin Panel > Settings > Authentication > New Sign Ups.")

Say = Callable[[str], None]


class NotClosed(Exception):
    """Open WebUI did not let the stack close signup. The text says why."""


def close(base_url: str, email: str, password: str, *, step: Say, warn: Say) -> None:
    """Close signup in the Open WebUI at `base_url`, as the admin `email`.

    Says one line through `step` when it was open. It says nothing when it
    was closed, because this runs at each start. A failure goes to `warn` with
    what to do by hand and is not raised, because ChatAI itself still works.
    """
    try:
        if _close(_signed_in(base_url, email, password)):
            step("ChatAI signup closed: only an admin adds people")
    except (NotClosed, Unreachable) as e:
        warn(f"ChatAI signup may be open to every device at home: {e}. {BY_HAND}")


def _signed_in(base_url: str, email: str, password: str) -> JsonClient:
    if not password:
        raise NotClosed("the stack has no admin password")
    answer = JsonClient(base_url).post("/api/v1/auths/signin", {"email": email, "password": password})
    token = answer.body.get("token")
    if not answer.ok or not token:
        raise NotClosed(f"the sign-in as {email} failed ({answer.detail})")
    return JsonClient(base_url, token=token)


def _close(admin: JsonClient) -> bool:
    """Turn signup off; False when it was off already.

    The write takes all of the admin settings, so what Open WebUI returned
    goes back with this one changed."""
    current = admin.get(SETTINGS)
    if not current.ok or "ENABLE_SIGNUP" not in current.body:
        raise NotClosed(f"the settings cannot be read ({current.detail})")
    if current.body["ENABLE_SIGNUP"] is False:
        return False
    written = admin.post(SETTINGS, {**current.body, "ENABLE_SIGNUP": False})
    if not written.ok:
        raise NotClosed(f"the settings cannot be written ({written.detail})")
    return True
