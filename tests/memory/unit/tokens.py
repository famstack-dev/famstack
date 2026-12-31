"""The two tokens of memory's test instance, as a test that serves the API itself hands them over.

    serve(CardsAPI(vault=vault), tokens=TOKENS, host="127.0.0.1", port=0)
"""

from __future__ import annotations

from stacklets.memory.bearer import Tokens
from tests.memory.unit.instance import AGENT_TOKEN, TOKEN

__all__ = ["TOKENS"]

TOKENS = Tokens(write=TOKEN, agent=AGENT_TOKEN)
