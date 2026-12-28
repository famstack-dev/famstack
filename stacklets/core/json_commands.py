"""The commands of the host API's JSON surface: their list, and the search tokens.

    json_commands.ALLOWED                 # {"status", "list", ..., "discover"}
    json_commands.DISCOVERY               # what `{"cmd": "discover"}` answers
    json_commands.search_tokens(stack)
    # {"PAPERLESS_TOKEN": "...", "IMMICH_API_KEY": "..."}

`famstack-api.py` takes a JSON request only when its command is in
`ALLOWED`, and runs it. The set comes from `DISCOVERY`, because a caller
must find every command there that the API takes.
"""

from __future__ import annotations

DISCOVERY = {
    "version": "0.2.1",
    "commands": {
        "status":   {"needs_stacklet": False, "description": "Server status overview"},
        "list":     {"needs_stacklet": False, "description": "List all stacklets and their state"},
        "config":   {"needs_stacklet": False, "description": "Show stack.toml configuration"},
        "up":       {"needs_stacklet": True,  "description": "Start a stacklet",
                     "options": ["stream", "surface"]},
        "down":     {"needs_stacklet": True,  "description": "Stop a stacklet"},
        "restart":  {"needs_stacklet": True,  "description": "Restart a stacklet"},
        "env":      {"needs_stacklet": True,  "description": "Render environment variables"},
        "logs":     {"needs_stacklet": True,  "description": "Get container logs", "options": ["tail", "grep"]},
        "family":   {"needs_stacklet": False, "description": "Show the family, or set it",
                     "options": ["action", "family"]},
        "chat_users": {"needs_stacklet": False,
                       "description": "Who has a chat account, and who has signed in"},
        "firewall": {"needs_stacklet": False,
                     "description": "Whether the Mac's firewall keeps phones away "
                                    "from the chat"},
        "configure": {"needs_stacklet": True, "options": ["answers"],
                      "description": "A stacklet's next setup form, or ready once the "
                                     "answers are applied"},
        "ai_recommended": {"needs_stacklet": False,
                           "description": "The settings recommended for this Mac, "
                                          "and the AI server the stack uses"},
        "ai_answer": {"needs_stacklet": False,
                      "description": "What the AI last answered the stack's one "
                                     "short question"},
        "ai_check": {"needs_stacklet": False,
                     "description": "Ask the AI one short question again, as "
                                    "'stack ai check' does, and keep the answer"},
        "ai_switch": {"needs_stacklet": False, "options": ["address", "key", "model"],
                      "description": "Use an AI server the stack does not manage, as "
                                     "'stack ai switch' does"},
        "ai_managed": {"needs_stacklet": False,
                       "description": "Use the engine the stack manages: write [ai] "
                                      "for it and start nothing, as 'stack ai switch "
                                      "managed --no-start' does"},
        "ai_welcome": {"needs_stacklet": False,
                       "description": "The AI's welcome, as text and MP3 audio"},
        "ai_intro": {"needs_stacklet": False,
                     "description": "The AI's introduction in its own words, as text "
                                    "and MP3 audio"},
        "ai_key": {"needs_stacklet": False,
                   "description": "Whether the key of the AI the stack manages is "
                                  "still the placeholder"},
        "devices": {"needs_stacklet": False,
                    "description": "The devices paired with the home address"},
        "devices_set": {"needs_stacklet": False,
                        "options": ["action", "person", "name", "key_hash", "id"],
                        "description": "Add, remove or mark as seen one paired device"},
        "devices_allow": {"needs_stacklet": False, "options": ["code", "as", "shared"],
                          "description": "Allow a browser that waits to join, as "
                                         "'stack devices allow' does"},
        "devices_dismiss": {"needs_stacklet": False, "options": ["code"],
                            "description": "End the request of a browser that waits "
                                           "to join, as 'stack devices dismiss' does"},
        "join_notice": {"needs_stacklet": False,
                        "options": ["kind", "browser", "system", "code", "since",
                                    "device", "by"],
                        "description": "Tell the Server room of a new device: a "
                                       "browser that waits, or one that was added"},
        "ai_new_key": {"needs_stacklet": False,
                       "description": "A new key for the AI the stack manages; the "
                                      "stacklets that use it restart on their own"},
        "search_tokens": {"needs_stacklet": False,
                                  "description": "The tokens core's tools server searches "
                                                 "documents and photos with"},
                "passwords": {"needs_stacklet": False, "options": ["people"],
                      "description": "The stored password of each family member "
                                     "named, for the pages that may show it"},
    },
}

ALLOWED = {*DISCOVERY["commands"], "discover"}

# The settings of core's env that hold the tokens of the two searches.
SEARCH_TOKENS = ("PAPERLESS_TOKEN", "IMMICH_API_KEY")


def search_tokens(stack) -> dict[str, str]:
    """The tokens of the document and the photo search, from core's env as
    it renders now. Empty for a service that is not set up.

    SAFETY: these are real secrets, while the `env` command hides them. The
    caller names none, and the host API answers this only to core's token.
    Never log the answer.
    """
    env = stack.env("core")
    return {name: env.get(name, "") for name in SEARCH_TOKENS}
