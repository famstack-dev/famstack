"""The agent's clients of the memory's HTTP API, one module for each part of it.

    from .memory_clients.cards_api import CardsAPI
    from .memory_clients.lists_client import ListsClient

| Module | What it asks |
|---|---|
| `cards_api.py` | the cards, as the people of one room may read them |
| `lists_client.py` | the changes of the family's lists, by the turn's person |

The memory is another stacklet. The agent sends it requests and imports none of its code.
"""
