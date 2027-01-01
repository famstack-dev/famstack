"""Docs CLI dispatcher, executed inside stack-core-bot-runner.

The host-side `stack docs <cmd>` dispatchers `docker exec` into the
bot-runner container and invoke this entry point. The container already
has aiohttp, loguru, yaml and the rendered Paperless and AI settings.
The host CLI therefore needs only the standard library, and the pipeline
is the one that the archivist bot runs.

The pattern is deliberately reusable: any stacklet CLI that needs
non-stdlib deps can grow its own `cli_entrypoint.py` here and a thin
dispatcher on the host. Beats either "install aiohttp on the host" or
"duplicate HTTP code in urllib".

Commands:

    show <id> [--content]           pretty-print Paperless state
    classify <id> [--dry] [--json]  classify + apply (--dry previews,
                                    --json dumps raw LLM output)
    reformat <id> [--dry] [--raw]   reformat OCR + apply content
                                    (--dry previews, --raw dumps markdown)
    reprocess <id|range>... [--msg "hint"]
                                    full pipeline (classify + reformat
                                    + mirror), accepts ids and ranges
                                    like `1-13`; missing ids skipped
                                    silently. --msg adds a user
                                    clarification to the classify prompt.
                                    Respects bot.toml [settings] flags:
                                    --[no-]reformat --no-mirror --dry
    mirror <id> [<id>...] [--dry]   push current Paperless state to the
                                    family/memory vault (no LLM). Useful
                                    for backfilling existing docs into
                                    a freshly-installed memory vault.
    capture "<text>" --by <person> [--bucket <scope>]
                                    file a note into the memory vault
                                    through the archivist's own pipeline.
                                    Reached as `stack memory capture`;
                                    it lives here only while the capture
                                    pipeline does. See cli/capture.py.
    reprocess-note                  what a filed note would be refiled
                                    as, written nowhere: the card in on
                                    stdin as JSON, the proposed file out.
                                    Reached as `stack memory reprocess`.
                                    See cli/reprocess_note.py.
    source                          a question about one document:
                                    JSON on stdin and stdout.
                                    Reached as `stack memory source`,
                                    which checks who may read it first.
                                    See cli/source.py.
    page <id> <n>                   page n of one document as a picture,
                                    JSON on stdout. Reached as
                                    `stack memory look`, which checks
                                    who may read it first. See cli/page.py.
    migrate-photos-to-notes [--trailer "<line>"]
                                    move the photos filed as bookmarks
                                    to notes; run by migration
                                    docs/0001 on `stack up docs`, not
                                    by hand. Answers in JSON.
    tags [--types] [--used|--unused] [--owner=N]
                                    list tags or document_types
    tags merge <from> <to> [--type] [--dry]    retag docs, drop source
    tags prune --lang <de|en> [--dry]          delete unused seeded entries
    tags delete <name> [--type] [--dry]        delete (refuses if in use)

Every write command accepts `--dry` and `--dry-run` interchangeably.

Each subcommand lives in cli/<name>.py as a single `async def run(...)`.
This file routes on argv[0]. It provides the shared aiohttp session, the
Paperless client and the classifier.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app")  # stack.resolve_model, stack.prompt

# This file runs as a script (`stack.bot_runner.call` starts it in the bot
# runner), so it says once where the stacklets are, and imports the
# archivist's modules as the package `stacklets.docs`. Its reprocess path
# reads memory's as `stacklets.memory`, as the archivist does at upload
# time, and sees the same vocabulary.
from stack.stacklet_code import import_stacklets

import_stacklets([Path(__file__).resolve().parents[2]])

import aiohttp  # noqa: E402

from stacklets.docs.bot.pipeline import Classifier, PaperlessAPI  # noqa: E402

from stacklets.docs.bot.cli import (  # noqa: E402
    capture, classify, migrate_photos_to_notes, mirror, page, reformat, reprocess,
    reprocess_note, show, source, tags,
)
from stacklets.docs.bot.cli._shared import err  # noqa: E402


_HANDLERS = {
    "show": show.run,
    "classify": classify.run,
    "reformat": reformat.run,
    "reprocess": reprocess.run,
    "mirror": mirror.run,
    "tags": tags.run,
    "capture": capture.run,
    "reprocess-note": reprocess_note.run,
}


async def main(argv: list[str]) -> int:
    if not argv:
        _usage()
        return 2

    cmd, *rest = argv
    # Runs on the first `stack up docs`, before core's env carries the
    # Paperless token, and needs only the family memory.
    if cmd == "migrate-photos-to-notes":
        return await migrate_photos_to_notes.run(rest)

    fn = _HANDLERS.get(cmd)
    if not fn and cmd not in ("source", "page"):
        err(f"Unknown command: {cmd}")
        _usage()
        return 2

    paperless_url = os.environ.get("PAPERLESS_URL", "")
    paperless_token = os.environ.get("PAPERLESS_TOKEN", "")
    if not paperless_url or not paperless_token:
        err("PAPERLESS_URL / PAPERLESS_TOKEN not set — bot-runner env missing docs creds.")
        return 1

    async with aiohttp.ClientSession() as http:
        paperless = PaperlessAPI(http, paperless_url, paperless_token)
        # It makes its own model client, because a stack can have no AI server.
        if cmd == "source":
            return await source.run(paperless)
        if cmd == "page":
            return await page.run(paperless, rest)
        classifier = Classifier.from_endpoint(
            os.environ.get("OPENAI_URL", ""),
            os.environ.get("OPENAI_KEY", ""),
            language=os.environ.get("LANGUAGE", "en"),
        )
        return await fn(paperless, classifier, rest)


def _usage() -> None:
    err((__doc__ or "").rstrip())


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
