"""Runs after the health check on every 'stack up chatai'.

Closes Open WebUI's signup when it is open. See signup.py.
"""

from stack.own_service import own_service_url

from ..signup import close


def run(ctx):
    from stack.users import TECH_ADMIN_EMAIL

    close(own_service_url(42050), TECH_ADMIN_EMAIL, ctx.secret("ADMIN_PASSWORD") or "",
          step=ctx.step, warn=ctx.warn)
