"""A family member's phone, as core's home address sees it.

    with paired_phone(test_stack, "homer") as phone:
        phone.opens("/card/person-homer").status    # 200

The phone is paired as the family pairs one: `stack devices pair`, and then
the link opened. The tests get it as the fixture `phone`.
"""

from __future__ import annotations

import http.client
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import Message
from typing import NamedTuple

HOME_ADDRESS = ("localhost", 42000)


class Opened(NamedTuple):
    """What the home address answered. A redirect is not followed."""

    status: int
    headers: Message
    body: bytes


@dataclass(frozen=True)
class Phone:
    """A browser with the cookie of its pairing, "" for one that is not paired."""

    cookie: str = ""

    def opens(self, address: str) -> Opened:
        """The answer to a path of the home address, or to a whole link to it."""
        path = urllib.parse.urlsplit(address)._replace(scheme="", netloc="").geturl()
        conn = http.client.HTTPConnection(*HOME_ADDRESS, timeout=30)
        try:
            conn.request("GET", path, headers={"Cookie": self.cookie})
            answer = conn.getresponse()
            return Opened(answer.status, answer.headers, answer.read())
        finally:
            conn.close()


@contextmanager
def paired_phone(test_stack, person: str) -> Iterator[Phone]:
    """A new phone of `person`. It is removed again when the block ends, also
    when the pairing fails halfway."""
    before = {d["id"] for d in test_stack.run("devices", "--json")["devices"]}
    try:
        answer = Phone().opens(test_stack.run("devices", "pair", person, "--json")["link"])
        cookies = [c.split(";", 1)[0] for c in answer.headers.get_all("Set-Cookie") or []]
        cookie = next((c for c in cookies if c.startswith("stack-device=")), "")
        assert cookie, f"the pairing link set no device cookie: {answer.status} {cookies}"
        yield Phone(cookie)
    finally:
        for device in test_stack.run("devices", "--json")["devices"]:
            if device["id"] not in before:
                test_stack.run("devices", "remove", device["id"])
