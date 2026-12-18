FROM python:3.12-slim

WORKDIR /app

# git reads the memory repo's history: when a linked card was removed.
# tzdata: the dashboard's "today" is the instance's (`TIMEZONE`).
RUN apt-get update && apt-get install -y --no-install-recommends git tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .
COPY access.py .
COPY wiki_door.py .
COPY browser_checks.py .
COPY resolver.py .
COPY cards_page.py .

COPY cards/ cards/
COPY memory_ui/ memory_ui/
COPY memory_home/ memory_home/
COPY dashboard_page.py .
COPY discovery/ discovery/
COPY family_view.py .
COPY activity_widget.py .
COPY person_tone.py .

COPY stack_widget.py .
COPY run_words.py .
COPY setup_page.py .
COPY ai_step.py .
COPY first_words_step.py .

COPY service_card.py .
COPY status_pills.py .
COPY live_routes.py .
COPY phone_page.py .
COPY sign_in_guide.py .
COPY phone_reach.py .

COPY qr_code.py .
COPY devices/ devices/
COPY person_profile/ person_profile/
COPY dashboard/ dashboard/
# The `stack` library (lib/stack) is not copied: compose mounts it at
# /app/stack, as it does for the bot-runner.

# --gecos "" suppresses the interactive Full Name/Room/Phone prompts
RUN adduser --disabled-password --gecos "" --uid 1000 tools
USER tools

# Three listeners (access.py): 8000 for the stack's containers, never
# published; 8001, published as 42000, which serves the links, the
# dashboard and the memory's pages; 8002, the host's writes to the memory,
# published on this Mac only.
CMD ["python", "server.py"]
