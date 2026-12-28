"""stack.bucket: the names inside a bucket of the memory, and which of them is a topic.

    DEFAULT_SHARED_BUCKET          # "family", for a stack.toml that names none
    is_topic_id("camping")         # True
    is_topic_id("lists")           # False: a folder every bucket keeps for itself

A bucket is the top folder of one person or of everyone. A topic is a folder
inside a bucket, next to the bucket's own folders. The host API checks where
the agent files a note, and the memory checks what a topic may be named.
Both read the names here, because two copies of them would disagree.

It is apart from `stack.vault`, because the host and the framework import no
part of the vault's layout. `stack.vault` hands these names on to the
stacklets. No I/O, standard library only.
"""

from __future__ import annotations

import re

DEFAULT_SHARED_BUCKET = "family"

# The folders a bucket files records into. A folder of a bucket that holds
# one of them is a topic (`family/itchy-scratchy-land/notes/...`).
CAPTURE_FOLDERS = ("notes", "bookmarks", "emails", "documents")

# The folders of the people's cards and of the diary, inside the shared bucket.
PEOPLE_DIR = "people"
DIARY_DIR = "diary"

# Names a topic never gets, because a bucket's own folders and pages use them. They
# are the capture folders the mirror writes, the correspondents and the family's
# lists. The rescue folder and the `about` pages of older releases are reserved
# too. Topics nest inside a bucket, and only names inside one can collide.
RESERVED_TOPIC_IDS = frozenset({
    "notes", "bookmarks", "documents", "correspondents", "lists", "_unfiled", "about",
})

# Every name inside a bucket that is no topic: the reserved names and the
# other folders a bucket files into.
NOT_TOPIC_IDS = RESERVED_TOPIC_IDS | {*CAPTURE_FOLDERS, PEOPLE_DIR, DIARY_DIR}

_TOPIC_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def is_topic_id(name: str) -> bool:
    """Whether `name` can be a topic's id, which is also its folder's name.

    An id of digits alone counts, because the archivist names the topic of
    the room "Topic: 2026" that way.

    >>> is_topic_id("itchy-scratchy-land"), is_topic_id("2026")
    (True, True)
    >>> is_topic_id("lists"), is_topic_id("../homer"), is_topic_id("")
    (False, False, False)
    """
    return bool(_TOPIC_ID.fullmatch(name)) and name not in NOT_TOPIC_IDS
