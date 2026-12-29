"""host_api_on_a_memory: the host API's checks, in front of a test's memory.

    api = load_host_api()
    with serving(host_api(memory, api, allow)) as port: ...   # answers the agent's client
    run_command(memory, ["memory", "find", "gift"])            # the admin's own `./stack`

The host API itself runs commands through the Mac's `./stack`, which would
reach whatever runs on this Mac. This side keeps the API's decision about
each line and runs the command on memory's test instance (`running_memory`).
`stacky_in_a_room` is the agent's side of the same wire.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import threading
from pathlib import Path

from stacklets.agent.bot.stack_api import EXIT_MARKER

__all__ = ["REPO_ROOT", "RUNTIME_KEY", "TOKEN", "host_api", "load_host_api", "run_command"]

REPO_ROOT = Path(__file__).resolve().parents[3]

# The key the runtime signs a room's people with, as `stack up agent` makes
# it. The host API checks each memory read against it.
RUNTIME_KEY = "runtime-audience-key-5c1e"
TOKEN = "agent-token-9b20"


def load_host_api():
    """The host API module, by its path because its name has a hyphen."""
    path = REPO_ROOT / "stacklets" / "core" / "famstack-api.py"
    loader = importlib.machinery.SourceFileLoader("famstack_api_for_the_room", str(path))
    spec = importlib.util.spec_from_file_location(loader.name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def host_api(memory, api, allow, run=None):
    """The host API's side of the client's wire, as a handler for `serving`.

    `allow` is what the API allows: the rows of the agent's command table
    for the memory's instance, as `_domain_allow` reads them. `run` takes the
    place of `run_command`, for a command whose service the test stands in for.

    It does what `handle_plaintext` does for the agent. The API's own
    `agent_command` turns the line into the command or a refusal. Then the
    command runs. The answer is its text, with a status line on failure.
    The token's own check is tested in `test_host_api_callers.py`.

    The commands run one at a time on the test's memory. The host's own
    `./stack` is not used, because it would reach what runs on this Mac.
    """
    run = run or run_command
    one_at_a_time = threading.Lock()

    def handle(conn) -> None:
        line = b""
        while not line.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            line += chunk
        command = line.decode().removeprefix(f"token {TOKEN} ")
        args, refusal = api.agent_command(command, allow, RUNTIME_KEY)
        if refusal:
            conn.sendall(refusal.encode())
            return
        with one_at_a_time:
            code, text = run(memory, args)
        if code:
            text = f"{text.rstrip(chr(10))}\n{EXIT_MARKER} {code}\n"
        conn.sendall(text.encode())
    return handle


def run_command(memory, args: list[str]) -> tuple[int, str]:
    """The exit code and the output of `./stack <args>` on the memory's instance.

    The CLI runs in a process of its own, as `handle_plaintext` runs it. Its
    `main()` reads the line once more and takes `--json` out, for example.
    The API's rules must hold for that reading.
    """
    done = subprocess.run(
        [sys.executable, "-m", "stack", *args], capture_output=True, text=True, timeout=60,
        cwd=str(REPO_ROOT),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "lib"),
             "STACK_DIR": str(memory.stack.instance_dir)})
    return done.returncode, done.stdout or done.stderr
