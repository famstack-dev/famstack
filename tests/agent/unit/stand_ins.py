"""Local HTTP stand-ins for the adapter's tests: Synapse, the cards API, the speech server.

The agent's bot talks to three services besides the AI server. Each
stand-in answers the requests of the bot as the real service does. It
records them for the test to read. They run on pytest-httpserver's port on
localhost, because the unit lane refuses any other address.

    homeserver = Homeserver(httpserver)
    homeserver.config["!family:home.test"] = {"voice": "on"}     # the room's `!config`
    ...                                             # the bot answers
    homeserver.sent[-1]["body"]                     # what it posted

The AI server's stand-in is `ModelServer` (`test_agent_own_runtime`). The
fixtures that make them are in `matrix_harness`.
"""

from __future__ import annotations

import itertools
import json
import re
from urllib.parse import unquote

from .paths import FIXTURES
from stack.ai.voice import voice_table
from werkzeug.wrappers import Response

__all__ = ["SPEECH_KEY", "VOICES", "Homeserver", "MemoryCards", "SpeechServer"]

SPEECH_KEY = "speech-key"
# The voice table as stack.toml may set it: English named for a server
# that is no oMLX, German the stack's own voice clone.
VOICES = voice_table({"en": {"model": "tts-1", "voice": "nova"}})


class Homeserver:
    """Accepts what the bot sends and uploads. Each message gets the next `$sent-N`.

    Keeps the bot's room config (`!config`) as Synapse keeps room account
    data: `config` by room id, 404 for a room nobody configured.

    With `refuses` set to an HTTP status, it answers each message with that
    error and keeps it in `refused`. `refuses_what` picks the messages by
    their content, every one unless set.

    Serves the files of its media repository: `media` by media id, 404 for
    one it has not, 500 for `None`. Serves the events a room has: `events`
    by event id, 404 for an unknown one, 500 for `None`. Records each
    download, each event read and each typing notice.
    """

    def __init__(self, httpserver):
        self.sent: list[dict] = []
        self.refuses = 0
        self.refuses_what = lambda content: True
        self.refused: list[dict] = []
        self.uploads: list[bytes] = []
        self.config: dict[str, dict] = {}
        self.media: dict[str, bytes | None] = {}
        self.downloads: list[str] = []
        self.events: dict[str, dict | None] = {}
        self.read: list[str] = []
        self.typing: list[tuple[str, bool]] = []
        self._ids = itertools.count(1)
        account_data = re.compile(r".*/rooms/[^/]+/account_data/dev\.famstack\.room$")
        httpserver.expect_request(account_data, method="GET").respond_with_handler(self._config)
        httpserver.expect_request(account_data, method="PUT").respond_with_handler(self._configure)
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/send/[^/]+/[^/]+$"),
                                  method="PUT").respond_with_handler(self._send)
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/typing/.*"),
                                  method="PUT").respond_with_handler(self._type)
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/event/[^/]+$"),
                                  method="GET").respond_with_handler(self._event)
        httpserver.expect_request(re.compile(r"/_matrix/client/v1/media/download/[^/]+/[^/]+$"),
                                  method="GET").respond_with_handler(self._download)
        httpserver.expect_request("/_matrix/media/v3/upload", method="POST") \
            .respond_with_handler(self._upload)
        self.url = httpserver.url_for("").rstrip("/")

    def _send(self, request):
        if self.refuses and self.refuses_what(json.loads(request.data)):
            self.refused.append(json.loads(request.data))
            return Response(json.dumps({"errcode": "M_UNKNOWN", "error": "refused"}),
                            status=self.refuses, content_type="application/json")
        event_id = f"$sent-{next(self._ids)}"
        self.sent.append({"event_id": event_id, **json.loads(request.data)})
        return Response(json.dumps({"event_id": event_id}), content_type="application/json")

    def _config(self, request):
        config = self.config.get(_room_of(request))
        if config is None:
            return Response(json.dumps({"errcode": "M_NOT_FOUND"}), status=404,
                            content_type="application/json")
        return Response(json.dumps(config), content_type="application/json")

    def _configure(self, request):
        self.config[_room_of(request)] = json.loads(request.data)
        return Response("{}", content_type="application/json")

    def _type(self, request):
        self.typing.append((_room_of(request), json.loads(request.data)["typing"]))
        return Response("{}", content_type="application/json")

    def _event(self, request):
        event_id = unquote(request.path.rsplit("/", 1)[1])
        self.read.append(event_id)
        return self._found(self.events, event_id)

    def _download(self, request):
        server, media_id = request.path.rsplit("/", 2)[1:]
        self.downloads.append(f"mxc://{server}/{media_id}")
        if self.media.get(media_id) is None:
            return self._found(self.media, media_id)
        return Response(self.media[media_id], content_type="image/png")

    def _found(self, kept: dict, key: str):
        if key not in kept:
            return Response(json.dumps({"errcode": "M_NOT_FOUND"}), status=404,
                            content_type="application/json")
        if kept[key] is None:
            return self._failed()
        return Response(json.dumps(kept[key]), content_type="application/json")

    @staticmethod
    def _failed():
        return Response(json.dumps({"errcode": "M_UNKNOWN"}), status=500,
                        content_type="application/json")

    def _upload(self, request):
        self.uploads.append(request.data)
        return Response(json.dumps({"content_uri": f"mxc://home.test/upload-{len(self.uploads)}"}),
                        content_type="application/json")


class MemoryCards:
    """memory's cards API (`GET /people`, `/card/<id>`, `/find?type=`): the
    family's `people` and `lists` as card dicts, nothing for a type it lacks.
    A person's line has the `meta` its dict names.

    A change of a list (`POST /lists/changes`) works for every item. `ticked` keeps the items of each tick.
    A list in `missing_lists` is not there, and git fails for an item in `failing_items`."""

    def __init__(self, httpserver):
        self.people: list[dict] = []
        self.lists: list[dict] = []
        self.ticked: list[list[str]] = []
        self.missing_lists: set[str] = set()
        self.failing_items: set[str] = set()
        httpserver.expect_request("/people").respond_with_handler(
            lambda _: Response(json.dumps({"people": [self._person(p) for p in self.people]}),
                               content_type="application/json"))
        httpserver.expect_request(re.compile(r"/card/.+")).respond_with_json({"meta": {}})
        httpserver.expect_request("/find").respond_with_handler(self._find)
        httpserver.expect_request("/lists/changes", method="POST").respond_with_handler(self._change)
        self.url = httpserver.url_for("").rstrip("/")

    @staticmethod
    def _person(person: dict) -> dict:
        return {"meta": {}, "person_page": person["id"].removeprefix("person-"), **person}

    def _change(self, request):
        change = request.get_json()
        if change["list"] in self.missing_lists:
            return self._problem(404, "no_list", f"no list {change['list']!r}. Lists: groceries")
        if self.failing_items & set(change["items"]):
            return self._problem(500, "failed", "git failed")
        if change["action"] == "tick":
            self.ticked.append(change["items"])
        did = {"tick": "ticked off {} on a list", "add": "added {} to a list"}[change["action"]]
        return Response(json.dumps({"action": change["action"], "said": did.format("; ".join(change["items"])),
                                    "after": [{"list": change["list"], "changed": True}]}),
                        content_type="application/json")

    @staticmethod
    def _problem(status: int, code: str, detail: str):
        return Response(json.dumps({"status": status, "code": code, "detail": detail}), status=status,
                        content_type="application/problem+json")

    def _find(self, request):
        cards = self.lists if request.args.get("type") == "list" else []
        return Response(json.dumps({"cards": cards}), content_type="application/json")


class SpeechServer:
    """`POST /v1/audio/speech`, OpenAI-shaped.

    It records each request and the key it carried, and answers Ogg Opus. It
    refuses as oMLX refuses a model it has not downloaded: every model
    (`refuses`), or those in `lacks`."""

    # 1.2 s of silence as Ogg Opus (ffmpeg, libopus), the format the speech server sends.
    AUDIO = (FIXTURES / "voice-1200ms.ogg").read_bytes()

    def __init__(self, httpserver):
        self.requests: list[dict] = []
        self.keys: list[str | None] = []
        self.refuses = False
        self.lacks: set[str] = set()
        self.empty = False
        httpserver.expect_request("/v1/audio/speech", method="POST") \
            .respond_with_handler(self._speak)
        self.url = httpserver.url_for("").rstrip("/")

    def _speak(self, request):
        self.requests.append(request.get_json())
        self.keys.append(request.headers.get("Authorization"))
        model = self.requests[-1]["model"]
        if self.refuses or model in self.lacks:
            return Response(json.dumps({"detail": f"Model '{model}' not found"}), status=404,
                            content_type="application/json")
        if self.empty:
            return Response(b"", content_type="audio/ogg")
        return Response(self.AUDIO, content_type="audio/ogg")


def _room_of(request) -> str:
    return unquote(request.path.split("/rooms/")[1].split("/")[0])
