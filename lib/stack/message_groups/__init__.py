"""Message groups: what one person sends in one go, and the parts that hold such a group until it is filed.

    from stack.message_groups import group_messages, is_close_marker
    from stack.message_groups.collector import GroupCollector
    from stack.message_groups.held import HeldMessage

What is in the package?
    | Module         | What it holds                                              |
    |----------------|------------------------------------------------------------|
    | `grouping`     | the rule: which messages form one group (`group_messages`)  |
    | `held`         | `HeldMessage`, the record of one message that waits         |
    | `collector`    | `GroupCollector`: holds a room's messages, files each group |
    | `store`        | the collector's state file                                  |
    | `rules`        | which messages wait, a group too small to file, back-off   |
    | `links`        | the links in a group and the words sent with them           |
    | `counts`       | what a filed group holds: messages, photos, files, links    |

Why is it one package?
    Any room that collects a person's messages into groups needs these
    parts: the diary reads the rule, and a room that files each group as
    one card needs the collector too. They are generic and do no Matrix
    reads, because a stacklet never imports another stacklet's code, so
    the shared parts live in the framework.

Why does the package re-export the grouping names only?
    The diary imports these names from `stack.message_groups`, and they
    are all it needs. The grouping rule is stdlib only, so importing the
    package costs nothing. The collector logs with loguru, which only the
    containers have, so a caller imports it from its own module.
"""

from .grouping import (
    GROUP_WINDOW_S,
    Groupable,
    MessageGroup,
    group_messages,
    is_close_marker,
    is_queued,
)

__all__ = [
    "GROUP_WINDOW_S",
    "Groupable",
    "MessageGroup",
    "group_messages",
    "is_close_marker",
    "is_queued",
]
