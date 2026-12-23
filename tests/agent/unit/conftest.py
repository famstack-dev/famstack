"""The agent's unit tests: the unit lane's rules, the Matrix harness, nanobot's runtime folder.

The lane's rules (`tests.lanes.unit`) apply here as to the rest of the unit
lane. The fixtures of `matrix_harness` run the adapter against local
stand-ins. These are Synapse, the AI server, the speech server and the
cards API.

The adapter imports `brief` and `join_greeting` by their bare names from
nanobot's `runtime/` folder. The agent's container has that folder on its
`PYTHONPATH`. This conftest puts that folder on `sys.path` for the same
reason, as `tests/unit/stacklets/conftest.py` does for nanobot's tests.
"""

import importlib
import sys
from pathlib import Path

import pytest
import stack.ai.models

from tests.lanes.unit import (  # noqa: F401
    diary_back_in_english, httpserver_listen_address, pytest_runtest_call,
    pytest_runtest_setup, pytest_runtest_teardown, stacklet_packages_as_they_were)

_RUNTIME = Path(__file__).resolve().parents[3] / "stacklets" / "agent" / "runtime"
if str(_RUNTIME) not in sys.path:
    sys.path.insert(0, str(_RUNTIME))

from .matrix_harness import (  # noqa: E402,F401
    bot, cards, homeserver, model_server, speech_server, vault)
from .paths import MODEL  # noqa: E402


@pytest.fixture(autouse=True)
def model_named(monkeypatch):
    """The model `[ai] default` names, as the stack hands it to the agent.

    `stack.ai.models` reads its environment once, when it is imported.
    Another test of the same process may have imported it first. Therefore
    the fixture reads it again with the model set. Afterwards it reads it
    again with the environment as the test found it.
    """
    monkeypatch.setenv("AI_DEFAULT_MODEL", MODEL)
    monkeypatch.setenv("AI_MODELS_JSON", "{}")
    importlib.reload(stack.ai.models)
    yield
    monkeypatch.undo()
    importlib.reload(stack.ai.models)
