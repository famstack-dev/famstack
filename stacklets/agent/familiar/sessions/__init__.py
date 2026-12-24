"""Conversation history, compaction, turn records and feedback types on disk.

Every chat room or thread keeps its own history in pi's session format
(JSONL). Compaction folds older turns into a short digest when the history
grows past its token budget. Turn records, the prefill log and the `Feedback`
record type sit next to the conversations for tuning and analysis.

    from familiar.sessions import Conversations, Prompt, Records

    conversations = Conversations(records_dir / "conversations", "famstack")
    records = Records(records_dir, "famstack")
    records.keep(turn, conversation, result, sent=["$answer"])

This package exists because storage, compaction and records share one file
format. It depends only on `familiar.kernel` for type annotations. Other
packages import only the names listed in `__all__`.
"""

from __future__ import annotations

from .compaction import (
    CHARS_PER_TOKEN,
    DIGEST_HEAD,
    IMAGE_TOKENS,
    NOTE_HEAD,
    digest,
    starts_turn,
    tokens_of,
    words_of,
)
from .conversation import Conversation
from .conversations import Conversations
from .feedback import Feedback
from .prefill import PREFILL_TURNS, PrefillLog
from .prompt import Prompt
from .records import Records
from .session_format import (
    SESSION_VERSION,
    file_name,
    from_entry,
    header,
    key_of,
    now_iso,
    now_ms,
    read_file,
    to_entry,
    usage_record,
)
from .turn_records import TurnRef, find_turn

__all__ = [
    "CHARS_PER_TOKEN",
    "DIGEST_HEAD",
    "IMAGE_TOKENS",
    "NOTE_HEAD",
    "PREFILL_TURNS",
    "SESSION_VERSION",
    "Conversation",
    "Conversations",
    "Feedback",
    "PrefillLog",
    "Prompt",
    "Records",
    "TurnRef",
    "digest",
    "file_name",
    "find_turn",
    "from_entry",
    "header",
    "key_of",
    "now_iso",
    "now_ms",
    "read_file",
    "starts_turn",
    "to_entry",
    "tokens_of",
    "usage_record",
    "words_of",
]
