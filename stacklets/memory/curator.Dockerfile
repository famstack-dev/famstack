# curator.Dockerfile: slim runtime for the memory curator.
#
# Deliberately NOT the bot-runner image: the curator needs python,
# git, loguru, and the OpenAI SDK (the framework LLM client behind the
# diary and the AI boxes). No Matrix, no libolm, no PDF stack. Code arrives by
# bind mount (see docker-compose.yml), same as the bot-runner, so
# code changes don't need an image rebuild; tzdata makes the
# WIKI_NIGHTLY local time honest inside the container.
#
# ffmpeg is the one heavy addition. The nightly diary runs in THIS
# container (curator.py subprocesses the compiler rather than exec-ing
# into the bot-runner), and the diary archives the media it publishes:
# voice notes need an AAC copy Safari can play, photographs need a
# bounded one a page can carry. Without it here the nightly run files
# originals and no page can show them.

FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git tzdata ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# jsonschema checks a change to a card against its type's schema
# (`card_schema.py`); the host CLI never validates, it asks this container.
#
# anyio carries the TLS connections of the openai client. 4.14.2 hardens how it encodes
# international host names. The floor also changes this line, because a
# cached layer would otherwise keep the version it first resolved.
RUN pip install --no-cache-dir "loguru>=0.7,<1.0" "openai>=1.50,<3.0" \
    "jsonschema>=4.18,<5" "anyio>=4.14.2"

RUN adduser --disabled-password --uid 1000 curator
USER curator

CMD ["python", "-u", "/stacklets/memory/bot/curator.py"]
