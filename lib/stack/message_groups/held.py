"""held: `HeldMessage`, the record of one message that waits in a collector until its group is filed.

    line = HeldMessage("$l1", "@marge:simpson", 1700000000000, "text", "Lisa wants blue squares")
    photo = HeldMessage("$p1", "@marge:simpson", 1700000060000, "image", "",
                        url="mxc://simpson/quilt", mime="image/jpeg", filename="quilt.jpg")
    HeldMessage.from_record(line.to_record()) == line   # True

What is it?
    The collector (`collector`) keeps each message a person sends to a
    grouping room until the message's group closes. `HeldMessage` is what
    it keeps: who sent the message, when, what kind it is and its words.
    An upload also keeps its address, type and name, because it is
    downloaded only when its group is filed. `sign` is the id of the
    reaction that shows a group is being collected. The collector sets it
    on a group's first message, and removes the reaction when the group is
    done.

    `stack.matrix.messages.held_message` makes one from a Matrix event.
    The grouping rule reads it as a `Groupable` (`grouping`).

Why is it frozen?
    A held message is shared by the collector's state, the open group and
    the filing. A change made in one place must not appear in another by
    accident. An edit or a sign therefore makes a new record
    (`dataclasses.replace`), and the collector puts it in the old one's
    place.

Why a record with fixed keys?
    The collector saves its state as JSON (`store`). `to_record` writes the
    keys the state file has always had, and `from_record` reads them back.
    A key that is not set (no upload, no sign) is left out of the record.

        line.to_record()
        # {"event_id": "$l1", "sender": "@marge:simpson", "ts": 1700000000000,
        #  "kind": "text", "body": "Lisa wants blue squares", "caption": ""}
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["HeldMessage"]

# The keys a record has only when they are set: an upload's three, and the sign.
_OPTIONAL = ("url", "mime", "filename", "sign")


@dataclass(frozen=True)
class HeldMessage:
    """One held message: `kind` is `text`, `voice`, `image` or `file`.

        HeldMessage("$end", "@marge:simpson", 1700000240000, "text", "--")

    `body` is the message's words without a reply's quoted fallback.
    `caption` is the words sent with an upload. `duration_ms` and `parent`
    are always None, because the grouping rule asks for them and a held
    message has neither: a quote reply is an ordinary message here.
    """

    event_id: str
    sender: str
    ts: int
    kind: str
    body: str = ""
    caption: str = ""
    url: str | None = None
    mime: str | None = None
    filename: str | None = None
    sign: str | None = None

    @property
    def duration_ms(self) -> int | None:
        """Always None: a held voice message is grouped like a line."""
        return None

    @property
    def parent(self) -> str | None:
        """Always None: a held message never joins a thread's group."""
        return None

    def to_record(self) -> dict:
        """The message as the state file's JSON object, without the keys that are not set.

            HeldMessage("$l1", "@marge:simpson", 1700000000000, "text", "hi").to_record()
            # {"event_id": "$l1", "sender": "@marge:simpson", "ts": 1700000000000,
            #  "kind": "text", "body": "hi", "caption": ""}
        """
        record = {"event_id": self.event_id, "sender": self.sender, "ts": self.ts,
                  "kind": self.kind, "body": self.body, "caption": self.caption}
        for key in _OPTIONAL:
            if (value := getattr(self, key)) is not None:
                record[key] = value
        return record

    @classmethod
    def from_record(cls, record: dict) -> "HeldMessage":
        """The message a state file's JSON object records. Raises KeyError
        when `event_id`, `sender`, `ts` or `kind` is missing.

            HeldMessage.from_record({"event_id": "$l1", "sender": "@marge:simpson",
                                     "ts": 1700000000000, "kind": "text", "body": "hi"})
            # HeldMessage("$l1", "@marge:simpson", 1700000000000, "text", "hi")
        """
        return cls(record["event_id"], record["sender"], int(record["ts"]), record["kind"],
                   record.get("body", ""), record.get("caption", ""),
                   **{key: record.get(key) for key in _OPTIONAL})
