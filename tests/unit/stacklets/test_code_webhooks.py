"""Forgejo may call the memory curator.

The code stacklet names the one host that Forgejo's webhooks may reach, and
the memory stacklet names the address its webhook goes to. This
test keeps the two in step, because neither imports the other. If they
differ, Forgejo drops each notice of a push. The curator then learns of a
push only at its next poll.

What Forgejo does with the list is in
`tests/integration/test_code_signup_closed.py`.
"""

from __future__ import annotations

from urllib.parse import urlparse

from stacklets.memory.lib import CURATOR_PUSH_URL
from tests.springfield import make_stack, write_instance


def test_forgejos_webhooks_may_reach_the_curator_and_only_it(tmp_path):
    env = make_stack(write_instance(tmp_path)).env("code")

    assert env["FORGEJO__webhook__ALLOWED_HOST_LIST"] == urlparse(CURATOR_PUSH_URL).hostname
