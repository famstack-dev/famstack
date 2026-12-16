"""Agent runtime tool for read-only family memory search.

`memory_search` prints vault paths such as `family/documents/2026/03/x.md`.
They name cards in the family memory, and no part of the memory is on the
agent's disk. A model that reads such a path with `read_file` gets "not
found". It then tries `list_dir`, and it can use every round of a turn
before it says that the letter does not exist. The search result and the
"not found" errors of those two tools therefore name the command that
opens a card. The model reads the way to the card in the answer itself,
because it does not always remember its skill.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys

from nanobot.agent.tools.base import Tool, tool_parameters
from nanobot.agent.tools.schema import (
    ArraySchema,
    IntegerSchema,
    StringSchema,
    tool_parameters_schema,
)

from room_people import audience_env
from turn import current as current_turn


# Hits past the first handful rarely hold the answer and cost prefill.
MAX_HITS = 8

# Said once under the hits, next to the paths it is about.
HOW_TO_OPEN = ("Open a result in full with `stack memory card <path>`. "
               "read_file and list_dir cannot reach these paths.")

# nanobot 0.3.5's answers for a path that is not on the agent's disk.
_FILE_NOT_FOUND = "Error: File not found:"
_DIR_NOT_FOUND = "Error: Directory not found:"


@tool_parameters(
    tool_parameters_schema(
        query=StringSchema(
            "Two to four literal keywords, words that appear on the page. "
            "Not a full question.",
            min_length=1,
        ),
        queries=ArraySchema(
            StringSchema("Keyword set for one search."),
            description="Up to three independent keyword sets, searched in "
                        "one call. Use instead of repeated search calls.",
            max_items=3,
            nullable=True,
        ),
        limit=IntegerSchema(
            description="Maximum number of results to return (at most 8).",
            minimum=1,
            maximum=8,
            nullable=True,
        ),
        scope=StringSchema(
            "Optional vault scope, such as family/itchy-scratchy-land. Leave empty for global search.",
            nullable=True,
        ),
        person=StringSchema(
            "Optional person the question is about, such as lisa. Added as "
            "a keyword: it ranks pages naming them higher, it does not "
            "hide pages that do not list them.",
            nullable=True,
        ),
        tag=StringSchema(
            "Optional tag filter.",
            nullable=True,
        ),
    )
)
class MemorySearchTool(Tool):
    """Search the family vault through the memory stacklet."""

    _scopes = {"core"}

    @property
    def name(self) -> str:
        return "memory_search"

    @property
    def description(self) -> str:
        return (
            "Search the family memory vault by keywords. Most relevant first: a page "
            "with a rare keyword ranks above pages with only common ones. Each result "
            "has date, persons, vault path, title, the matching line, which keywords "
            "matched, and a source link for notes, bookmarks and diary cards. Use before answering "
            "factual questions about family people, plans, documents, notes, "
            "bookmarks, or topics."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(
        self,
        query: str | None = None,
        queries: list[str] | None = None,
        limit: int | None = None,
        scope: str | None = None,
        person: str | None = None,
        tag: str | None = None,
    ) -> str:
        """Run one search, or up to three from `queries`, and return the hits.

        Either `query` or `queries` is enough. The schema marks neither as
        required, so a model that sends only `queries` gets its searches,
        not a crash on a missing argument. With neither, the model gets an
        error it can act on and no search runs.
        """
        # `queries` batches independent lookups into one tool call, so
        # one LLM iteration answers a question that needs two or three
        # searches. Each iteration costs a prompt prefill; the searches
        # themselves are cheap and run concurrently.
        batch = [q for q in (queries or []) if q and q.strip()]
        if not batch and query and query.strip():
            batch = [query]
        if not batch:
            return "Error: give `query` with two to four keywords, or `queries`."
        batch = batch[:3]
        # Every hit is prompt the model reads before its next step: about
        # 150 tokens each, and 5-7 s of local prefill per 1k tokens.
        limit = min(limit or 5, MAX_HITS)
        searched = await asyncio.gather(
            *(self._search_one(q, limit, scope, person, tag) for q in batch)
        )
        results = [text for text, _ in searched]
        if len(batch) == 1:
            answer = results[0]
        else:
            answer = "\n\n".join(
                f"## {q}\n{r}" for q, r in zip(batch, results)
            )
        if any(found for _, found in searched):
            answer = f"{answer}\n\n{HOW_TO_OPEN}"
        return answer

    async def _search_one(
        self,
        query: str,
        limit: int | None,
        scope: str | None,
        person: str | None,
        tag: str | None,
    ) -> tuple[str, bool]:
        """One search's text for the model, and whether it found anything."""
        # The CLI's query language is a regex, and adjacent words match
        # nothing. Join the model's keywords with `|` so each keyword
        # matches on its own. This replaces the CLI's `--nl` rewrite,
        # which made a second LLM call inside every multi-word search
        # (measured 2026-09-15: one full model call per search, on the
        # same GPU as the turn). The model now supplies the keywords.
        words = query.split()
        # The person is a keyword, not a filter. `--person` drops every
        # page whose frontmatter does not list them, and a diary entry
        # written by a parent about a child usually lists the parent.
        # As a keyword, the name ranks their pages up, and the ranking
        # weighs it low because it is on many pages.
        if person and person.lower() not in {w.lower() for w in words}:
            words.append(person)
        words = [re.escape(w) for w in words]
        pattern = "|".join(words) if len(words) > 1 else query
        args = [
            "stack",
            "memory",
            "search",
            pattern,
            "--limit",
            str(limit or 5),
        ]
        for flag, value in (("--scope", scope), ("--tag", tag)):
            if value:
                args.extend([flag, value])

        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # The room's people: the API reads the memory for them alone.
            env=audience_env(dict(os.environ), current_turn().people),
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=130)
        out = stdout.decode(errors="replace").strip()
        err = stderr.decode(errors="replace").strip()
        # `stack memory search` exits 1 for "nothing matched", which is an
        # answer. Only 2 and up (bad arguments, unreadable vault) are
        # failures. Reporting an empty result as a failure tells the model
        # to try again when the honest reply is that there is nothing there.
        _log_search(query, pattern, proc.returncode, out)
        if proc.returncode not in (0, 1):
            return f"Error: memory search failed with exit {proc.returncode}: {err or out}", False
        # The status decides, not the text. A search that matched nothing
        # reaches here as the API's generic "(no output)" placeholder, which
        # reads like something went wrong; the model's next move after an
        # ambiguous non-answer is to ask again.
        if proc.returncode == 1 or not out:
            return "(no memory results)", False
        return out, True


def _log_search(query: str, pattern: str, returncode: int, out: str) -> None:
    """Write the query and the ranked result paths to the container log.

    nanobot logs the tool call but not its result, so a search that
    missed the page looked the same as a model that ignored it. Paths
    and matched keywords only: the excerpt is page text and stays out.
    """
    if returncode not in (0, 1):
        outcome, hits = f"error exit {returncode}", []
    else:
        # One block per result; its first line ends with the vault path.
        blocks = [b for b in out.split("\n\n") if b.strip()] if returncode == 0 else []
        hits = []
        for block in blocks:
            lines = block.strip().splitlines()
            path = lines[0].split()[-1]
            matches = next((ln.strip() for ln in lines[1:]
                            if ln.strip().startswith("matches:")), "")
            hits.append(f"{path}  {matches}".rstrip())
        outcome = f"{len(hits)} results"
    lines = [f"[memory_search] query={query!r} pattern={pattern!r} -> {outcome}"]
    lines += [f"  {i}. {hit}" for i, hit in enumerate(hits, 1)]
    print("\n".join(lines), file=sys.stderr, flush=True)


def _file_hint(path: str | None, answer):
    """read_file's answer, with the card command added to a missing page.

    Only a markdown path gets it, because every card is markdown. The
    answer stays nanobot's error, so the loop still treats it as one.
    """
    if not (str(answer).startswith(_FILE_NOT_FOUND) and (path or "").endswith(".md")):
        return answer
    from nanobot.agent.tools.base import ToolResult
    return ToolResult.error(
        f"{answer}\nThe family memory is not on this disk. If memory_search "
        f"printed this path, open it with `stack memory card {path}`.")


def _dir_hint(answer):
    """list_dir's answer, with the way into the memory added to a miss."""
    if not str(answer).startswith(_DIR_NOT_FOUND):
        return answer
    from nanobot.agent.tools.base import ToolResult
    return ToolResult.error(
        f"{answer}\nThe family memory is not on this disk. Find its cards "
        f"with memory_search, and open one with `stack memory card <path>`.")


def install() -> None:
    """Append MemorySearchTool to nanobot discovery without forking nanobot,
    and make read_file and list_dir name the way to a card they cannot find.

    The wrappers are `async def` because nanobot awaits every tool's
    `execute`.
    """
    from nanobot.agent.tools.filesystem import ListDirTool, ReadFileTool
    from nanobot.agent.tools.loader import ToolLoader

    original_read = ReadFileTool.execute
    original_list = ListDirTool.execute

    async def read_with_hint(self, path=None, **kwargs):
        return _file_hint(path, await original_read(self, path=path, **kwargs))

    async def list_with_hint(self, path=None, **kwargs):
        return _dir_hint(await original_list(self, path=path, **kwargs))

    ReadFileTool.execute = read_with_hint
    ListDirTool.execute = list_with_hint

    original = ToolLoader.discover

    def discover_with_memory(self: ToolLoader) -> list[type[Tool]]:
        tools = list(original(self))
        if MemorySearchTool not in tools:
            tools.append(MemorySearchTool)
        return tools

    ToolLoader.discover = discover_with_memory
