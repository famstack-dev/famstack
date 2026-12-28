# Dockerfile: the agent's container: familiar and its famstack adapter.
#
# The image holds only Python and the packages the adapter imports. Compose
# mounts the code read-only (the stacklet at /app/stacklets/agent, the
# framework at /app/stack), so an edit and a restart take effect without a
# rebuild, and the image never holds a second copy of the code.

FROM python:3.12-slim

# libolm is needed by matrix-nio for E2E encryption; gcc builds its binding.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libolm-dev \
    && rm -rf /var/lib/apt/lists/*

# The same ranges as the bot runner's requirements, so the agent runs the
# framework (`stack.bot`, `stack.ai`) on the versions core tests it with.
# anyio carries the TLS connections of the openai client. 4.14.2 hardens how
# it encodes international host names.
RUN pip install --no-cache-dir \
    "matrix-nio[e2e]>=0.25,<1.0" \
    "pycryptodome>=3.15" \
    "aiohttp>=3.9,<4.0" \
    "loguru>=0.7,<1.0" \
    "Pillow>=10.0,<12.0" \
    "PyYAML>=6.0,<7.0" \
    "markdown>=3.5,<4.0" \
    "openai>=1.50,<3.0" \
    "anyio>=4.14.2" \
    "typing_extensions>=4.5"

# User 1000, as core's bot runner and the agent images of earlier releases,
# so the agent can write in the data folder they wrote before.
RUN adduser --disabled-password --uid 1000 agent
USER agent

WORKDIR /app
ENV PYTHONPATH=/app
CMD ["python", "-u", "-m", "stacklets.agent.bot.main"]
