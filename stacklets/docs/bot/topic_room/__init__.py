"""topic_room: the archivist's parts that only a topic room has.

    from .topic_room.filing import file_group
    from .topic_room.desk import ArchivistDesk, sign_collecting, lift_sign
    from .topic_room.texts import topic_welcome, entries_switch_text

What is in the package?
    | Module    | What it holds                                                |
    |-----------|--------------------------------------------------------------|
    | `filing`  | the order in which a closed group is filed, and its `Desk`   |
    | `desk`    | the archivist's `Desk`, and the 📥 of a group being collected |
    | `notice`  | the notice a topic room gets when a group is filed           |
    | `texts`   | the welcome and the answer to a switch of the `entries` mode |

Why is it apart from the collecting of groups?
    Holding a person's messages until they form one group is generic and
    lives in `stack.message_groups`. A topic room adds what is its own:
    its words, its notice and how a group becomes the topic's entry.
"""
