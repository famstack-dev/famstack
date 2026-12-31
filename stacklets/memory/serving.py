"""The memory's HTTP API, put together from its parts and served.

    server = serve_memory(vault.store, write_token=token, agent_token=agent_token,
                          sync=vault.sync_now, on_push=wake)

| Part | What it answers |
|---|---|
| `cards_api.CardsAPI` | the reads of the cards |
| `card_edit.CardEditor` | the changes of one card |
| `cards.StoreAPI` | the card store: commits, the sync, a card's history |
| `lists.routes.ListsAPI` | the family's lists |

Each part knows only the card store. This module is the one place that knows them all.
The curator calls it. Memory's test instance calls it too, because a test must ask the API that ships.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .bearer import Tokens
from .card_edit import CardEditor
from .cards import CardStore, StoreAPI
from .cards_api import CardsAPI
from .http_server import PORT, CuratorServer, serve
from .lists import Lists
from .lists.routes import ListsAPI

__all__ = ["serve_memory"]


def serve_memory(store: CardStore, *, write_token: str, agent_token: str,
                 shared_bucket: str = "family", language: str = "en",
                 media: Path | None = None, fonts: Path | None = None,
                 sync: Callable | None = None, on_push: Callable[[], None] | None = None,
                 unmigrated: Callable[[], list[str]] = list,
                 host: str = "0.0.0.0", port: int = PORT) -> CuratorServer:
    """Serve the memory in `store` on `host:port` in a background thread, and return the server.

    - `write_token` opens every route. `agent_token` opens the lists and the reads of cards,
      for the people a request names. An empty token opens nothing (`bearer.Tokens`).
    - `sync` brings the clone up to Forgejo, the store's own way by default.
    - `on_push` is called when Forgejo says that something was pushed.
    - `unmigrated` names the migrations the memory waits for. The agent's
      requests to the lists wait too. Its reads of cards do not, because its prompt needs them.

    Raises `OSError` when the port is taken.
    """
    tokens = Tokens(write=write_token, agent=agent_token)
    return serve(
        CardsAPI(vault=store.repo, fonts=fonts, media=media, shared_bucket=shared_bucket, language=language),
        tokens=tokens, host=host, port=port, on_push=on_push,
        editor=CardEditor(store=store, token=write_token, shared_bucket=shared_bucket, language=language),
        store_api=StoreAPI(store, token=write_token, sync=sync),
        lists_api=ListsAPI(Lists(store, shared_bucket=shared_bucket, sync=sync),
                           tokens=tokens, unmigrated=unmigrated))
