"""A page changes a card: the door's rules (`door.py`) and its routes (`routes.py`).

    from memory_ui import editing

    editing.routes(app, reads=_reads)   # PATCH /card/<id>, POST /card/<id>/items
"""

from memory_ui.editing.routes import routes

__all__ = ["routes"]
