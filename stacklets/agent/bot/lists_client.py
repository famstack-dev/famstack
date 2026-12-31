"""The agent's ticks on the family's lists: requests to the memory's lists API.

    lists = ListsClient.from_env()
    answer = await lists.change({"action": "tick", "list": "groceries", "items": ["Milk"]},
                                person="homer", audience=("homer", "marge"))
    answer["changes"]        # [{"item": "Milk", "was": "open", "now": "ticked", ...}]

`ListsClient` implements `familiar.Lists` over the curator's `POST /lists/changes`
(`stacklets/memory/lists/routes.py`). The agent's own token opens only the lists routes.
The person and the audience go into the request's headers, from the turn. The model's fields
never name either of them.

A request goes to the memory directly, as the cards do (`cards_api`). The other
list commands still go through the host API.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence

from stack.memory import CURATOR_URL, CuratorDown, MemoryAPI, Refused

__all__ = ["ListsClient"]

# The refusals that a better call repairs. Any other one is a fault of the stack.
_FOR_THE_MODEL = ("no_list", "bad_request", "changed")


class ListsClient:
    """The lists API at `url`, asked with the agent's lists `token`."""

    def __init__(self, url: str, *, token: str):
        self._api = MemoryAPI(url, token=token, where="the memory's curator (`stack up memory`)")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> ListsClient:
        """The API at `MEMORY_API_URL`, else on the stack network, with `LISTS_AGENT_TOKEN`."""
        return cls(environ.get("MEMORY_API_URL") or CURATOR_URL, token=environ.get("LISTS_AGENT_TOKEN", ""))

    async def change(self, request: Mapping[str, object], *, person: str, audience: Sequence[str]) -> dict:
        """The API's answer, or `{"refused": <its sentence>}` when another call can work.

        Raises `OSError` for every other refusal, and when nobody answers.
        """
        try:
            return await asyncio.to_thread(self._api.change_list, request, by=person, audience=audience)
        except Refused as e:
            if e.reason in _FOR_THE_MODEL:
                return {"refused": str(e)}
            raise OSError(f"the lists API refused the agent ({e.status} {e.reason}): {e}") from e
        except CuratorDown as e:
            raise OSError(str(e)) from e
