"""The services Forgejo talks to on the stack network, for its tests.

A test runs this file in a container of its own, on a network of its own.
It listens on the ports of the memory curator and of core's tools server.
For each POST it prints the host and port that the sender asked for.
`docker logs` then shows which deliveries arrived, and under which name.

It is also a single sign-on provider. Every login there is Lisa's, and any
code is good. The token has no real signature, because Forgejo does not check
the signature of a token that it fetched itself.

It imports the standard library only, because it runs in a plain Python image.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CURATOR_PORT = 8090
TOOLS_PORT = 8001

ISSUER = f"http://stack-test-provider:{CURATOR_PORT}"
CLIENT_ID = "forgejo"
PERSON = {"sub": "lisa-1", "preferred_username": "lisa", "email": "lisa@springfield.example"}


class StandIn(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        """The provider's discovery document, whatever the path."""
        self._answer({"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                      "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/keys"})

    def do_POST(self) -> None:
        """A webhook delivery, or Forgejo asking for the token of a login."""
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        print("POST", self.headers["Host"], self.path, flush=True)
        self._answer({"access_token": "t", "token_type": "Bearer", "id_token": _id_token()})

    def _answer(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _id_token() -> str:
    now = int(time.time())
    claims = {**PERSON, "iss": ISSUER, "aud": CLIENT_ID, "iat": now, "exp": now + 600}
    return ".".join(base64.urlsafe_b64encode(part).rstrip(b"=").decode() for part in (
        json.dumps({"alg": "RS256", "typ": "JWT"}).encode(), json.dumps(claims).encode(), b"unsigned"))


if __name__ == "__main__":
    tools = ThreadingHTTPServer(("", TOOLS_PORT), StandIn)
    threading.Thread(target=tools.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("", CURATOR_PORT), StandIn).serve_forever()
