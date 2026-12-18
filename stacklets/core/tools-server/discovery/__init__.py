"""What the root of the tools server answers.

A caller that is not a browser (the bot runner, curl) reads `DISCOVERY`,
the commands the host API offers. A browser goes on to the dashboard.
A person who types the address wants a page, not JSON.

    is_browser("text/html,application/xhtml+xml")    # True
    is_browser("application/json")                   # False
"""

DISCOVERY = {
    "version": "0.2.1",
    "commands": {
        "status":   {"needs_stacklet": False, "description": "Server status overview"},
        "list":     {"needs_stacklet": False, "description": "List all stacklets and their state"},
        "config":   {"needs_stacklet": False, "description": "Show stack.toml configuration"},
        "up":       {"needs_stacklet": True,  "description": "Start a stacklet", "params": ["stacklet"]},
        "down":     {"needs_stacklet": True,  "description": "Stop a stacklet", "params": ["stacklet"]},
        "restart":  {"needs_stacklet": True,  "description": "Restart a stacklet", "params": ["stacklet"]},
        "env":      {"needs_stacklet": True,  "description": "Render environment variables", "params": ["stacklet"]},
        "logs":     {"needs_stacklet": True,  "description": "Get container logs", "params": ["stacklet", "tail", "grep"]},
    },
}


def is_browser(accept: str) -> bool:
    """Whether an `Accept` header asks for a page."""
    return "text/html" in accept
