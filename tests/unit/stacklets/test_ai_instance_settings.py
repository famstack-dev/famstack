"""The AI setup reads `[ai]` from the instance, not from the code checkout.

An instance can live outside the checkout (`STACK_DIR`). Its `stack.toml`
names the AI server the admin configured, and a checkout may hold a
different `stack.toml` of its own. The install hook of the ai stacklet and
the `stack ai models` command must ask the instance's server.
"""

from __future__ import annotations

from pathlib import Path

from stack import Stack, render
from stack.hooks import HookResolver, build_hook_ctx
from stack.output import CollectorOutput

from tests.unit.stacklets.omlx_stand_in import KEY, OMLX

REPO_ROOT = Path(__file__).resolve().parents[3]
DEAD = "http://127.0.0.1:9/v1"


def _split_instance(tmp_path, server) -> Stack:
    """A checkout whose `stack.toml` names a dead server, and an instance
    outside it whose `stack.toml` names `server`."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "stacklets").symlink_to(REPO_ROOT / "stacklets")
    (checkout / "stack.toml").write_text(
        f'[ai]\nprovider = "remote"\nopenai_url = "{DEAD}"\n')
    instance = tmp_path / "instance"
    (instance / ".stack").mkdir(parents=True)
    url = server.url_for("/").rstrip("/")
    (instance / "stack.toml").write_text(
        f'[core]\ndata_dir = "{tmp_path / "data"}"\n\n'
        f'[ai]\nprovider = "remote"\ndefault = "some-model"\n'
        f'openai_url = "{url}/v1"\nopenai_key = "{KEY}"\n')
    return Stack(checkout, tmp_path / "data", instance_dir=instance,
                 output=CollectorOutput())


def test_the_install_hook_asks_the_instances_ai_server(tmp_path, httpserver):
    OMLX(httpserver)
    stack = _split_instance(tmp_path, httpserver)
    ctx = build_hook_ctx("ai", env=render.env(stack, "ai"), step_fn=stack.output.step, stack=stack)

    HookResolver(REPO_ROOT / "stacklets" / "ai").run("on_install_success", ctx)

    assert httpserver.log, "the instance's AI server was never asked"


def test_stack_ai_models_lists_the_instances_models(tmp_path, httpserver):
    OMLX(httpserver, downloaded=["some-model"])
    stack = _split_instance(tmp_path, httpserver)

    result = stack.run_cli_command("ai", "models")

    assert "error" not in result, result
